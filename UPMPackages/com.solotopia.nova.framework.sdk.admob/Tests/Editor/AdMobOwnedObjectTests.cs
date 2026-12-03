using System;
using System.Collections;
using System.Collections.Generic;
using System.Reflection;
using System.Runtime.Serialization;
using System.Threading;
using Cysharp.Threading.Tasks;
using GoogleMobileAds;
using GoogleMobileAds.Api;
using GoogleMobileAds.Common;
using NovaFramework.Runtime;
using NovaFramework.SDK.AdPlugin.Runtime;
using NovaFramework.SDK.AdMobAdPlugin.Runtime;
using AdFormat = NovaFramework.Runtime.AdFormat;

using System.Threading.Tasks;
using NUnit.Framework;

namespace NovaFramework.Tests.Editor
{
public sealed class AdMobOwnedObjectTests
{
    /// <summary>AdMob 暂不拥有隐私流程，初始化前的聚合隐私等待也必须立即完成且不调用原厂入口。</summary>
    [Test]
    public void PrivacyWaitCompletesWithoutStartingInitialization()
    {
        var plugin = new AdMobAdPlugin();
        try { Assert.That(plugin.WaitForPrivacyFlowAsync().Status, Is.EqualTo(UniTaskStatus.Succeeded)); }
        finally { ((IAdChannelLifecycle)plugin).DisposeAsync(CancellationToken.None).GetAwaiter().GetResult(); }
    }

    /// <summary>成功初始化后缓存三种全屏广告，业务无需首拉，已配置的 Banner 仍按需请求。</summary>
    [Test]
    public async Task SuccessfulInitializationPreloadsAndCachesFullscreenOnly()
    {
        using var google = new ControlledGoogleAds();
        var plugin = new AdMobAdPlugin();
        var config = new AdMobAdChannelConfig();
        Write(config, "m_RVPlacementGroups", new List<string> { "rewarded" });
        Write(config, "m_InterPlacementGroups", new List<string> { "interstitial" });
        Write(config, "m_AppOpenPlacementGroups", new List<string> { "app-open" });
        Write(config, "m_BannerPlacementIds", new List<string> { "banner" });
        bool initializedBeforeLoading = false;
        plugin.OnInitResult += success => initializedBeforeLoading = success && google.Clients.Count == 0;
        try
        {
            Write(plugin, "m_Lifetime", new object());
            Call(plugin, "CompleteInitialization", config, CancellationToken.None);
            await DrainCallbacks();

            Assert.That(initializedBeforeLoading, Is.True);
            Assert.That(google.Clients, Has.Count.EqualTo(3));
            CollectionAssert.AreEquivalent(new[] { "rewarded", "interstitial", "app-open" }, ((IDictionary)Read(plugin, "m_Ads")).Keys);
            foreach (var client in google.Clients) client.Loaded();
            await DrainCallbacks();

            Assert.That(plugin.IsReady(AdFormat.Rewarded), Is.True);
            Assert.That(plugin.IsReady(AdFormat.Interstitial), Is.True);
            Assert.That(plugin.IsReady(AdFormat.AppOpen), Is.True);
            Assert.That(plugin.IsReady(AdFormat.Banner), Is.False);
            Assert.That(google.Clients, Has.Count.EqualTo(3));

            var show = plugin.ShowAsync(AdFormat.Interstitial);
            google.Clients[1].Opened();
            google.Clients[1].Closed();
            await DrainCallbacks();
            Assert.That(show.Status, Is.EqualTo(UniTaskStatus.Succeeded));
            Assert.That((await show).Success, Is.True);
        }
        finally { await plugin.DisposeAsync(CancellationToken.None); }
    }

    /// <summary>Editor 平台初始化失败时，即使配置了全屏广告也不会发出请求。</summary>
    [Test]
    public async Task UnsupportedPlatformDoesNotPreload()
    {
        using var google = new ControlledGoogleAds();
        var plugin = new AdMobAdPlugin();
        var config = new AdMobAdChannelConfig();
        Write(config, "m_RVPlacementGroups", new List<string> { "rewarded" });
        bool? initialized = null;
        plugin.OnInitResult += success => initialized = success;
        try
        {
            await plugin.InitializeAsync(config, CancellationToken.None);
            await DrainCallbacks();

            Assert.That(initialized, Is.False);
            Assert.That(google.Clients, Is.Empty);
            Assert.That(plugin.IsReady(AdFormat.Rewarded), Is.False);
        }
        finally { await plugin.DisposeAsync(CancellationToken.None); }
    }

