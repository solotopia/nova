/***************************************************************
 * (c) copyright 2026 - 2030, Solotopia
 * All Rights Reserved.
 * -------------------------------------------------------------
 * filename:  NativeManagerConfig.cs
 * author:    taoye
 * created:   2026/8/7
 * descrip:   NativeManager 启动配置
 ***************************************************************/

using System;

namespace NovaFramework.Runtime
{
    /// <summary>
    /// NativeManager 启动配置；平台安装能力默认关闭，权限与系统确认只能显式发起。
    /// </summary>
    [Serializable]
    public sealed class NativeManagerConfig
    {
        /// <summary>允许业务显式安装自身 APK；默认 false，开启后 Android 构建声明来源安装权限，API28 以下不支持。</summary>
        public bool EnableAndroidAppInstall;

        /// <summary>允许读取当前应用可见的 Android VPN 状态，构建时声明网络状态权限。</summary>
        public bool EnableAndroidVpnQuery;

        /// <summary>构建 Android Manifest 时声明的包名，用于扩展系统可见性。默认空，包名区分大小写。</summary>
        public string[] AndroidQueryPackages = Array.Empty<string>();

        /// <summary>允许逐项查询的 iOS URL scheme。填写名称本身，如 mygame。</summary>
        public string[] IOSQuerySchemes = Array.Empty<string>();

        /// <summary>判断包名是否可以交给 Android 查询。实际可见性取决于当前用户和系统。</summary>
        public bool CanQueryAndroidPackage(string packageName)
        {
            return IsValidAndroidPackage(packageName);
        }

        /// <summary>判断给定绝对 URL 的 scheme 是否在本配置的 iOS 查询名单中。</summary>
        public bool CanQueryIOSUrl(string url)
        {
            if (string.IsNullOrEmpty(url) || url != url.Trim()) return false;
            int colon = url.IndexOf(':');
            if (colon <= 0 || !Uri.TryCreate(url, UriKind.Absolute, out Uri absolute)) return false;
            string scheme = url.Substring(0, colon);
            return string.Equals(scheme, absolute.Scheme, StringComparison.OrdinalIgnoreCase) &&
                Contains(IOSQuerySchemes, scheme, StringComparison.OrdinalIgnoreCase);
        }

        /// <summary>校验 Android application ID，包括系统保留包 android。</summary>
        public static bool IsValidAndroidPackage(string packageName)
        {
            if (string.IsNullOrEmpty(packageName)) return false;
            if (packageName == "android") return true;
            bool segmentStart = true;
            bool hasDot = false;
            foreach (char ch in packageName)
            {
                bool letter = ch >= 'a' && ch <= 'z' || ch >= 'A' && ch <= 'Z';
                if (ch == '.' && !segmentStart) { segmentStart = true; hasDot = true; continue; }
                if (!letter && (segmentStart || !(ch == '_' || ch >= '0' && ch <= '9'))) return false;
                segmentStart = false;
            }
            return hasDot && !segmentStart;
        }

        /// <summary>按平台大小写规则检查名单，兼容旧配置缺少数组或空白项。</summary>
        private static bool Contains(string[] entries, string value, StringComparison comparison)
        {
            if (entries == null) return false;
            foreach (string entry in entries)
                if (string.Equals(entry?.Trim(), value, comparison)) return true;
            return false;
        }
    }
}

