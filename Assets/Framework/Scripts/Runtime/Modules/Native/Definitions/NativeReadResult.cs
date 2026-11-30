/***************************************************************
 * (c) copyright 2026 - 2030, Solotopia
 * All Rights Reserved.
 * -------------------------------------------------------------
 * filename:  NativeReadResult.cs
 * author:    taoye
 * created:   2026/11/30
 * descrip:   原生只读查询状态和值
 ***************************************************************/

using System;

namespace NovaFramework.Runtime
{
    /// <summary>区分已取得的值、此刻无值、未请求、未开启和平台不支持。</summary>
    public enum NativeReadStatus
    {
        NotRequested = 0,
        Available,
        Unavailable,
        Unsupported,
        Disabled
    }

    /// <summary>只有 Status 为 Available 时 Value 才有业务含义，例如确定的 false。</summary>
    public readonly struct NativeReadResult<T>
    {
        public NativeReadStatus Status { get; }
        public T Value { get; }

        /// <summary>构造没有有效值的结果；有效值请通过 FromValue 创建。</summary>
        public NativeReadResult(NativeReadStatus status)
        {
            if (status == NativeReadStatus.Available)
                throw new ArgumentException("Available 需要提供实际值。", nameof(status));
            Status = status;
            Value = default;
        }

        /// <summary>记录一次成功的读取。</summary>
        private NativeReadResult(T value)
        {
            if (value is null)
                throw new ArgumentNullException(nameof(value), "可用状态需要提供实际值。");
            Status = NativeReadStatus.Available;
            Value = value;
        }

        /// <summary>构造有值的结果，允许数值零和布尔 false。</summary>
        public static NativeReadResult<T> FromValue(T value) => new NativeReadResult<T>(value);
    }
}
