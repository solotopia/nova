/***************************************************************
 * (c) copyright 2026 - 2030, Solotopia
 * All Rights Reserved.
 * -------------------------------------------------------------
 * filename:  AdResult.cs
 * author:    taoye
 * created:   2026/4/28
 * descrip:   广告展示结果数据类
 ***************************************************************/

using NovaFramework.Runtime;

namespace NovaFramework.SDK.AdPlugin.Runtime
{
    /// <summary>
    /// 广告展示操作结果数据类，由 AdPlugin.Events 的展示、失败与关闭事件发布。
    /// 字段由渠道填充；本数据类不强制校验错误信息、金额或币种，未填字段保持默认值。
    /// </summary>
    public sealed class AdResult
    {
        /// <summary>
        /// 广告展示操作是否成功完成。
        /// </summary>
        public bool Success;

        /// <summary>
        /// 用户是否满足激励广告的完成条件；MAX / AdMob 在激励关闭时取官方奖励回调状态。
        /// 仅 AdFormat.Rewarded 有意义；其他格式固定为 false。
        /// </summary>
        public bool UserCompleted;

        /// <summary>
        /// 本次展示对应的广告位唯一标识。
        /// </summary>
        public string PlacementId;

        /// <summary>
        /// 本次展示的广告格式。
        /// </summary>
        public AdFormat Format;

        /// <summary>
        /// 展示失败时的错误描述；成功时为 null。
        /// </summary>
        public string ErrorMessage;

        /// <summary>
        /// 广告真实投放网络名称（如 "AdMob"、"Meta"）。
        /// Mediation SDK 必须填写，直接接入可留 null。
        /// </summary>
        public string Network;

        /// <summary>
        /// 本次曝光的广告收入，单位 USD，值 >= 0。
        /// Mediation 回传后填入；无法获取时为 0。
        /// </summary>
        public double Revenue;

        /// <summary>
        /// Revenue 对应的货币代码，固定为 "USD"。
        /// </summary>
        public string Currency;

        /// <summary>
        /// 当前回调携带的奖励资格，实际发奖由业务处理。
        /// MAX 和 AdMob 的插屏、开屏在展示成功与正常关闭时均为 true。
        /// 激励视频展示时为 false，关闭时取本次官方奖励回调状态。展示失败时各格式均为 false。
        /// </summary>
        public bool RewardGranted;
    }
}
