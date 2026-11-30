#import <Foundation/Foundation.h>
#import <GoogleMobileAds/GADAdValue.h>
#import <objc/runtime.h>
#include <stdint.h>
#include <string.h>

namespace
{
    // SDK 13.4.0 和 13.13.0 的设备库包含这些类型和字段。按声明检查，布局改变时返回缺价。
    id ReadObjectField(id owner, Class declaringClass, const char *name, const char *expectedEncoding)
    {
        if (!declaringClass || ![owner isKindOfClass:declaringClass]) return nil;
        Ivar field = class_getInstanceVariable(declaringClass, name);
        const char *encoding = field ? ivar_getTypeEncoding(field) : nullptr;
        if (!encoding || strcmp(encoding, expectedEncoding) != 0) return nil;
        return object_getIvar(owner, field);
    }

    const char *ReadAmount(GADAdValue *adValue, int64_t &micros)
    {
        if (![adValue isKindOfClass:GADAdValue.class]) return "missingAdValue";
        NSString *currency = adValue.currencyCode;
        if (![currency isKindOfClass:NSString.class] || [currency caseInsensitiveCompare:@"USD"] != NSOrderedSame)
            return "nonUsdCurrency";
        if (adValue.precision < GADAdValuePrecisionUnknown || adValue.precision > GADAdValuePrecisionPrecise)
            return "invalidPrecision";

        NSDecimalNumber *amount = adValue.value;
        if (![amount isKindOfClass:NSDecimalNumber.class] || [amount isEqualToNumber:NSDecimalNumber.notANumber]
            || [amount compare:NSDecimalNumber.zero] == NSOrderedAscending) return "invalidAmount";

        // GADAdValue.value 是单次展示美元。和 GADU 的 Paid 回调使用同一个十进制转换。
        NSDecimalNumber *scaled = [amount decimalNumberByMultiplyingByPowerOf10:6];
        NSDecimalNumber *limit = [NSDecimalNumber decimalNumberWithMantissa:INT64_MAX exponent:0 isNegative:NO];
        if ([scaled isEqualToNumber:NSDecimalNumber.notANumber] || [scaled compare:limit] == NSOrderedDescending)
            return "invalidAmount";
        micros = scaled.longLongValue;
        return nullptr;
    }
}

// valueMicros = -1 表示缺价。返回的原因是静态字符串，由原生端持有。
extern "C" __attribute__((visibility("default")))
const char *NovaAdMobReadLoadedUsdMicros(void *wrapperPointer, int64_t *valueMicros)
{
    if (!valueMicros) return "missingOutput";
    *valueMicros = -1;
    if (!wrapperPointer) return "missingNativeAd";
    if (![NSThread isMainThread]) return "notMainThread";

    @autoreleasepool
    {
        @try
        {
            id wrapper = (__bridge id)wrapperPointer;
            Class interstitialWrapper = objc_lookUpClass("GADUInterstitial");
            Class rewardedWrapper = objc_lookUpClass("GADURewardedAd");
            Class adClass;
            id ad;
            if ([wrapper isKindOfClass:interstitialWrapper])
            {
                adClass = objc_lookUpClass("GADInterstitialAd");
                ad = ReadObjectField(wrapper, interstitialWrapper, "_interstitialAd", "@\"GADInterstitialAd\"");
            }
            else if ([wrapper isKindOfClass:rewardedWrapper])
            {
                adClass = objc_lookUpClass("GADRewardedAd");
                ad = ReadObjectField(wrapper, rewardedWrapper, "_rewardedAd", "@\"GADRewardedAd\"");
            }
            else return "unsupportedWrapper";
            if (!ad) return "missingNativeAd";

            id fullScreen = ReadObjectField(ad, adClass, "_fullScreenAd", "@\"GADFullScreenAd\"");
            id content = ReadObjectField(fullScreen, objc_lookUpClass("GADFullScreenAd"),
                "_fullScreenAdContent", "@\"GADFullScreenAdContent\"");
            if (![content isKindOfClass:objc_lookUpClass("GADFullScreenAdContent")]) return "missingFullScreenContent";

            NSArray *monitors = ReadObjectField(content, objc_lookUpClass("GADAdContent"), "_monitors", "@\"NSMutableArray\"");
            if (![monitors isKindOfClass:NSArray.class]) return "missingMonitorList";
            Class paidMonitor = objc_lookUpClass("GADPaidEventMonitor");
            if (!paidMonitor) return "missingPaidMonitorClass";

            // ad_event_value 随加载下发时由 Paid 监听器保存；部分请求要到展示后才收到金额。
            int64_t found = -1;
            for (id monitor in [monitors copy])
            {
                if (![monitor isKindOfClass:paidMonitor]) continue;
                // SDK 按当前 content 派发 Paid 通知。核对消息源，避免多个并存广告串价。
                id source = ReadObjectField(monitor, paidMonitor, "_messageSource", "@\"<GADEventContextSource>\"");
                if (source != content) continue;
                GADAdValue *value = ReadObjectField(monitor, paidMonitor, "_estimatedValue", "@\"GADAdValue\"");
                int64_t micros;
                const char *error = ReadAmount(value, micros);
                if (error) return error;
                if (found >= 0 && micros != found) return "conflictingAmounts";
                found = micros;
            }

            if (found < 0) return "noMatchingPaidMonitor";
            *valueMicros = found;
            return nullptr;
        }
        @catch (NSException *)
        {
            return "nativeReadError";
        }
    }
}
