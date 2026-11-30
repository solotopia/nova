package com.solotopia.nova.admob;

import android.os.Bundle;
import android.os.Parcel;
import android.os.Parcelable;
import androidx.annotation.Keep;
import com.google.android.gms.ads.AdValue;
import com.google.android.gms.ads.AdapterResponseInfo;
import com.google.android.gms.ads.FullScreenContentCallback;
import com.google.android.gms.ads.OnPaidEventListener;
import com.google.android.gms.ads.ResponseInfo;
import com.google.android.gms.ads.appopen.AppOpenAd;
import com.google.android.gms.ads.interstitial.InterstitialAd;
import com.google.android.gms.ads.rewarded.RewardedAd;
import com.google.android.gms.common.internal.safeparcel.SafeParcelReader;
import java.lang.reflect.Field;
import java.lang.reflect.Modifier;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.IdentityHashMap;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.concurrent.atomic.AtomicReference;

/** 从本次 AdMob 加载对象读取胜出广告源的 USD 微单位金额。 */
@Keep
public final class AdMobLoadedValueProbe {
    private static final int MAX_MILLIS = 120;
    private static final int MAX_NODES = 180;
    private static final int MAX_TRACKED_NODES = 600;
    private static final int MAX_DEPTH = 12;
    private static final int MAX_FIELDS = 64;
    private static final int MAX_ITEMS = 24;
    private static final int MAX_SOURCE_LINES = 8;
    private static final int MAX_EARLY_AMOUNTS = 4;
    private static final int MAX_PARCELS = 16;
    private static final int MAX_PARCEL_FIELDS = 32;
    private static final int MAX_PARCEL_BYTES = 64 * 1024;
    private static final String AMOUNT_TYPE = "com.google.android.gms.ads.internal.client.zzt";
    private static final String TRANSACTION_TYPE = "com.google.android.gms.ads.nonagon.transaction.a";
    private static final String LOCAL_TRANSACTION_TYPE = "com.google.android.gms.internal.ads.zzflq";
    private static final String INTERSTITIAL_HINT = "ad.interstitialAd.zzc<base>.zza.a.b.d.d";

    private final long started = System.nanoTime();
    private final String sourceId;
    private final boolean priceOnly;
    private Long loadedMicros;
    private boolean conflictingAmounts;
    private boolean matchedTransaction;
    private String adEventValueState = "unobserved";
    private final IdentityHashMap<Object, Boolean> priceParcels = new IdentityHashMap<>();
    private final ArrayDeque<Node> pending = new ArrayDeque<>();
    private final IdentityHashMap<Object, Node> discovered = new IdentityHashMap<>();
    private final ArrayList<Amount> amounts = new ArrayList<>();
    private final StringBuilder report = new StringBuilder();
    private int nodes;
    private int sourceMatches;
    private int earlyAmounts;
    private int parcelAttempts;
    private int parcelRejected;
    private int errors;
    private boolean timeLimit;
    private boolean truncated;

    private AdMobLoadedValueProbe(String sourceId, boolean priceOnly) {
        this.sourceId = sourceId;
        this.priceOnly = priceOnly;
    }

    /** 本次广告的单次展示微美元金额，-1 表示未知，0 是有效价格。 */
    @Keep
    public static final class LoadedPrice {
        public final long valueMicros;
        public final String unavailableReason;

        private LoadedPrice(long valueMicros, String unavailableReason) {
            this.valueMicros = valueMicros;
            this.unavailableReason = unavailableReason;
        }
    }

    /** 读取 Google onAdLoaded 交付对象的 USD eCPM，未知返回 null。 */
    @Keep
    public static Double getLoadedEcpmUsd(Object adObj) {
        long micros = readLoadedPrice(adObj).valueMicros;
        return micros < 0 ? null : micros / 1_000d;
    }

