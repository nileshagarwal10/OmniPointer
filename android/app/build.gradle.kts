plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "com.omnipointer.app"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.omnipointer.app"
        minSdk = 26
        targetSdk = 36
        versionCode = 10
        versionName = "0.3.5"
    }

    // Two builds of the same app (src/full and src/play hold what differs):
    //  - full: the website's APK and the one the desktop app installs. Also for Fire TV, where it switches its
    //    accessibility service on itself (WRITE_SECURE_SETTINGS, granted over ADB) and runs the TV key helper.
    //  - play: Google Play, for phones and tablets. The user turns the accessibility service on in Settings, after
    //    the in-app disclosure; nothing runs over ADB.
    flavorDimensions += "store"
    productFlavors {
        create("full") {
            dimension = "store"
            isDefault = true
        }
        create("play") {
            dimension = "store"
        }
    }

    // The Google Play upload key, when scripts\build-play.ps1 provides it; the key never goes in the repository.
    val uploadKeystore = System.getenv("OMP_UPLOAD_KEYSTORE")
    signingConfigs {
        if (uploadKeystore != null) {
            create("upload") {
                storeFile = file(uploadKeystore)
                storePassword = System.getenv("OMP_UPLOAD_KEYSTORE_PASSWORD")
                keyAlias = System.getenv("OMP_UPLOAD_KEY_ALIAS") ?: "omnipointer-upload"
                keyPassword = System.getenv("OMP_UPLOAD_KEY_PASSWORD") ?: System.getenv("OMP_UPLOAD_KEYSTORE_PASSWORD")
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            if (uploadKeystore != null) signingConfig = signingConfigs.getByName("upload")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
}

dependencies {
    testImplementation("junit:junit:4.13.2")
}
