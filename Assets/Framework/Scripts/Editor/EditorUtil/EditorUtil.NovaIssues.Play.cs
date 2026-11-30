/***************************************************************
 * (c) copyright 2026 - 2030, Solotopia
 * All Rights Reserved.
 * -------------------------------------------------------------
 * filename: EditorUtil.NovaIssues.Play.cs
 * descrip:  归集 Editor Play 阶段的框架运行证据。
 ***************************************************************/

using System;
using System.Collections.Generic;
using NovaFramework.Runtime;
using UnityEditor;

namespace NovaFramework.Editor
{
    public static partial class EditorUtil
    {
        internal static partial class NovaIssues
        {
            private const string c_PlayAttemptKey = "Nova.Issues.EditorPlay";
            private const double c_PlayCallsIntervalSeconds = 15;
            private static readonly EditorPlayModule[] s_PlayModules =
                (EditorPlayModule[])Enum.GetValues(typeof(EditorPlayModule));
            private const int c_PlayCallBatchSize = 500;
            private static readonly LinkedList<List<long>>[] s_PlayCallBatches = new LinkedList<List<long>>[s_PlayModules.Length];
            // 域重载后的首帧也能记录调用，框架包归属由已有工作区检查更新。
            private static volatile bool s_CollectPlayCalls = true;
            private static string s_PlayAttempt;
            private static double s_NextPlayCallsReport;

            /// <summary>只在消费工程的调用点记录秒级时间。高频入口仅写内存。</summary>
            private static void ObservePlayCall(EditorPlayModule module)
            {
                if (!s_CollectPlayCalls)
                    return;
                long stamp = Now();
                lock (s_PlayCallBatches)
                {
                    var batches = s_PlayCallBatches[(int)module] ??= new LinkedList<List<long>>();
                    if (batches.Last == null || batches.Last.Value.Count == c_PlayCallBatchSize)
                        batches.AddLast(new List<long>());
                    batches.Last.Value.Add(stamp);
                }
            }

            /// <summary>定时提交。积压时逐帧提交每个模块的一批，避免在一帧处理整段高频调用。</summary>
            private static void PollPlayCalls(double editorTime)
            {
                if (editorTime < s_NextPlayCallsReport)
                    return;
                bool more = FlushPlayCalls(oneBatchPerModule: true);
                s_NextPlayCallsReport = more ? editorTime : editorTime + c_PlayCallsIntervalSeconds;
            }

            /// <summary>退出和重载前提交全部批次，入队失败的批次保留原时间等待重试。</summary>
            private static bool FlushPlayCalls(bool oneBatchPerModule = false)
            {
                bool more = false;
                foreach (var module in s_PlayModules)
                {
                    while (true)
                    {
                        List<long> times;
                        lock (s_PlayCallBatches)
                        {
                            var batches = s_PlayCallBatches[(int)module];
                            if (batches?.First == null)
                                break;
                            times = batches.First.Value;
                            batches.RemoveFirst();
                        }
                        if (!ObserveImplementation("editor-module", "success", step: module.ToString().ToLowerInvariant(),
                                callTimes: times, origin: UsageOrigin.Editor))
                        {
                            lock (s_PlayCallBatches)
                                s_PlayCallBatches[(int)module].AddFirst(times);
                            break;
                        }
                        if (oneBatchPerModule)
                        {
                            lock (s_PlayCallBatches)
                                more |= s_PlayCallBatches[(int)module].Count != 0;
                            break;
                        }
                    }
                }
                return more;
            }

            /// <summary>表注册成功属于准备情况，与业务取表使用不同。</summary>
            private static void ObserveTablesReady()
            {
                ObserveImplementation("table-ready", "success",
                    reportId: EventId("editor-play-table-ready", CurrentPlayAttempt()));
            }

            /// <summary>同一 Play 在脚本重载前后沿用同一会话编号。</summary>
            private static string CurrentPlayAttempt()
            {
                if (s_PlayAttempt != null)
                    return s_PlayAttempt;
                s_PlayAttempt = SessionState.GetString(c_PlayAttemptKey, string.Empty);
                if (s_PlayAttempt.Length == 0)
                {
                    s_PlayAttempt = Guid.NewGuid().ToString("N");
                    SessionState.SetString(c_PlayAttemptKey, s_PlayAttempt);
                }
                return s_PlayAttempt;
            }
        }
    }
}
