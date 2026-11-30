/***************************************************************
 * (c) copyright 2026 - 2030, Solotopia
 * All Rights Reserved.
 * -------------------------------------------------------------
 * filename:  AdPlugin.cs
 * author:    yingzheng
 * created:   2026/5/13
 * descrip:   广告聚合调度层公开接口，sealed partial，实现 IAdPlugin
 ***************************************************************/

using System;
using System.Collections.Generic;
using System.Threading;
using Cysharp.Threading.Tasks;
using NovaFramework.Runtime;
using UnityEngine;

namespace NovaFramework.SDK.AdPlugin.Runtime
{
    /// <summary>
    /// 广告聚合调度层（sealed partial）。
    /// 初始化时根据 AdPluginConfig.ChannelConfigs 反射创建并启用渠道；
    /// RequestAsync 时并行广播给所有支持该格式的渠道；
    /// ShowAsync 时选当前 Revenue 最高的就绪渠道执行；
    /// 渠道事件统一桥接到 Events（AdPluginEvents）容器，支持 Sticky/Replay 补发模式。
    /// 默认业务通过 Nova.SDK.Get<IAdPlugin>() 使用聚合入口；需要固定渠道时通过具体类的定向入口调用。
    /// </summary>
    [SDKPluginConfigType(typeof(AdPluginConfig))]
    public sealed partial class AdPlugin : SDKPluginBase, IAdPlugin, ISDKLoginReceiver, ISDKInitializationDependencies
    {
        /// <summary>
        /// 声明本插件所需配置类型，SDKManager 自动从 IConfigManager 拉取并注入。
        /// </summary>
        protected override Type ConfigType => typeof(AdPluginConfig);

        /// <summary>
        /// 按配置创建并持有渠道，先桥接事件与登记业务列表，再启动可选生命周期初始化。
        /// 聚合就绪不等待全部原厂初始化；单渠道失败保留所有权，释放时统一收回。
        /// </summary>
        /// <param name="config">由 SDKManager 注入的 AdPluginConfig。</param>
        /// <param name="ct">调用方初始化令牌。</param>
        /// <returns>渠道创建与启动观察完成的任务，不代表全部原厂初始化成功。</returns>
        protected override UniTask OnInitializeAsync(ISDKPluginConfig config, CancellationToken ct)
        {
            ct.ThrowIfCancellationRequested();
            if (m_ChannelsDisposed) throw new ObjectDisposedException(Name);
            m_RuntimeConfig = config as AdPluginConfig;
            var adConfig = m_RuntimeConfig;
            if (adConfig == null) throw new InvalidOperationException("AdPlugin 配置缺失。");
            m_ChannelPlugins = new List<IAdInternalPlugin>();
            var configs = adConfig.ChannelConfigs.Items;
            for (int i = 0; i < configs.Count; i++)
            {
                if (m_ChannelsDisposed || ct.IsCancellationRequested) break;
                var channelConfig = configs[i];
                var channel = CreateChannel(channelConfig);
                if (channel == null) continue;
                var registration = new ChannelRegistration();
                // 先保存所有权和完成信号，再进入可能同步回调或抛错的准备流程。
                m_ChannelRegistrations.Add(channel, registration);
                PrepareAndInitializeChannelAsync(channel, channelConfig, adConfig, registration, ct).Forget();
            }
            return UniTask.CompletedTask;
        }

        /// <summary>
        /// 共享聚合清理任务；先发布完成源，再关闭入口并等待渠道准备、初始化退出。
        /// 清理不受调用方取消中断，重复调用等待同一实际释放终点。
        /// </summary>
        /// <param name="ct">调用方释放令牌；不用于中断本聚合的必需清理。</param>
        /// <returns>当前聚合的共享释放任务。</returns>
        protected override UniTask OnDisposeAsync(CancellationToken ct)
        {
            if (m_ChannelDisposalCompletion != null) return m_ChannelDisposalCompletion.Task;
            var completion = new UniTaskCompletionSource();
            m_ChannelDisposalCompletion = completion;
            DisposeChannelsAsync(completion).Forget();
            return completion.Task;
        }