    /// <summary>真实初始化失败必须输出独立 AdMob 标签，不再混入通用 AD；替换日志助手仅用于内存捕获。</summary>
    [Test]
    public void InitializationFailureEmitsDedicatedAdMobLog()
    {
        var field = typeof(Log).GetField("s_LogHelper", BindingFlags.Static | BindingFlags.NonPublic);
        var original = (ILogHelper)field.GetValue(null);
        var recorder = new RecordingLogHelper();
        var plugin = new AdMobAdPlugin();
        Log.SetHelper(recorder);
        try
        {
            var initialization = (UniTask)Call(plugin, "InitChannelSDKAsync", null, CancellationToken.None);
            Assert.Throws<ArgumentException>(() => initialization.GetAwaiter().GetResult());
            Assert.That(recorder.Tags, Does.Contain("[SDK][AD][AdMob]"));
            Assert.That(recorder.Messages.Exists(message => message.Contains("渠道初始化失败")), Is.True);
            Assert.That(recorder.Tags, Does.Not.Contain(LogTag.AD));
        }
        finally
        {
            try { ((IAdChannelLifecycle)plugin).DisposeAsync(CancellationToken.None).GetAwaiter().GetResult(); }
            finally { Log.SetHelper(original); }
        }
    }

    /// <summary>捕获实际日志门面的标签和正文，不写控制台、文件或外部服务。</summary>
    private sealed class RecordingLogHelper : ILogHelper
    {
        public readonly List<string> Tags = new List<string>();
        public readonly List<string> Messages = new List<string>();
        /// <summary>内存助手无需捕获线程上下文。</summary>
        public void Initialize() { }
        /// <summary>记录实际日志标签及正文，供原厂初始化前置失败测试核对。</summary>
        /// <param name="level">本次日志级别。</param>
        /// <param name="tag">日志来源标签。</param>
        /// <param name="message">已构造的日志正文。</param>
        public void Print(LogLevel level, string tag, object message)
        {
            Tags.Add(tag);
            Messages.Add(message?.ToString() ?? string.Empty);
        }
    }

    private const BindingFlags Flags = BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public;
    private static readonly Type Plugin = typeof(AdMobAdPlugin);
    private static readonly Type Session = Plugin.GetNestedType("AdSession", BindingFlags.NonPublic);
    /// <summary>检查实际生命周期状态，失败交给 NUnit 报告。</summary>
    private static void Check(bool value, string name) { if (!value) throw new InvalidOperationException(name); }
    /// <summary>读取测试涉及的确切自有字段，不调用原厂静态入口。</summary>
    private static object Read(object target, string name) => target.GetType().GetField(name, Flags).GetValue(target);
    /// <summary>向内存自有对象设置测试身份或完成源，不写项目资产。</summary>
    private static void Write(object target, string name, object value) => target.GetType().GetField(name, Flags).SetValue(target, value);
    /// <summary>仅调用本包确切生命周期方法，不接受外部代码或广告网络目标。</summary>
    private static object Call(object target, string name, params object[] args) => Plugin.GetMethod(name, Flags).Invoke(target, args);
    /// <summary>创建一条内存广告记录并赋予本轮身份，不生成原厂资源。</summary>
    private static object Add(AdMobAdPlugin plugin, string id, AdFormat format = AdFormat.Rewarded)
    {
        object lifetime = Read(plugin, "m_Lifetime");
        if (lifetime == null) { lifetime = new object(); Write(plugin, "m_Lifetime", lifetime); }
        object session = Activator.CreateInstance(Session, Flags, null, new object[] { format, id, lifetime, CancellationToken.None }, null);
        ((IDictionary)Read(plugin, "m_Ads")).Add(id, session);
        return session;
    }

