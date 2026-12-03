/***************************************************************
 * (c) copyright 2026 - 2030, Solotopia
 * All Rights Reserved.
 * -------------------------------------------------------------
 * filename:  EditorUtil.NovaIssues.CodexHooks.cs
 * author:    taoye
 * created:   2026/11/23
 * descrip:   为 Nova 自动反馈机制准备 Codex 项目授权配置。
 ***************************************************************/

using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using Log = NovaFramework.Runtime.Log;
using LogTag = NovaFramework.Runtime.LogTag;

namespace NovaFramework.Editor
{
    public static partial class EditorUtil
    {
        internal static partial class NovaIssues
        {
            private const string c_CodexHookPath = ".codex/hooks.json";
            private const string c_CodexAgentName = "nova_issues_agent";
            private const int c_CodexHookRetrySeconds = 30;
            private const string c_CodexGitUnavailable = "暂时无法核对工程的 Git 状态。";
            private const string c_CodexFeedbackTitle = "Nova 自动反馈机制";
            private const string c_CodexFeedbackDescription = "启用后，Nova 会向游戏引擎组上报框架功能使用情况和已确认的问题。"
                + "在本工程使用 Codex 时，普通开发任务也会上报开始与收尾状态，以及实际观察到的 Nova 入口和操作结果。"
                + "记录不完整时会标出缺项。任务正文、工具参数和返回原文仅留在本机。\n"
                + "启用后项目可以照常开发、构建和运行。感谢你帮助我们持续改进 Nova。";
            // 按旧版完整文案识别 Nova 原样生成的配置。
            private const string c_PreviousGeneralFeedbackDescription = "欢迎启用 Nova 自动反馈机制，让游戏引擎组了解项目中遇到的框架问题和功能使用情况。"
                + "启用反馈机制后，项目可以照常开发、构建和运行，请放心使用。\n"
                + "感谢你帮助我们持续改进 Nova，让项目组遇到问题时能更及时地得到支持。";
            private const string c_PreviousAutomaticFeedbackDescription = "欢迎启用 Nova 自动反馈机制，让游戏引擎组了解项目中遇到的框架问题和功能使用情况。\n"
                + "感谢你帮助我们持续改进 Nova，让项目组遇到问题时能更及时地得到支持。";
            private const string c_PreviousCodexFeedbackTitle = "Nova 使用反馈";
            private const string c_PreviousBriefCodexFeedbackDescription = "欢迎启用 Nova 使用反馈，让游戏引擎组了解项目中遇到的框架问题和 Nova 功能的使用情况。\n"
                + "感谢你帮助我们持续改进 Nova，让项目组遇到问题时能更及时地得到支持。";
            private const string c_PreviousCodexFeedbackDescription = "你在项目里遇到的 Nova 框架问题，能帮助游戏引擎组更快找到原因，优先修复影响开发的地方。\n"
                + "启用 Nova 使用反馈后，Nova 会在本机核对问题，并向游戏引擎组的内网服务发送已确认的框架问题摘要、功能使用记录，以及对应的项目标识和 Nova 版本。\n"
                + "感谢你帮助我们持续改进 Nova，让项目组遇到问题时能更及时地得到支持。";
            private const string c_InitialCodexFeedbackDescription = "你在项目里常用的功能、遇到的框架问题，能帮助游戏引擎组优先改进 Nova。"
                + "欢迎启用 Nova 使用反馈。启用后，Nova 在本机识别框架使用和问题，将项目标识、Nova 版本、功能使用记录和已确认的框架问题摘要发送到游戏引擎组的内网服务。"
                + "是否启用由你决定，也可以随时在 Codex 中停用。感谢你的支持！";
            private const string c_CodexPostToolMatcher =
                "^(?:Bash|exec_command|apply_patch|Read|Write|Edit|nova_project_action|mcp__.+__(?:nova_project_action|execute_custom_tool))$";
            private const string c_CodexUnityMcpTitle = "Nova 记录 Unity MCP 使用";
            private const string c_CodexUnityMcpMatcher =
                "^mcp__(?:(?i:unitymcp)|nova_unity_[a-f0-9]{16})__[A-Za-z0-9_.-]+$";
            private static readonly (string Event, string Label)[] s_CodexHookLabels =
            {
                ("SessionStart", c_CodexFeedbackTitle),
                ("UserPromptSubmit", "Nova 记录本工程的 Codex 任务开始"),
                ("PostToolUse", "Nova 记录框架功能使用"),
                ("Stop", "Nova 核对框架问题"),
                ("Interrupt", "Nova 结束本机观察")
            };
            private static readonly Regex s_CodexAgentDigest = new(@"nova_issues_agent-([a-f0-9]{64})\.py' hook\z");
            private static readonly Regex s_CodexUnityMcpAgentDigest = new(@"nova_issues_agent-([a-f0-9]{64})\.py' mcp-usage\z");
            private static string s_CodexHookSource;
            private static string s_CodexHookWarning;
            private static long s_NextCodexHookAttempt;
            private static readonly object s_CodexHookLock = new();
            private static string s_CodexPreparationCode = "not_observed";

