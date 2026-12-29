package com.angel.protocolo

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.Settings
import android.widget.Toast
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL

/**
 * Actualizaciones OTA desde GitHub Releases.
 * GitHub Actions publica cada versión como «vX.Y» con el APK adjunto; la app lo compara
 * con su propia versión y, si hay una más nueva, lo descarga e instala.
 */
object Actualizar {
    data class Nueva(val version: String, val urlApk: String, val notas: String, val tamano: Long)

    /** owner/repo con el que se compiló (lo pone GitHub Actions). Vacío = sin actualizaciones. */
    val repo: String get() = BuildConfig.REPO_GITHUB
    val activo: Boolean get() = repo.contains("/")

    private fun numeros(v: String) = v.trim().removePrefix("v").removePrefix("V")
        .split(".").map { it.takeWhile(Char::isDigit).toIntOrNull() ?: 0 }

    fun esMasNueva(remota: String, local: String): Boolean {
        val a = numeros(remota); val b = numeros(local)
        for (i in 0 until maxOf(a.size, b.size)) {
            val x = a.getOrElse(i) { 0 }; val y = b.getOrElse(i) { 0 }
            if (x != y) return x > y
        }
        return false
    }

    /** null = ya está al día (o no hay internet). Lanza excepción solo si se pide con [avisarErrores]. */
    suspend fun buscar(avisarErrores: Boolean = false): Nueva? = withContext(Dispatchers.IO) {
        if (!activo) return@withContext null
        try {
            val con = URL("https://api.github.com/repos/$repo/releases/latest").openConnection() as HttpURLConnection
            con.connectTimeout = 8000; con.readTimeout = 8000
            con.setRequestProperty("Accept", "application/vnd.github+json")
            if (con.responseCode == 404) return@withContext null   // aún no hay ninguna versión publicada
            if (con.responseCode != 200) error("GitHub HTTP ${con.responseCode}")
            val j = JSONObject(con.inputStream.bufferedReader().use { it.readText() })
            val tag = j.optString("tag_name")
            if (!esMasNueva(tag, BuildConfig.VERSION_NAME)) return@withContext null
            val assets = j.optJSONArray("assets") ?: return@withContext null
            for (k in 0 until assets.length()) {
                val a = assets.getJSONObject(k)
                if (a.optString("name").endsWith(".apk"))
                    return@withContext Nueva(tag.removePrefix("v"), a.getString("browser_download_url"),
                        j.optString("body"), a.optLong("size"))
            }
            null
        } catch (e: Exception) {
            if (avisarErrores) throw e else null
        }
    }

    suspend fun descargar(ctx: Context, n: Nueva, progreso: (Float) -> Unit): File = withContext(Dispatchers.IO) {
        val destino = ctx.cacheDir.resolve("actualizacion.apk")
        var url = URL(n.urlApk)
        var con: HttpURLConnection
        var saltos = 0
        while (true) {   // GitHub redirige al almacenamiento de archivos
            con = url.openConnection() as HttpURLConnection
            con.instanceFollowRedirects = false
            con.connectTimeout = 15000; con.readTimeout = 30000
            val c = con.responseCode
            if (c in 300..399 && saltos++ < 5) { url = URL(url, con.getHeaderField("Location")); continue }
            if (c != 200) error("HTTP $c")
            break
        }
        val total = con.contentLengthLong.takeIf { it > 0 } ?: n.tamano
        con.inputStream.use { ent ->
            destino.outputStream().use { sal ->
                val buf = ByteArray(64 * 1024); var leido = 0L
                while (true) {
                    val r = ent.read(buf); if (r < 0) break
                    sal.write(buf, 0, r); leido += r
                    if (total > 0) withContext(Dispatchers.Main) { progreso(leido.toFloat() / total) }
                }
            }
        }
        destino
    }

    /** false = falta el permiso «Instalar apps desconocidas» (se abre el ajuste para darlo). */
    fun instalar(ctx: Context, apk: File): Boolean {
        if (!ctx.packageManager.canRequestPackageInstalls()) {
            ctx.startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                Uri.parse("package:" + ctx.packageName)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            return false
        }
        ctx.startActivity(Intent(Intent.ACTION_VIEW)
            .setDataAndType(Archivos.uri(ctx, apk), "application/vnd.android.package-archive")
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK))
        return true
    }
}

/** Diálogo «Hay una versión nueva»: descarga con barra de progreso e instala. */
@Composable
fun DialogoActualizacion(n: Actualizar.Nueva, onCerrar: () -> Unit) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    var progreso by remember { mutableStateOf<Float?>(null) }
    var apk by remember { mutableStateOf<File?>(null) }
    var error by remember { mutableStateOf<String?>(null) }

    fun instalar(f: File) {
        if (!Actualizar.instalar(ctx, f))
            Toast.makeText(ctx, t("Activa «Permitir de esta fuente» y regresa para instalar.",
                "Turn on «Allow from this source» and come back to install."), Toast.LENGTH_LONG).show()
    }

    AlertDialog(
        onDismissRequest = { if (progreso == null || apk != null) onCerrar() },
        title = { Text(t("Nueva versión v${n.version}", "New version v${n.version}")) },
        text = {
            Column(Modifier.heightIn(max = 360.dp).verticalScroll(rememberScrollState())) {
                Text(t("Tienes la v${BuildConfig.VERSION_NAME}. La actualización conserva tus fotos, pruebas y ajustes.",
                    "You have v${BuildConfig.VERSION_NAME}. The update keeps your photos, tests and settings."))
                if (n.notas.isNotBlank()) {
                    Text(t("Cambios:", "Changes:"), fontSize = 13.sp, modifier = Modifier.padding(top = 10.dp))
                    Text(n.notas.take(1500), fontSize = 13.sp)
                }
                progreso?.let {
                    LinearProgressIndicator(progress = { it }, modifier = Modifier.fillMaxWidth().padding(top = 12.dp))
                    Text(if (apk != null) t("Descargada.", "Downloaded.") else t("Descargando… ${(it * 100).toInt()} %", "Downloading… ${(it * 100).toInt()} %"),
                        fontSize = 13.sp)
                }
                error?.let { Text(it, color = MaterialTheme.colorScheme.error, fontSize = 13.sp) }
            }
        },
        confirmButton = {
            val f = apk
            if (f != null) TextButton(onClick = { instalar(f) }) { Text(t("Instalar", "Install")) }
            else TextButton(enabled = progreso == null, onClick = {
                error = null; progreso = 0f
                scope.launch {
                    try {
                        val d = Actualizar.descargar(ctx, n) { progreso = it }
                        progreso = 1f; apk = d; instalar(d)
                    } catch (e: Exception) {
                        progreso = null
                        error = t("No se pudo descargar: ", "Could not download: ") + (e.message ?: e.javaClass.simpleName)
                    }
                }
            }) { Text(t("Actualizar", "Update")) }
        },
        dismissButton = {
            if (progreso == null || apk != null) TextButton(onClick = onCerrar) { Text(t("Después", "Later")) }
        }
    )
}