    /** 保留原有单行诊断接口，复用业务取价结果。 */
    @Keep
    public static String inspectLoadedPrice(Object unityAd) {
        LoadedPrice result = readLoadedPrice(unityAd);
        if (result.valueMicros < 0) return "AD_OBJ_PRICE status=unavailable reason=" + result.unavailableReason;
        return "AD_OBJ_PRICE status=found currency=USD valueMicros=" + result.valueMicros
                + " ecpmUSD=" + result.valueMicros / 1_000d;
    }

    /** 从当前 Unity 包装或 Google 原生广告读取整数金额，保留缺价原因供调试。 */
    @Keep
    public static LoadedPrice readLoadedPrice(Object unityAd) {
        try {
            if (unityAd == null) return new LoadedPrice(-1L, "missingNativeAd");
            Object adObj;
            switch (unityAd.getClass().getName()) {
                case "com.google.unity.ads.Interstitial": adObj = readField(unityAd, "interstitialAd"); break;
                case "com.google.unity.ads.UnityRewardedAd": adObj = readField(unityAd, "rewardedAd"); break;
                case "com.google.unity.ads.UnityAppOpenAd": adObj = readField(unityAd, "appOpenAd"); break;
                default: adObj = unityAd; break;
            }
            if (adObj == null) return new LoadedPrice(-1L, "missingNativeAd");
            AdMobLoadedValueProbe probe = readLoadedObject(adObj);
            if (probe.loadedMicros != null && !probe.conflictingAmounts) {
                return new LoadedPrice(probe.loadedMicros, null);
            }
            String reason;
            if (probe.sourceId == null) reason = "missingLoadedSource";
            else if (probe.conflictingAmounts) reason = "conflictingAmounts";
            else if (probe.matchedTransaction) reason = "noRecognizedLocalAmount";
            else if (probe.truncated) reason = "searchLimit";
            else reason = "noLocalAmount";
            return new LoadedPrice(-1L, reason + " winnerTransaction=" + (probe.matchedTransaction ? "matched" : "unobserved")
                    + " adEventValue=" + probe.adEventValueState + " searchTruncated=" + probe.truncated);
        } catch (ReflectiveOperationException | RuntimeException | LinkageError unavailable) {
            return new LoadedPrice(-1L, unavailable.getClass().getSimpleName());
        }
    }

    /** adObj 是本次 Google 加载成功回调保存的实例，胜出源也取自这个实例。 */
    private static AdMobLoadedValueProbe readLoadedObject(Object adObj) {
        ResponseInfo response = null;
        if (adObj instanceof InterstitialAd) response = ((InterstitialAd) adObj).getResponseInfo();
        else if (adObj instanceof RewardedAd) response = ((RewardedAd) adObj).getResponseInfo();
        else if (adObj instanceof AppOpenAd) response = ((AppOpenAd) adObj).getResponseInfo();
        AdapterResponseInfo winner = response == null ? null : response.getLoadedAdapterResponseInfo();
        String source = winner == null ? null : winner.getAdSourceId();
        AdMobLoadedValueProbe probe = new AdMobLoadedValueProbe(source == null || source.isEmpty() ? null : source, true);
        if (probe.sourceId != null && (!(adObj instanceof InterstitialAd) || !probe.readCurrentInterstitial(adObj))) {
            probe.scan(adObj);
        }
        return probe;
    }

    private static Object readField(Object owner, String name) throws ReflectiveOperationException {
        Field field = owner.getClass().getDeclaredField(name);
        field.setAccessible(true);
        return field.get(owner);
    }

    /** 优先从实测插屏的字段路径找到本次交易，再核对类型和胜出源。 */
    private boolean readCurrentInterstitial(Object adObj) {
        try {
            Object bridge = readField(adObj, "zzc");
            if (bridge == null || bridge.getClass().getSuperclass() == null) return false;
            Field ref = bridge.getClass().getSuperclass().getDeclaredField("zza");
            ref.setAccessible(true);
            Object transaction = ref.get(bridge);
            for (String field : new String[] {"a", "b", "d", "d"}) {
                if (transaction == null || !isSdkType(transaction.getClass())) return false;
                transaction = readField(transaction, field);
            }
            if (transaction == null) return false;
            readLoadedTransaction(new Node(transaction, INTERSTITIAL_HINT, 6));
            return loadedMicros != null && !conflictingAmounts;
        } catch (ReflectiveOperationException | RuntimeException | LinkageError unavailable) {
            return false;
        }
    }