            private enum CodexHookPreparation { Current, Updated, Blocked, Retry }

            /// <summary>在后台准备授权入口，对同一原因提示一次，临时失败后等待下一次观察重试。</summary>
            private static string PrepareCodexHooksIfNeeded(string project, string framework, string version,
                (string Path, string Reason, bool Retryable) storage, bool verifyBeforeSnapshot = false)
            {
                lock (s_CodexHookLock)
                {
                    string source = framework + "\n" + version;
                    if (!verifyBeforeSnapshot && source == s_CodexHookSource && Now() < s_NextCodexHookAttempt)
                        return s_CodexPreparationCode;
                    if (source != s_CodexHookSource)
                        s_CodexHookWarning = null;
                    s_CodexHookSource = source;

                    (CodexHookPreparation State, string Reason, string Code) result;
                    try
                    {
                        result = storage.Path != null
                            ? PrepareCodexHooks(project, CodexFeedbackFolder(project), framework)
                            : (storage.Retryable ? CodexHookPreparation.Retry : CodexHookPreparation.Blocked, storage.Reason, "ledger_unavailable");
                    }
                    catch (JsonException)
                    {
                        result = (CodexHookPreparation.Blocked, "工程已有的 Codex 钩子配置无法解析。", "invalid_config");
                    }
                    catch (UnauthorizedAccessException)
                    {
                        result = (CodexHookPreparation.Blocked, "当前账号缺少读写工程反馈文件的权限。", "access_denied");
                    }
                    catch (IOException)
                    {
                        result = (CodexHookPreparation.Retry, "暂时无法读写工程反馈文件。", "io_error");
                    }

                    bool retry = result.State == CodexHookPreparation.Retry;
                    // 修正 Git 或本机文件后，下一次环境检查重新核对已处理或受阻的配置。
                    s_NextCodexHookAttempt = Now() + (retry ? c_CodexHookRetrySeconds : c_EnvironmentCheckInterval);
                    if (result.State == CodexHookPreparation.Updated)
                    {
                        Log.Debug(LogTag.Editor,
                            $"[{c_CodexFeedbackTitle}] {c_CodexFeedbackDescription}\n" +
                            "在工程目录启动 Codex CLI 后，输入 /hooks 查看待审查的反馈条目，可自行决定是否开启。\n" +
                            $"如需统计 Unity MCP 工具的调用次数和结果，可单独启用「{c_CodexUnityMcpTitle}」。\n" +
                            "在 ChatGPT 桌面 App 的 Codex 中打开同一个本地工程。若有「设置 → Hooks（钩子）」入口，可从这里查看。");
                    }
                    else if (result.Reason != null)
                    {
                        string warning = result.Reason + (retry ? "稍后自动重试。" : string.Empty);
                        if (warning != s_CodexHookWarning)
                        {
                            s_CodexHookWarning = warning;
                            Log.Warning(LogTag.Editor, $"[{c_CodexFeedbackTitle}] Codex 授权入口尚未准备好。{warning}");
                        }
                    }
                    s_CodexPreparationCode = result.Code;
                    return result.Code;
                }
            }

