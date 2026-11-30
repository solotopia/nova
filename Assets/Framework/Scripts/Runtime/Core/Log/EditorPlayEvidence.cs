/***************************************************************
 * (c) copyright 2026 - 2030, Solotopia
 * All Rights Reserved.
 * -------------------------------------------------------------
 * filename: EditorPlayEvidence.cs
 * descrip:  向编辑器提供 Play 模式的框架运行证据。
 ***************************************************************/

#if UNITY_EDITOR
using System;
using UnityEngine;

namespace NovaFramework.Runtime
{
    internal enum EditorPlayModule
    {
        Asset,
        Procedure,
        Table,
        Localization,
        UI,
        Network,
        Persist,
        Event,
        Sound,
        Vibrate
    }

    /// <summary>只在 Editor Play 中向编辑器通知真实的框架运行结果。</summary>
    internal static class EditorPlayEvidence
    {
        internal static event Action<EditorPlayModule> ModuleUsed;
        private static bool s_TablesReady;
        internal static event Action<string, PlatformType, ChannelType, DevelopMode?> ConfigLoadFinished;
        internal static event Action TablesReady;

        /// <summary>每次进入 Play 重新观察表注册，兼容禁用域重载的项目。</summary>
        internal static void ResetTableRegistration()
        {
            s_TablesReady = false;
        }

        /// <summary>成功调用时同步通知 Editor，使发生时间取自当前调用。</summary>
        internal static void Use(EditorPlayModule module)
        {
            try
            {
                if (Application.isPlaying)
                    ModuleUsed?.Invoke(module);
            }
            catch (Exception) { /* 观察不参与运行结果。 */ }
        }

        /// <summary>已注册真实表数据，独立于业务取表次数。</summary>
        internal static void RegisterTableEvidence()
        {
            try
            {
                if (s_TablesReady || TablesReady == null || !Application.isPlaying)
                    return;
                s_TablesReady = true;
                TablesReady.Invoke();
            }
            catch (Exception) { /* 观察不参与表注册结果。 */ }
        }

        /// <summary>在实际加载结算时通知 Editor，仅复制可公开的配置坐标。</summary>
        internal static void FinishConfigLoad(ConfigRuntimeSO config, Exception failure)
        {
            try
            {
                if (!Application.isPlaying)
                    return;
                string outcome = failure == null ? "success" : failure is OperationCanceledException ? "cancelled" : "failed";
                ConfigLoadFinished?.Invoke(outcome, config?.Platform ?? PlatformType.None,
                    config?.Channel ?? ChannelType.None, config?.DevelopMode);
            }
            catch (Exception) { /* 观察不参与配置加载结果。 */ }
        }
    }
}
#endif