        /// <summary>只向指定渠道请求广告；渠道未启用或不可用时失败，不回退到其他渠道。</summary>
        /// <param name="channel">明确选择的广告渠道。</param>
        /// <param name="format">广告格式。</param>
        /// <param name="customProps">本次业务属性。</param>
        /// <param name="ct">仅取消业务等待的令牌。</param>
        /// <returns>指定渠道的加载结果。</returns>
        public UniTask<AdLoadResult> RequestChannelAsync(AdChannelType channel, AdFormat format, Dictionary<string, object> customProps = null, CancellationToken ct = default)
            => RequestCoreAsync(channel, format, customProps, ct);

        /// <summary>请求可控制的 Banner，默认在加载成功后显示一次。加载中隐藏可保留缓存，销毁会结束本次请求。</summary>
        /// <param name="channel">指定 MAX 或 AdMob 等渠道；留空时由聚合选择一个就绪渠道。</param>
        /// <param name="autoShow">默认显示，传 false 仅加载。新的自动显示请求取代先前等待中的显示意愿。</param>
        /// <param name="customProps">本次请求的业务属性。</param>
        /// <param name="ct">取消本次等待及尚未发出的自动显示。</param>
        /// <returns>加载结果。隐藏后仍可加载成功；请求中销毁返回失败。曝光以渠道回调为准。</returns>
        public async UniTask<AdLoadResult> RequestBannerAsync(AdChannelType? channel = null, bool autoShow = true, Dictionary<string, object> customProps = null, CancellationToken ct = default)
        {
            await UniTask.SwitchToMainThread(ct);
            ct.ThrowIfCancellationRequested();
            if (autoShow)
            {
                if (IsBannerChannelAvailable(m_ActiveBannerChannel))
                {
                    if (channel.HasValue && channel != m_ActiveBannerChannel.Channel)
                        return BuildLoadFailure(AdFormat.Banner, null, -12, "请先销毁当前渠道的 Banner，再请求显示另一个渠道。");
                    channel = m_ActiveBannerChannel.Channel;
                }
                foreach (var pending in m_BannerRequests) pending.Superseded = true;
            }

            using var wait = CancellationTokenSource.CreateLinkedTokenSource(ct);
            var request = new BannerRequest { Channel = channel, AutoShow = autoShow, Wait = wait };
            m_BannerRequests.Add(request);
            try
            {
                var result = await RequestCoreAsync(channel, AdFormat.Banner, customProps, wait.Token, request);
                ct.ThrowIfCancellationRequested();
                if (!request.Destroyed)
                {
                    if (request.AutoShow && !request.Superseded && result?.Success == true && !m_ChannelsDisposed)
                        TryShowBannerCore(channel);
                    return result;
                }
            }
            catch (OperationCanceledException) when (request.Destroyed && !ct.IsCancellationRequested && !m_ChannelsDisposed)
            {
                // 主动销毁按加载失败返回；页面取消和聚合释放仍走原取消路径。
            }
            finally
            {
                await UniTask.SwitchToMainThread();
                m_BannerRequests.Remove(request);
                request.Wait = null;
            }
            return BuildLoadFailure(AdFormat.Banner, null, -3, "本次请求的 Banner 已销毁。");
        }

        /// <summary>仅查询指定渠道的真实就绪状态，其他渠道可播不能代替目标渠道。</summary>
        /// <param name="channel">目标广告渠道。</param>
        /// <param name="format">广告格式。</param>
        /// <returns>指定渠道仍有效且真实就绪时为 true。</returns>
        public bool IsChannelReady(AdChannelType channel, AdFormat format)
        {
            if (m_ChannelsDisposed || m_ChannelPlugins == null) return false;
            for (int i = 0; i < m_ChannelPlugins.Count; i++)
                if (m_ChannelPlugins[i].Channel == channel && m_ChannelPlugins[i].IsReady(format)) return true;
            return false;
        }

        /// <summary>仅展示指定渠道的全屏广告；未就绪时跳过，跨渠道原生展示占用仍然互斥。</summary>
        /// <param name="channel">目标广告渠道。</param>
        /// <param name="format">全屏广告格式。</param>
        /// <param name="customProps">本次业务属性。</param>
        /// <param name="ct">只取消等待，不撤销已经发出的原生展示。</param>
        /// <returns>指定渠道的展示等待任务。</returns>
        public UniTask ShowChannelAsync(AdChannelType channel, AdFormat format, Dictionary<string, object> customProps = null, CancellationToken ct = default)
            => ShowCoreAsync(channel, format, customProps, ct);

