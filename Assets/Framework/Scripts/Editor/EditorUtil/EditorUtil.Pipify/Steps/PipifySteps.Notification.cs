/***************************************************************
 * (c) copyright 2026 - 2030, Solotopia
 * All Rights Reserved.
 * -------------------------------------------------------------
 * filename:  PipifySteps.Notification.cs
 * author:    Codex
 * created:   2026/7/23
 * descrip:   Pipify 内置 Step 合集 —— 外部通知
 ***************************************************************/

using System;
using System.Globalization;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Net.Sockets;
using System.Security.Authentication;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using Cysharp.Threading.Tasks;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace NovaFramework.Editor
{
    /// <summary>
    /// Pipify 内置 Step 合集（partial）：飞书机器人等外部通知入口。
    /// </summary>
    internal static partial class PipifySteps
    {
        private static readonly HttpClient s_FeishuHttpClient = new HttpClient
        {
            Timeout = TimeSpan.FromSeconds(15),
        };

        /// <summary>
        /// Step：向飞书自定义机器人发送标准文本消息。
        /// </summary>
        /// <param name="ctx">Runner 下发的运行时上下文。</param>
        /// <param name="parameters">Webhook URL 与自定义文案。</param>
        /// <returns>请求完成后的 UniTask。</returns>
        [PipifyStep("notification.feishu_webhook", "飞书机器人 Webhook", "通知", ParamsType = typeof(FeishuWebhookParams))]
        internal static UniTask RunFeishuWebhook(PipifyContext ctx, FeishuWebhookParams parameters)
        {
            return SendFeishuWebhookAsync(
                ctx,
                parameters,
                s_FeishuHttpClient.SendAsync);
        }

        /// <summary>
        /// 校验参数并发送飞书文本请求；发送委托用于隔离网络传输并支持编辑器测试。
        /// </summary>
        /// <param name="ctx">Runner 下发的运行时上下文。</param>
        /// <param name="parameters">Webhook URL 与自定义文案。</param>
        /// <param name="sendAsync">实际执行 HTTP 请求的委托。</param>
        /// <returns>请求与飞书业务响应均成功时完成的 UniTask。</returns>
        internal static async UniTask SendFeishuWebhookAsync(
            PipifyContext ctx,
            FeishuWebhookParams parameters,
            Func<HttpRequestMessage, CancellationToken, Task<HttpResponseMessage>> sendAsync)
        {
            await SendFeishuWebhookAsync(ctx, parameters, sendAsync, message => message);
        }

        /// <summary>
        /// 校验参数、按调用方提供的文本处理器转换消息并发送飞书文本请求。
        /// </summary>
        internal static async UniTask SendFeishuWebhookAsync(
            PipifyContext ctx,
            FeishuWebhookParams parameters,
            Func<HttpRequestMessage, CancellationToken, Task<HttpResponseMessage>> sendAsync,
            Func<string, string> resolveMessage)
        {
            if (ctx == null) throw new ArgumentNullException(nameof(ctx));
            if (parameters == null) throw new ArgumentNullException(nameof(parameters));
            if (sendAsync == null) throw new ArgumentNullException(nameof(sendAsync));
            if (resolveMessage == null) throw new ArgumentNullException(nameof(resolveMessage));
            if (!Uri.TryCreate(parameters.WebhookUrl, UriKind.Absolute, out Uri webhookUri) ||
                (webhookUri.Scheme != Uri.UriSchemeHttps && webhookUri.Scheme != Uri.UriSchemeHttp))
            {
                throw FeishuFailure.Mark(new ArgumentException("[Pipify] 飞书 Webhook URL 为空或格式无效。", nameof(parameters)), "webhook-url-invalid");
            }
            if (string.IsNullOrWhiteSpace(parameters.MessageText))
            {
                throw FeishuFailure.Mark(new ArgumentException("[Pipify] 飞书机器人文案不能为空。", nameof(parameters)), "message-empty");
            }

            string resolvedMessage = resolveMessage(parameters.MessageText);
            string payload = BuildFeishuTextPayload(resolvedMessage);
            using (var request = new HttpRequestMessage(HttpMethod.Post, webhookUri))
            {
                request.Content = new StringContent(payload, Encoding.UTF8, "application/json");
                try
                {
                    using HttpResponseMessage response = await sendAsync(request, ctx.CancellationToken);
                    if (!response.IsSuccessStatusCode)
                        EnsureFeishuResponseSucceeded(response.StatusCode, null);
                    string responseBody = response.Content == null
                        ? string.Empty
                        : await response.Content.ReadAsStringAsync();
                    EnsureFeishuResponseSucceeded(response.StatusCode, responseBody);
                }
                catch (OperationCanceledException ex) when (!ctx.CancellationToken.IsCancellationRequested)
                {
                    // HttpClient 自身的 15 秒超时也表现为取消，Runner 只把主动取消计为 cancelled。
                    throw FeishuFailure.Mark(new TimeoutException("[Pipify] 飞书机器人请求超时。", ex), "transport-timeout");
                }
                catch (Exception ex) when (ex is HttpRequestException or WebException or IOException or
                                           SocketException or AuthenticationException or TimeoutException)
                {
                    FeishuFailure.Mark(ex, TransportFailureReason(ex));
                    throw;
                }
            }
        }

        private static string TransportFailureReason(Exception error)
        {
            string reason = "transport-failed";
            for (; error != null; error = error.InnerException)
            {
                switch (error)
                {
                    case WebException { Status: WebExceptionStatus.NameResolutionFailure or WebExceptionStatus.ProxyNameResolutionFailure }:
                    case SocketException { SocketErrorCode: SocketError.HostNotFound or SocketError.NoData or SocketError.TryAgain }:
                        return "transport-dns";
                    case WebException { Status: WebExceptionStatus.TrustFailure or WebExceptionStatus.SecureChannelFailure }:
                    case AuthenticationException:
                        return "transport-tls";
                    case WebException { Status: WebExceptionStatus.Timeout }:
                    case SocketException { SocketErrorCode: SocketError.TimedOut }:
                    case TimeoutException:
                        return "transport-timeout";
                    case WebException { Status: WebExceptionStatus.ConnectFailure }:
                        reason = "transport-connect";
                        break;
                    case SocketException { SocketErrorCode: SocketError.ConnectionRefused or SocketError.HostUnreachable or SocketError.NetworkUnreachable }:
                        return "transport-connect";
                }
            }
            return reason;
        }

        /// <summary>
        /// 构造飞书自定义机器人标准文本消息 JSON。
        /// </summary>
        /// <param name="messageText">待发送文案。</param>
        /// <returns>UTF-8 请求体使用的 JSON 文本。</returns>
        internal static string BuildFeishuTextPayload(string messageText)
        {
            return JsonUtility.ToJson(new FeishuTextPayload
            {
                msg_type = "text",
                content = new FeishuTextContent { text = messageText },
            });
        }

        /// <summary>
        /// 同时校验 HTTP 状态与飞书业务码；响应结构异常或非零业务码时中断流水线。
        /// </summary>
        /// <param name="statusCode">HTTP 响应状态码。</param>
        /// <param name="responseBody">飞书响应 JSON。</param>
        internal static void EnsureFeishuResponseSucceeded(HttpStatusCode statusCode, string responseBody)
        {
            int numericStatus = (int)statusCode;
            if (numericStatus < 200 || numericStatus >= 300)
            {
                var error = new InvalidOperationException($"[Pipify] 飞书机器人请求失败，HTTP 状态码：{numericStatus}。");
                throw numericStatus is >= 100 and <= 599
                    ? FeishuFailure.Mark(error, "http-error", numericStatus)
                    : FeishuFailure.Mark(error, "response-invalid");
            }

            JObject response;
            try
            {
                response = JObject.Parse(responseBody ?? string.Empty);
            }
            catch (JsonException exception)
            {
                throw FeishuFailure.Mark(new InvalidOperationException("[Pipify] 飞书机器人响应不是有效 JSON。", exception), "response-invalid");
            }

            JToken status = response["code"] ?? response["StatusCode"];
            if (status?.Type != JTokenType.Integer ||
                !int.TryParse(status.ToString(Formatting.None), NumberStyles.AllowLeadingSign, CultureInfo.InvariantCulture, out int code))
                throw FeishuFailure.Mark(new InvalidOperationException("[Pipify] 飞书机器人响应缺少有效的整数业务状态码。"), "response-invalid");
            if (code != 0)
                throw FeishuFailure.Mark(new InvalidOperationException($"[Pipify] 飞书机器人返回失败，业务码：{code}。"), "provider-rejected", code);
        }

        [Serializable]
        private sealed class FeishuTextPayload
        {
            public string msg_type;
            public FeishuTextContent content;
        }

        [Serializable]
        private sealed class FeishuTextContent
        {
            public string text;
        }

        // 只有飞书步骤能给具体异常附上诊断；Runner 不从异常消息、请求或响应正文推断原因。
        [Serializable]
        internal sealed class FeishuFailure
        {
            private const string c_DataKey = "Nova.Pipify.FeishuFailure";
            internal readonly string Reason;
            internal readonly int? Code;

            private FeishuFailure(string reason, int? code)
            {
                Reason = reason;
                Code = code;
            }

            internal static T Mark<T>(T error, string reason, int? code = null) where T : Exception
            {
                error.Data[c_DataKey] = new FeishuFailure(reason, code);
                return error;
            }

            internal static FeishuFailure From(Exception error) => error.Data[c_DataKey] as FeishuFailure;
        }
    }
}