    /// <summary>全屏缓存到期后从实际请求入口重载同一广告位。旧缓存或旧加载回调都不能提前结束新轮。</summary>
    /// <param name="format">独立 AdMob 支持的全屏格式。</param>
    /// <param name="hours">当前格式缓存的有效小时数。</param>
    [TestCase(AdFormat.Rewarded, 1)]
    [TestCase(AdFormat.Interstitial, 1)]
    [TestCase(AdFormat.AppOpen, 4)]
    public async Task ExpiredCacheWaitsForReplacementLoad(AdFormat format, int hours)
    {
        using var google = new ControlledGoogleAds();
        var plugin = new AdMobAdPlugin();
        const string id = "same-fullscreen-placement";
        int loadFailures = 0;
        plugin.OnAdLoadFailed += _ => loadFailures++;
        try
        {
            Write(plugin, "m_Lifetime", new object());
            Call(plugin, "RegisterPlacements", format, new[] { id });
            var first = plugin.RequestAsync(format);
            google.Clients[0].Loaded();
            await DrainCallbacks();
            Assert.That(first.Status, Is.EqualTo(UniTaskStatus.Succeeded));
            Assert.That((await first).Success, Is.True);
            var oldSession = ((IDictionary)Read(plugin, "m_Ads"))[id];
            Write(oldSession, "LoadedAtUtc", DateTime.UtcNow.AddHours(-hours).AddMinutes(1));
            Assert.That(plugin.IsReady(format), Is.True);
            Write(oldSession, "LoadedAtUtc", DateTime.UtcNow.AddHours(-hours));

            var replacement = plugin.RequestAsync(format);
            Assert.That(google.Clients, Has.Count.EqualTo(2));
            google.Clients[0].Loaded();
            await DrainCallbacks();
            Assert.That(replacement.Status, Is.EqualTo(UniTaskStatus.Pending));
            Assert.That(loadFailures, Is.Zero);

            google.Clients[1].Loaded();
            await DrainCallbacks();
            Assert.That(replacement.Status, Is.EqualTo(UniTaskStatus.Succeeded));
            Assert.That((await replacement).PlacementId, Is.EqualTo(id));
            Assert.That(plugin.IsReady(format), Is.True);
            Assert.That(loadFailures, Is.Zero);
        }
        finally { await plugin.DisposeAsync(CancellationToken.None); }
    }

    /// <summary>从实际展示入口播放全屏广告，检查展示通知、关闭通知和本次等待返回的奖励资格。</summary>
    /// <param name="format">本次播放的全屏格式。</param>
    /// <param name="earnedReward">是否触发 Google 激励回调。</param>
    /// <param name="grantedOnDisplay">展示成功时的预期奖励资格。</param>
    /// <param name="grantedOnClose">关闭时的预期奖励资格。</param>
    [TestCase(AdFormat.Interstitial, false, true, true)]
    [TestCase(AdFormat.AppOpen, false, true, true)]
    [TestCase(AdFormat.Rewarded, false, false, false)]
    [TestCase(AdFormat.Rewarded, true, false, true)]
    public async Task FullscreenRewardFollowsFormatAndCallback(AdFormat format, bool earnedReward, bool grantedOnDisplay, bool grantedOnClose)
    {
        using var google = new ControlledGoogleAds();
        var plugin = new AdMobAdPlugin();
        const string id = "fullscreen";
        AdResult displayed = null;
        AdResult closed = null;
        plugin.OnShowCompleted += result => displayed = result;
        plugin.OnAdClosed += result => closed = result;
        try
        {
            Write(plugin, "m_Lifetime", new object());
            Call(plugin, "RegisterPlacements", format, new[] { id });
            var load = plugin.RequestAsync(format);
            var client = google.Clients[0];
            client.Loaded();
            Assert.That((await load).Success, Is.True);

            var show = plugin.ShowAsync(format);
            client.Opened();
            if (earnedReward) client.EarnedReward(new Reward());
            client.Closed();
            await DrainCallbacks();

            Assert.That(show.Status, Is.EqualTo(UniTaskStatus.Succeeded));
            var result = await show;
            Assert.That(displayed, Is.Not.Null);
            Assert.That(displayed.Success, Is.True);
            Assert.That(displayed.UserCompleted, Is.False);
            Assert.That(displayed.RewardGranted, Is.EqualTo(grantedOnDisplay));
            Assert.That(closed, Is.Not.Null);
            Assert.That(closed.Success, Is.True);
            Assert.That(closed.UserCompleted, Is.EqualTo(earnedReward));
            Assert.That(closed.RewardGranted, Is.EqualTo(grantedOnClose));
            Assert.That(result.RewardGranted, Is.EqualTo(grantedOnClose));
        }
        finally { await plugin.DisposeAsync(CancellationToken.None); }
    }