        /// <summary>仅显示指定渠道的 Banner；存在其他渠道的显示归属时须先销毁旧 Banner。</summary>
        /// <param name="channel">目标广告渠道。</param>
        /// <returns>目标渠道的显示调用已正常发出时为 true。</returns>
        public bool TryShowChannelBanner(AdChannelType channel) => TryShowBannerCore(channel);

        /// <summary>在 Unity 主线程请求打开指定渠道的原厂调试器。仅使用已启用并成功初始化的渠道。</summary>
        /// <param name="channel">要调试的渠道，与广告展示所选渠道相互独立。</param>
        /// <param name="onError">可选的主线程回调，接收原厂在请求发出后报告的错误。</param>
        /// <returns>已向原厂发出打开请求时为 true。</returns>
        public bool TryOpenChannelDebugger(AdChannelType channel, Action<string> onError = null)
        {
            if (m_ChannelsDisposed) return false;
            foreach (var plugin in m_ChannelPlugins)
            {
                if (plugin.Channel != channel || plugin is not AdChannelPluginBase adapter) continue;
                if (!m_ChannelRegistrations.TryGetValue(plugin, out var registration) || !registration.Active || !registration.Initialized) continue;
                try { return adapter.TryOpenDebugger(onError); }
                catch (Exception ex)
                {
                    Log.Warning(LogTag.AD, $"打开 {channel} 广告调试器失败：{ex.Message}");
                    return false;
                }
            }
            return false;
        }

        /// <summary>隐藏指定渠道的 Banner，并撤回包含该渠道的在途请求的自动显示。加载继续。</summary>
        /// <param name="channel">目标广告渠道。</param>
        public void HideChannelBanner(AdChannelType channel) => HideBannerCore(channel);

        /// <summary>销毁指定渠道的 Banner，结束包含该渠道的在途专用请求，并清除该渠道的控制归属。</summary>
        /// <param name="channel">需要结束 Banner 控制周期的渠道。</param>
        public void DestroyChannelBanner(AdChannelType channel) => DestroyBannerCore(channel);

        /// <summary>
        /// 查询指定广告格式是否有任意渠道正在播放中。
        /// 原生展示发出后保持占用，业务等待取消不改变播放状态。
        /// </summary>
        /// <param name="format">广告格式。</param>
        /// <returns>至少一个渠道正在播放返回 true，否则 false。</returns>
        public bool IsAdPlaying(AdFormat format)
        {
            for (int i = 0; i < m_ChannelPlugins.Count; i++)
                if (m_ChannelPlugins[i] is AdChannelPluginBase channel && channel.IsAdPlaying(format)) return true;
            return false;
        }

        /// <summary>
        /// 查询是否有广告渠道已取得用户明确的广告隐私授权决定。
        /// 多渠道场景按配置顺序查询，任一渠道已取得决定即返回 true。
        /// </summary>
        /// <returns>存在明确授权决定时返回 true；尚未设置或渠道均不支持查询时返回 false。</returns>
        public bool IsUserConsentSet()
        {
            return TryGetUserConsent(out _);
        }

        /// <summary>
        /// 查询用户是否同意广告隐私授权。
        /// 多渠道场景采用配置顺序中第一个已取得明确决定的渠道结果。
        /// </summary>
        /// <returns>用户已明确同意时返回 true；拒绝、尚未设置或渠道均不支持查询时返回 false。</returns>
        public bool HasUserConsent()
        {
            return TryGetUserConsent(out bool consented) && consented;
        }

