/***************************************************************
 * (c) copyright 2026 - 2030, Solotopia
 * All Rights Reserved.
 * -------------------------------------------------------------
 * filename:  NativeComponent.DeviceInfo.cs
 * author:    taoye
 * created:   2026/11/30
 * descrip:   读取本机地区信息与指定外部应用状态
 ***************************************************************/

namespace NovaFramework.Runtime
{
    public sealed partial class NativeComponent
    {
        /// <summary>在主线程按需读取当前设备信息，不请求权限或网络，不提供国家分组结论。</summary>
        public DeviceRegionInfo ReadDeviceRegionInfo(DeviceRegionFields fields)
        {
            DeviceRegionInfo.ValidateFields(fields);
            return m_NativeManager is INativeDeviceInfo reader
                ? reader.ReadDeviceRegionInfo(fields)
                : DeviceRegionInfo.Decode(fields, DeviceRegionFields.None, DeviceRegionFields.None, null);
        }

        /// <summary>在主线程按包名查询 Android 可见性。未显式声明的合法包名也会查询。</summary>
        public NativeReadResult<bool> QueryPackageAvailability(string packageName) =>
            m_NativeManager is INativeDeviceInfo reader ? reader.QueryPackageAvailability(packageName)
                : new NativeReadResult<bool>(NativeReadStatus.Unsupported);

        /// <summary>在主线程检查 iOS 是否可打开指定 URL，不打开应用。</summary>
        public NativeReadResult<bool> CanOpenUrl(string url) =>
            m_NativeManager is INativeDeviceInfo reader ? reader.CanOpenUrl(url)
                : new NativeReadResult<bool>(NativeReadStatus.Unsupported);
    }
}