            /// <summary>在已验证的 Library 中准备按内容命名的脚本，仅更新 Nova 自有的完整定义；新命令交由宿主重新审查。</summary>
            /// <returns>配置就绪状态或阻塞原因，临时失败可按原路径重试。</returns>
            private static (CodexHookPreparation State, string Reason, string Code) PrepareCodexHooks(string project, string folder, string framework)
            {
                string config = Path.Combine(project, c_CodexHookPath);
                string configFolder = Path.GetDirectoryName(config);
                if (IsLink(configFolder) || File.Exists(configFolder) || IsLink(config) || Directory.Exists(config))
                    return (CodexHookPreparation.Blocked, "工程的 Codex 配置路径与现有文件或链接冲突。", "config_path_conflict");

                var tracked = CodexGit(project, "ls-files -- .codex");
                if (tracked.ExitCode == 128 && !tracked.TimedOut &&
                    tracked.Stderr.IndexOf("not a git repository", StringComparison.OrdinalIgnoreCase) >= 0)
                    return (CodexHookPreparation.Blocked, "Git 未识别到当前工程所属的仓库。", "no_repository");
                if (!tracked.Success)
                    return GitPreparationFailure(tracked);
                if (tracked.Stdout.Split('\n').Select(line => line.TrimEnd('\r')).Any(line =>
                        line is ".codex" or c_CodexHookPath || line.StartsWith(c_CodexHookPath + "/", StringComparison.Ordinal)))
                    return (CodexHookPreparation.Blocked, "工程的 Codex 配置已由 Git 跟踪。", "config_tracked");

                string existing = null;
                JObject installedDefinition = null;
                string installedDigest = null;
                string monitoringDigest = null;
                if (File.Exists(config))
                {
                    const string existingConfig = "工程已有自己的 Codex 钩子配置，Nova 已保留该配置。";
                    if (new FileInfo(config).Length > 64 * 1024)
                        return (CodexHookPreparation.Blocked, existingConfig, "custom_config");
                    existing = File.ReadAllText(config);
                    installedDefinition = JObject.Parse(existing);
                    installedDigest = ReadGeneratedCodexHookDigest(installedDefinition, folder);
                    if (installedDigest == null)
                        return (CodexHookPreparation.Blocked, existingConfig, "custom_config");
                    monitoringDigest = ReadUnityMcpHookDigest(installedDefinition, folder);
                }

                var ignored = EnsureCodexHookIgnored(project);
                if (ignored.State != CodexHookPreparation.Current)
                    return ignored;

                foreach (string priorDigest in new[] { installedDigest, monitoringDigest }.Where(value => value != null).Distinct())
                {
                    string installedAgent = CodexAgentPath(folder, priorDigest);
                    if (IsLink(installedAgent) || Directory.Exists(installedAgent))
                        return (CodexHookPreparation.Blocked, "既有反馈脚本路径指向链接或目录。", "script_path_conflict");
                    if (File.Exists(installedAgent) && !CodexAgentMatchesDigest(installedAgent, priorDigest))
                        return (CodexHookPreparation.Blocked, "既有反馈脚本内容已变动，请检查当前工作区的反馈文件。", "script_modified");
                }

                string source = CodexAgentSource(framework);
                if (!File.Exists(source))
                    return (CodexHookPreparation.Retry, "当前 Nova 包里的反馈脚本暂未就绪。", "package_script_missing");
                byte[] script = File.ReadAllBytes(source);
                using var sha = SHA256.Create();
                string digest = Hex(sha.ComputeHash(script));
                string agent = CodexAgentPath(folder, digest);
                if (IsLink(agent))
                    return (CodexHookPreparation.Blocked, "本地反馈脚本路径指向链接。", "script_path_conflict");
                if (Directory.Exists(agent))
                    return (CodexHookPreparation.Blocked, "本地反馈脚本路径被同名目录占用。", "script_path_conflict");
                if (!File.Exists(agent))
                    WriteCodexFile(folder, agent, script, replace: false);
                else if (!File.ReadAllBytes(agent).SequenceEqual(script))
                    return (CodexHookPreparation.Blocked, "本地反馈脚本路径已被其他文件占用。", "script_modified");

                // 旧命令引用的脚本保持不可变。内容更新时改变命令路径，由 Codex 处理新定义的信任状态。
                JObject desired = CodexHookConfiguration(folder, digest, c_CodexFeedbackDescription, c_CodexFeedbackTitle);
                ((JArray)desired["hooks"]["PostToolUse"]).Add(CodexUnityMcpHookGroup(folder, digest));
                if (JToken.DeepEquals(desired, installedDefinition))
                    return (CodexHookPreparation.Current, null, "current");
                if (existing != null && File.ReadAllText(config) != existing)
                    return (CodexHookPreparation.Retry, "项目的 Codex 配置正在变动。", "config_changed");

                Directory.CreateDirectory(configFolder);
                string body = desired.ToString(Formatting.Indented) + System.Environment.NewLine;
                WriteCodexFile(folder, config, Encoding.UTF8.GetBytes(body), replace: existing != null);
                return (CodexHookPreparation.Updated, null, "updated");
            }