        /// <summary>
        /// 等待所有已启用广告渠道在初始化期间触发的隐私授权流程结束。
        /// 不支持隐私流程的渠道会立即完成；调用前应先等待 Nova.SDK.InitializeTask，确保渠道列表已经创建。
        /// </summary>
        /// <param name="ct">取消令牌。</param>
        /// <returns>全部广告渠道隐私授权流程完成任务。</returns>
        public async UniTask WaitForPrivacyFlowAsync(CancellationToken ct = default)
        {
            if (m_ChannelPlugins == null || m_ChannelPlugins.Count == 0)
            {
                return;
            }

            var tasks = new List<UniTask>(m_ChannelPlugins.Count);
            for (int i = 0; i < m_ChannelPlugins.Count; i++)
            {
                tasks.Add(m_ChannelPlugins[i].WaitForPrivacyFlowAsync(ct));
            }

            await UniTask.WhenAll(tasks);
        }

        /// <summary>
        /// 异步获取广告 SDK 返回的有效国家或地区代码。
        /// 优先等待广告国家码数据槽位；等待超时后返回空字符串。
        /// </summary>
        /// <param name="ct">取消令牌。</param>
        /// <returns>大写国家或地区代码；不可用时返回空字符串。</returns>
        public async UniTask<string> GetCountryCodeAsync(CancellationToken ct = default)
        {
            TimeSpan waitTimeout = GetCountryCodeWaitTimeout();
            if (waitTimeout <= TimeSpan.Zero)
            {
                return string.Empty;
            }

            using (CancellationTokenSource timeoutCts = CancellationTokenSource.CreateLinkedTokenSource(ct))
            {
                timeoutCts.CancelAfter(waitTimeout);
                try
                {
                    object countryObj = await FetchDataAsync(SDKDataKeys.AdCountryCode, timeoutCts.Token);
                    string countryCode = countryObj as string;
                    if (TryNormalizeCountryCode(countryCode, out string normalizedCountryCode))
                    {
                        return normalizedCountryCode;
                    }

                    Log.Debug(LogTag.AD, $"广告国家码无效，返回空字符串：{countryCode ?? string.Empty}。");
                    return string.Empty;
                }
                catch (OperationCanceledException) when (!ct.IsCancellationRequested)
                {
                    Log.Debug(LogTag.AD, "等待广告国家码超时，返回空字符串。");
                    return string.Empty;
                }
            }
        }

        /// <summary>
        /// 向所有渠道并行预加载并记录请求入口，返回成功或错误详情；Banner 成功仅更新预加载候选，不替换显示归属。
        /// </summary>
        /// <param name="format">广告格式。</param>
        /// <param name="customProps">自定义属性字典，透传到渠道层打点；可为 null。</param>
        /// <param name="ct">取消令牌。</param>
        /// <returns>首个完成的加载结果；全部失败时返回最后一次失败结果。</returns>
        public UniTask<AdLoadResult> RequestAsync(AdFormat format, Dictionary<string, object> customProps = null, CancellationToken ct = default)
            => RequestCoreAsync(null, format, customProps, ct);

        /// <summary>共用请求入口；指定渠道时只向该渠道请求，不广播或回退到其他渠道。</summary>
        /// <param name="requestedChannel">目标渠道；null 保持原有聚合行为。</param>
        /// <param name="format">广告格式。</param>
        /// <param name="customProps">本次业务属性。</param>
        /// <param name="ct">仅取消业务等待的令牌。</param>
        /// <param name="bannerRequest">专用请求的控制范围；通用预加载不登记显示意愿。</param>
        /// <returns>目标范围内的真实加载结果。</returns>
        private async UniTask<AdLoadResult> RequestCoreAsync(AdChannelType? requestedChannel, AdFormat format, Dictionary<string, object> customProps, CancellationToken ct, BannerRequest bannerRequest = null)
        {
            int bannerVersion = m_BannerControlVersion;
            Log.Debug(LogTag.AD, $"业务准备请求广告：format={format}，渠道数={m_ChannelPlugins.Count}。");
            try
            {
                if (format == AdFormat.Banner && m_DestroyingBannerBatch)
                    await UniTask.Yield(PlayerLoopTiming.Update, ct);
                var result = await BroadcastRequestAsync(format, customProps, ct, requestedChannel, bannerRequest);
                if (bannerRequest != null) await UniTask.SwitchToMainThread(ct);
                if (format == AdFormat.Banner && result?.Success == true && !m_ChannelsDisposed &&
                    (bannerRequest == null ? bannerVersion == m_BannerControlVersion : !bannerRequest.Destroyed && !bannerRequest.Superseded))
                {
                    m_PreparedBannerChannel = SelectBestChannel(format, requestedChannel);
                }
                return result;
            }
            catch (OperationCanceledException)
            {
                throw;
            }
            catch (Exception ex)
            {
                Log.Warning(LogTag.AD, $"业务广告请求异常结束：format={format}，异常={ex.GetType().Name}，原因={ex.Message}。");
                throw;
            }
        }

