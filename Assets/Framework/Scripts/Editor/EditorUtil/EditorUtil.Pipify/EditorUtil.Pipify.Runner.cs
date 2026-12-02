/***************************************************************
 * (c) copyright 2026 - 2030, Solotopia
 * All Rights Reserved.
 * -------------------------------------------------------------
 * filename:  EditorUtil.Pipify.Runner.cs
 * author:    taoye
 * created:   2026/5/10
 * descrip:   Pipify 纯执行引擎（UI 与 CLI 共用）
 ***************************************************************/

using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Reflection;
using System.Runtime.ExceptionServices;
using System.Threading;
using Cysharp.Threading.Tasks;
using NovaFramework.Runtime;
using UnityEditor;

namespace NovaFramework.Editor
{
    public static partial class EditorUtil
    {
        public static partial class Pipify
        {
            /// <summary>
            /// 纯执行引擎：按 Batch Item 顺序执行，任一步 throw 即中断。
            /// 不依赖 UI，不做 CLI 解析；由外部 public 入口对外暴露。
            /// </summary>
            internal static class Runner
            {
                /// <summary>
                /// 防止同一 Unity Editor 进程并发执行两个会共享全局工作区与 AssetDatabase 的 Batch。
                /// </summary>
                private static bool s_IsRunning;

                /// <summary>当前域中的执行态；窗口重载等待态由外层 SessionState 检查点补充。</summary>
                internal static bool IsRunning => s_IsRunning;

                /// <summary>
                /// 执行 Batch。
                /// </summary>
                /// <param name="batch">待执行 Batch。</param>
                /// <param name="reporter">进度汇报宿主。</param>
                /// <param name="overrides">参数覆盖字典（可为 null）。</param>
                /// <param name="ct">取消令牌。</param>
                public static UniTask RunBatchAsync(Batch batch, IPipifyProgressReporter reporter, IReadOnlyDictionary<string, string> overrides, CancellationToken ct)
                {
                    return RunBatchCoreAsync(batch, reporter, overrides, ct, null);
                }

