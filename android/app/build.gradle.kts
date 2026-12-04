plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("com.chaquo.python")
}

// Release signing comes from the environment (CI secrets); without it the build is debug-signed.
val ks = System.getenv("DOPA_KEYSTORE")
// CI builds the APK with -PdopaAbis=arm64-v8a; the AAB keeps both (Play delivers one ABI per device).
val abis = (findProperty("dopaAbis") as String? ?: "arm64-v8a,x86_64").split(",").map { it.trim() }
// Slim holidays wheel from tools/holidays_android_wheel.py when built; else the full package from PyPI.
val holidaysWheel = file("wheels").listFiles { f -> f.name.startsWith("holidays-") && f.name.endsWith(".whl") }
    ?.singleOrNull()?.absolutePath

android {
    namespace = "io.github.chaereepark.dopa"
    compileSdk = 36
    defaultConfig {
        applicationId = "io.github.chaereepark.dopa"
        minSdk = 24
        targetSdk = 36
        versionCode = (System.getenv("DOPA_VERSION_CODE") ?: "1").toInt()
        versionName = System.getenv("DOPA_VERSION_NAME") ?: "dev"
        ndk { abiFilters += abis }
    }
    signingConfigs {
        if (ks != null) {
            create("release") {
                storeFile = file(ks)
                storePassword = System.getenv("DOPA_KEYSTORE_PASSWORD")
                keyAlias = System.getenv("DOPA_KEY_ALIAS") ?: "dopa"
                keyPassword = System.getenv("DOPA_KEY_PASSWORD") ?: System.getenv("DOPA_KEYSTORE_PASSWORD")
            }
        }
    }
    buildTypes {
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
            signingConfig = if (ks != null) signingConfigs.getByName("release") else signingConfigs.getByName("debug")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    // Only _sqlite3 loads it, and neither dopa nor its requirements import sqlite3 (1.2 MB per ABI).
    packaging { jniLibs { excludes += "**/libsqlite3_python.so" } }
}

chaquopy {
    defaultConfig {
        version = "3.12"
        pip { install(holidaysWheel ?: "holidays>=0.107") }
    }
    sourceSets {
        getByName("main") { srcDir("../../src") }  // the same dopa package as the desktop app
    }
}
