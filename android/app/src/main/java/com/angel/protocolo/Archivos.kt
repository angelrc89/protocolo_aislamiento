package com.angel.protocolo

import android.content.ActivityNotFoundException
import android.content.ClipData
import android.content.ClipboardManager
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Matrix
import android.net.Uri
import android.os.Environment
import android.provider.MediaStore
import android.provider.OpenableColumns
import androidx.core.content.FileProvider
import androidx.exifinterface.media.ExifInterface
import java.io.File

/** Fotos, miniaturas, portapapeles, compartir y guardar PDFs. */
object Archivos {
    private val patron = Regex("""(?i)(?<![a-z0-9])u[\s_-]?(\d{1,2})(?!\d)""")

    fun carpetaFotos(ctx: Context): File = ctx.filesDir.resolve("fotos").apply { mkdirs() }
    fun carpetaPdf(ctx: Context): File = ctx.filesDir.resolve("pdf").apply { mkdirs() }

    fun fotos(ctx: Context): List<File> =
        carpetaFotos(ctx).listFiles { f -> f.isFile && !f.name.startsWith("tmp_") }
            ?.sortedWith(compareBy({ unidadDe(it.name) }, { it.name.lowercase() })) ?: emptyList()

    fun unidadDe(nombre: String): String = patron.find(nombre)?.groupValues?.get(1)?.padStart(2, '0') ?: "99"

    fun uri(ctx: Context, f: File): Uri = FileProvider.getUriForFile(ctx, ctx.packageName + ".archivos", f)

    fun archivoTemporalCamara(ctx: Context): File = carpetaFotos(ctx).resolve("tmp_camara.jpg")

    /** Nombre libre UXX_testY(.jpg); si ya existe se agrega _b, _c… */
    fun nombreLibre(ctx: Context, unidad: String, pagina: Int): File {
        val base = "U${unidad}_test$pagina"
        var f = carpetaFotos(ctx).resolve("$base.jpg")
        var letra = 'b'
        while (f.exists()) {
            f = carpetaFotos(ctx).resolve("${base}_$letra.jpg"); letra++
        }
        return f
    }

