/***************************************************************
 * (c) copyright 2026 - 2030, Solotopia
 * All Rights Reserved.
 * -------------------------------------------------------------
 * filename:  AdMobAdPlugin.IOSDiagnostics.cs
 * author:    Codex
 * created:   2026/11/18
 * descrip:   在 iOS 全屏加载回调中同步检查本次广告的候选金额
 ***************************************************************/

#if UNITY_IOS && !UNITY_EDITOR && (ENABLE_LOG || ENABLE_DEBUG_LOG || ENABLE_DEBUG_AND_ABOVE_LOG)
using System;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using GoogleMobileAds.Api;
using NovaFramework.Runtime;

namespace NovaFramework.SDK.AdMobAdPlugin.Runtime
{
    public sealed partial class AdMobAdPlugin
    {
        /// <summary>借用原厂包装对象执行同步诊断，将 UTF-8 日志写入调用方缓冲区。</summary>
        /// <param name="wrapper">已加载对象的 GADU 包装指针，由原厂持有。</param>
        /// <param name="format">原生诊断格式，1 为插屏、2 为激励、3 为开屏。</param>
        /// <param name="sourceId">官方加载响应的胜出源 ID，无法取得时为空。</param>
        /// <param name="report">以零字节结尾的 UTF-8 输出。</param>
        /// <param name="reportCapacity">输出缓冲区容量，包含结尾零字节。</param>
        [DllImport("__Internal", CallingConvention = CallingConvention.Cdecl)]
        private static extern void NovaAdMobInspectLoadedValue(IntPtr wrapper, int format, string sourceId,
            [Out] byte[] report, int reportCapacity);

        /// <summary>读取开屏原生句柄，将候选金额与该实例的收益回调按加载时间匹配。</summary>
        /// <param name="session">已由主线程确认有效并记录加载时间的广告。</param>
        /// <param name="ad">本次加载的开屏广告。</param>
        private static void DumpIOSAppOpen(AdSession session, AppOpenAd ad)
        {
            const BindingFlags fields = BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public;
            string prefix = $"[LoadedValueProbe] platform=iOS, format={session.Format}, placement={session.PlacementId}, loadTicks={session.LoadedAtUtc.Ticks} | ";
            try
            {
                Version unityVersion = MobileAds.GetVersion();
                Log.Debug(c_AdMobLogTag, prefix + $"BEGIN unity={unityVersion}, native={MobileAds.GetPlatformVersion()}");
                if (unityVersion != new Version(11, 7, 0))
                {
                    Log.Debug(c_AdMobLogTag, prefix + "END reason=unsupportedUnityBridge");
                    return;
                }

                string sourceId = null;
                try
                {
                    sourceId = ad.GetResponseInfo()?.GetLoadedAdapterResponseInfo()?.AdSourceId;
                }
                catch (Exception ex)
                {
                    Log.Debug(c_AdMobLogTag, prefix + "SOURCE_UNAVAILABLE " + ex.GetType().Name);
                }

                // appOpenAdPtr 保存原厂 GADU 包装地址。
                object client = ad.GetType().GetField("_client", fields)?.GetValue(ad);
                if (!(client?.GetType().GetField("appOpenAdPtr", fields)?.GetValue(client) is IntPtr wrapper) || wrapper == IntPtr.Zero)
                {
                    Log.Debug(c_AdMobLogTag, prefix + "END reason=missingNativeAd");
                    return;
                }

                byte[] buffer = new byte[8192];
                NovaAdMobInspectLoadedValue(wrapper, 3, sourceId ?? string.Empty, buffer, buffer.Length);
                int length = Array.IndexOf(buffer, (byte)0);
                if (length <= 0)
                {
                    Log.Debug(c_AdMobLogTag, prefix + "END reason=invalidNativeReport");
                    return;
                }
                foreach (string line in Encoding.UTF8.GetString(buffer, 0, length).Split('\n'))
                    if (line.Length != 0) Log.Debug(c_AdMobLogTag, prefix + line);
            }
            catch (Exception ex)
            {
                Log.Debug(c_AdMobLogTag, prefix + "END reason=bridgeError " + ex.GetType().Name);
            }
            finally
            {
                GC.KeepAlive(ad);
            }
        }
    }
}
#endif
