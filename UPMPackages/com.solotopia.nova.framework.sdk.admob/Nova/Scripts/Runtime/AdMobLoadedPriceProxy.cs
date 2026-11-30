/***************************************************************
 * (c) copyright 2026 - 2030, Solotopia
 * All Rights Reserved.
 * -------------------------------------------------------------
 * filename:  AdMobLoadedPriceProxy.cs
 * author:    Codex
 * created:   2026/11/25
 * descrip:   从本次插屏或激励加载对象读取单次展示微美元价格
 ***************************************************************/

#if !UNITY_EDITOR && (UNITY_ANDROID || UNITY_IOS)
using System;
using System.Reflection;
using GoogleMobileAds.Api;
#if UNITY_ANDROID
using UnityEngine;
#else
using System.Runtime.InteropServices;
#endif
#endif

namespace NovaFramework.SDK.AdMobAdPlugin.Runtime
{
    /// <summary>在主线程加载回调中借用 Google 的包装对象读取本次广告价格。</summary>
    internal static class AdMobLoadedPriceProxy
    {
        /// <summary>读取插屏或激励的单次展示价格，有效零价和缺价可分别诊断。</summary>
        /// <param name="ad">本次 Google 加载回调交付的广告。</param>
        /// <param name="reason">供 Debug 日志使用的缺价原因。</param>
        /// <returns>非负整数表示微美元，-1 表示缺价。</returns>
        internal static long ReadUsdMicros(object ad, out string reason)
        {
#if !UNITY_EDITOR && (UNITY_ANDROID || UNITY_IOS)
            try
            {
                bool interstitial = ad is InterstitialAd;
                if (!interstitial && !(ad is RewardedAd))
                {
                    reason = "unsupportedFormat";
                    return -1;
                }

                return ReadNativeMicros(ReadField(ad, "_client"), interstitial, out reason);
            }
            catch (Exception ex)
            {
                reason = "bridgeError error=" + ex.GetType().Name;
                return -1;
            }
            finally
            {
                GC.KeepAlive(ad);
            }
#else
            reason = "unsupportedPlatform";
            return -1;
#endif
        }

#if !UNITY_EDITOR && (UNITY_ANDROID || UNITY_IOS)
        /// <summary>读取 Google Unity 插件保存客户端或原生包装的实例字段。</summary>
        /// <param name="owner">字段所属对象。</param>
        /// <param name="name">当前插件版本的字段名。</param>
        /// <returns>字段值，缺失时为空。</returns>
        private static object ReadField(object owner, string name)
        {
            const BindingFlags fields = BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic;
            return owner?.GetType().GetField(name, fields)?.GetValue(owner);
        }
#endif

#if UNITY_ANDROID && !UNITY_EDITOR
        /// <summary>通过 Java 探针读取本次 Android 广告胜出源的金额。</summary>
        /// <param name="client">Google 的 Android 客户端。</param>
        /// <param name="interstitial">插屏为 true，激励为 false。</param>
        /// <param name="reason">供 Debug 日志使用的缺价原因。</param>
        /// <returns>单次展示微美元或 -1。</returns>
        private static long ReadNativeMicros(object client, bool interstitial, out string reason)
        {
            string field = interstitial ? "androidInterstitialAd" : "androidRewardedAd";
            if (!(ReadField(client, field) is AndroidJavaObject wrapper))
            {
                reason = "missingJavaAd";
                return -1;
            }

            using var probe = new AndroidJavaClass("com.solotopia.nova.admob.AdMobLoadedValueProbe");
            using var result = probe.CallStatic<AndroidJavaObject>("readLoadedPrice", wrapper);
            if (result == null)
            {
                reason = "emptyBridgeResult";
                return -1;
            }
            long micros = result.Get<long>("valueMicros");
            reason = null;
#if ENABLE_LOG || ENABLE_DEBUG_LOG || ENABLE_DEBUG_AND_ABOVE_LOG
            if (micros < 0) reason = result.Get<string>("unavailableReason");
#endif
            return micros;
        }
#elif UNITY_IOS && !UNITY_EDITOR
        /// <summary>从 iOS 原生包装读取当前广告的展示价格。</summary>
        /// <param name="wrapper">由 Google 持有的 GADU 原生对象。</param>
        /// <param name="valueMicros">单次展示微美元或 -1。</param>
        /// <returns>成功为空指针，失败为原生端持有的静态原因字符串。</returns>
        [DllImport("__Internal", CallingConvention = CallingConvention.Cdecl)]
        private static extern IntPtr NovaAdMobReadLoadedUsdMicros(IntPtr wrapper, out long valueMicros);

        /// <summary>按广告类型从 Google iOS 客户端借用 GADU 包装指针。</summary>
        /// <param name="client">Google 的 iOS 客户端。</param>
        /// <param name="interstitial">插屏为 true，激励为 false。</param>
        /// <param name="reason">供 Debug 日志使用的缺价原因。</param>
        /// <returns>单次展示微美元或 -1。</returns>
        private static long ReadNativeMicros(object client, bool interstitial, out string reason)
        {
            string type = interstitial ? "GoogleMobileAds.iOS.InterstitialClient" : "GoogleMobileAds.iOS.RewardedAdClient";
            string field = interstitial ? "interstitialPtr" : "rewardedAdPtr";
            // Google Unity 11.7.0 的 *ClientPtr 保存托管 GCHandle，原生桥需要上述 GADU 对象指针。
            if (client?.GetType().FullName != type ||
                !(ReadField(client, field) is IntPtr wrapper) || wrapper == IntPtr.Zero)
            {
                reason = "missingNativeAd";
                return -1;
            }

            IntPtr error = NovaAdMobReadLoadedUsdMicros(wrapper, out long micros);
            reason = error == IntPtr.Zero ? null : Marshal.PtrToStringAnsi(error);
            return error == IntPtr.Zero ? micros : -1;
        }
#endif
    }
}