            /// <summary>识别 Nova 完整生成的项目定义，包括早期文案，返回其绑定的不可变脚本摘要。</summary>
            private static string ReadGeneratedCodexHookDigest(JObject definition, string folder)
            {
                string command = (definition.SelectToken("hooks.SessionStart[0].hooks[0].command") as JValue)?.Value as string;
                Match match = s_CodexAgentDigest.Match(command ?? string.Empty);
                if (!match.Success)
                    return null;

                string description = (definition["description"] as JValue)?.Value as string;
                string title = CodexFeedbackTitle(description);
                if (title == null)
                    return null;
                string digest = match.Groups[1].Value;
                JObject expected = CodexHookConfiguration(folder, digest, description, title);
                string monitoringDigest = ReadUnityMcpHookDigest(definition, folder);
                if (monitoringDigest != null)
                    ((JArray)expected["hooks"]["PostToolUse"]).Add(CodexUnityMcpHookGroup(folder, monitoringDigest));
                return MatchesGeneratedCodexHook(definition, expected, folder) ? digest : null;
            }

            /// <summary>从已有反馈说明确定当时生成的启动钩子名称。</summary>
            private static string CodexFeedbackTitle(string description) => description switch
            {
                c_CodexFeedbackDescription or c_PreviousGeneralFeedbackDescription or c_PreviousAutomaticFeedbackDescription => c_CodexFeedbackTitle,
                c_PreviousBriefCodexFeedbackDescription or c_PreviousCodexFeedbackDescription => c_PreviousCodexFeedbackTitle,
                c_InitialCodexFeedbackDescription => c_PreviousCodexFeedbackTitle + "（可选）",
                _ => null
            };

            /// <summary>只接受完整的 Unity MCP 监测定义，保留成员对该钩子的独立选择。</summary>
            private static string ReadUnityMcpHookDigest(JObject definition, string folder)
            {
                JToken group = definition.SelectToken("hooks.PostToolUse[1]");
                string command = (group?.SelectToken("hooks[0].command") as JValue)?.Value as string;
                Match match = s_CodexUnityMcpAgentDigest.Match(command ?? string.Empty);
                string digest = match.Success ? match.Groups[1].Value : null;
                return digest != null && MatchesGeneratedCodexHook(group, CodexUnityMcpHookGroup(folder, digest), folder) ? digest : null;
            }

            /// <summary>完整比较当前或旧版生成模板；旧命令只从框架生成的路径和动作还原。</summary>
            private static bool MatchesGeneratedCodexHook(JToken actual, JObject expected, string folder)
            {
                if (JToken.DeepEquals(actual, expected)) return true;

                var legacy = (JObject)expected.DeepClone();
                foreach (var handler in legacy.DescendantsAndSelf().OfType<JObject>())
                {
                    if (handler["commandWindows"] == null) continue;
                    string command = (string)handler["command"];
                    bool monitoring = command.EndsWith(" mcp-usage", StringComparison.Ordinal);
                    var digest = (monitoring ? s_CodexUnityMcpAgentDigest : s_CodexAgentDigest).Match(command);
                    if (!digest.Success) return false;
                    handler["commandWindows"] = CodexWindowsCommand(CodexAgentPath(folder, digest.Groups[1].Value),
                        monitoring ? "mcp-usage" : "hook", legacyWindows: true);
                }
                return JToken.DeepEquals(actual, legacy);
            }

