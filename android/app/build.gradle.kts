plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("com.chaquo.python")
}

// Release signing comes from the environment (CI secrets); without it the build is debug-signed.
val ks = System.getenv("DOPA_KEYSTORE")

android {
    namespace = "io.github.chaereepark.dopa"
    compileSdk = 36
    defaultConfig {
        applicationId = "io.github.chaereepark.dopa"
        minSdk = 24
        targetSdk = 36
        versionCode = (System.getenv("DOPA_VERSION_CODE") ?: "1").toInt()
        versionName = System.getenv("DOPA_VERSION_NAME") ?: "dev"
        ndk { abiFilters += listOf("arm64-v8a", "x86_64") }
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
            isMinifyEnabled = false
            signingConfig = if (ks != null) signingConfigs.getByName("release") else signingConfigs.getByName("debug")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
}

chaquopy {
    defaultConfig {
        version = "3.12"
        pip { install("holidays>=0.107") }
    }
    sourceSets {
        getByName("main") { srcDir("../../src") }  // the same dopa package as the desktop app
    }
}
