# Chaquopy: native code and Python reach these by JNI / reflection.
-keep class com.chaquo.python.** { *; }
-dontwarn com.chaquo.python.**
# WebView bridges (none today): R8 would strip or rename them.
-keepclassmembers class * {
    @android.webkit.JavascriptInterface <methods>;
}
