/***************************************************************
 * (c) copyright 2026 - 2030, Solotopia
 * All Rights Reserved.
 * -------------------------------------------------------------
 * filename:  NovaDeviceRegionBridge.java
 * author:    Codex
 * created:   2026/11/30
 * descrip:   按需读取设备地区信息和指定可见应用
 ***************************************************************/

package com.solotopia.nova.nativebridge;

import android.Manifest;
import android.app.LocaleManager;
import android.content.Context;
import android.content.pm.PackageManager;
import android.content.res.Configuration;
import android.content.res.Resources;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.os.Build;
import android.os.LocaleList;
import android.telephony.SubscriptionManager;
import android.telephony.TelephonyManager;

import org.json.JSONObject;

import java.util.HashMap;
import java.util.Locale;
import java.util.Map;
import java.util.TimeZone;

/** 由 NativeManager 显式调用。每次仅查询传入掩码选中的字段。 */
public final class NovaDeviceRegionBridge {
    private static final int TIME_ZONE = 1;
    private static final int LANGUAGE = 2;
    private static final int REGION = 4;
    private static final int SIM_STATE = 8;
    private static final int SIM_OPERATOR = 16;
    private static final int SIM_COUNTRY = 32;
    private static final int CELLULAR_COUNTRY = 64;
    private static final int TELEPHONE_SERVICE = 128;
    private static final int VPN = 256;
    private static final int RADIO_FIELDS = SIM_STATE | SIM_OPERATOR | SIM_COUNTRY | CELLULAR_COUNTRY;

    private NovaDeviceRegionBridge() {}

    private interface FieldReader {
        String read();
    }

    /** 字段独立取值，单项服务异常或未提供值时，保留本次其余字段。 */
    private static void readField(Map<String, String> result, int fields, int field,
                                  String key, FieldReader source) {
        if ((fields & field) == 0) return;
        try {
            String value = source.read();
            if (value != null && !value.isEmpty()) result.put(key, value);
        } catch (RuntimeException ignored) {
            // 无此硬件、系统服务暂不可用或查询权限不足时，托管层将缺项标为不可用。
        }
    }

    /** 返回系统语言列表首项；Android 13 及以上忽略应用单独覆盖的语言。 */
    @SuppressWarnings("deprecation")
    private static Locale readSystemLocale(Context context) {
        if (Build.VERSION.SDK_INT >= 33 && context != null) {
            LocaleManager manager = context.getSystemService(LocaleManager.class);
            if (manager != null) {
                LocaleList list = manager.getSystemLocales();
                if (!list.isEmpty()) return list.get(0);
            }
        }
        Configuration configuration = Resources.getSystem().getConfiguration();
        if (Build.VERSION.SDK_INT >= 24) {
            LocaleList list = configuration.getLocales();
            return list.isEmpty() ? null : list.get(0);
        }
        return configuration.locale;
    }

    private static void readLocale(Map<String, String> result, Context context, int fields) {
        if ((fields & (LANGUAGE | REGION)) == 0) return;
        try {
            Locale locale = readSystemLocale(context);
            if (locale != null) {
                readField(result, fields, LANGUAGE, "languageCode", locale::getLanguage);
                readField(result, fields, REGION, "regionCode", locale::getCountry);
            }
        } catch (RuntimeException ignored) {
            // 保留时区及独立的电话、网络字段。
        }
    }

    /** 统一使用系统默认订阅；不枚举 SIM、订阅标识或电话号码。 */
    private static void readTelephony(Map<String, String> result, Context context, int fields) {
        if (context == null || (fields & (TELEPHONE_SERVICE | RADIO_FIELDS)) == 0) return;
        try {
            TelephonyManager service = context.getSystemService(TelephonyManager.class);
            if ((fields & TELEPHONE_SERVICE) != 0) {
                result.put("telephoneServiceAvailable", Boolean.toString(service != null));
            }
            if (service == null || (fields & RADIO_FIELDS) == 0) return;
            if (Build.VERSION.SDK_INT >= 24) {
                int subscription = SubscriptionManager.getDefaultSubscriptionId();
                if (subscription != SubscriptionManager.INVALID_SUBSCRIPTION_ID) {
                    service = service.createForSubscriptionId(subscription);
                }
            }
            final TelephonyManager phone = service;
            if (phone == null) return;
            readField(result, fields, SIM_STATE, "simState", () -> Integer.toString(phone.getSimState()));
            readField(result, fields, SIM_OPERATOR, "simOperatorCode", phone::getSimOperator);
            readField(result, fields, SIM_COUNTRY, "simCountryCode", () -> upperCountry(phone.getSimCountryIso()));
            readField(result, fields, CELLULAR_COUNTRY, "cellularNetworkCountryCode", () -> upperCountry(phone.getNetworkCountryIso()));
        } catch (RuntimeException ignored) {
            // 服务查询失败与系统明确报告没有电话服务是两种结果。
        }
    }

    private static String upperCountry(String value) {
        return value == null ? null : value.toUpperCase(Locale.ROOT);
    }

    /** 只查询本应用可见的网络。网络在采样过程中消失时，仍优先报告已确认的 VPN。 */
    @SuppressWarnings("deprecation")
    private static String readVpn(Context context) {
        if (context == null || context.checkSelfPermission(Manifest.permission.ACCESS_NETWORK_STATE)
                != PackageManager.PERMISSION_GRANTED) return null;
        ConnectivityManager manager = context.getSystemService(ConnectivityManager.class);
        if (manager == null) return null;
        Network active = manager.getActiveNetwork();
        NetworkCapabilities capabilities = active == null ? null : manager.getNetworkCapabilities(active);
        if (capabilities != null && capabilities.hasTransport(NetworkCapabilities.TRANSPORT_VPN)) return "true";

        boolean complete = active == null || capabilities != null;
        for (Network network : manager.getAllNetworks()) {
            if (network.equals(active)) continue;
            capabilities = manager.getNetworkCapabilities(network);
            if (capabilities == null) complete = false;
            else if (capabilities.hasTransport(NetworkCapabilities.TRANSPORT_VPN)) return "true";
        }
        return complete ? "false" : null;
    }

    /** 同次采样各字段按字符串编码，空字段留给托管层区分未请求与暂不可用。 */
    public static String read(Context context, int fields) {
        Map<String, String> result = new HashMap<>();
        readField(result, fields, TIME_ZONE, "timeZoneId", () -> TimeZone.getDefault().getID());
        readLocale(result, context, fields);
        readTelephony(result, context, fields);
        readField(result, fields, VPN, "vpnActive", () -> readVpn(context));
        return new JSONObject(result).toString();
    }

    /** 查询传入的单个包名，0 表示未安装或当前应用不可见，-1 表示查询失败。 */
    @SuppressWarnings("deprecation")
    public static int queryPackage(Context context, String packageName) {
        if (context == null || packageName == null || packageName.isEmpty()) return -1;
        try {
            context.getPackageManager().getPackageInfo(packageName, 0);
            return 1;
        } catch (PackageManager.NameNotFoundException ignored) {
            return 0;
        } catch (RuntimeException ignored) {
            return -1;
        }
    }
}
