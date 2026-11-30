/***************************************************************
 * (c) copyright 2026 - 2030, Solotopia
 * All Rights Reserved.
 * -------------------------------------------------------------
 * filename:  AdMobLoadedValueProbe.mm
 * author:    Codex
 * created:   2026/11/18
 * descrip:   读取 iOS AdMob 全屏广告加载对象中的金额线索
 ***************************************************************/

#import <Foundation/Foundation.h>
#import <mach/mach_time.h>
#import <objc/runtime.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

#if !__has_feature(objc_arc)
#error AdMobLoadedValueProbe requires Objective-C ARC.
#endif

/// <summary>声明 Google Mobile Ads 已公布的只读方法签名，探针不承担原生 SDK 链接。</summary>
@protocol NovaAdMobProbeGetters
- (id)interstitialAd;
- (id)rewardedAd;
- (id)appOpenAd;
- (id)responseInfo;
- (id)loadedAdNetworkResponseInfo;
- (NSDecimalNumber *)value;
- (NSString *)currencyCode;
- (NSInteger)precision;
@end

namespace
{
constexpr unsigned MaxNodes = 96;
constexpr unsigned MaxDepth = 8;
constexpr unsigned MaxFields = 48;
constexpr unsigned MaxArrayItems = 12;
constexpr unsigned MaxClassLevels = 6;
constexpr unsigned MaxCandidates = 8;
constexpr unsigned MaxSourceLines = 6;
constexpr double MaxMilliseconds = 25;

struct Stats
{
    unsigned nodes = 0;
    unsigned candidates = 0;
    unsigned sourceMatches = 0;
    unsigned unverifiedIvars = 0;
    unsigned outsideScope = 0;
    bool timeLimit = false;
    bool truncated = false;
};

struct Report
{
    char *data;
    size_t capacity;
    size_t length = 0;
    bool truncated = false;

    /// <summary>借用调用方传入且已清空的输出缓冲区。</summary>
    Report(char *buffer, size_t size) : data(buffer), capacity(size) {}

    /// <summary>以完整行输出诊断并为 END 预留空间；无法容纳时丢弃该行。</summary>
    __attribute__((format(printf, 2, 3)))
    void line(const char *format, ...)
    {
        constexpr size_t endReserve = 256;
        const size_t separator = length != 0 ? 1 : 0;
        if (capacity - length <= endReserve + separator)
        {
            truncated = true;
            return;
        }
        const size_t available = capacity - length - separator - endReserve;
        va_list arguments;
        va_start(arguments, format);
        const int written = vsnprintf(data + length + separator, available, format, arguments);
        va_end(arguments);
        if (written < 0 || static_cast<size_t>(written) >= available)
        {
            data[length] = '\0';
            truncated = true;
            return;
        }
        if (separator) data[length] = '\n';
        length += separator + static_cast<size_t>(written);
    }