    /// <summary>用真实 Banner 收益订阅连续提交两笔款项，再销毁视图；同 ID 新视图不影响已收到的批次，渠道释放仍取消队列。</summary>
    /// <param name="disposeChannel">为 true 时在处理队列前释放整个渠道。</param>
    [TestCase(false)]
    [TestCase(true)]
    public async Task ReceivedBannerPaymentsRespectChannelLifetime(bool disposeChannel)
    {
        using var google = new ControlledGoogleAds();
        var plugin = new AdMobAdPlugin();
        var loggerField = typeof(Log).GetField("s_LogHelper", BindingFlags.Static | BindingFlags.NonPublic);
        var originalLogger = (ILogHelper)loggerField.GetValue(null);
        var logger = new RecordingLogHelper();
        var payments = new List<AdEvent>();
        var storage = new Dictionary<string, object>();
        const string id = "same-banner-placement";
        try
        {
            Log.SetHelper(logger);
            Write(plugin, "m_Lifetime", new object());
            Write(plugin, "m_BannerPlacementId", id);
            Call(plugin, "RegisterPlacements", AdFormat.Banner, new[] { id });
            var config = new AdChannelConfigList();
            Write(config, "m_BannerIlrdInterval", 2);
            plugin.ApplyGlobalConfig(config, "__AdMobTestMissingCmd__");
            typeof(AdChannelPluginBase).GetField("m_BannerIlrdPersistManager", Flags).SetValue(plugin, CreateMemoryStorage(storage));
            plugin.OnAdRevenuePaid += payments.Add;

            var first = plugin.RequestAsync(AdFormat.Banner);
            google.Clients[0].Loaded();
            await DrainCallbacks();
            Assert.That(first.Status, Is.EqualTo(UniTaskStatus.Succeeded));
            Assert.That((await first).Success, Is.True);
            var amount = new AdValue { CurrencyCode = "USD", Value = 10_000 };
            google.Clients[0].Paid(amount);
            amount.Value = 20_000;
            google.Clients[0].Paid(amount);
            amount.CurrencyCode = "EUR";
            amount.Value = 50_000;
            if (disposeChannel) await plugin.DisposeAsync(CancellationToken.None);
            else
            {
                google.Clients[0].Loaded();
                plugin.DestroyBanner();
                var next = plugin.RequestAsync(AdFormat.Banner);
                await DrainCallbacks();
                Assert.That(next.Status, Is.EqualTo(UniTaskStatus.Pending), "旧横幅的刷新不能完成同帧新建的请求。");
                google.Clients[1].Loaded();
                await DrainCallbacks();
                Assert.That(next.Status, Is.EqualTo(UniTaskStatus.Succeeded));
                Assert.That((await next).Success, Is.True);
                Assert.That(plugin.TryShowBanner(), Is.True);
            }
            await DrainCallbacks();
            Assert.That(payments.ConvertAll(p => p.Revenue), Is.EqualTo(disposeChannel ? Array.Empty<double>() : new[] { 0.01d, 0.02d }));
            Assert.That(payments.TrueForAll(p => p.PlacementId == id && p.Currency == "USD"), Is.True);
            var batches = logger.Messages.FindAll(message => message.Contains("[AdMobAdPlugin] 收到广告收益"));
            Assert.That(batches, Has.Count.EqualTo(disposeChannel ? 0 : 1));
            if (!disposeChannel) Assert.That(batches[0], Does.Contain("price_usd=0.03。"));
            Assert.That(storage, Is.Empty);
        }
        finally
        {
            try { await plugin.DisposeAsync(CancellationToken.None); }
            finally { Log.SetHelper(originalLogger); }
        }
    }