    fun nombreMostrado(ctx: Context, uri: Uri): String {
        ctx.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
            if (c.moveToFirst()) return c.getString(0) ?: ""
        }
        return uri.lastPathSegment ?: "photo.jpg"
    }

    fun copiarDesde(ctx: Context, uri: Uri, destino: File) {
        ctx.contentResolver.openInputStream(uri)!!.use { entrada ->
            destino.outputStream().use { entrada.copyTo(it) }
        }
    }

    /** Miniatura derecha (respeta la rotación EXIF de la cámara). */
    fun miniatura(f: File, lado: Int = 360): Bitmap? = try {
        val op = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeFile(f.absolutePath, op)
        var muestra = 1
        while (op.outWidth / (muestra * 2) >= lado && op.outHeight / (muestra * 2) >= lado) muestra *= 2
        val bmp = BitmapFactory.decodeFile(f.absolutePath, BitmapFactory.Options().apply { inSampleSize = muestra })
        val giro = when (ExifInterface(f.absolutePath).getAttributeInt(
            ExifInterface.TAG_ORIENTATION, ExifInterface.ORIENTATION_NORMAL)) {
            ExifInterface.ORIENTATION_ROTATE_90 -> 90f
            ExifInterface.ORIENTATION_ROTATE_180 -> 180f
            ExifInterface.ORIENTATION_ROTATE_270 -> 270f
            else -> 0f
        }
        if (bmp != null && giro != 0f)
            Bitmap.createBitmap(bmp, 0, 0, bmp.width, bmp.height, Matrix().apply { postRotate(giro) }, true)
        else bmp
    } catch (e: Exception) {
        null
    }

    fun copiarTexto(ctx: Context, etiqueta: String, texto: String) {
        val cm = ctx.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        cm.setPrimaryClip(ClipData.newPlainText(etiqueta, texto))
    }

    fun leerPortapapeles(ctx: Context): String {
        val cm = ctx.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        val clip = cm.primaryClip ?: return ""
        if (clip.itemCount == 0) return ""
        return clip.getItemAt(0).coerceToText(ctx)?.toString() ?: ""
    }

    /** Manda las fotos (y las instrucciones) a la app de Claude; si no está, deja elegir. */
    fun enviarAClaude(ctx: Context, copias: List<File>, instrucciones: String) {
        val uris = ArrayList(copias.map { uri(ctx, it) })
        val intent = Intent(Intent.ACTION_SEND_MULTIPLE).apply {
            type = "image/jpeg"
            putParcelableArrayListExtra(Intent.EXTRA_STREAM, uris)
            putExtra(Intent.EXTRA_TEXT, instrucciones)
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            clipData = ClipData.newRawUri("", uris.first()).apply { uris.drop(1).forEach { addItem(ClipData.Item(it)) } }
        }
        try {
            ctx.startActivity(Intent(intent).setPackage("com.anthropic.claude").addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        } catch (e: ActivityNotFoundException) {
            ctx.startActivity(Intent.createChooser(intent, t("Enviar las fotos a Claude", "Send the photos to Claude")).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        }
    }

    /** Guarda una copia en Descargas/Protocolos (visible en «Archivos» del teléfono). */
    fun guardarEnDescargas(ctx: Context, pdf: File): Boolean = try {
        val carpeta = Environment.DIRECTORY_DOWNLOADS + "/Protocolos/"
        val cr = ctx.contentResolver
        val coleccion = MediaStore.Downloads.EXTERNAL_CONTENT_URI
        cr.delete(coleccion, "${MediaStore.MediaColumns.DISPLAY_NAME}=? AND ${MediaStore.MediaColumns.RELATIVE_PATH}=?",
            arrayOf(pdf.name, carpeta))
        val valores = ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, pdf.name)
            put(MediaStore.MediaColumns.MIME_TYPE, "application/pdf")
            put(MediaStore.MediaColumns.RELATIVE_PATH, carpeta)
        }
        val destino = cr.insert(coleccion, valores)!!
        cr.openOutputStream(destino)!!.use { salida -> pdf.inputStream().use { it.copyTo(salida) } }
        true
    } catch (e: Exception) {
        false
    }

    fun verImagen(ctx: Context, foto: File) {
        val i = Intent(Intent.ACTION_VIEW).setDataAndType(uri(ctx, foto), "image/jpeg")
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
        try { ctx.startActivity(i) } catch (_: ActivityNotFoundException) { }
    }

    fun abrirPdf(ctx: Context, pdf: File) {
        val i = Intent(Intent.ACTION_VIEW).setDataAndType(uri(ctx, pdf), "application/pdf")
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
        try { ctx.startActivity(i) } catch (_: ActivityNotFoundException) { }
    }

    fun enviarCorreo(ctx: Context, pdfs: List<File>, para: String, asunto: String, cuerpo: String) {
        val uris = ArrayList(pdfs.map { uri(ctx, it) })
        val intent = Intent(Intent.ACTION_SEND_MULTIPLE).apply {
            type = "application/pdf"
            putExtra(Intent.EXTRA_EMAIL, para.split(';', ',', ' ').map { it.trim() }.filter { "@" in it }.toTypedArray())
            putExtra(Intent.EXTRA_SUBJECT, asunto)
            putExtra(Intent.EXTRA_TEXT, cuerpo)
            putParcelableArrayListExtra(Intent.EXTRA_STREAM, uris)
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            if (uris.isNotEmpty())
                clipData = ClipData.newRawUri("", uris.first()).apply { uris.drop(1).forEach { addItem(ClipData.Item(it)) } }
        }
        ctx.startActivity(Intent.createChooser(intent, t("Enviar los protocolos", "Send the protocols")).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    }
}
