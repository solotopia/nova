/***************************************************************
 * (c) copyright 2026 - 2030, Solotopia
 * All Rights Reserved.
 * -------------------------------------------------------------
 * filename:  NativeManager.DeviceInfo.cs
 * author:    taoye
 * created:   2026/11/30
 * descrip:   本机地区与指定应用查询的平台分发
 ***************************************************************/

using System;
#if UNITY_ANDROID && !UNITY_EDITOR
using UnityEngine;
#elif UNITY_IOS && !UNITY_EDITOR
using System.Runtime.InteropServices;
#endif

namespace NovaFramework.Runtime
{
    internal sealed partial class NativeManager : INativeDeviceInfo
    {
#if UNITY_ANDROID && !UNITY_EDITOR
        private const DeviceRegionFields c_DeviceFields = DeviceRegionInfo.KnownFields;
        private const string c_DeviceRegionBridge = "com.solotopia.nova.nativebridge.NovaDeviceRegionBridge";
#elif UNITY_IOS && !UNITY_EDITOR
        private const DeviceRegionFields c_DeviceFields = DeviceRegionInfo.LocaleFields;

        /// <summary>取得本次显式请求的 UTF-8 JSON，所有权由调用方接管。</summary>
        [DllImport("__Internal", CallingConvention = CallingConvention.Cdecl)]
        private static extern IntPtr Nova_ReadDeviceRegionInfo(int fields);

        /// <summary>使用分配快照的原生库归还缓冲区。</summary>
        [DllImport("__Internal", CallingConvention = CallingConvention.Cdecl)]
        private static extern void Nova_FreeDeviceRegionInfo(IntPtr json);

        /// <summary>检查当前归档声明和系统 URL 处理能力。</summary>
        [DllImport("__Internal", CallingConvention = CallingConvention.Cdecl)]
        private static extern int Nova_CanOpenUrl([MarshalAs(UnmanagedType.LPUTF8Str)] string url);
#else
        private const DeviceRegionFields c_DeviceFields = DeviceRegionFields.None;
#endif

        /// <summary>读取本次选中的字段；过滤未支持和未开启项后才进入平台，未请求不采样。</summary>
        public DeviceRegionInfo ReadDeviceRegionInfo(DeviceRegionFields fields)
        {
            EnsureInitialized();
            DeviceRegionInfo.ValidateFields(fields);
            DeviceRegionFields disabled = m_Config.EnableAndroidVpnQuery ? DeviceRegionFields.None : DeviceRegionFields.VpnActive;
            DeviceRegionFields read = fields & c_DeviceFields & ~disabled;
            string json = null;
            if (read != DeviceRegionFields.None)
            {
                try
                {
#if UNITY_ANDROID && !UNITY_EDITOR
                    using var bridge = new AndroidJavaClass(c_DeviceRegionBridge);
                    using AndroidJavaObject activity = GetCurrentActivity();
                    json = bridge.CallStatic<string>("read", activity, (int)read);
#elif UNITY_IOS && !UNITY_EDITOR
                    IntPtr buffer = Nova_ReadDeviceRegionInfo((int)read);
                    if (buffer != IntPtr.Zero)
                    {
                        try { json = Marshal.PtrToStringUTF8(buffer); }
                        finally { Nova_FreeDeviceRegionInfo(buffer); }
                    }
#endif
                }
                catch (Exception e)
                {
                    Log.Warning(LogTag.Base, "本机地区信息读取失败（{0}）。", e.GetType().Name);
                }
            }

            return DeviceRegionInfo.Decode(fields, c_DeviceFields, disabled, json);
        }

        /// <summary>按合法包名查询 Android 当前用户可见的包。格式无效或查询异常时返回无值。</summary>
        public NativeReadResult<bool> QueryPackageAvailability(string packageName)
        {
            EnsureInitialized();
#if UNITY_ANDROID && !UNITY_EDITOR
            if (!m_Config.CanQueryAndroidPackage(packageName))
                return new NativeReadResult<bool>(NativeReadStatus.Unavailable);
            try
            {
                using var bridge = new AndroidJavaClass(c_DeviceRegionBridge);
                using AndroidJavaObject activity = GetCurrentActivity();
                return MapAvailability(bridge.CallStatic<int>("queryPackage", activity, packageName));
            }
            catch (Exception e)
            {
                Log.Warning(LogTag.Base, "Android 指定包查询失败（{0}）。", e.GetType().Name);
                return new NativeReadResult<bool>(NativeReadStatus.Unavailable);
            }
#else
            return new NativeReadResult<bool>(NativeReadStatus.Unsupported);
#endif
        }

        /// <summary>检查已配置的 iOS URL 是否有处理程序，不启动外部应用，不收集设备应用清单。</summary>
        public NativeReadResult<bool> CanOpenUrl(string url)
        {
            EnsureInitialized();
#if UNITY_IOS && !UNITY_EDITOR
            if (!m_Config.CanQueryIOSUrl(url))
                return new NativeReadResult<bool>(NativeReadStatus.Disabled);
            try { return MapAvailability(Nova_CanOpenUrl(url)); }
            catch (Exception e)
            {
                Log.Warning(LogTag.Base, "iOS 外部链接查询失败（{0}）。", e.GetType().Name);
                return new NativeReadResult<bool>(NativeReadStatus.Unavailable);
            }
#else
            return new NativeReadResult<bool>(NativeReadStatus.Unsupported);
#endif
        }

        /// <summary>平台只用 1/0 表示确认的有或无；失败、缺少声明及未知码均无有效值。</summary>
        private static NativeReadResult<bool> MapAvailability(int code)
        {
            return code == 1 || code == 0 ? NativeReadResult<bool>.FromValue(code == 1)
                : new NativeReadResult<bool>(NativeReadStatus.Unavailable);
        }
    }
}