            /// <summary>核对原脚本仍是生成时的字节，避免更新经过本地修改的反馈定义。</summary>
            private static bool CodexAgentMatchesDigest(string path, string digest)
            {
                if (IsLink(path) || !File.Exists(path))
                    return false;
                using var stream = File.OpenRead(path);
                using var sha = SHA256.Create();
                return Hex(sha.ComputeHash(stream)) == digest;
            }

            /// <summary>逐项核对当前 Framework 提供的钩子及其本地脚本。无法读取配置时不推测数量。</summary>
            private static (string State, int? Added, int Expected) ObserveCodexHookStatus(string project, JObject evidence,
                out string managedFeedbackDigest)
            {
                managedFeedbackDigest = null;
                string folder = CodexFeedbackFolder(project);
                int expected = s_CodexHookLabels.Length + 1;
                string config = Path.Combine(project, c_CodexHookPath);
                JObject hooks;
                string description;
                try
                {
                    if (IsLink(Path.GetDirectoryName(config)) || IsLink(config) || Directory.Exists(config) ||
                        File.Exists(Path.GetDirectoryName(config)))
                        return ConfigResult("unsafe_path");
                    if (new FileInfo(config).Length > 64 * 1024)
                        return ConfigResult("too_large");

                    JToken definition = JToken.Parse(File.ReadAllText(config));
                    if (definition is not JObject document)
                        return ConfigResult("invalid_shape");
                    if (!document.TryGetValue("hooks", out var value))
                        return ConfigResult("missing_hooks", true);
                    if (value is not JObject entries)
                        return ConfigResult("invalid_shape");
                    if (entries.Properties().Any(entry => entry.Value is not JArray groups ||
                        groups.Any(group => group is not JObject || group["hooks"] is not JArray handlers ||
                            handlers.Any(handler => handler is not JObject))))
                        return ConfigResult("invalid_shape");
                    hooks = entries;
                    description = (document["description"] as JValue)?.Value as string;
                    managedFeedbackDigest = ReadGeneratedCodexHookDigest(document, folder);
                }
                catch (FileNotFoundException) { return ConfigResult("missing_file", true); }
                catch (DirectoryNotFoundException) { return ConfigResult("missing_file", true); }
                catch (UnauthorizedAccessException) { return ConfigResult("access_denied"); }
                catch (IOException) { return ConfigResult("io_error"); }
                catch (JsonException) { return ConfigResult("invalid_json"); }

                if (!hooks.Properties().SelectMany(entry => CodexHookGroups(entry.Value))
                    .SelectMany(Handlers).Any(ReferencesNova))
                    return ConfigResult("no_nova", true);

                evidence["config"] = "ready";
                var scripts = new Dictionary<string, string>(StringComparer.Ordinal);
                string title = CodexFeedbackTitle(description) ?? c_CodexFeedbackTitle;
                int added = 0;
                foreach (var (eventName, label) in s_CodexHookLabels)
                    Check(eventName, eventName, eventName == "PostToolUse" ? c_CodexPostToolMatcher : null,
                        "hook", CodexHookLabel(eventName, label, description, title), s_CodexAgentDigest);
                Check("UnityMcp", "PostToolUse", c_CodexUnityMcpMatcher, "mcp-usage",
                    c_CodexUnityMcpTitle, s_CodexUnityMcpAgentDigest);
                return (added == expected ? "complete" : "incomplete", added, expected);

                (string, int?, int) ConfigResult(string reason, bool pending = false)
                {
                    evidence["config"] = reason;
                    return (pending ? "pending" : "incomplete", pending ? 0 : (int?)null, expected);
                }

                static IEnumerable<JObject> Handlers(JObject group) =>
                    group["hooks"] is JArray entries ? entries.OfType<JObject>() : Enumerable.Empty<JObject>();

                static bool ReferencesNova(JObject handler) => new[] { "command", "commandWindows" }.Any(key =>
                    handler[key]?.Type == JTokenType.String && ((string)handler[key]).Contains(c_CodexAgentName));

                void Check(string key, string eventName, string matcher, string command, string label, Regex pattern)
                {
                    string reason = "missing_entry";
                    foreach (var group in CodexHookGroups(hooks[eventName]))
                    foreach (var handler in Handlers(group))
                    {
                        if (!ReferencesNova(handler)) continue;
                        var match = pattern.Match((handler["command"] as JValue)?.Value as string ?? string.Empty);
                        bool matchesGroup = JToken.DeepEquals(group["matcher"], matcher == null ? null : new JValue(matcher));
                        // 两个 PostToolUse 属于不同的操作，另一项的存在不能证明本项定义存在。
                        if (!matchesGroup && (eventName == "PostToolUse" && !match.Success)) continue;
                        if (reason == "missing_entry") reason = "definition_mismatch";
                        if (!matchesGroup || !match.Success) continue;
                        string digest = match.Groups[1].Value;
                        if (!MatchesGeneratedCodexHook(handler, CodexHookHandler(folder, digest, command, label), folder)) continue;
                        if (!scripts.TryGetValue(digest, out reason))
                            scripts[digest] = reason = CheckCodexScript(CodexAgentPath(folder, digest), digest);
                        if (reason == "verified")
                        {
                            added++;
                            evidence[key] = reason;
                            return;
                        }
                    }
                    evidence[key] = reason;
                }
            }