    /**
     * 检查当前加载成功的广告对象并返回按换行分隔的诊断。
     * @param ad 官方 Unity Android 广告包装对象
     * @param loadedSourceId 官方加载响应的广告源 ID，可为空
     * @return 仅包含本次探测结果的有限诊断行
     */
    @Keep
    public static String inspect(Object ad, String loadedSourceId) {
        AdMobLoadedValueProbe probe = new AdMobLoadedValueProbe(validatedSource(loadedSourceId), false);
        probe.emit("LOADED_SOURCE adSourceId=" + (probe.sourceId == null ? "<missing-or-redacted>" : probe.sourceId));
        try {
            probe.scan(ad);
        } catch (RuntimeException | LinkageError failure) {
            probe.errors++;
            probe.truncated = true;
        }
        return probe.finish();
    }

    /** 仅保留非空且不超过 64 位的纯数字广告源 ID。 */
    private static String validatedSource(String value) {
        if (value == null || value.isEmpty() || value.length() > 64) return null;
        for (int i = 0; i < value.length(); i++) {
            char digit = value.charAt(i);
            if (digit < '0' || digit > '9') return null;
        }
        return value;
    }

    /** 判断 Java SDK 类型是否可读取实例字段。 */
    private static boolean isSdkType(Class<?> type) {
        String name = type.getName();
        return name.startsWith("com.google.android.gms.") || name.startsWith("com.google.unity.ads.");
    }

    /** 仅展开放行的固定容器类型，避免调用未知实现的容器方法。 */
    private static boolean isContainerType(Class<?> type) {
        return type == Bundle.class || type == AtomicReference.class || type == ArrayList.class
                || type == HashMap.class || type == LinkedHashMap.class
                || (type.isArray() && !type.getComponentType().isPrimitive());
    }

    /** 在读取节点、字段和 Parcel 字段之间检查时间预算。 */
    private boolean hasTime() {
        if (System.nanoTime() - started < MAX_MILLIS * 1_000_000L) return true;
        timeLimit = true;
        truncated = true;
        return false;
    }

    /** 按待查顺序逐节点展开，单个对象读取失败后继续剩余分支。 */
    private void scan(Object root) {
        enqueue(root, null, priceOnly && root instanceof InterstitialAd ? "ad.interstitialAd" : "ad");
        while (!pending.isEmpty() && nodes < MAX_NODES && hasTime()) {
            Node node = pending.removeFirst();
            node.visited = true;
            nodes++;
            try {
                if (isSdkType(node.value.getClass())) {
                    if (priceOnly && !readLoadedTransaction(node)) continue;
                    readFields(node);
                    if (priceOnly && node.sourcePath != null) {
                        for (Node child : node.children) {
                            if (!hasTime()) break;
                            readOwnedAmount(child, false);
                        }
                    }
                } else {
                    readContainer(node);
                }
            } catch (RuntimeException | LinkageError failure) {
                errors++;
            }

            if (node.sourcePath != null) {
                for (Node parent : node.parents) {
                    if (!hasTime()) break;
                    prioritizeChildren(parent);
                }
                prioritizeChildren(node);
            } else {
                for (Node child : node.children) {
                    if (child.sourcePath == null) continue;
                    prioritizeChildren(node);
                    break;
                }
            }
            if (node.hintChild != null) prioritize(node.hintChild);
            if (!priceOnly && node.value instanceof Parcelable && isSdkType(node.value.getClass())
                    && (node.containsUsd || node.value.getClass().getName().equals(AMOUNT_TYPE))) {
                Amount amount = readAmount(node);
                if (amount != null) amounts.add(amount);
            }
        }
        truncated |= !pending.isEmpty();
    }