                /// <summary>
                /// 共用顺序执行链；窗口仅在上传尚未开始的检查点恢复，CLI 与 Job 不自动重放。
                /// </summary>
                internal static async UniTask RunBatchCoreAsync(Batch batch, IPipifyProgressReporter reporter,
                    IReadOnlyDictionary<string, string> overrides, CancellationToken ct, WindowUploadCheckpoint checkpoint)
                {
                    if (batch == null) throw new ArgumentNullException(nameof(batch));
                    if (reporter == null) throw new ArgumentNullException(nameof(reporter));
                    if (IsBatchRunning) throw new InvalidOperationException($"{c_LogPrefix} 已有 Batch 正在执行，不能并发启动第二个 Batch。");
                    Registry.EnsureAllStepsRegistered(batch);
                    if (!Config.WorkspaceActive.TryGetPersistedConfigMaster(
                            out ConfigMasterSO frozenMaster, out string frozenMasterGuid, out _, out string masterError))
                    {
                        throw new InvalidOperationException($"{c_LogPrefix} {masterError}");
                    }
                    if (!Config.WorkspaceActive.TryGetPersistedPipifySettings(
                            out PipifySettingsSO frozenSettings, out string frozenPipifyGuid, out _, out string pipifyError))
                    {
                        throw new InvalidOperationException($"{c_LogPrefix} {pipifyError}");
                    }

                    Stopwatch total = Stopwatch.StartNew();
                    string attempt = checkpoint?.FeedbackAttempt ?? Guid.NewGuid().ToString("N");
                    var origin = checkpoint == null ? NovaIssues.CurrentUsageOrigin : checkpoint.FeedbackOrigin;
                    reporter.BeginBatch(batch.Name, batch.Items.Count);
                    bool success = false, cancelled = false, ranStep = false;
                    PipifySteps.FeishuFailure notificationFailure = null;
                    string platform = EditorUserBuildSettings.activeBuildTarget.ToString();
                    string channel = frozenMaster.CurrentChannel.ToString();
                    string mode = frozenMaster.CurrentDevelopMode.ToString();
                    string currentStep = "workspace";
                    var buildState = new PipifyBuildState { LatestArtifact = checkpoint?.RestoreArtifact() };
                    s_IsRunning = true;
                    // 不冻结 Domain Reload 也不进入 Asset Editing：
                    // LockReloadAssemblies 期间 SBP BuildCache 看到的 .bytes contentHash 不会随 ImportAsset 同步刷新，
                    // 导致 bundlebuilder.build 命中陈旧 cache 复用上一轮 bundle 产物。
                    // HybridCLR Generate 与 Player 构建可能请求脚本编译；窗口上传前单独交接重载，不能假设整批没有重载。
                    try
                    {
                        PipifySettingsSO settings = FindSettingsContaining(batch);
                        if (!ReferenceEquals(settings, frozenSettings))
                        {
                            throw new InvalidOperationException($"{c_LogPrefix} Batch 所属 PipifySettings 与冻结工作区不一致。");
                        }
                        for (int i = checkpoint?.NextStepIndex ?? 0; i < batch.Items.Count; i++)
                        {
                            ct.ThrowIfCancellationRequested();
                            currentStep = "workspace";
                            ValidateFrozenWorkspace(frozenMasterGuid, frozenPipifyGuid);
                            BatchItem item = batch.Items[i];
                            currentStep = item.StepId;
                            PipifyStepInfo info = Registry.FindById(item.StepId);
                            if (info == null) throw new InvalidOperationException(string.Format("{0} 未注册的 StepId：{1}", c_LogPrefix, item.StepId));

                            object paramsInstance = ResolveParamsForRun(
                                info,
                                i,
                                item,
                                settings,
                                overrides);

                            PipifyContext ctx = new PipifyContext
                            {
                                BatchName = batch.Name,
                                CurrentStepIndex = i,
                                TotalSteps = batch.Items.Count,
                                Reporter = reporter,
                                CancellationToken = ct,
                                BuildState = buildState
                            };

                            bool? followingDevelopmentBuild = IsHybridCLRStep(item.StepId)
                                ? ResolveFollowingPackageDevelopmentBuild(batch, i, settings, overrides)
                                : null;
                            bool previousDevelopmentBuild = EditorUserBuildSettings.development;
                            try
                            {
                                if (followingDevelopmentBuild.HasValue)
                                {
                                    EditorUserBuildSettings.development = followingDevelopmentBuild.Value;
                                    Log.Debug(LogTag.Editor,
                                        "{0} 对齐 HybridCLR 开发构建：step={1}, developmentBuild={2}",
                                        c_LogPrefix, item.StepId, followingDevelopmentBuild.Value);
                                }

                                if (reporter.ReportStep(i, info.DisplayName, 0f)) throw new OperationCanceledException(ct);

                                Stopwatch sw = new Stopwatch();
                                try
                                {
                                    if ((checkpoint == null || checkpoint.NextStepIndex != i) && reporter is WindowReporter windowReporter &&
                                        string.Equals(item.StepId, "googleplay.upload_aab", StringComparison.Ordinal) &&
                                        buildState.LatestArtifact != null)
                                    {
                                        // 只保存尚未调用的上传位置；重载后从同一 Runner 继续，不重复构建或已经开始的远端请求。
                                        var uploadInput = PipifySteps.ResolveGooglePlayInput(ctx,
                                            (PipifySteps.GooglePlayUploadParams)paramsInstance, System.IO.Path.GetDirectoryName(UnityEngine.Application.dataPath));
                                        await HandOffWindowUploadAsync(batch, i, buildState.LatestArtifact,
                                            uploadInput, frozenMasterGuid, frozenPipifyGuid, windowReporter, ct, attempt, origin);
                                    }
                                    object[] args = info.ParamsType == null ? new object[] { ctx } : new object[] { ctx, paramsInstance };
                                    sw.Start();
                                    UniTask invoked;
                                    using (origin.Enter()) invoked = (UniTask)info.Method.Invoke(null, args);
                                    await invoked;
                                    ValidateFrozenWorkspace(frozenMasterGuid, frozenPipifyGuid);
                                }
                                catch (TargetInvocationException tie)
                                {
                                    sw.Stop();
                                    Exception toThrow = tie.InnerException ?? tie;
                                    reporter.EndStep(i, false, sw.Elapsed, toThrow);
                                    ExceptionDispatchInfo.Capture(toThrow).Throw();
                                    throw; // 编译器可达性占位，实际不执行
                                }
                                catch (Exception ex)
                                {
                                    sw.Stop();
                                    reporter.EndStep(i, false, sw.Elapsed, ex);
                                    throw;
                                }
                                sw.Stop();
                                ranStep = true;
                                reporter.EndStep(i, true, sw.Elapsed, null);
                            }
                            finally
                            {
                                if (followingDevelopmentBuild.HasValue)
                                {
                                    EditorUserBuildSettings.development = previousDevelopmentBuild;
                                }
                            }
                        }
                        success = true;
                    }
                    catch (OperationCanceledException)
                    {
                        cancelled = true;
                        throw;
                    }
                    catch (Exception error)
                    {
                        notificationFailure = PipifySteps.FeishuFailure.From(error);
                        throw;
                    }
                    finally
                    {
                        // 故意不在这里调 AssetDatabase.Refresh()：Refresh 会立刻触发 C# 编译 + Domain Reload，
                        // 若 Console 勾选 "Clear on Recompile" 会把本批次所有日志一次性清空。
                        // 产物会在 Unity 下次获得焦点时由 AutoRefresh 自动扫描，用户可先看完日志再切焦点触发编译。
                        total.Stop();
                        s_IsRunning = false;
                        ClearWindowUploadCheckpoint();
                        if (!success || ranStep)
                            NovaIssues.ObserveImplementation("pipify-batch", success ? "success" : cancelled ? "cancelled" : "failed",
                                platform, channel, mode, success ? null : currentStep, reportId: attempt, origin: origin,
                                notificationFailure: notificationFailure);
                        reporter.EndBatch(success, total.Elapsed);
                    }
                }

