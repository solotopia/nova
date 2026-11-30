/***************************************************************
 * (c) copyright 2026 - 2030, Solotopia
 * All Rights Reserved.
 * -------------------------------------------------------------
 * filename:  AdPluginExtensions.cs
 * author:    Codex
 * created:   2026/11/30
 * descrip:   广告插件已发布数据的即时查询
 ***************************************************************/

namespace NovaFramework.Runtime
{
    /// <summary>
    /// 广告插件的即时查询。
    /// </summary>
    public static class AdPluginExtensions
    {
        /// <summary>
        /// 读取此广告插件本次运行最近发布的国家或地区代码。
        /// </summary>
        /// <param name="plugin">项目已注册的广告插件。</param>
        /// <param name="countryCode">已发布的大写国家或地区代码。读取失败时为空字符串。</param>
        /// <returns>插件已按广告国家码约定发布数据时返回 true，其他情况立即返回 false。</returns>
        public static bool TryGetCountryCode(this IAdPlugin plugin, out string countryCode)
        {
            if (plugin is SDKPluginBase publisher &&
                publisher.TryGetPublishedData(SDKDataKeys.AdCountryCode, out object value) &&
                value is string code && code.Length > 0)
            {
                countryCode = code;
                return true;
            }

            countryCode = string.Empty;
            return false;
        }
    }
}