    /** 先读取当前节点的实例字段，扫描字符串并记录对象引用。 */
    private void readFields(Node node) {
        int count = 0;
        String path = node.path;
        for (Class<?> type = node.value.getClass(); type != null && isSdkType(type); type = type.getSuperclass()) {
            if (!hasTime()) return;
            for (Field field : type.getDeclaredFields()) {
                if (Modifier.isStatic(field.getModifiers())) continue;
                if (count == MAX_FIELDS) {
                    truncated = true;
                    return;
                }
                if (!hasTime()) return;
                count++;
                try {
                    field.setAccessible(true);
                    readValue(node, field.get(node.value), path + "." + field.getName());
                } catch (IllegalAccessException | RuntimeException | LinkageError failure) {
                    errors++;
                }
            }
            path += "<base>";
        }
    }

    /** 有界读取放行容器，使用位置编号，省略 Bundle 和 Map 的键。 */
    @SuppressWarnings("deprecation")
    private void readContainer(Node node) {
        Object value = node.value;
        if (value instanceof AtomicReference) {
            readValue(node, ((AtomicReference<?>) value).get(), node.path + ".get");
        } else if (value instanceof Bundle) {
            Bundle bundle = (Bundle) value;
            int index = 0;
            for (String key : bundle.keySet()) {
                if (!allowItem(index)) break;
                readValue(node, bundle.get(key), node.path + "[" + index++ + "]");
            }
        } else if (value instanceof Object[]) {
            Object[] items = (Object[]) value;
            for (int i = 0; i < items.length && allowItem(i); i++) {
                readValue(node, items[i], node.path + "[" + i + "]");
            }
        } else {
            Iterable<?> items = value instanceof Map ? ((Map<?, ?>) value).values() : (ArrayList<?>) value;
            int index = 0;
            for (Object item : items) {
                if (!allowItem(index)) break;
                readValue(node, item, node.path + "[" + index++ + "]");
            }
        }
    }

    /** 限制同一容器可读取的条目数量。 */
    private boolean allowItem(int index) {
        if (index < MAX_ITEMS) return hasTime();
        truncated = true;
        return false;
    }

    /** 检查当前标量的币种和广告源信号，并安排可继续检查的对象。 */
    private void readValue(Node owner, Object value, String path) {
        if (value instanceof String) {
            owner.containsUsd |= "USD".equalsIgnoreCase((String) value);
            if (sourceId != null && sourceId.equals(value)) {
                if (owner.sourcePath == null) owner.sourcePath = path;
                sourceMatches++;
                if (!priceOnly && sourceMatches <= MAX_SOURCE_LINES) {
                    emit("SOURCE_ID_MATCH " + displayPath(path) + " owner=" + owner.value.getClass().getName());
                }
            }
            return;
        }
        enqueue(value, owner, path);
    }

    /** 检查路径是否到达已实测插屏路径中的完整字段或继承层。 */
    private static boolean matchesInterstitialHint(String path) {
        if (!INTERSTITIAL_HINT.startsWith(path)) return false;
        return path.length() == INTERSTITIAL_HINT.length()
                || INTERSTITIAL_HINT.charAt(path.length()) == '.'
                || INTERSTITIAL_HINT.startsWith("<base>", path.length());
    }

    /** 按对象身份去重，保留已发现的直接引用关系，按线索安排扫描优先级。 */
    private void enqueue(Object value, Node parent, String path) {
        if (value == null) return;
        Class<?> type = value.getClass();
        if (priceOnly && parent != null && (value instanceof InterstitialAd || value instanceof RewardedAd
                || value instanceof AppOpenAd || value instanceof ResponseInfo || value instanceof AdapterResponseInfo
                || value instanceof OnPaidEventListener || value instanceof FullScreenContentCallback
                || type.getName().startsWith("com.google.unity.ads."))) return;
        if (!isSdkType(type) && !isContainerType(type)) return;

        Node node = discovered.get(value);
        int depth = parent == null ? 0 : parent.depth + 1;
        boolean hinted = matchesInterstitialHint(path);
        if (node == null) {
            if (depth > MAX_DEPTH || discovered.size() == MAX_TRACKED_NODES) {
                truncated = true;
                return;
            }
            node = new Node(value, path, depth);
            discovered.put(value, node);
            if (TRANSACTION_TYPE.equals(type.getName()) || (priceOnly && LOCAL_TRANSACTION_TYPE.equals(type.getName()))) {
                pending.addFirst(node);
            } else if (earlyAmounts < MAX_EARLY_AMOUNTS && AMOUNT_TYPE.equals(type.getName())) {
                earlyAmounts++;
                pending.addFirst(node);
            } else {
                pending.addLast(node);
            }
        }
        if (parent == null || parent == node) return;
        if (!parent.children.contains(node)) {
            parent.children.add(node);
            node.parents.add(parent);
        }
        if (hinted && !node.visited) {
            node.path = path;
            node.depth = depth;
            parent.hintChild = node;
        }
    }

