/***************************************************************
 * (c) copyright 2026 - 2030, Solotopia
 * All Rights Reserved.
 * -------------------------------------------------------------
 * filename:  NovaDeviceRegion.mm
 * author:    Codex
 * created:   2026/11/30
 * descrip:   iOS 地区设置、系统时区与外部链接处理能力查询
 ***************************************************************/

#import <Foundation/Foundation.h>
#import <UIKit/UIKit.h>
#include <stdlib.h>
#include <string.h>

/// 仅返回当前 App 可读取的地区设置与系统时区，UTF-8 缓冲区交由调用方释放。
extern "C" char *Nova_ReadDeviceRegionInfo(int fields)
{
    @autoreleasepool {
        NSMutableDictionary<NSString *, NSString *> *data = [NSMutableDictionary dictionary];
        if (fields & 1) data[@"timeZoneId"] = NSTimeZone.localTimeZone.name;
        if (fields & 2) {
            NSString *preferred = NSLocale.preferredLanguages.firstObject;
            if (preferred.length) data[@"languageCode"] = [NSLocale localeWithLocaleIdentifier:preferred].languageCode;
        }
        if (fields & 4) data[@"regionCode"] = NSLocale.currentLocale.countryCode;
        NSData *json = [NSJSONSerialization dataWithJSONObject:data options:0 error:nil];
        if (!json) return nullptr;
        char *buffer = static_cast<char *>(malloc(json.length + 1));
        if (!buffer) return nullptr;
        memcpy(buffer, json.bytes, json.length);
        buffer[json.length] = '\0';
        return buffer;
    }
}

/// 与 Nova_ReadDeviceRegionInfo 的 malloc 使用同一原生分配器。
extern "C" void Nova_FreeDeviceRegionInfo(char *json)
{
    free(json);
}

/// 核对实际归档声明，再询问系统能否打开此 URL；不打开应用、不枚举已安装程序。
extern "C" int Nova_CanOpenUrl(const char *value)
{
    @autoreleasepool {
        if (!value) return -1;
        NSString *text = [NSString stringWithUTF8String:value];
        if (!text.length) return -1;
        NSURL *url = [NSURL URLWithString:text];
        if (!url.scheme.length) return -1;
        NSArray *declared = [NSBundle.mainBundle objectForInfoDictionaryKey:@"LSApplicationQueriesSchemes"];
        if (![declared isKindOfClass:NSArray.class]) return -1;
        for (id scheme in declared) {
            if ([scheme isKindOfClass:NSString.class] &&
                [url.scheme caseInsensitiveCompare:scheme] == NSOrderedSame) {
                return [UIApplication.sharedApplication canOpenURL:url] ? 1 : 0;
            }
        }
        return -1;
    }
}