        /// <summary>
        /// 查询是否有任意渠道的指定格式广告已就绪。
        /// </summary>
        /// <param name="format">广告格式。</param>
        /// <returns>至少一个渠道就绪返回 true，否则 false。</returns>
        public bool IsReady(AdFormat format)
        {
            for (int i = 0; i < m_ChannelPlugins.Count; i++)
                if (m_ChannelPlugins[i].IsReady(format)) return true;
            return false;
        }

        /// <summary>
        /// 展示指定格式广告，按比价开关选择就绪渠道并记录展示入口；全屏占用时发布 Busy，Banner 请使用 ShowBanner()。
        /// </summary>
        /// <param name="format">广告格式。</param>
        /// <param name="customProps">自定义属性字典，透传到渠道层 show/show_result 成功与失败分支/hidden 打点；可为 null。</param>
        /// <param name="ct">取消令牌。</param>
        public UniTask ShowAsync(AdFormat format, Dictionary<string, object> customProps = null, CancellationToken ct = default)
            => ShowCoreAsync(null, format, customProps, ct);

        /// <summary>共用全屏展示入口；指定渠道时不回退，跨渠道全屏占用门仍然生效。</summary>
        /// <param name="requestedChannel">目标渠道；null 保持原有聚合行为。</param>
        /// <param name="format">全屏广告格式。</param>
        /// <param name="customProps">本次业务属性。</param>
        /// <param name="ct">仅取消业务等待，不撤销原生展示。</param>
        /// <returns>真实展示等待任务；无可用渠道时不发出展示。</returns>
        private async UniTask ShowCoreAsync(AdChannelType? requestedChannel, AdFormat format, Dictionary<string, object> customProps, CancellationToken ct)
        {
            Log.Debug(LogTag.AD, $"业务准备展示广告：format={format}。");
            IAdInternalPlugin best = null;
            try
            {
                ct.ThrowIfCancellationRequested();
                if (m_ChannelsDisposed) throw new ObjectDisposedException(Name);
                // 各渠道保留原生展示占用；取消业务等待后仍需等真实终态才能发出下一次全屏展示。
                if ((format == AdFormat.Rewarded || format == AdFormat.Interstitial || format == AdFormat.AppOpen)
                    && (IsAdPlaying(AdFormat.Rewarded) || IsAdPlaying(AdFormat.Interstitial) || IsAdPlaying(AdFormat.AppOpen)))
                {
                    Events.ShowFailed.Invoke(new AdResult { Format = format, ErrorMessage = "Busy(-12)：广告正在展示，请等待当前广告关闭。" });
                    return;
                }
                best = SelectBestChannel(format, requestedChannel);
                if (best == null)
                {
                    Log.Warning(LogTag.AD, $"业务广告展示已跳过：format={format}，原因=无就绪广告渠道。");
                    return;
                }
                await best.ShowAsync(format, customProps, ct);
            }
            catch (OperationCanceledException)
            {
                throw;
            }
            catch (Exception ex)
            {
                Log.Warning(LogTag.AD, $"业务广告展示异常结束：format={format}，channel={best?.Channel.ToString() ?? "未选择"}，异常={ex.GetType().Name}，原因={ex.Message}。");
                throw;
            }
        }

        /// <summary>
        /// 显示 Banner；首次显示选择当前就绪渠道，已显示或隐藏的实例保持原归属。
        /// 无可用渠道或原厂调用异常时记录警告并跳过。
        /// </summary>
        public void ShowBanner() => TryShowBanner();

        /// <summary>
        /// 尝试向当前 Banner 所属渠道发起显示；首次显示重新选择就绪渠道，支持后台重试或取消等待后的加载结果。
        /// 返回 true 仅代表显示调用正常发出且归属仍有效，不代表实际曝光；失败只记录警告并返回 false。
        /// </summary>
        /// <returns>已发出调用且未被同步销毁或释放时为 true；无就绪渠道或生命周期失效时为 false。</returns>
        public bool TryShowBanner() => TryShowBannerCore(null);

