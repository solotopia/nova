/***************************************************************
 * (c) copyright 2026 - 2030, Solotopia
 * All Rights Reserved.
 * -------------------------------------------------------------
 * filename:  DeviceRegionInfo.cs
 * author:    taoye
 * created:   2026/11/30
 * descrip:   一次读取的设备地区信息
 ***************************************************************/

using System;
using System.Globalization;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace NovaFramework.Runtime
{
    /// <summary>一次本机查询的结果。每项独立报告状态，不联网、不推断玩家位置。</summary>
    public sealed class DeviceRegionInfo
    {
        /// <summary>当前时区的系统标识，例如 Asia/Shanghai。</summary>
        public NativeReadResult<string> TimeZoneId { get; }
        /// <summary>系统返回的首选语言代码，例如 zh。iOS 可能反映用户为当前应用选择的语言。</summary>
        public NativeReadResult<string> LanguageCode { get; }
        /// <summary>设备区域设置提供的地区代码，例如 CN，用户可在系统设置中更改。</summary>
        public NativeReadResult<string> RegionCode { get; }
        /// <summary>Android 返回的 SIM 状态整数，保留原始系统值。</summary>
        public NativeReadResult<int> SimState { get; }
        /// <summary>SIM 运营商数字代码（MCC 和 MNC），以字符串保留前导零。</summary>
        public NativeReadResult<string> SimOperatorCode { get; }
        /// <summary>默认 SIM 归属国家或地区的代码。</summary>
        public NativeReadResult<string> SimCountryCode { get; }
        /// <summary>当前蜂窝网络提供的国家或地区代码，漫游时可能与 SIM 归属国不同。</summary>
        public NativeReadResult<string> CellularNetworkCountryCode { get; }
        /// <summary>当前应用能否取得 Android 电话系统服务。无 SIM 的设备也可能提供此服务。</summary>
        public NativeReadResult<bool> TelephoneServiceAvailable { get; }
        /// <summary>Android 对当前应用可见的网络中是否有 VPN。</summary>
        public NativeReadResult<bool> VpnActive { get; }

        /// <summary>按字段创建快照，未传字段为 NotRequested。自定义原生 Manager 可用此构造函数返回同一契约。</summary>
        public DeviceRegionInfo(
            NativeReadResult<string> timeZoneId = default, NativeReadResult<string> languageCode = default,
            NativeReadResult<string> regionCode = default, NativeReadResult<int> simState = default,
            NativeReadResult<string> simOperatorCode = default, NativeReadResult<string> simCountryCode = default,
            NativeReadResult<string> cellularNetworkCountryCode = default,
            NativeReadResult<bool> telephoneServiceAvailable = default, NativeReadResult<bool> vpnActive = default)
        {
            TimeZoneId = timeZoneId;
            LanguageCode = languageCode;
            RegionCode = regionCode;
            SimState = simState;
            SimOperatorCode = simOperatorCode;
            SimCountryCode = simCountryCode;
            CellularNetworkCountryCode = cellularNetworkCountryCode;
            TelephoneServiceAvailable = telephoneServiceAvailable;
            VpnActive = vpnActive;
        }

        internal const DeviceRegionFields LocaleFields =
            DeviceRegionFields.TimeZoneId | DeviceRegionFields.LanguageCode | DeviceRegionFields.RegionCode;
        internal const DeviceRegionFields KnownFields = LocaleFields |
            DeviceRegionFields.SimState | DeviceRegionFields.SimOperatorCode | DeviceRegionFields.SimCountryCode |
            DeviceRegionFields.CellularNetworkCountryCode | DeviceRegionFields.TelephoneServiceAvailable |
            DeviceRegionFields.VpnActive;

        /// <summary>未知标志属于调用错误，不静默扩大或缩小请求。</summary>
        internal static void ValidateFields(DeviceRegionFields fields)
        {
            if ((fields & ~KnownFields) != 0)
                throw new ArgumentOutOfRangeException(nameof(fields), fields, "包含未定义的设备地区字段。");
        }

        /// <summary>以本次请求、平台能力和有效配置为准解码原生数据；部分字段缺失不会影响其余字段。</summary>
        internal static DeviceRegionInfo Decode(DeviceRegionFields requested, DeviceRegionFields supported,
            DeviceRegionFields disabled, string json)
        {
            ValidateFields(requested);
            JObject data = null;
            if (!string.IsNullOrEmpty(json))
            {
                try { data = JObject.Parse(json); }
                catch (JsonException) { /* 平台返回异常时，请求且已启用的字段报告本次无值。 */ }
            }

            // 字段名和标志与 Android/iOS 桥接共享。原生端省略取不到的字段。
            NativeReadResult<string> Read(DeviceRegionFields field, string key)
            {
                if ((requested & field) == 0) return default;
                if ((supported & field) == 0) return new NativeReadResult<string>(NativeReadStatus.Unsupported);
                if ((disabled & field) != 0) return new NativeReadResult<string>(NativeReadStatus.Disabled);
                JToken token = data?[key];
                string value = token?.Type == JTokenType.String ? (string)token : null;
                return !string.IsNullOrEmpty(value) ? NativeReadResult<string>.FromValue(value)
                    : new NativeReadResult<string>(NativeReadStatus.Unavailable);
            }

            return new DeviceRegionInfo(
                Read(DeviceRegionFields.TimeZoneId, "timeZoneId"),
                Read(DeviceRegionFields.LanguageCode, "languageCode"),
                Read(DeviceRegionFields.RegionCode, "regionCode"),
                ReadInt(Read(DeviceRegionFields.SimState, "simState")),
                Read(DeviceRegionFields.SimOperatorCode, "simOperatorCode"),
                Read(DeviceRegionFields.SimCountryCode, "simCountryCode"),
                Read(DeviceRegionFields.CellularNetworkCountryCode, "cellularNetworkCountryCode"),
                ReadBool(Read(DeviceRegionFields.TelephoneServiceAvailable, "telephoneServiceAvailable")),
                ReadBool(Read(DeviceRegionFields.VpnActive, "vpnActive")));
        }

        /// <summary>转换原始 SIM 整数；保留系统明确给出的零状态，格式错误为无值。</summary>
        private static NativeReadResult<int> ReadInt(NativeReadResult<string> field)
        {
            if (field.Status != NativeReadStatus.Available) return new NativeReadResult<int>(field.Status);
            return int.TryParse(field.Value, NumberStyles.Integer, CultureInfo.InvariantCulture, out int value)
                ? NativeReadResult<int>.FromValue(value) : new NativeReadResult<int>(NativeReadStatus.Unavailable);
        }

        /// <summary>保留系统明确返回的 false；缺失或无法解析不等于关闭。</summary>
        private static NativeReadResult<bool> ReadBool(NativeReadResult<string> field)
        {
            if (field.Status != NativeReadStatus.Available) return new NativeReadResult<bool>(field.Status);
            return bool.TryParse(field.Value, out bool value)
                ? NativeReadResult<bool>.FromValue(value) : new NativeReadResult<bool>(NativeReadStatus.Unavailable);
        }
    }
}
