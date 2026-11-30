/***************************************************************
 * (c) copyright 2026 - 2030, Solotopia
 * All Rights Reserved.
 * -------------------------------------------------------------
 * filename:  NativeComponentInspector.Visitors.cs
 * author:    taoye
 * created:   2026/8/7
 * descrip:   Native 组件 Inspector 字段
 ***************************************************************/

using System.Collections.Generic;
using UnityEditor;

namespace NovaFramework.Editor
{
    internal sealed partial class NativeComponentInspector : BaseComponentInspector
    {
        /// <summary>
        /// 当前 NativeManager 类型名称。
        /// </summary>
        private SerializedProperty m_CurNativeManagerTypeName;

        /// <summary>默认关闭的显式 Android 自身安装总门，与构建来源权限声明使用同一配置。</summary>
        private SerializedProperty m_EnableAndroidAppInstall;

        /// <summary>查询 Android 可见网络的 VPN 状态。</summary>
        private SerializedProperty m_EnableAndroidVpnQuery;

        /// <summary>Android 构建时追加到可见性声明的包名。</summary>
        private SerializedProperty m_AndroidQueryPackages;

        /// <summary>iOS 允许查询能否打开的 URL scheme。</summary>
        private SerializedProperty m_IOSQuerySchemes;

        /// <summary>
        /// 所有可选 INativeManager 实现类型名称。
        /// </summary>
        private List<string> m_NativeManagerTypeNames;
    }
}
