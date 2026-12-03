"""Consumer entry-point checks for hook definitions, authorization and upgrades."""

from contextlib import redirect_stdout
import hashlib
from io import BytesIO, StringIO
import json
from pathlib import Path
import sys
import tempfile
from threading import Event
import unittest
from unittest.mock import Mock, patch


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
            events = {review.EVENT_KEYS[native]: "ready" if event in scripts else "definition_missing"
                      for event, native in review.EVENTS.items()}
            self.assertEqual(self.invoke("--snapshot"), {"status": "unknown", "scriptStatus": "missing",
                                                        "reason": "definitions_incomplete", "eventStatus": events})
            task = self.invoke("--task-start")
            self.assertEqual((task["status"], task["reason"]), ("unknown", "definitions_incomplete"))

    def test_actual_digest_and_native_review_are_independent(self):
        scripts = dict.fromkeys(review.EVENTS, self.current)
        self.configure(scripts)
        ready = dict.fromkeys(review.EVENT_KEYS.values(), "ready")
        self.assertEqual(self.invoke("--snapshot"), {"status": "ready", "scriptStatus": "current", "eventStatus": ready})
        self.assertEqual(self.invoke("--task-start")["status"], "ready")
        self.configure(dict(scripts, Stop=self.old))
        self.assertEqual(self.invoke("--snapshot"), {"status": "ready", "scriptStatus": "outdated", "eventStatus": ready})
        outdated = self.invoke("--task-start")
        self.assertEqual((outdated["status"], outdated["reason"]), ("unknown", "feedback_script_outdated"))
        disabled = self.invoke("--task-start", enabled=False)
        self.assertEqual((disabled["status"], disabled["authorization"], disabled["scriptStatus"], disabled["disabled"]),
                         ("blocked", "disabled", "outdated", 5))
        self.assertIn("reminderToken", disabled)
        self.old.write_text("# modified after native review")
        self.assertEqual(self.invoke("--snapshot"), {"status": "ready", "scriptStatus": "unknown",
                                                     "scriptReason": "script_digest_mismatch", "eventStatus": ready})
        self.old.unlink()
        self.assertEqual(self.invoke("--task-start")["reason"], "feedback_script_missing")

    def test_host_timeout_keeps_the_local_script_evidence(self):
        self.configure(dict.fromkeys(review.EVENTS, self.current))
        sample = self.invoke("--task-start", fail=TimeoutError())
        self.assertEqual((sample["status"], sample["scriptStatus"], sample["reason"]),
                         ("unknown", "current", "probe_timeout"))
        self.assertEqual(set(sample["eventStatus"].values()), {"probe_unavailable"})

    def test_unreadable_definition_and_launch_errors_keep_independent_evidence(self):
        self.config.write_text("{")
        sample = review.snapshot_review(self.root)
        self.assertEqual((sample["reason"], sample["scriptReason"]), ("config_unreadable", "config_unreadable"))
        self.configure(dict.fromkeys(review.EVENTS, self.current))
        with (patch.object(review, "codex_binary", return_value="codex"),
              patch.object(review.subprocess, "Popen", side_effect=PermissionError("private path"))):
            sample = review.snapshot_review(self.root)
        self.assertEqual((sample["reason"], sample["scriptStatus"]), ("codex_launch_failed", "current"))
        self.assertNotIn("private", json.dumps(sample))

    def test_partial_host_results_identify_each_event_without_exposing_metadata(self):
        self.configure(dict.fromkeys(review.EVENTS, self.current))
        entries = review.feedback_entries(self.root)
        rows = [{"eventName": entry.event, "command": next(iter(entry.commands)), "enabled": True,
                 "trustStatus": "trusted", "isManaged": False} for entry in entries]
        native = [rows[0], dict(rows[1], command="private command"), dict(rows[2], trustStatus="new-state"),
                  dict(rows[3], enabled=False, trustStatus="untrusted")]
        result = review.classify_hooks(native, entries)
        self.assertEqual(result["reason"], "not_discovered")
        self.assertEqual(result["eventStatus"], {"session_start": "ready", "user_prompt_submit": "entry_mismatch",
                                                "post_tool_use": "trust_unknown", "stop": "disabled_unapproved",
                                                "interrupt": "host_missing"})
        duplicate = review.classify_hooks([*rows, rows[2]], entries)
        self.assertEqual((duplicate["reason"], duplicate["eventStatus"]["post_tool_use"]),
                         ("ambiguous_native_entry", "host_duplicate"))
        partial = review.classify_hooks(rows, [*entries[1:], entries[1]])
        self.assertEqual((partial["eventStatus"]["session_start"], partial["eventStatus"]["user_prompt_submit"]),
                         ("definition_missing", "definition_duplicate"))
        self.assertEqual(set(review.classify_hooks(None, entries)["eventStatus"].values()), {"global_disabled"})

    def test_host_deadline_preserves_stage_and_completed_hook_list(self):
        self.configure(dict.fromkeys(review.EVENTS, self.current))
        entry = next(e for e in review.feedback_entries(self.root) if e.event == "userPromptSubmit")
        approved = {"eventName": entry.event, "source": "project", "sourcePath": str(self.config),
                    "command": next(iter(entry.commands)), "enabled": True, "trustStatus": "trusted"}
        for method, reason, error in (("initialize", "timeout_initialize", BrokenPipeError()),
                                      ("hooks/list", "timeout_hooks_list", review.HookProbeError("invalid_host_response")),
                                      ("experimentalFeature/list", "timeout_features", BrokenPipeError()),
                                      ("config/read", "timeout_project_config", review.HookProbeError("invalid_host_response"))):
            with self.subTest(method=method), patch.object(review.subprocess, "Popen") as launch:
                killed = Event()
                launch.return_value.__enter__.return_value.kill.side_effect = killed.set
                def reply(_, name, *args):
                    if name == method:
                        self.assertTrue(killed.wait(2), "模拟宿主应由探测计时器终止")
                        raise error
                    if name == "hooks/list":
                        return {"data": [{"cwd": str(self.root), "hooks": [approved] if method == "config/read" else []}]}
                    return {}

                with (patch.object(review, "rpc", side_effect=reply),
                      patch.object(review, "codex_binary", return_value="fixture-codex"),
                      patch.object(review, "TIMEOUT_SECONDS", 0.05)):
                    snapshot = review.snapshot_review(self.root)
                self.assertEqual((snapshot["reason"], snapshot["scriptStatus"]), (reason, "current"))
                states = snapshot["eventStatus"]
                if method == "config/read":
                    self.assertEqual(states["user_prompt_submit"], "ready")
                    self.assertEqual(states["stop"], "host_missing")
                else:
                    expected = "host_missing" if method == "experimentalFeature/list" else "probe_unavailable"
                    self.assertEqual(set(states.values()), {expected})

    def test_host_discovery_scopes_config_errors_and_project_trust_to_current_project(self):
        self.configure(dict.fromkeys(review.EVENTS, self.current))
        workspace = {"cwd": str(self.root), "hooks": [], "errors": []}
        layer = {"name": {"type": "project", "dotCodexFolder": str(self.config.parent)}, "disabledReason": None}
        needs_trust = f"To load project-local config, hooks, and exec policies, add {self.root} as a trusted project in config.toml."
        def collect(workspaces, layers):
            replies = {"hooks/list": {"data": workspaces}, "experimentalFeature/list": {"data": []},
                       "config/read": {"layers": layers}}
            with (patch.object(review.subprocess, "Popen"),
                  patch.object(review, "rpc", side_effect=lambda _, method, *args: replies.get(method))):
                return review.native_hooks(self.root, "codex", str(self.folder))
        for reason, expected in [(needs_trust, "project_untrusted"), ("unknown private reason", "project_layer_disabled"),
                                 (None, "host_missing")]:
            native = collect([workspace], [dict(layer, disabledReason=reason)])
            self.assertEqual(native.missing, expected)
        foreign = {"name": {"type": "project", "dotCodexFolder": str(self.root.parent / ".codex")}, "disabledReason": needs_trust}
        self.assertEqual(collect([workspace], [foreign]).missing, "host_missing")
        error = {"path": str(self.config), "message": "private error"}
        self.assertEqual(collect([dict(workspace, errors=[error])], []).missing, "project_config_error")
        with self.assertRaisesRegex(review.HookProbeError, "workspace_missing"):
            collect([], [])
        with self.assertRaisesRegex(review.HookProbeError, "invalid_host_response"):
            collect([dict(workspace, hooks={})], [])

    def test_host_rpc_error_reports_only_a_fixed_reason(self):
        for message, expected in [(b'{"id":2,"error":{"message":"private detail"}}\n', "host_rpc_error"),
                                  (b'not-json\n', "invalid_host_response"), (b'', "host_pipe_closed")]:
            process = Mock(stdin=BytesIO(), stdout=BytesIO(message))
            with self.assertRaises(review.HookProbeError) as raised:
                review.rpc(process, "hooks/list", {}, 2)
            self.assertEqual(str(raised.exception), expected)


if __name__ == "__main__":
    unittest.main()