    /// <summary>首次请求只自动显示一次。加载中隐藏可手动恢复，之后刷新始终遵循最近的显隐操作。</summary>
    [TestCase(false)]
    [TestCase(true)]
    public async Task BannerFirstDisplayFromLoadedCallbackIsSentOnce(bool hideWhileLoading)
    {
        using var google = new ControlledGoogleAds();
        var plugin = new AdMobAdPlugin();
        var aggregate = new AdPlugin();
        const string id = "controlled-banner";
        try
        {
            Write(plugin, "m_Lifetime", new object());
            Write(plugin, "m_BannerPlacementId", id);
            Call(plugin, "RegisterPlacements", AdFormat.Banner, new[] { id });
            typeof(AdPlugin).GetMethod("RegisterChannel", Flags).Invoke(aggregate, new object[] { plugin });
            var request = aggregate.RequestBannerAsync(AdChannelType.AdMob);
            if (hideWhileLoading) aggregate.HideChannelBanner(AdChannelType.AdMob);
            google.Clients[0].Loaded();
            await DrainCallbacks();
            Assert.That((await request).Success, Is.True);
            if (hideWhileLoading)
            {
                Assert.That(google.Clients[0].BannerShows, Is.Zero);
                Assert.That(aggregate.TryShowChannelBanner(AdChannelType.AdMob), Is.True);
            }
            Assert.That(google.Clients[0].BannerShows, Is.EqualTo(1));
            google.Clients[0].Loaded();
            await DrainCallbacks();
            Assert.That(google.Clients[0].BannerShows, Is.EqualTo(2));
            aggregate.HideChannelBanner(AdChannelType.AdMob);
            google.Clients[0].Loaded();
            await DrainCallbacks();
            Assert.That(google.Clients[0].BannerShows, Is.EqualTo(2));
        }
        finally
        {
            await aggregate.DisposeAsync(CancellationToken.None);
            await plugin.DisposeAsync(CancellationToken.None);
        }
    }

    /// <summary>原厂显示期间同步隐藏并抛错，后续刷新必须保留这次隐藏。</summary>
    [Test]
    public async Task FailedBannerShowPreservesNewerHide()
    {
        using var google = new ControlledGoogleAds();
        var plugin = new AdMobAdPlugin();
        const string id = "banner-show-failure";
        try
        {
            Write(plugin, "m_Lifetime", new object());
            Write(plugin, "m_BannerPlacementId", id);
            Call(plugin, "RegisterPlacements", AdFormat.Banner, new[] { id });
            var request = plugin.RequestAsync(AdFormat.Banner);
            var client = google.Clients[0];
            client.Loaded();
            await DrainCallbacks();
            Assert.That((await request).Success, Is.True);
            Assert.That(plugin.TryShowBanner(), Is.True);
            client.DuringBannerShow = () =>
            {
                plugin.HideBanner();
                throw new InvalidOperationException("模拟原厂显示失败");
            };
            Assert.That(plugin.TryShowBanner(), Is.False);
            client.DuringBannerShow = null;
            client.Loaded();
            await DrainCallbacks();
            Assert.That(client.BannerShows, Is.EqualTo(2), "原厂刷新不能撤销隐藏。");
            Assert.That(plugin.TryShowBanner(), Is.True);
            Assert.That(client.BannerShows, Is.EqualTo(3));
        }
        finally { await plugin.DisposeAsync(CancellationToken.None); }
    }

    /// <summary>等待广告渠道的主线程回调队列和本次任务的续接。</summary>
    private static async UniTask DrainCallbacks()
    {
        await UniTask.Yield();
        await UniTask.Yield();
    }

    /// <summary>为累计测试提供内存文件片段，保留真实累计逻辑使用的读、写、删除和保存语义。</summary>
    /// <param name="values">本次测试自有的条目，用于断言批次已经清除。</param>
    /// <returns>仅在本次渠道中使用的内存存储。</returns>
    private static IFileFragmentManager CreateMemoryStorage(Dictionary<string, object> values)
        => CallbackProxy.For<IFileFragmentManager>((method, args) =>
        {
            if (method.Name == "Save") return true;
            string key = (string)args[0] + "/" + (string)args[1];
            switch (method.Name)
            {
                case "GetInt":
                case "GetString": return values.TryGetValue(key, out var value) ? value : args[2];
                case "SetInt":
                case "SetString": values[key] = args[2]; return null;
                case "HasItem": return values.ContainsKey(key);
                case "RemoveItem": return values.Remove(key);
                default: throw new NotSupportedException(method.Name);
            }
        });

