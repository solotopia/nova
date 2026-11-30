/***************************************************************
 * (c) copyright 2026 - 2030, Solotopia
 * All Rights Reserved.
 * -------------------------------------------------------------
 * filename:  DeviceRegionFields.cs
 * author:    taoye
 * created:   2026/11/30
 * descrip:   按需读取的设备地区字段
 ***************************************************************/

using System;

namespace NovaFramework.Runtime
{
    /// <summary>一次本机读取所需的字段。只请求实际使用的数据，未选字段不访问平台。</summary>
    [Flags]
    public enum DeviceRegionFields
    {
        None = 0,
        TimeZoneId = 1 << 0,
        LanguageCode = 1 << 1,
        RegionCode = 1 << 2,
        SimState = 1 << 3,
        SimOperatorCode = 1 << 4,
        SimCountryCode = 1 << 5,
        CellularNetworkCountryCode = 1 << 6,
        TelephoneServiceAvailable = 1 << 7,
        VpnActive = 1 << 8
    }
}