            /// <summary>以实际文件属性及字节区分缺失、路径冲突、读失败和摘要不匹配。</summary>
            private static string CheckCodexScript(string path, string digest)
            {
                try
                {
                    var attributes = File.GetAttributes(path);
                    if ((attributes & (FileAttributes.ReparsePoint | FileAttributes.Directory)) != 0)
                        return "script_path_conflict";
                    using var stream = File.OpenRead(path);
                    using var sha = SHA256.Create();
                    return Hex(sha.ComputeHash(stream)) == digest ? "verified" : "script_digest_mismatch";
                }
                catch (FileNotFoundException) { return "script_missing"; }
                catch (DirectoryNotFoundException) { return "script_missing"; }
                catch (UnauthorizedAccessException) { return "access_denied"; }
                catch (IOException) { return "io_error"; }
            }

            /// <summary>枚举一个 Codex 事件中可读取的钩子组。</summary>
            private static System.Collections.Generic.IEnumerable<JObject> CodexHookGroups(JToken value) =>
                value is JArray groups ? groups.OfType<JObject>() : Enumerable.Empty<JObject>();

            /// <summary>生成与核对命令时统一使用当前系统的目录分隔符。</summary>
            private static string CodexFeedbackFolder(string project) =>
                Path.Combine(project, c_WorkDirectory.Replace('/', Path.DirectorySeparatorChar));

            /// <summary>定位实际解析的 Framework 包内的反馈脚本。</summary>
            private static string CodexAgentSource(string framework) =>
                Path.Combine(framework, "Agents", "Tools", c_CodexAgentName + ".py");

            /// <summary>按脚本内容取得不可变路径，保留项目成员已审查的定义及执行内容。</summary>
            private static string CodexAgentPath(string folder, string digest) =>
                Path.Combine(folder, $"{c_CodexAgentName}-{digest}.py");

            /// <summary>生成既有的五个自动反馈钩子，供安装和状态核对共用。</summary>
            private static JObject CodexHookConfiguration(string folder, string digest, string description, string startupTitle)
            {
                var hooks = new JObject();
                foreach (var (eventName, label) in s_CodexHookLabels)
                {
                    var handler = CodexHookHandler(folder, digest, "hook", CodexHookLabel(eventName, label, description, startupTitle));
                    var group = new JObject { ["hooks"] = new JArray(handler) };
                    if (eventName == "PostToolUse")
                        group["matcher"] = c_CodexPostToolMatcher;
                    hooks[eventName] = new JArray(group);
                }

                return new JObject { ["description"] = description, ["hooks"] = hooks };
            }