        /// <summary>共用 Banner 显示入口；指定渠道时禁止复用其他渠道的显示归属或就绪广告。</summary>
        /// <param name="requestedChannel">目标渠道；null 保持原有聚合行为。</param>
        /// <returns>目标范围内已发出显示调用且归属仍有效时为 true。</returns>
        private bool TryShowBannerCore(AdChannelType? requestedChannel)
        {
            if (m_ChannelsDisposed)
            {
                Log.Warning(LogTag.AD, "Banner 显示已跳过：广告聚合已释放。");
                return false;
            }
            var previous = m_ActiveBannerChannel;
            IAdInternalPlugin channel = null;
            int version = m_BannerControlVersion;
            try
            {
                if (requestedChannel.HasValue && IsBannerChannelAvailable(previous) && previous.Channel != requestedChannel.Value)
                {
                    Log.Warning(LogTag.AD, "请先销毁当前渠道的 Banner，再显示另一个渠道的 Banner。");
                    return false;
                }
                channel = IsBannerChannelAvailable(previous) ? previous : SelectBestChannel(AdFormat.Banner, requestedChannel);
                if (!IsBannerChannelAvailable(channel))
                {
                    Log.Warning(LogTag.AD, "Banner 显示已跳过：当前没有就绪的 Banner 渠道。");
                    return false;
                }
                // 调用前临时登记，使渠道同步回调中的 Hide/Destroy 也能操作同一实例；失败时按版本回滚。
                m_ActiveBannerChannel = channel;
                if (channel is AdChannelPluginBase bannerChannel)
                {
                    if (!bannerChannel.TryShowBanner())
                    {
                        if (!m_ChannelsDisposed && version == m_BannerControlVersion && ReferenceEquals(m_ActiveBannerChannel, channel)) m_ActiveBannerChannel = previous;
                        return false;
                    }
                }
                else channel.ShowBanner();
                if (m_ChannelsDisposed || version != m_BannerControlVersion || !ReferenceEquals(m_ActiveBannerChannel, channel)) return false;
                Log.Debug(LogTag.AD, $"Banner 显示调用已发出：channel={channel.Channel}。");
                return true;
            }
            catch (Exception ex)
            {
                if (!m_ChannelsDisposed && version == m_BannerControlVersion && ReferenceEquals(m_ActiveBannerChannel, channel)) m_ActiveBannerChannel = previous;
                Log.Warning(LogTag.AD, $"Banner 显示调用失败：channel={channel?.GetType().Name ?? "未选择"}，{ex.Message}");
                return false;
            }
        }

        /// <summary>
        /// 隐藏当前 Banner，保留缓存和显示归属。加载期间调用也会撤回在途请求的自动显示。
        /// </summary>
        public void HideBanner() => HideBannerCore(null);

        /// <summary>即使视图尚未加载，也立即撤回对应请求的显示意愿；已有归属则同时隐藏原厂视图。</summary>
        /// <param name="channel">仅限制指定渠道，留空表示本聚合的 Banner。</param>
        private void HideBannerCore(AdChannelType? channel)
        {
            foreach (var request in m_BannerRequests)
                if (IncludesBannerChannel(request, channel)) request.AutoShow = false;
            GetBannerControlChannel(channel)?.HideBanner();
        }

        /// <summary>判断此次控制是否覆盖请求范围，避免操作一个未参与的渠道时撤回其他渠道的显示。</summary>
        /// <param name="request">尚未返回的专用请求。</param>
        /// <param name="channel">控制目标；留空时包含所有请求。</param>
        /// <returns>该请求参与了目标渠道时为 true。</returns>
        private bool IncludesBannerChannel(BannerRequest request, AdChannelType? channel)
        {
            if (!channel.HasValue) return true;
            if (request.Channel.HasValue) return request.Channel == channel;
            return m_ChannelPlugins.Exists(plugin => plugin.Channel == channel.Value);
        }