    // Google 11.7.0 保留此派发开关。测试临时关闭原厂队列以控制回调到达顺序，退出时恢复原值。
#pragma warning disable CS0618
    /// <summary>测试期间将 Google 托管工厂指向受控客户端，各广告仍经正式加载和回调绑定入口；退出恢复原工厂。</summary>
    private sealed class ControlledGoogleAds : IDisposable
    {
        private readonly FieldInfo m_FactoryField = typeof(MobileAds).GetField("clientFactory", BindingFlags.Static | BindingFlags.NonPublic);
        private readonly object m_OriginalFactory;
        private readonly bool m_OriginalMainThreadEvents;
        internal readonly List<NativeCallbacks> Clients = new();

        /// <summary>接管当前测试的 Google 客户端创建与回调时序，不初始化原厂服务。</summary>
        public ControlledGoogleAds()
        {
            m_OriginalFactory = m_FactoryField.GetValue(null);
            m_OriginalMainThreadEvents = MobileAds.RaiseAdEventsOnUnityMainThread;
            m_FactoryField.SetValue(null, CallbackProxy.For<IClientFactory>((method, _) =>
            {
                var callbacks = new NativeCallbacks();
                Clients.Add(callbacks);
                switch (method.Name)
                {
                    case nameof(IClientFactory.BuildBannerClient): return CallbackProxy.For<IBannerClient>(callbacks.Receive);
                    case nameof(IClientFactory.BuildInterstitialClient): return CallbackProxy.For<IInterstitialClient>(callbacks.Receive);
                    case nameof(IClientFactory.BuildRewardedAdClient): return CallbackProxy.For<IRewardedAdClient>(callbacks.Receive);
                    case nameof(IClientFactory.BuildAppOpenAdClient): return CallbackProxy.For<IAppOpenAdClient>(callbacks.Receive);
                    default: throw new NotSupportedException(method.Name);
                }
            }));
            MobileAds.RaiseAdEventsOnUnityMainThread = false;
        }

        /// <summary>恢复 Google 工厂和原有派发设置，供后续测试继续使用。</summary>
        public void Dispose()
        {
            m_FactoryField.SetValue(null, m_OriginalFactory);
            MobileAds.RaiseAdEventsOnUnityMainThread = m_OriginalMainThreadEvents;
        }
    }
#pragma warning restore CS0618

    /// <summary>记录 Google 客户端注册的加载、展示、奖励、关闭和收益委托，供测试控制顺序。</summary>
    private sealed class NativeCallbacks
    {
        internal int BannerShows;
        internal Action DuringBannerShow;
        internal Action Loaded;
        internal Action<AdValue> Paid;
        internal Action Opened;
        internal Action Closed;
        internal Action<Reward> EarnedReward;

        /// <summary>接收 Google 包装层的事件订阅和无网络的原厂命令。</summary>
        /// <param name="method">原厂客户端接口的方法。</param>
        /// <param name="args">原厂传入的委托或命令参数。</param>
        /// <returns>本测试使用的命令均无返回值。</returns>
        internal object Receive(MethodInfo method, object[] args)
        {
            switch (method.Name)
            {
                case nameof(IBannerClient.ShowBannerView):
                    BannerShows++;
                    DuringBannerShow?.Invoke();
                    break;
                case "add_OnAdLoaded": Loaded += (Action)args[0]; break;
                case "remove_OnAdLoaded": Loaded -= (Action)args[0]; break;
                case "add_OnPaidEvent": Paid += (Action<AdValue>)args[0]; break;
                case "remove_OnPaidEvent": Paid -= (Action<AdValue>)args[0]; break;
                case "add_OnAdDidPresentFullScreenContent": Opened += (Action)args[0]; break;
                case "remove_OnAdDidPresentFullScreenContent": Opened -= (Action)args[0]; break;
                case "add_OnAdDidDismissFullScreenContent": Closed += (Action)args[0]; break;
                case "remove_OnAdDidDismissFullScreenContent": Closed -= (Action)args[0]; break;
                case "add_OnUserEarnedReward": EarnedReward += (Action<Reward>)args[0]; break;
                case "remove_OnUserEarnedReward": EarnedReward -= (Action<Reward>)args[0]; break;
            }
            return null;
        }
    }