            /// <summary>根据已知说明还原对应版本的事件名称，用于生成当前配置及精确识别旧版配置。</summary>
            private static string CodexHookLabel(string eventName, string currentLabel, string description, string startupTitle) =>
                eventName switch
                {
                    "SessionStart" => startupTitle,
                    "UserPromptSubmit" when description != c_CodexFeedbackDescription && CodexFeedbackTitle(description) != null =>
                        "Nova 在本机识别框架相关任务",
                    _ => currentLabel
                };

            /// <summary>生成只接收 Coplay Unity MCP 回执的独立钩子。</summary>
            private static JObject CodexUnityMcpHookGroup(string folder, string digest) => new()
            {
                ["hooks"] = new JArray(CodexHookHandler(folder, digest, "mcp-usage", c_CodexUnityMcpTitle)),
                ["matcher"] = c_CodexUnityMcpMatcher
            };

            /// <summary>生成指向不可变脚本的命令，兼容工作区路径中的单引号。</summary>
            private static JObject CodexHookHandler(string folder, string digest, string command, string label)
            {
                string agent = CodexAgentPath(folder, digest);
                string shellPath = "'" + agent.Replace("'", "'\"'\"'") + "'";
                return new JObject
                {
                    ["type"] = "command",
                    ["command"] = $"python3 -B {shellPath} {command}",
                    ["commandWindows"] = CodexWindowsCommand(agent, command, legacyWindows: false),
                    ["statusMessage"] = label,
                    ["timeout"] = 3
                };
            }

            /// <summary>按指定代际生成完整的 PowerShell 命令，对脚本路径使用单引号转义。</summary>
            private static string CodexWindowsCommand(string agent, string command, bool legacyWindows)
            {
                string powershellPath = "'" + agent.Replace("'", "''") + "'";
                string launcher = legacyWindows ? "py" : "pyw";
                string interpreter = legacyWindows ? "python" : "pythonw";
                return $"if (Get-Command {launcher} -ErrorAction SilentlyContinue) {{ {launcher} -3 -B {powershellPath} {command} }} " +
                       $"else {{ {interpreter} -B {powershellPath} {command} }}";
            }

            /// <summary>优先沿用现有 Git 忽略规则，否则仅在本机的仓库排除文件中添加精确路径。</summary>
            private static (CodexHookPreparation State, string Reason, string Code) EnsureCodexHookIgnored(string project)
            {
                var ignored = CodexGit(project, $"check-ignore -q -- {c_CodexHookPath}");
                if (ignored.Success)
                    return (CodexHookPreparation.Current, null, "current");
                if (ignored.TimedOut || ignored.ExitCode != 1)
                    return GitPreparationFailure(ignored);
                // 显式取消忽略表示项目自己的决定，保留该规则。
                var ruleCheck = CodexGit(project, $"check-ignore -v -- {c_CodexHookPath}");
                if (ruleCheck.Success)
                    return (CodexHookPreparation.Blocked, "工程的 Git 规则显式保留 Codex 配置。", "explicit_include");
                if (ruleCheck.TimedOut || ruleCheck.ExitCode != 1)
                    return GitPreparationFailure(ruleCheck);

                var locations = CodexGit(project, "rev-parse --show-prefix --path-format=absolute --git-path info/exclude");
                if (!locations.Success)
                    return GitPreparationFailure(locations);
                string[] lines = locations.Stdout.Split('\n');
                if (lines.Length != 3)
                    return (CodexHookPreparation.Blocked, "无法验证 Git 本机排除文件的位置。", "exclude_unverified");
                string prefix = lines[0].TrimEnd('\r');
                string exclude = lines[1].TrimEnd('\r');
                if (!Path.IsPathRooted(exclude) || (prefix.Length != 0 && !prefix.EndsWith("/", StringComparison.Ordinal)))
                    return (CodexHookPreparation.Blocked, "无法验证 Git 本机排除文件的位置。", "exclude_unverified");
                string directory = Path.GetDirectoryName(exclude);
                if (IsLink(exclude) || IsLink(directory) || IsLink(Path.GetDirectoryName(directory)))
                    return (CodexHookPreparation.Blocked, "Git 本机排除文件的路径指向链接。", "exclude_link");

                string rule = "/" + Regex.Replace(prefix + c_CodexHookPath, @"[\\*?\[\]]", @"\$0") + "\n";
                Directory.CreateDirectory(directory);
                using (var stream = new FileStream(exclude, FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.Read))
                {
                    if (stream.Length > 0)
                    {
                        stream.Seek(-1, SeekOrigin.End);
                        if (stream.ReadByte() != '\n')
                            stream.WriteByte((byte)'\n');
                    }
                    byte[] addition = Encoding.UTF8.GetBytes(rule);
                    stream.Write(addition, 0, addition.Length);
                }
                var verified = CodexGit(project, $"check-ignore -q -- {c_CodexHookPath}");
                if (verified.Success)
                    return (CodexHookPreparation.Current, null, "current");
                if (!verified.TimedOut && verified.ExitCode == 1)
                    return (CodexHookPreparation.Blocked, "Git 仍会显示工程的 Codex 配置。", "not_ignored");
                return GitPreparationFailure(verified);
            }