    /** 将已入队且尚未展开的对象移到队首。 */
    private void prioritize(Node node) {
        if (!node.visited && pending.remove(node)) pending.addFirst(node);
    }

    /** 将同一对象的待查引用提前，保留原路径和已检查结果。 */
    private void prioritizeChildren(Node owner) {
        for (int i = owner.children.size() - 1; i >= 0 && hasTime(); i--) {
            prioritize(owner.children.get(i));
        }
    }

    /** 检查交易所属广告源，读取该交易的 ad_event_value 和直接持有的金额对象。 */
    private boolean readLoadedTransaction(Node owner) {
        String name = owner.value.getClass().getName();
        boolean local = LOCAL_TRANSACTION_TYPE.equals(name);
        if (!local && !TRANSACTION_TYPE.equals(name)) return true;
        try {
            String sourceField = local ? "zzG" : "G";
            if (!sourceId.equals(readField(owner.value, sourceField))) return false;
            owner.sourcePath = owner.path + "." + sourceField;
            matchedTransaction = true;
            String field = local ? "zzae" : "ae";
            try {
                Object value = readField(owner.value, field);
                if (value != null) {
                    adEventValueState = "present";
                    readOwnedAmount(new Node(value, owner.path + "." + field, owner.depth + 1), true);
                } else if (!"present".equals(adEventValueState)) {
                    adEventValueState = "null";
                }
            } catch (NoSuchFieldException missing) {
                if ("unobserved".equals(adEventValueState)) adEventValueState = "fieldMissing";
            }
            // 此交易有上百个字段。只取金额对象或 Parcelable，原始数字和毫秒时间戳不会占用候选名额。
            for (Field candidate : owner.value.getClass().getDeclaredFields()) {
                if (!hasTime()) return true;
                Class<?> type = candidate.getType();
                if (Modifier.isStatic(candidate.getModifiers()) || candidate.getName().equals(field)
                        || (!AdValue.class.isAssignableFrom(type) && !Parcelable.class.isAssignableFrom(type))) continue;
                candidate.setAccessible(true);
                Object amount = candidate.get(owner.value);
                if (amount != null && isSdkType(amount.getClass())) {
                    readOwnedAmount(new Node(amount, owner.path + "." + candidate.getName(), owner.depth + 1), false);
                }
            }
            return true;
        } catch (ReflectiveOperationException | RuntimeException | LinkageError failure) {
            errors++;
            return owner.sourcePath != null;
        }
    }

    /** 只采纳源对象直接持有的、有已知微单位语义的金额。混淆的动态交易金额核对 Parcel 字段编号。 */
    private void readOwnedAmount(Node node, boolean transactionValue) {
        Object value = node.value;
        try {
            if (value instanceof AdValue) {
                AdValue amount = (AdValue) value;
                recordMicros(amount.getPrecisionType(), amount.getCurrencyCode(), amount.getValueMicros());
            } else if (AMOUNT_TYPE.equals(value.getClass().getName())) {
                // GMA 25.5.0 的 zza/zzb/zzc/zzd 分别映射 type_num、precision_num、currency、value。
                if (Integer.valueOf(3).equals(readField(value, "zza"))) {
                    recordMicros((Integer) readField(value, "zzb"), (String) readField(value, "zzc"),
                            (Long) readField(value, "zzd"));
                }
            } else if (value instanceof Parcelable && !(value instanceof Bundle)
                    && (transactionValue || hasUsdAmountFields(value)) && priceParcels.put(value, true) == null) {
                Amount amount = readAmount(node);
                if (amount != null && amount.type == 3 && amount.usd) {
                    recordMicros(amount.precision, "USD", amount.micros);
                }
            }
        } catch (ReflectiveOperationException | RuntimeException | LinkageError failure) {
            errors++;
        }
    }