                /// <summary>
                /// 验证 Batch 启动时冻结的 Master/Pipify GUID 在步骤前后均未变化。
                /// 检测到场景切换或外部改写时立即中断，防止后续 Step 混用另一工作区。
                /// </summary>
                /// <param name="masterGuid">Batch 启动时的 Master GUID。</param>
                /// <param name="pipifyGuid">Batch 启动时的 Pipify GUID。</param>
                private static void ValidateFrozenWorkspace(string masterGuid, string pipifyGuid)
                {
                    if (!Config.WorkspaceActive.TryGetPersistedConfigMaster(
                            out _, out string activeMasterGuid, out _, out string masterError))
                    {
                        throw new InvalidOperationException($"{c_LogPrefix} Batch 执行期间工作区失效：{masterError}");
                    }
                    if (!Config.WorkspaceActive.TryGetPersistedPipifySettings(
                            out _, out string activePipifyGuid, out _, out string pipifyError))
                    {
                        throw new InvalidOperationException($"{c_LogPrefix} Batch 执行期间工作区失效：{pipifyError}");
                    }
                    if (!string.Equals(masterGuid, activeMasterGuid, StringComparison.OrdinalIgnoreCase) ||
                        !string.Equals(pipifyGuid, activePipifyGuid, StringComparison.OrdinalIgnoreCase))
                    {
                        throw new InvalidOperationException(
                            $"{c_LogPrefix} Batch 执行期间活动工作区发生变化，已中断以避免跨工作区混合产物。");
                    }
                }

                /// <summary>
                /// 解析当前步骤之后首个 Player 打包项的 DevelopmentBuild（含 CLI 覆盖）。
                /// HybridCLR 的预生成命令读取全局 EditorUserBuildSettings，必须与最终 BuildPlayer 选项一致。
                /// </summary>
                /// <returns>找到后续 build.package 时返回最终开发构建值；没有后续 Player 构建时返回 null。</returns>
                internal static bool? ResolveFollowingPackageDevelopmentBuild(
                    Batch batch,
                    int currentStepIndex,
                    PipifySettingsSO settings,
                    IReadOnlyDictionary<string, string> overrides)
                {
                    if (batch == null) throw new ArgumentNullException(nameof(batch));

                    for (int i = currentStepIndex + 1; i < batch.Items.Count; i++)
                    {
                        BatchItem candidate = batch.Items[i];
                        if (!string.Equals(candidate.StepId, "build.package", StringComparison.Ordinal))
                        {
                            continue;
                        }

                        PipifyStepInfo packageInfo = Registry.FindById(candidate.StepId);
                        if (packageInfo == null)
                        {
                            throw new InvalidOperationException(string.Format(
                                "{0} 未注册的 StepId：{1}",
                                c_LogPrefix,
                                candidate.StepId));
                        }

                        PipifySteps.PackageParams packageParams = ResolveParamsForRun(
                            packageInfo,
                            i,
                            candidate,
                            settings,
                            overrides,
                            null,
                            false) as PipifySteps.PackageParams;
                        if (packageParams == null)
                        {
                            throw new InvalidOperationException(string.Format(
                                "{0} StepId {1} 的参数类型必须是 {2}",
                                c_LogPrefix,
                                candidate.StepId,
                                typeof(PipifySteps.PackageParams).FullName));
                        }

                        return packageParams.DevelopmentBuild;
                    }

                    return null;
                }

                private static bool IsHybridCLRStep(string stepId)
                {
                    return !string.IsNullOrEmpty(stepId)
                           && stepId.StartsWith("hybridclr.", StringComparison.Ordinal);
                }
            }
        }
    }
}
