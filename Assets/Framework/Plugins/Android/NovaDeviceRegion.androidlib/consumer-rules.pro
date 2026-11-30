# Unity 通过 JNI 按名称调用以下入口。
-keep class com.solotopia.nova.nativebridge.NovaDeviceRegionBridge {
    public static java.lang.String read(android.content.Context, int);
    public static int queryPackage(android.content.Context, java.lang.String);
}
