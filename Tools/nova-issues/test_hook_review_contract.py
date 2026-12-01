"""Consumer entry-point checks for hook definitions, authorization and upgrades."""

from contextlib import redirect_stdout
import hashlib
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


TOOLS = Path(__file__).resolve().parents[2] / "Assets/Framework/Agents/Tools"
with patch.object(sys, "path", [str(TOOLS), *sys.path]):
    import nova_hook_review as review


class ConsumerHookReviewTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        settings = self.root / "ProjectSettings"
        settings.mkdir()
        (settings / "ProjectVersion.txt").write_text("m_EditorVersion: 6000.4.2f1\n")
        packages = self.root / "Packages"
        packages.mkdir()
        (packages / "manifest.json").write_text(json.dumps({"dependencies": {review.FRAMEWORK: "0.7.21"}}))
        self.folder = self.root / review.WORKDIR
        self.folder.mkdir(parents=True)
        self.config = self.root / review.HOOK_CONFIG
        self.config.parent.mkdir()
        self.current = self.write_script((TOOLS / "nova_issues_agent.py").read_bytes())
        self.old = self.write_script(b"# previous immutable feedback script\n")

    def write_script(self, data):
        digest = hashlib.sha256(data).hexdigest()
        script = self.folder / f"nova_issues_agent-{digest}.py"
        script.write_bytes(data)
        return script

    def configure(self, scripts):
        hooks = {event: [{"hooks": [{"type": "command", "command": f"python3 -B '{script}' hook"}]}]
                 for event, script in scripts.items()}
        self.config.write_text(json.dumps({"hooks": hooks}))

    def invoke(self, flag, *, enabled=True, fail=None):
        rows = [{"eventName": entry.event, "command": next(iter(entry.commands)), "enabled": enabled,
                 "trustStatus": "trusted", "isManaged": False} for entry in review.feedback_entries(self.root)]
        captured = StringIO()
        with (patch.object(sys, "argv", ["review", "--project", str(self.root), flag]),
              patch.object(review, "codex_binary", return_value="codex"),
              patch.object(review, "native_hooks", return_value=rows, side_effect=fail),
              patch.object(review, "project_folder", return_value=self.folder),
              redirect_stdout(captured)):
            review.main()
        return json.loads(captured.getvalue())

    def test_missing_and_partial_definitions_do_not_pass_task_entry(self):
        for scripts in ({}, {"SessionStart": self.current}):
            if scripts:
                self.configure(scripts)
            self.assertEqual(self.invoke("--snapshot"), {"status": "unknown", "scriptStatus": "missing", "reason": "definitions_incomplete"})
            task = self.invoke("--task-start")
            self.assertEqual((task["status"], task["reason"]), ("unknown", "definitions_incomplete"))

    def test_actual_digest_and_native_review_are_independent(self):
        scripts = dict.fromkeys(review.EVENTS, self.current)
        self.configure(scripts)
        self.assertEqual(self.invoke("--snapshot"), {"status": "ready", "scriptStatus": "current"})
        self.assertEqual(self.invoke("--task-start")["status"], "ready")
        self.configure(dict(scripts, Stop=self.old))
        self.assertEqual(self.invoke("--snapshot"), {"status": "ready", "scriptStatus": "outdated"})
        outdated = self.invoke("--task-start")
        self.assertEqual((outdated["status"], outdated["reason"]), ("unknown", "feedback_script_outdated"))
        disabled = self.invoke("--task-start", enabled=False)
        self.assertEqual((disabled["status"], disabled["authorization"], disabled["scriptStatus"], disabled["disabled"]),
                         ("blocked", "disabled", "outdated", 5))
        self.assertIn("reminderToken", disabled)
        self.old.write_text("# modified after native review")
        self.assertEqual(self.invoke("--snapshot"), {"status": "ready", "scriptStatus": "unknown"})
        self.old.unlink()
        self.assertEqual(self.invoke("--task-start")["reason"], "feedback_script_missing")

    def test_host_timeout_keeps_the_local_script_evidence(self):
        self.configure(dict.fromkeys(review.EVENTS, self.current))
        sample = self.invoke("--task-start", fail=TimeoutError())
        self.assertEqual((sample["status"], sample["scriptStatus"], sample["reason"]),
                         ("unknown", "current", "probe_timeout"))


if __name__ == "__main__":
    unittest.main()
