/***************************************************************
 * (c) copyright 2026 - 2030, Solotopia
 * All Rights Reserved.
 * -------------------------------------------------------------
 * filename:  INativeDeviceInfo.cs
 * author:    taoye
 * created:   2026/11/30
 * descrip:   可选的本机地区与外部应用查询
 ***************************************************************/

namespace NovaFramework.Runtime
{
    /// <summary>可选原生读取能力，旧版 INativeManager 及其外部实现可继续工作。所有入口在主线程显式调用。</summary>
    public interface INativeDeviceInfo
    {
        /// <summary>一次读取选中的本机字段，保留各字段来源和可用性。</summary>
        DeviceRegionInfo ReadDeviceRegionInfo(DeviceRegionFields fields);

        /// <summary>检查任意合法 Android 包名，false 表示未安装或对当前应用不可见。</summary>
        NativeReadResult<bool> QueryPackageAvailability(string packageName);

        /// <summary>查询 iOS 是否可打开项目已配置方案的 URL，无启动副作用。</summary>
        NativeReadResult<bool> CanOpenUrl(string url);
    }
}
