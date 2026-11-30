/***************************************************************
 * (c) copyright 2026 - 2030, Solotopia
 * All Rights Reserved.
 * -------------------------------------------------------------
 * filename:  AdMobAdPlugin.AndroidDiagnostics.cs
 * author:    Codex
 * created:   2026/11/18
 * descrip:   将 Android 全屏加载对象交给原生金额诊断
 ***************************************************************/

#if UNITY_ANDROID && !UNITY_EDITOR && (ENABLE_LOG || ENABLE_DEBUG_LOG || ENABLE_DEBUG_AND_ABOVE_LOG)
using System;
using System.Reflection;
using GoogleMobileAds.Api;
using NovaFramework.Runtime;
using UnityEngine;

namespace NovaFramework.SDK.AdMobAdPlugin.Runtime
{
    public sealed partial class AdMobAdPlugin
    {
        /// <summary>在开屏加载成功时记录候选金额，供 Debug 日志对照。</summary>
        /// <param name="session">已记录加载时间的广告对象。</param>
        /// <param name="ad">本次加载的开屏广告。</param>
        private static void DumpAndroidAppOpen(AdSession session, AppOpenAd ad)
        {
            const BindingFlags fields = BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public;
            string result;
            try
            {
                // 包装由官方插件持有。Java 从同一原生广告读取胜出源与金额。
                object client = ad.GetType().GetField("_client", fields)?.GetValue(ad);
                var wrapper = client?.GetType().GetField("androidAppOpenAd", fields)?.GetValue(client) as AndroidJavaObject;
                if (wrapper == null)
                {
                    result = "AD_OBJ_PRICE status=unavailable reason=missingJavaAd";
                }
                else
                {
                    using var probe = new AndroidJavaClass("com.solotopia.nova.admob.AdMobLoadedValueProbe");
                    result = probe.CallStatic<string>("inspectLoadedPrice", wrapper);
                }
            }
            catch (Exception ex)
            {
                result = "AD_OBJ_PRICE status=unavailable reason=bridgeError error=" + ex.GetType().Name;
            }
            Log.Debug(c_AdMobLogTag, $"[LoadedValueProbe] format={session.Format}, placement={session.PlacementId}, loadTicks={session.LoadedAtUtc.Ticks} | {result}");
        }
    }
}
#endif