        /// <summary>
        /// 销毁当前控制的 Banner 及在途专用请求已创建的视图，结束这些请求并清除显示归属和预加载候选。
        /// </summary>
        public void DestroyBanner() => DestroyBannerCore(null);

        /// <summary>先使旧请求失效，再释放指定范围的已创建视图；销毁中的业务回调可安全发起下一次请求。</summary>
        /// <param name="channel">留空时释放当前控制目标及在途专用请求的渠道。</param>
        private void DestroyBannerCore(AdChannelType? channel)
        {
            var owner = GetBannerControlChannel(channel);
            var targets = new HashSet<IAdInternalPlugin>();
            if (owner != null) targets.Add(owner);
            var pending = m_BannerRequests.ToArray();
            m_BannerControlVersion++;
            foreach (var request in pending)
            {
                if (request.Destroyed || !IncludesBannerChannel(request, channel)) continue;
                request.Destroyed = true;
                foreach (var started in request.Started)
                    if (!channel.HasValue || channel == started.Channel) targets.Add(started);
            }
            if (!channel.HasValue || m_ActiveBannerChannel?.Channel == channel) m_ActiveBannerChannel = null;
            if (!channel.HasValue || m_PreparedBannerChannel?.Channel == channel) m_PreparedBannerChannel = null;

            bool wasDestroying = m_DestroyingBannerBatch;
            m_DestroyingBannerBatch |= targets.Count > 1;
            try
            {
                Exception firstError = null;
                foreach (var target in targets)
                {
                    try { target.DestroyBanner(); }
                    catch (Exception ex) { firstError ??= ex; }
                }
                if (firstError != null) System.Runtime.ExceptionServices.ExceptionDispatchInfo.Capture(firstError).Throw();
            }
            finally
            {
                m_DestroyingBannerBatch = wasDestroying;
                foreach (var request in pending)
                    if (request.Destroyed) request.Wait?.Cancel();
            }
        }

        /// <summary>
        /// 通过枚举更新 Banner 停靠位置，优先使用显示归属，其次使用预加载候选。
        /// </summary>
        /// <param name="position">Banner 停靠位置。</param>
        public void UpdateBannerPosition(BannerPosition position) => GetBannerControlChannel()?.UpdateBannerPosition(position);

        /// <summary>
        /// 通过像素坐标更新 Banner 位置，优先使用显示归属，其次使用预加载候选。
        /// </summary>
        /// <param name="position">Banner 屏幕坐标（逻辑像素）。</param>
        public void UpdateBannerPosition(Vector2 position) => GetBannerControlChannel()?.UpdateBannerPosition(position);

        /// <summary>
        /// 开启 Banner 自动刷新，优先使用显示归属，其次使用预加载候选。
        /// </summary>
        public void StartBannerAutoRefresh() => GetBannerControlChannel()?.StartBannerAutoRefresh();

        /// <summary>
        /// 停止 Banner 自动刷新，优先使用显示归属，其次使用预加载候选。
        /// </summary>
        public void StopBannerAutoRefresh() => GetBannerControlChannel()?.StopBannerAutoRefresh();

        /// <summary>
        /// 设置 Banner 宽度，优先使用显示归属，其次使用预加载候选。
        /// </summary>
        /// <param name="width">Banner 宽度（逻辑像素）。</param>
        public void SetBannerWidth(float width) => GetBannerControlChannel()?.SetBannerWidth(width);

        /// <summary>
        /// 获取 Banner 自适应高度，优先使用显示归属，其次使用预加载候选；无目标时返回 -1。
        /// </summary>
        /// <param name="width">指定宽度，-1 表示屏幕宽度。</param>
        /// <returns>自适应高度（逻辑像素）；无显示归属或候选时返回 -1。</returns>
        public float GetAdaptiveBannerHeight(float width = -1f)
            => GetBannerControlChannel()?.GetAdaptiveBannerHeight(width) ?? -1f;

        /// <summary>
        /// 设置 Banner 背景色，优先使用显示归属，其次使用预加载候选。
        /// </summary>
        /// <param name="color">背景颜色。</param>
        public void SetBannerBackgroundColor(Color color) => GetBannerControlChannel()?.SetBannerBackgroundColor(color);
    }
}
