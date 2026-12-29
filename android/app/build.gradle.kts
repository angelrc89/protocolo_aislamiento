import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
    id("com.chaquo.python")
}

// La versión sale de llenar_protocolo.py (VERSION = "1.1"): la misma en Windows y Android.
val nucleo = rootProject.file("../llenar_protocolo.py")
val versionApp: String = Regex("""VERSION = "([0-9.]+)"""").find(nucleo.readText())?.groupValues?.get(1) ?: "1.0"
val codigoVersion: Int = versionApp.split(".").let { (it[0].toInt() * 100) + (it.getOrNull(1)?.toInt() ?: 0) }

// Repositorio de GitHub para las actualizaciones OTA (GitHub Actions lo pone solo).
val repoGithub: String = System.getenv("GITHUB_REPOSITORY")
    ?: (project.findProperty("repoGithub") as String?) ?: ""

// Llave de firma fija: la MISMA en GitHub y en la PC, si no Android no deja instalar encima.
// GitHub: secretos KEYSTORE_BASE64/KEYSTORE_PASSWORD/KEY_ALIAS/KEY_PASSWORD.
// PC (opcional): android/keystore.properties con storeFile, storePassword, keyAlias, keyPassword.
val firmaLocal = Properties().apply {
    rootProject.file("keystore.properties").takeIf { it.exists() }?.inputStream()?.use { load(it) }
}
val archivoLlave: File? = (System.getenv("KEYSTORE_FILE") ?: firmaLocal.getProperty("storeFile"))
    ?.let { rootProject.file(it) }?.takeIf { it.exists() }

android {
    namespace = "com.angel.protocolo"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.angel.protocolo"
        minSdk = 29
        targetSdk = 35
        versionCode = codigoVersion
        versionName = versionApp
        buildConfigField("String", "REPO_GITHUB", "\"$repoGithub\"")
        ndk {
            abiFilters += listOf("arm64-v8a", "x86_64")
        }
    }

    signingConfigs {
        if (archivoLlave != null) create("ota") {
            storeFile = archivoLlave
            storePassword = System.getenv("KEYSTORE_PASSWORD") ?: firmaLocal.getProperty("storePassword")
            keyAlias = System.getenv("KEY_ALIAS") ?: firmaLocal.getProperty("keyAlias")
            keyPassword = System.getenv("KEY_PASSWORD") ?: firmaLocal.getProperty("keyPassword")
        }
    }

    buildTypes {
        val firma = signingConfigs.findByName("ota") ?: signingConfigs.getByName("debug")
        debug { signingConfig = firma }
        release {
            isMinifyEnabled = false
            signingConfig = firma
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
    buildFeatures {
        compose = true
        buildConfig = true
    }
}

chaquopy {
    defaultConfig {
        version = "3.11"
        pip {
            install("pypdf")
            install("pillow")
            install("numpy")
        }
    }
    sourceSets {
        getByName("main") {
            srcDir("src/main/python")
            srcDir("build/pycore")
        }
    }
}

// El núcleo de Python y la plantilla son los MISMOS archivos que usa la versión de Windows.
val copiarNucleo by tasks.registering(Copy::class) {
    from(rootProject.file("../llenar_protocolo.py"), rootProject.file("../plantilla.pdf"))
    into(layout.projectDirectory.dir("build/pycore"))
}
tasks.named("preBuild") { dependsOn(copiarNucleo) }
// Las tareas de Python de Chaquopy leen build/pycore: deben correr después de copiarlo
tasks.configureEach {
    if (name != "copiarNucleo" && name.contains("Python")) dependsOn(copiarNucleo)
}

dependencies {
    val composeBom = platform("androidx.compose:compose-bom:2024.10.01")
    implementation(composeBom)
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.activity:activity-compose:1.9.3")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.8.7")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.foundation:foundation")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-core")
    implementation("androidx.exifinterface:exifinterface:1.3.7")
}