    /// <summary>在 Editor 内实现测试用接口，仅将调用转交同一测试中的委托。</summary>
    public class CallbackProxy : DispatchProxy
    {
        private Func<MethodInfo, object[], object> m_Invoke;

        /// <summary>创建由指定委托响应的测试接口。</summary>
        /// <typeparam name="T">用于代替原厂或存储实现的接口。</typeparam>
        /// <param name="invoke">处理接口调用的委托。</param>
        /// <returns>实现指定接口的内存对象。</returns>
        internal static T For<T>(Func<MethodInfo, object[], object> invoke) where T : class
        {
            var proxy = Create<T, CallbackProxy>();
            ((CallbackProxy)(object)proxy).m_Invoke = invoke;
            return proxy;
        }

        /// <summary>将接口调用转发到本次测试提供的处理器。</summary>
        /// <param name="targetMethod">接口声明的方法。</param>
        /// <param name="args">接口方法参数。</param>
        /// <returns>处理器生成的结果。</returns>
        protected override object Invoke(MethodInfo targetMethod, object[] args) => m_Invoke(targetMethod, args);
    }

    /// <summary>只创建原厂 null-client C# 对象，验证准确回调释放、奖励关闭、晚到资源、重复展示拒绝及初始化阶段异常/取消。</summary>
    [Test]
    public async Task OwnedObjectsAndInitializationCallbacksRespectLifetime()
    {
        // 只构造当前自有渠道和未初始化的官方 C# 数据对象；不调用 MobileAds/UMP 静态入口。
        var report = new Dictionary<string, object>();
        var plugin = new AdMobAdPlugin();
        var gatePlugin = new AdMobAdPlugin();
        try
        {
            object late = Add(plugin, "late"); Write(late, "Active", false);
            int destroyed = 0, accepted = 0;
            Call(plugin, "AcceptNativeAd", late, (Action)(() => destroyed++), (Action)(() => accepted++));
            Check(destroyed == 1 && accepted == 0, "late-loaded object not destroyed exactly once");
            ((IDictionary)Read(plugin, "m_Ads")).Clear();
            report["lateLoadCleanup"] = true;

            object session = Add(plugin, "rewarded");
    #pragma warning disable SYSLIB0050
            var rewarded = (RewardedAd)FormatterServices.GetUninitializedObject(typeof(RewardedAd));
    #pragma warning restore SYSLIB0050
            Call(plugin, "AcceptRewarded", session, rewarded, null);
            Check(((List<Action>)Read(session, "Unsubscribe")).Count == 5, "official delegates not paired");
            Check((bool)Read(session, "Loaded"), "accept did not mark loaded");
            var completion = new UniTaskCompletionSource<AdResult>(); Write(session, "Showing", completion);
            Call(plugin, "OnRequestAsync", AdFormat.Rewarded, "rewarded", CancellationToken.None);
            Check(ReferenceEquals(((IDictionary)Read(plugin, "m_Ads"))["rewarded"], session), "pending native show replaced by request");
            Write(session, "Rewarded", true); Call(plugin, "Closed", session);
            AdResult result = completion.Task.GetAwaiter().GetResult();
            Check(result.Success && result.UserCompleted && result.RewardGranted, "reward not retained at close");
            Check(!(bool)Read(session, "Active") && ((List<Action>)Read(session, "Unsubscribe")).Count == 0, "close did not release precise handlers");
            Check(((IDictionary)Read(plugin, "m_Ads")).Count == 0, "closed object retained");
            report["rewardedCloseAndNativeShowOwnership"] = true;

            object a = Add(plugin, "release-rv"); object b = Add(plugin, "release-inter", AdFormat.Interstitial);
            int destroyAll = 0, unsubscribeAll = 0;
            var pending = new UniTaskCompletionSource<AdResult>(); Write(a, "Showing", pending);
            foreach (object item in new[] { a, b })
            {
                Write(item, "Destroy", (Action)(() => destroyAll++));
                ((List<Action>)Read(item, "Unsubscribe")).Add(() => unsubscribeAll++);
            }
            ((IAdChannelLifecycle)plugin).DisposeAsync(CancellationToken.None).GetAwaiter().GetResult();
            ((IAdChannelLifecycle)plugin).DisposeAsync(new CancellationToken(true)).GetAwaiter().GetResult();
            Check(destroyAll == 2 && unsubscribeAll == 2, "owned release not exactly once");
            Check(((IDictionary)Read(plugin, "m_Ads")).Count == 0 && Read(plugin, "m_Lifetime") == null, "release state retained");
            Check(pending.Task.Status == UniTaskStatus.Canceled, "release pending show not canceled");
            int afterReleaseDestroy = 0;
            Call(plugin, "AcceptNativeAd", a, (Action)(() => afterReleaseDestroy++), (Action)(() => accepted++));
            Check(afterReleaseDestroy == 1 && accepted == 0, "post-dispose late load skipped resource cleanup");
            report["releaseAllAndLateLoadAfterDispose"] = true;
            object gateSession = Add(gatePlugin, "gate");
            var gate = new UniTaskCompletionSource();
            object gateLifetime = Read(gatePlugin, "m_Lifetime");
            Call(gatePlugin, "PostInitialization", gateLifetime, CancellationToken.None, (Action)(() => throw new InvalidOperationException("probe init stage")), gate);
            var canceledGate = new UniTaskCompletionSource();
            int canceledAction = 0;
            Call(gatePlugin, "PostInitialization", gateLifetime, new CancellationToken(true), (Action)(() => canceledAction++), canceledGate);
            // 同一原厂展示仍被持有时，第二次 Show 不会掉入原厂加载或误发布一个失败续杯。
            Write(gateSession, "Showing", new UniTaskCompletionSource<AdResult>());
            var secondShow = (UniTask<AdResult>)Call(gatePlugin, "OnShowAsync", AdFormat.Rewarded, "gate", CancellationToken.None);
            bool showingRejected = false;
            try { secondShow.GetAwaiter().GetResult(); }
            catch (InvalidOperationException) { showingRejected = true; }
            Check(showingRejected, "second native show not rejected");
            report["initExceptionCompletion"] = gate;
            report["canceledInitCompletion"] = canceledGate;
            report["canceledInitAction"] = (Func<int>)(() => canceledAction);
            report["gatePlugin"] = gatePlugin;
            report["nativeShowingSecondCallRejected"] = true;
            report["networkCalls"] = 0;
            await UniTask.Yield();
            await UniTask.Yield();
            Check(gate.Task.Status == UniTaskStatus.Faulted, "init stage exception left pending");
            Assert.Throws<InvalidOperationException>(() => gate.Task.GetAwaiter().GetResult());
            Check(canceledGate.Task.Status == UniTaskStatus.Pending && canceledAction == 0, "canceled init action executed");
        }
        finally
        {
            ((IAdChannelLifecycle)plugin).DisposeAsync(CancellationToken.None).GetAwaiter().GetResult();
            ((IAdChannelLifecycle)gatePlugin).DisposeAsync(CancellationToken.None).GetAwaiter().GetResult();
        }
    }

    /// <summary>渠道初始化取消或配置校验失败仍传播原始异常；继承的无隐私流程等待立即完成。</summary>
    /// <param name="canceled">为 true 时验证进入渠道时已取消，为 false 时验证配置类型不匹配。</param>
    [TestCase(false)]
    [TestCase(true)]
    public void InitializationValidationFailureCompletesPrivacy(bool canceled)
    {
        var plugin = new AdMobAdPlugin();
        try
        {
            var initialization = (UniTask)Call(plugin, "InitChannelSDKAsync", null, new CancellationToken(canceled));
            if (canceled) Assert.Throws<OperationCanceledException>(() => initialization.GetAwaiter().GetResult());
            else Assert.Throws<ArgumentException>(() => initialization.GetAwaiter().GetResult());
            Assert.That(plugin.WaitForPrivacyFlowAsync().Status, Is.EqualTo(UniTaskStatus.Succeeded));
        }
        finally { ((IAdChannelLifecycle)plugin).DisposeAsync(CancellationToken.None).GetAwaiter().GetResult(); }
    }
}

}