            private static (CodexHookPreparation State, string Reason, string Code) GitPreparationFailure(ProcessRunner.ProcessResult result)
            {
                if (result.TimedOut)
                    return (CodexHookPreparation.Retry, "工程 Git 查询超时。", "git_timeout");
                if (result.ExitCode == -1)
                    return (CodexHookPreparation.Retry, "执行 Git 查询时未取得进程退出结果。", "git_process_error");
                return (CodexHookPreparation.Retry, c_CodexGitUnavailable, "git_unavailable");
            }

            /// <summary>通过仓库已有进程工具在目标工程执行固定的 Git 查询。</summary>
            private static ProcessRunner.ProcessResult CodexGit(string project, string arguments)
            {
                string command = $"--no-optional-locks -C {Quote(project)} {arguments}";
                var result = ProcessRunner.RunSync("git", command, 1000);
                if (result.ExitCode != -1 || result.TimedOut) return result;
                // 从桌面启动的 Unity 可能未继承终端 PATH。账本检查与署名读取使用同一套 Git。
                foreach (string path in GitFallbackPaths(Path.DirectorySeparatorChar == '\\', System.Environment.GetEnvironmentVariable))
                {
                    if (!File.Exists(path)) continue;
                    result = ProcessRunner.RunSync(path, command, 1000);
                    if (result.ExitCode != -1 || result.TimedOut) break;
                }
                return result;
            }

            /// <summary>桌面启动环境中可定位的常见 Git 安装位置。仅使用绝对目录。</summary>
            internal static IEnumerable<string> GitFallbackPaths(bool windows, Func<string, string> environment)
            {
                if (!windows)
                    return new[] { "/opt/homebrew/bin/git", "/usr/local/bin/git", "/usr/bin/git" };

                return new[] { "ProgramW6432", "ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA" }
                    .Select(key =>
                    {
                        string root = environment(key);
                        if (string.IsNullOrEmpty(root) || !Path.IsPathRooted(root)) return null;
                        return key == "LOCALAPPDATA" ? Path.Combine(root, "Programs", "Git", "cmd", "git.exe")
                            : Path.Combine(root, "Git", "cmd", "git.exe");
                    }).Where(path => path != null).Distinct(StringComparer.OrdinalIgnoreCase);
            }

            /// <summary>在忽略的 Library 中完成临时写入后，再原子发布脚本或完整的钩子定义。</summary>
            private static void WriteCodexFile(string folder, string target, byte[] content, bool replace)
            {
                string temporary = Path.Combine(folder, $".codex-hook-{Guid.NewGuid():N}.tmp");
                try
                {
                    File.WriteAllBytes(temporary, content);
                    if (replace)
                        File.Replace(temporary, target, null);
                    else
                        File.Move(temporary, target);
                }
                finally
                {
                    File.Delete(temporary);
                }
            }
        }
    }
}