    /** 源对象直接持有的其他混淆类，须同时符合金额字段形状和后续的 SafeParcel 字段协议。 */
    private boolean hasUsdAmountFields(Object value) throws IllegalAccessException {
        Field[] fields = value.getClass().getDeclaredFields();
        if (fields.length > MAX_FIELDS) return false;
        int integers = 0;
        int longs = 0;
        int currencies = 0;
        for (Field field : fields) {
            if (!hasTime()) return false;
            if (Modifier.isStatic(field.getModifiers())) continue;
            if (field.getType() == int.class) integers++;
            else if (field.getType() == long.class) longs++;
            else if (field.getType() == String.class) {
                field.setAccessible(true);
                if (!"USD".equalsIgnoreCase((String) field.get(value))) return false;
                currencies++;
            } else return false;
        }
        return integers == 2 && longs == 1 && currencies == 1;
    }

    private void recordMicros(int precision, String currency, long micros) {
        if (precision < 0 || precision > 3 || !"USD".equalsIgnoreCase(currency) || micros < 0) return;
        if (loadedMicros != null && loadedMicros.longValue() != micros) conflictingAmounts = true;
        else loadedMicros = micros;
    }

    /** 序列化到探针自有的 Parcel，返回通过金额协议校验的候选。 */
    private Amount readAmount(Node node) {
        if (!hasTime()) return null;
        if (parcelAttempts == MAX_PARCELS) {
            truncated = true;
            return null;
        }
        parcelAttempts++;
        try {
            Parcel parcel = Parcel.obtain();
            try {
                ((Parcelable) node.value).writeToParcel(parcel, 0);
                Amount amount = decodeParcel(node, parcel);
                if (amount == null) parcelRejected++;
                return amount;
            } finally {
                parcel.recycle();
            }
        } catch (RuntimeException | LinkageError failure) {
            errors++;
            parcelRejected++;
            return null;
        }
    }

    /** 核对 Parcel 对象和各字段的边界，读取完整且无重复的四项金额字段。 */
    private Amount decodeParcel(Node node, Parcel parcel) {
        int size = parcel.dataSize();
        if (size < 8 || size > MAX_PARCEL_BYTES || !hasTime()) return null;
        parcel.setDataPosition(0);
        int end = SafeParcelReader.validateObjectHeader(parcel);
        if (end < parcel.dataPosition() || end > size) return null;
        int mask = 0;
        int type = 0;
        int precision = 0;
        long micros = 0L;
        String currency = null;
        for (int fields = 0; parcel.dataPosition() < end; fields++) {
            if (fields == MAX_PARCEL_FIELDS || !hasTime() || end - parcel.dataPosition() < 4) return null;
            int header = SafeParcelReader.readHeader(parcel);
            int headerEnd = parcel.dataPosition();
            if ((header >>> 16) == 0xffff && end - headerEnd < 4) return null;
            int fieldSize = SafeParcelReader.readSize(parcel, header);
            int start = parcel.dataPosition();
            if (fieldSize < 0 || fieldSize > end - start) return null;
            parcel.setDataPosition(headerEnd);

            int id = SafeParcelReader.getFieldId(header);
            if (id >= 1 && id <= 4) {
                int flag = 1 << (id - 1);
                if ((mask & flag) != 0) return null;
                mask |= flag;
            }
            switch (id) {
                case 1: type = SafeParcelReader.readInt(parcel, header); break;
                case 2: precision = SafeParcelReader.readInt(parcel, header); break;
                case 3: currency = SafeParcelReader.createString(parcel, header); break;
                case 4: micros = SafeParcelReader.readLong(parcel, header); break;
                default: SafeParcelReader.skipUnknownField(parcel, header); break;
            }
            if (parcel.dataPosition() != start + fieldSize) return null;
        }
        if (mask != 15 || parcel.dataPosition() != end || micros < 0) return null;
        return new Amount(node, type, precision, "USD".equalsIgnoreCase(currency), micros);
    }