    /// <summary>为成功、不可用和截断提供可识别的收尾行，保持输出以 NUL 结束。</summary>
    void finish(const char *reason, const Stats &stats, double milliseconds)
    {
        const size_t separator = length != 0 ? 1 : 0;
        const size_t available = capacity - length - separator;
        const int written = snprintf(data + length + separator, available,
            "END reason=%s nodes=%u candidates=%u sourceMatches=%u elapsedMs=%.2f timeLimit=%d truncated=%d reportTruncated=%d",
            reason, stats.nodes, stats.candidates, stats.sourceMatches, milliseconds,
            stats.timeLimit, stats.truncated || truncated, truncated);
        if (written >= 0 && static_cast<size_t>(written) < available)
        {
            if (separator) data[length] = '\n';
            return;
        }
        constexpr char shortEnd[] = "END reason=reportBufferTooSmall truncated=1";
        if (capacity >= sizeof(shortEnd)) memcpy(data, shortEnd, sizeof(shortEnd));
        else if (capacity >= sizeof("END")) memcpy(data, "END", sizeof("END"));
        else data[0] = '\0';
    }
};

struct FormatInfo
{
    const char *wrapperName;
    const char *adName;
    SEL getter;
    id (*read)(id<NovaAdMobProbeGetters>);
};

const FormatInfo Formats[] = {
    { "GADUInterstitial", "GADInterstitialAd", @selector(interstitialAd),
        [](id<NovaAdMobProbeGetters> wrapper) { return [wrapper interstitialAd]; } },
    { "GADURewardedAd", "GADRewardedAd", @selector(rewardedAd),
        [](id<NovaAdMobProbeGetters> wrapper) { return [wrapper rewardedAd]; } },
    { "GADUAppOpenAd", "GADAppOpenAd", @selector(appOpenAd),
        [](id<NovaAdMobProbeGetters> wrapper) { return [wrapper appOpenAd]; } },
};

/// <summary>只将数字形式的官方加载广告源 ID 带入诊断，可为空。</summary>
const char *ValidatedSource(const char *source)
{
    if (source == nullptr || *source == '\0') return nullptr;
    for (unsigned i = 0; i <= 64; ++i)
    {
        if (source[i] == '\0') return source;
        if (source[i] < '0' || source[i] > '9') break;
    }
    return nullptr;
}

/// <summary>通过运行时类继承关系核对实例类型，不向对象发送类型查询消息。</summary>
bool IsType(Class type, Class expected)
{
    if (expected == Nil) return false;
    for (; type != Nil; type = class_getSuperclass(type))
        if (type == expected) return true;
    return false;
}

/// <summary>限定字符串、数值和数组的具体实现来自 Apple Foundation。</summary>
bool IsFoundationClass(Class type)
{
    const char *image = class_getImageName(type);
    if (image == nullptr) return false;
    const char *base = strrchr(image, '/');
    return base != nullptr && (strcmp(base, "/Foundation") == 0 || strcmp(base, "/CoreFoundation") == 0);
}

/// <summary>验证字段名或类名是短标识符，避免将非标识符内容写进路径日志。</summary>
bool IsIdentifier(const char *name, size_t limit)
{
    if (name == nullptr || *name == '\0') return false;
    for (size_t i = 0; i <= limit; ++i)
    {
        const char c = name[i];
        if (c == '\0') return true;
        if (!(c == '_' || c == '$' || c == '.' || (c >= 'a' && c <= 'z')
            || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9'))) return false;
    }
    return false;
}

/// <summary>确认公开选择器的运行时返回类型及参数个数，SDK 签名漂移时跳过。</summary>
bool HasGetter(Class type, SEL selector, const char *returnType)
{
    Method method = class_getInstanceMethod(type, selector);
    if (method == nullptr || method_getNumberOfArguments(method) != 2) return false;
    char encoding[16] = {};
    method_getReturnType(method, encoding, sizeof(encoding));
    return strcmp(encoding, returnType) == 0;
}

/// <summary>识别 ObjC 对象字段，排除 block、Class 和其他非对象字段。</summary>
bool IsObjectEncoding(const char *encoding)
{
    return encoding != nullptr && encoding[0] == '@' && (encoding[1] == '\0' || encoding[1] == '"');
}

/// <summary>判断 ObjC 布局的跳过和扫描区间是否覆盖整个槽位区间，或是否存在任一交集。</summary>
bool LayoutCovers(const uint8_t *layout, size_t first, size_t last, bool requireAll)
{
    if (layout == nullptr) return false;
    size_t slot = 0;
    for (unsigned i = 0; i < 256 && slot <= last && layout[i] != 0; ++i)
    {
        slot += layout[i] >> 4;
        const size_t end = slot + (layout[i] & 15);
        if (end > first && end > slot && slot <= last)
        {
            if (!requireAll) return true;
            if (slot > first) return false;
            if (end > last) return true;
            first = end;
        }
        slot = end;
    }
    return false;
}

struct IvarList
{
    Class type;
    unsigned count = 0;
    Ivar *fields;
    size_t minStart;
    size_t maxStart;

    /// <summary>获取当前声明类的字段，并从公开元数据界定对齐后的布局起点。</summary>
    explicit IvarList(Class declaringClass)
        : type(declaringClass), fields(class_copyIvarList(type, &count)),
          minStart(class_getInstanceSize(class_getSuperclass(type))), maxStart(class_getInstanceSize(type))
    {
        for (unsigned i = 0; i < count && i < MaxFields; ++i)
        {
            const ptrdiff_t offset = ivar_getOffset(fields[i]);
            if (offset < 0) continue;
            const size_t aligned = (static_cast<size_t>(offset) + sizeof(id) - 1) & ~(sizeof(id) - 1);
            if (aligned < maxStart) maxStart = aligned;
        }
    }

    /// <summary>释放运行时返回的字段列表，字段描述符本身由运行时持有。</summary>
    ~IvarList() { free(fields); }

    /// <summary>在所有可能的布局起点都证明字段为强引用时才读取。</summary>
    bool ownsStrongly(Ivar field) const
    {
        const size_t offset = static_cast<size_t>(ivar_getOffset(field));
        if (maxStart < minStart || offset < maxStart || offset >= class_getInstanceSize(type)
            || offset % sizeof(id) != 0) return false;
        // ARC 布局从声明类首字段向上对齐后的地址开始，元数据可能省略匿名位段。
        // 因此用父类尺寸与可见首字段夹定起点，区间内出现弱引用或未确认槽位就不借用。
        const size_t first = (offset - maxStart) / sizeof(id);
        const size_t last = (offset - minStart) / sizeof(id);
        return last < 256 && LayoutCovers(class_getIvarLayout(type), first, last, true)
            && !LayoutCovers(class_getWeakIvarLayout(type), first, last, false);
    }
};

/// <summary>经 GADU 包装中已核实的只读访问器取得包装强持有的原生广告对象。</summary>
id Unwrap(void *pointer, const FormatInfo &format, Report &report, const char *&reason)
{
    if (pointer == nullptr) { reason = "missingWrapper"; return nil; }
    const Class wrapperType = object_getClass((__bridge id)pointer);
    if (wrapperType == Nil || wrapperType != objc_lookUpClass(format.wrapperName))
    {
        reason = "wrapperTypeMismatch";
        return nil;
    }
    // GADU 11.7.0 的三个访问器在设备二进制中读取对应强持有的广告槽。
    if (!HasGetter(wrapperType, format.getter, "@"))
    {
        reason = "wrapperGetterUnavailable";
        report.line("EXCLUDED path=wrapper.%s reason=%s", sel_getName(format.getter), reason);
        return nil;
    }
    id wrapper = (__bridge id)pointer;
    id ad = format.read(wrapper);
    if (ad == nil) { reason = "missingNativeAd"; return nil; }
    if (!IsType(object_getClass(ad), objc_lookUpClass(format.adName))) { reason = "nativeAdTypeMismatch"; return nil; }
    return ad;
}

/// <summary>只读取 Foundation 文字中的三个 ASCII 大写字母作为币种。</summary>
bool ReadCurrency(id value, char (&currency)[4])
{
    const Class type = object_getClass(value);
    if (!IsType(type, [NSString class]) || !IsFoundationClass(type)) return false;
    NSString *code = value;
    if (code.length != 3) return false;
    for (NSUInteger i = 0; i < 3; ++i)
    {
        const unichar c = [code characterAtIndex:i];
        if (c < 'A' || c > 'Z') return false;
        currency[i] = static_cast<char>(c);
    }
    currency[3] = '\0';
    return true;
}

/// <summary>只格式化来自 Foundation 数值对象的短数字，避免输出原始字符串和对象描述。</summary>
bool ReadNumber(id value, char (&text)[96], bool integerOnly = false)
{
    const Class type = object_getClass(value);
    if (!IsType(type, [NSNumber class]) || !IsFoundationClass(type)) return false;
    NSString *number = [(NSNumber *)value stringValue];
    if (![number getCString:text maxLength:sizeof(text) encoding:NSASCIIStringEncoding] || text[0] == '\0') return false;
    for (const char *c = text; *c != '\0'; ++c)
    {
        if (*c >= '0' && *c <= '9') continue;
        if (integerOnly && c == text && (*c == '-' || *c == '+') && text[1] != '\0') continue;
        if (integerOnly || (*c != '.' && *c != '+' && *c != '-' && *c != 'e' && *c != 'E')) return false;
    }
    return true;
}

enum class AmountField { None, Amount, Currency, Precision };

/// <summary>只将同时出现的明确金额、币种和精度字段视为普通结构线索。</summary>
AmountField ClassifyAmountField(const char *name)
{
    if (*name == '_') ++name;
    if (strcasecmp(name, "amount") == 0 || strcasecmp(name, "value") == 0
        || strcasecmp(name, "adValue") == 0 || strcasecmp(name, "valueMicros") == 0
        || strcasecmp(name, "ecpm") == 0 || strcasecmp(name, "price") == 0) return AmountField::Amount;
    if (strcasecmp(name, "currency") == 0 || strcasecmp(name, "currencyCode") == 0) return AmountField::Currency;
    if (strcasecmp(name, "precision") == 0 || strcasecmp(name, "precisionType") == 0) return AmountField::Precision;
    return AmountField::None;
}

struct AmountFields
{
    id values[3] = {};
    Ivar ivars[3] = {};
    unsigned seen = 0;
    bool ambiguous = false;

    /// <summary>记录一个命名字段及已安全读出的对象，重名时视为单位和结构不明。</summary>
    void add(AmountField field, Ivar ivar, id value)
    {
        if (field == AmountField::None) return;
        const unsigned index = static_cast<unsigned>(field) - 1;
        const unsigned bit = 1u << index;
        if ((seen & bit) != 0) ambiguous = true;
        seen |= bit;
        values[index] = value;
        ivars[index] = ivar;
    }
};

/// <summary>从已核实实例中只复制与类型编码一致的整数，校验字段对齐和完整对象边界。</summary>
template <typename Integer, bool IsSigned>
bool ReadIntegerIvar(id owner, Ivar field, char (&text)[96])
{
    const ptrdiff_t fieldOffset = ivar_getOffset(field);
    if (fieldOffset < 0) return false;
    const size_t offset = static_cast<size_t>(fieldOffset);
    const size_t size = class_getInstanceSize(object_getClass(owner));
    if (offset < sizeof(id) || offset % alignof(Integer) != 0 || offset >= size || sizeof(Integer) > size - offset)
        return false;
    const auto *bytes = static_cast<const unsigned char *>((__bridge const void *)owner);
    Integer value;
    memcpy(&value, bytes + offset, sizeof(value));
    if (IsSigned) snprintf(text, sizeof(text), "%lld", static_cast<long long>(value));
    else snprintf(text, sizeof(text), "%llu", static_cast<unsigned long long>(value));
    return true;
}

/// <summary>读取已命名金额或精度字段的装箱数字或固定宽度整数，不解释普通结构的单位。</summary>
bool ReadAmountNumber(id owner, Ivar field, id boxed, char (&text)[96], bool integerOnly = false)
{
    const char *encoding = ivar_getTypeEncoding(field);
    if (IsObjectEncoding(encoding)) return ReadNumber(boxed, text, integerOnly);
    if (encoding == nullptr || encoding[0] == '\0' || encoding[1] != '\0') return false;
    switch (encoding[0])
    {
        case 'i': return ReadIntegerIvar<int32_t, true>(owner, field, text);
        case 'I': return ReadIntegerIvar<uint32_t, false>(owner, field, text);
        case 'q': return ReadIntegerIvar<int64_t, true>(owner, field, text);
        case 'Q': return ReadIntegerIvar<uint64_t, false>(owner, field, text);
        default: return false;
    }
}

struct Node
{
    id value;
    NSString *path;
    const char *scope;
    unsigned depth;
};

class Probe
{
    Report &report;
    Stats &stats;
    const char *sourceId;
    size_t sourceLength;
    const char *sdkImage;
    const Class valueType = objc_lookUpClass("GADAdValue");
    const Class responderType = objc_lookUpClass("UIResponder");
    const Class layerType = objc_lookUpClass("CALayer");
    const uint64_t start = mach_absolute_time();
    mach_timebase_info_data_t clockScale = {};
    Node queue[MaxNodes] = {};
    unsigned queued = 0;

    /// <summary>仅允许同一原厂 image 内的 SDK 类，排除 Unity 包装和原生界面对象。</summary>
    bool isSdkClass(Class type) const
    {
        if (type == Nil || class_isMetaClass(type)) return false;
        const char *name = class_getName(type);
        if (name == nullptr || strncmp(name, "GADU", 4) == 0 || !IsIdentifier(name, 96)) return false;
        if (strncmp(name, "GAD", 3) != 0 && strncmp(name, "GoogleMobileAds.", 16) != 0
            && strncmp(name, "_TtC15GoogleMobileAds", sizeof("_TtC15GoogleMobileAds") - 1) != 0) return false;
        const char *image = class_getImageName(type);
        return image != nullptr && strcmp(image, sdkImage) == 0
            && !IsType(type, responderType) && !IsType(type, layerType);
    }

    /// <summary>允许已知不可变的 Foundation 数组，不调用第三方容器实现。</summary>
    bool isArrayClass(Class type) const
    {
        const char *name = class_getName(type);
        return name != nullptr && (strcmp(name, "__NSArrayI") == 0 || strcmp(name, "__NSArray0") == 0
            || strcmp(name, "__NSSingleObjectArrayI") == 0) && IsFoundationClass(type);
    }

    /// <summary>单次扫描用单调时钟检查耗时上限。</summary>
    bool hasTime()
    {
        if (elapsed() < MaxMilliseconds) return true;
        stats.truncated = stats.timeLimit = true;
        return false;
    }

    /// <summary>复制当前节点的强引用，去重后以发现顺序处理 SDK 对象和放行数组。</summary>
    void enqueue(id value, NSString *path, const char *scope, unsigned depth)
    {
        if (value == nil) return;
        const Class type = object_getClass(value);
        if (!isSdkClass(type) && !isArrayClass(type))
        {
            ++stats.outsideScope;
            return;
        }
        for (unsigned i = 0; i < queued; ++i)
            if (queue[i].value == value) return;
        if (queued == MaxNodes || depth > MaxDepth || path.length > 240)
        {
            stats.truncated = true;
            return;
        }
        queue[queued++] = { value, path, scope, depth };
    }

    /// <summary>只用字符串等值核对加载来源，不输出对象里的其他字符串。</summary>
    void readEdge(const Node &node, id value, NSString *path)
    {
        const Class type = object_getClass(value);
        if (value == nil) return;
        if (IsType(type, [NSString class]) && IsFoundationClass(type))
        {
            char text[65];
            NSString *candidate = value;
            if (sourceId != nullptr && candidate.length == sourceLength
                && [candidate getCString:text maxLength:sizeof(text) encoding:NSASCIIStringEncoding]
                && strcmp(text, sourceId) == 0)
            {
                if (++stats.sourceMatches <= MaxSourceLines)
                    report.line("SOURCE_ID_MATCH path=%s scope=%s", path.UTF8String, node.scope);
                else stats.truncated = true;
            }
            return;
        }
        if (IsType(type, [NSNumber class]) && IsFoundationClass(type)) return;
        enqueue(value, path, node.scope, node.depth + 1);
    }

    /// <summary>将缺少单位依据的完整字段组保留为未验证候选，无法安全读取时给出原因。</summary>
    void emitUnverified(const Node &node, const AmountFields &fields)
    {
        if (fields.seen != 7) return;
        const char *path = node.path.UTF8String;
        char value[96], currency[4], precision[96];
        // 先确认经 object_getIvar 读取的强持有货币对象；运行时对 tagged pointer 不会返回字段值。
        if (fields.ambiguous || !ReadCurrency(fields.values[1], currency)
            || !ReadAmountNumber(node.value, fields.ivars[0], fields.values[0], value)
            || !ReadAmountNumber(node.value, fields.ivars[2], fields.values[2], precision, true))
        {
            report.line("EXCLUDED path=%s reason=unreadableOrAmbiguousAmountFields units=unknown", path);
            return;
        }
        if (stats.candidates == MaxCandidates) { stats.truncated = true; return; }
        ++stats.candidates;
        report.line("AMOUNT_CANDIDATE path=%s.%s owner=%s rawValue=%s currency=%s precision=%s units=unknown scope=%s sourceAssociation=unverified",
            path, ivar_getName(fields.ivars[0]), class_getName(object_getClass(node.value)), value, currency, precision, node.scope);
    }

    /// <summary>按 GADAdValue 已公布的单次金额单位换算，微单位输出与原厂 Unity 桥接一致的整数。</summary>
    void emitAdValue(const Node &node)
    {
        const char *path = node.path.UTF8String;
        const Class type = object_getClass(node.value);
        if (!HasGetter(type, @selector(value), "@") || !HasGetter(type, @selector(currencyCode), "@")
            || !HasGetter(type, @selector(precision), @encode(NSInteger)))
        {
            report.line("EXCLUDED path=%s reason=adValueSignatureUnavailable", path);
            return;
        }
        const id<NovaAdMobProbeGetters> adValue = node.value;
        NSDecimalNumber *value = [adValue value];
        const NSInteger precision = [adValue precision];
        char raw[96], currency[4];
        if (!IsType(object_getClass(value), [NSDecimalNumber class]) || !ReadNumber(value, raw)
            || !ReadCurrency([adValue currencyCode], currency))
        {
            report.line("EXCLUDED path=%s reason=invalidAdValueFields", path);
            return;
        }
        if (stats.candidates == MaxCandidates) { stats.truncated = true; return; }
        ++stats.candidates;
        report.line("AMOUNT_CANDIDATE path=%s owner=GADAdValue rawValue=%s currency=%s precision=%lld units=currencyPerImpression scope=%s sourceAssociation=unverified",
            path, raw, currency, static_cast<long long>(precision), node.scope);

        NSDecimal amount = value.decimalValue, micros, roundedMicros, ecpm;
        NSDecimal zero = [NSDecimalNumber zero].decimalValue;
        NSDecimal maxMicros = [NSDecimalNumber decimalNumberWithMantissa:INT64_MAX exponent:0 isNegative:NO].decimalValue;
        char ecpmText[96];
        if (NSDecimalIsNotANumber(&amount) || NSDecimalCompare(&amount, &zero) == NSOrderedAscending)
        {
            report.line("EXCLUDED path=%s reason=invalidAmount", path);
            return;
        }
        if (NSDecimalMultiplyByPowerOf10(&micros, &amount, 6, NSRoundPlain) != NSCalculationNoError
            || NSDecimalMultiplyByPowerOf10(&ecpm, &amount, 3, NSRoundPlain) != NSCalculationNoError
            || !ReadNumber([NSDecimalNumber decimalNumberWithDecimal:ecpm], ecpmText))
        {
            report.line("EXCLUDED path=%s reason=decimalConversionUnavailable", path);
            return;
        }
        // 原厂 Unity iOS 桥接先按十进制放大六位再取 longLongValue，未满 1 微单位的尾数被截掉。
        NSDecimalRound(&roundedMicros, &micros, 0, NSRoundDown);
        if (NSDecimalCompare(&roundedMicros, &maxMicros) == NSOrderedDescending)
        {
            report.line("EXCLUDED path=%s reason=microsOutOfRange", path);
            return;
        }
        const long long valueMicros = [NSDecimalNumber decimalNumberWithDecimal:micros].longLongValue;
        if (valueMicros < 0)
        {
            report.line("EXCLUDED path=%s reason=microsOutOfRange", path);
            return;
        }
        report.line("PRICE_DIAGNOSTIC path=%s currency=%s singleImpression=%s valueMicros=%lld ecpm=%s sourceAssociation=unverified",
            path, currency, raw, valueMicros, ecpmText);
    }

    /// <summary>检查由 SDK 强持有的对象字段，保持声明类边界并忽略未经确认的引用。</summary>
    void readFields(const Node &node)
    {
        AmountFields amount;
        unsigned levels = 0, checked = 0;
        for (Class type = object_getClass(node.value); isSdkClass(type); type = class_getSuperclass(type))
        {
            if (++levels > MaxClassLevels) { stats.truncated = true; break; }
            IvarList list(type);
            for (unsigned i = 0; i < list.count; ++i)
            {
                if (checked++ == MaxFields) { stats.truncated = true; return; }
                if (!hasTime()) return;
                Ivar field = list.fields[i];
                const char *name = ivar_getName(field);
                if (!IsIdentifier(name, 64)) continue;
                id value = nil;
                if (IsObjectEncoding(ivar_getTypeEncoding(field)))
                {
                    if (list.ownsStrongly(field)) value = object_getIvar(node.value, field);
                    else ++stats.unverifiedIvars;
                }
                amount.add(ClassifyAmountField(name), field, value);
                if (value != nil) readEdge(node, value, [node.path stringByAppendingFormat:@".%s", name]);
            }
        }
        emitUnverified(node, amount);
    }

public:
    /// <summary>初始化单次扫描预算，所有成员均在本次加载回调返回前释放。</summary>
    Probe(Report &output, Stats &counters, const char *loadedSource, const char *image)
        : report(output), stats(counters), sourceId(loadedSource),
          sourceLength(loadedSource == nullptr ? 0 : strlen(loadedSource)), sdkImage(image)
    {
        mach_timebase_info(&clockScale);
    }

    /// <summary>将单调时钟滴答换算为本次扫描耗时。</summary>
    double elapsed() const
    {
        return clockScale.denom == 0 ? 0 : static_cast<double>(mach_absolute_time() - start)
            * clockScale.numer / clockScale.denom / 1000000;
    }

    /// <summary>优先访问加载胜出源和响应节点，再查当前广告所持有的 SDK 对象。</summary>
    void inspect(id ad)
    {
        const Class adType = object_getClass(ad);
        if (!isSdkClass(adType))
        {
            report.line("EXCLUDED path=ad reason=outsideSdkObjectScope");
            return;
        }
        id response = nil;
        id winner = nil;
        const char *responseReason = "responseUnavailable";
        @try
        {
            if (HasGetter(adType, @selector(responseInfo), "@"))
                response = [(id<NovaAdMobProbeGetters>)ad responseInfo];
            const Class responseType = object_getClass(response);
            if (response != nil && (!IsType(responseType, objc_lookUpClass("GADResponseInfo")) || !isSdkClass(responseType)))
            {
                response = nil;
                responseReason = "responseTypeMismatch";
            }
            else if (HasGetter(responseType, @selector(loadedAdNetworkResponseInfo), "@"))
                winner = [(id<NovaAdMobProbeGetters>)response loadedAdNetworkResponseInfo];
        }
        @catch (NSException *exception)
        {
            report.line("EXCLUDED path=ad.responseInfo reason=responseGetterError");
        }
        if (response == nil) report.line("EXCLUDED path=ad.responseInfo reason=%s", responseReason);
        else if (winner == nil) report.line("EXCLUDED path=ad.responseInfo.loadedAdNetworkResponseInfo reason=loadedAdapterUnavailable");
        else if (!IsType(object_getClass(winner), objc_lookUpClass("GADAdNetworkResponseInfo")) || !isSdkClass(object_getClass(winner)))
        {
            report.line("EXCLUDED path=ad.responseInfo.loadedAdNetworkResponseInfo reason=loadedAdapterTypeMismatch");
            winner = nil;
        }

        enqueue(winner, @"ad.responseInfo.loadedAdNetworkResponseInfo", "winnerResponse", 0);
        enqueue(response, @"ad.responseInfo", "responseInfo", 0);
        enqueue(ad, @"ad", "ad", 0);
        for (unsigned i = 0; i < queued && hasTime(); ++i)
        {
            const Node &node = queue[i];
            const Class type = object_getClass(node.value);
            ++stats.nodes;
            if (IsType(type, valueType)) emitAdValue(node);
            else if (isArrayClass(type))
            {
                NSArray *items = node.value;
                const NSUInteger count = items.count;
                if (count > MaxArrayItems) stats.truncated = true;
                for (NSUInteger j = 0; j < count && j < MaxArrayItems && hasTime(); ++j)
                    readEdge(node, [items objectAtIndex:j], [node.path stringByAppendingFormat:@"[%lu]", (unsigned long)j]);
            }
            else readFields(node);
        }
        if (stats.unverifiedIvars != 0)
            report.line("EXCLUDED reason=nonStrongOrUnverifiedIvars count=%u", stats.unverifiedIvars);
        if (stats.outsideScope != 0)
            report.line("EXCLUDED reason=outsideSdkObjectScope count=%u", stats.outsideScope);
    }
};
} // namespace

/// <summary>在加载回调持有包装对象期间同步检查三种全屏格式，只返回本次诊断文本。</summary>
extern "C" __attribute__((visibility("default"), used)) void NovaAdMobInspectLoadedValue(
    void *wrapper, int format, const char *sourceId, char *report, int reportCapacity)
{
    if (report == nullptr || reportCapacity <= 0) return;
    report[0] = '\0';
    Report output{ report, static_cast<size_t>(reportCapacity) };
    Stats stats;
    double milliseconds = 0;
    const char *reason = "unsupportedFormat";
    @autoreleasepool
    {
        @try
        {
            const char *source = ValidatedSource(sourceId);
            output.line("LOADED_SOURCE adSourceId=%s", source == nullptr ? "<missing-or-redacted>" : source);
            if (![NSThread isMainThread]) reason = "notMainThread";
            else if (format >= 1 && format <= 3)
            {
                const FormatInfo &info = Formats[format - 1];
                id ad = Unwrap(wrapper, info, output, reason);
                if (ad != nil)
                {
                    const char *image = class_getImageName(objc_lookUpClass(info.adName));
                    if (image == nullptr) reason = "sdkImageUnavailable";
                    else
                    {
                        Probe probe(output, stats, source, image);
                        probe.inspect(ad);
                        milliseconds = probe.elapsed();
                        reason = stats.nodes == 0 ? "noInspectableObject" : "completed";
                    }
                }
            }
        }
        @catch (NSException *exception)
        {
            reason = "objectiveCException";
            stats.truncated = true;
        }
    }
    output.finish(reason, stats, milliseconds);
}