    /** 从对象的已记录引用关系中寻找源 ID，保留来源字段的实际访问路径。 */
    private static String sourceEvidence(Node node) {
        if (node.sourcePath != null) return formatEvidence("sameObject", node.sourcePath);
        for (Node parent : node.parents) {
            if (parent.sourcePath != null) return formatEvidence("parentObject", parent.sourcePath);
        }
        for (Node parent : node.parents) {
            for (Node sibling : parent.children) {
                if (sibling.sourcePath != null) return formatEvidence("siblingObject", sibling.sourcePath);
            }
        }
        return "idMatchScope=none";
    }

    /** 组合源 ID 的邻近关系和命中字段的日志。 */
    private static String formatEvidence(String scope, String path) {
        return "idMatchScope=" + scope + ", sourceEvidencePath=" + displayPath(path);
    }

    /** 返回适合日志的对象路径，保留入口和末端字段名。 */
    private static String displayPath(String path) {
        if (path.length() <= 480) return path;
        return path.substring(0, 120) + "..." + path.substring(path.length() - 357);
    }

    /** 追加单行诊断，输出数量由源 ID 和 Parcel 的独立上限控制。 */
    private void emit(String line) {
        if (report.length() != 0) report.append('\n');
        report.append(line);
    }

    /** 输出金额和完成统计，源 ID 邻近关系只作为未验证的线索。 */
    private String finish() {
        for (Amount amount : amounts) {
            String path = displayPath(amount.node.path);
            emit("AMOUNT_CANDIDATE " + path + ": type=" + amount.type + ", precision=" + amount.precision
                    + ", currency=" + (amount.usd ? "USD" : "<other-or-missing>") + ", valueMicros=" + amount.micros
                    + ", " + sourceEvidence(amount.node) + ", sourceAssociation=unverified");
            if (amount.usd) {
                emit("PRICE_DIAGNOSTIC " + path + ": singleImpressionUSD=" + amount.micros / 1_000_000d
                        + ", ecpmUSD=" + amount.micros / 1_000d + ", sourceAssociation=unverified");
            }
        }
        emit("END nodes=" + nodes + ", sourceMatches=" + sourceMatches + ", parcelAttempts=" + parcelAttempts
                + ", parcelRejected=" + parcelRejected + ", candidates=" + amounts.size() + ", errors=" + errors
                + ", elapsedMs=" + (System.nanoTime() - started) / 1_000_000L
                + ", timeLimit=" + timeLimit + ", truncated=" + truncated);
        return report.toString();
    }

    /** 按身份去重的对象节点及其已发现引用。 */
    private static final class Node {
        final Object value;
        String path;
        int depth;
        final ArrayList<Node> parents = new ArrayList<>();
        final ArrayList<Node> children = new ArrayList<>();
        Node hintChild;
        boolean visited;
        String sourcePath;
        boolean containsUsd;

        /** 保存首次发现时从广告对象到本节点的路径。 */
        Node(Object value, String path, int depth) {
            this.value = value;
            this.path = path;
            this.depth = depth;
        }
    }

    /** 已通过字段和边界校验的金额候选。 */
    private static final class Amount {
        final Node node;
        final int type;
        final int precision;
        final boolean usd;
        final long micros;

        /** 保存金额候选及其原始位置。 */
        Amount(Node node, int type, int precision, boolean usd, long micros) {
            this.node = node;
            this.type = type;
            this.precision = precision;
            this.usd = usd;
            this.micros = micros;
        }
    }
}
