package com.angel.protocolo

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.pdf.PdfRenderer
import android.os.ParcelFileDescriptor
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File

/** Página [pagina] del PDF como imagen (Android dibuja el PDF ya aplanado por Python). */
private fun paginaPdf(f: File, pagina: Int): Pair<Bitmap, Int> =
    ParcelFileDescriptor.open(f, ParcelFileDescriptor.MODE_READ_ONLY).use { pfd ->
        PdfRenderer(pfd).use { r ->
            val total = r.pageCount
            r.openPage(Math.floorMod(pagina, total)).use { p ->
                val ancho = 1400
                val alto = (ancho.toFloat() * p.height / p.width).toInt()
                val b = Bitmap.createBitmap(ancho, alto, Bitmap.Config.ARGB_8888)
                b.eraseColor(android.graphics.Color.WHITE)
                p.render(b, null, null, PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY)
                b to total
            }
        }
    }

/**
 * Vista previa debajo de las pruebas: recorre las fotos (en orden de página) o las páginas del PDF
 * de la prueba elegida. «Ver PDF» / «Ver foto» cambia entre las dos; ◀ ▶ dan la vuelta al llegar al final.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun VistaPrevia(est: Estado, notasClaude: Boolean, onFoto: (String, File) -> Unit,
                onGenerar: (Int) -> Unit, onAbrirPrueba: (Int) -> Unit) {
    val ctx = LocalContext.current
    if (est.pruebas.isEmpty()) return
    var sel by rememberSaveable { mutableIntStateOf(est.pruebas.first().getInt("indice")) }
    var verPdf by rememberSaveable { mutableStateOf(false) }
    var pos by rememberSaveable { mutableIntStateOf(0) }
    val prueba = est.pruebas.firstOrNull { it.getInt("indice") == sel } ?: est.pruebas.first()
    val idx = prueba.getInt("indice")

    var bmp by remember { mutableStateOf<Bitmap?>(null) }
    var titulo by remember { mutableStateOf("") }
    var total by remember { mutableIntStateOf(0) }
    var cargando by remember { mutableStateOf(false) }
    var mensaje by remember { mutableStateOf<String?>(null) }
    var pdf by remember { mutableStateOf<File?>(null) }
    var firmaPdf by remember { mutableStateOf("") }
    var fotoActual by remember { mutableStateOf<File?>(null) }
    var menu by remember { mutableStateOf(false) }

    // se vuelve a cargar al cambiar de prueba, de modo, de página, o cuando cambian los datos
    LaunchedEffect(idx, verPdf, pos, est.pruebas, notasClaude, Idioma.espanol) {
        cargando = true; mensaje = null
        try {
            if (!verPdf) {
                val r = withContext(Dispatchers.IO) {
                    val a = Py.lista("paginas_foto", idx)
                    val pags = (0 until a.length()).map { a.getInt(it) }
                    if (pags.isEmpty()) return@withContext null
                    val j = pags[Math.floorMod(pos, pags.size)]
                    val png = File(ctx.cacheDir, "vista_previa_foto.png")
                    val tit = Py.texto("foto_completa", idx, j, png.absolutePath)
                    Triple(BitmapFactory.decodeFile(png.absolutePath), tit, pags.size) to
                            File(prueba.getJSONArray("fotos").optString(j))
                }
                if (r == null) {
                    bmp = null; total = 0; titulo = ""; fotoActual = null
                    mensaje = t("Esta prueba no tiene fotos (se escribió a mano).", "This test has no photos (typed by hand).")
                } else {
                    bmp = r.first.first; titulo = r.first.second; total = r.first.third; fotoActual = r.second
                }
            } else {
                val firma = withContext(Dispatchers.IO) { Py.texto("firma_prueba", idx, notasClaude) + "|" + idx }
                val previo: File? = pdf
                val f: File = if (previo != null && previo.exists() && firma == firmaPdf) previo else {
                    val nuevo = withContext(Dispatchers.IO) {
                        File(Py.texto("vista_previa_pdf", idx, File(ctx.cacheDir, "vista_previa_pdf").absolutePath, notasClaude))
                    }
                    pdf = nuevo; firmaPdf = firma
                    nuevo
                }
                val pagina = pos
                val r = withContext(Dispatchers.IO) { paginaPdf(f, pagina) }
                bmp = r.first; total = r.second
                titulo = t("PDF · página ${Math.floorMod(pos, r.second) + 1} de ${r.second} · ${f.name}",
                    "PDF · page ${Math.floorMod(pos, r.second) + 1} of ${r.second} · ${f.name}")
            }
        } catch (e: Exception) {
            bmp = null
            mensaje = t("No se pudo mostrar: ", "Could not show it: ") + Py.mensaje(e)
        } finally {
            cargando = false
        }
    }

    Column(Modifier.fillMaxWidth().padding(top = 10.dp)) {
        HorizontalDivider()
        Row(Modifier.fillMaxWidth().padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(t("Vista previa", "Preview"), fontWeight = FontWeight.Bold, fontSize = 15.sp, modifier = Modifier.weight(1f))
            // botón para intercambiar entre las páginas de foto y las del PDF
            Button(onClick = {
                // la misma hoja en las dos vistas: foto de la tabla (página 2) <-> página 2 del PDF
                val hojas = try {
                    Py.lista("hojas_en_orden", idx).let { a -> (0 until a.length()).map { a.getInt(it) } }
                } catch (e: Exception) { emptyList() }
                pos = if (!verPdf) {
                    val h = hojas.getOrNull(Math.floorMod(pos, maxOf(hojas.size, 1))) ?: 0
                    if (h in 1..3) h - 1 else 0
                } else {
                    hojas.indexOf(Math.floorMod(pos, maxOf(total, 1)) + 1).takeIf { it >= 0 } ?: 0
                }
                verPdf = !verPdf
            }) {
                Text(if (verPdf) t("Ver foto", "View photo") else t("Ver PDF", "View PDF"))
            }
        }
        if (est.pruebas.size > 1) {
            Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(vertical = 4.dp),
                horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                est.pruebas.forEach { p ->
                    val i = p.getInt("indice")
                    FilterChip(selected = i == idx, onClick = { sel = i; pos = 0 },
                        label = {
                            val u = p.optString("unidad")
                            val f = p.optString("fecha").split("-").takeIf { it.size == 3 }?.let { " · ${it[2]}/${it[1]}" } ?: ""
                            Text((if (u.isBlank()) "#${i + 1}" else "U$u") + f)
                        })
                }
            }
        }
        Box {
            VistaFoto(bmp, titulo, hayCasilla = false, nFotos = total,
                onFlecha = { paso -> if (total > 0) pos = Math.floorMod(pos + paso, total) },
                alto = 440.dp, vacio = mensaje ?: t("Cargando…", "Loading…"),
                fondo = if (verPdf) Color(0xFF334155) else Color(0xFF0F172A))
            if (cargando) LinearProgressIndicator(Modifier.fillMaxWidth().align(Alignment.BottomCenter))
        }
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Text(t("Pellizca para ampliar.", "Pinch to zoom."), fontSize = 12.sp, color = Color.Gray, modifier = Modifier.weight(1f))
            TextButton(enabled = !cargando && (if (verPdf) pdf != null else fotoActual != null), onClick = {
                if (verPdf) pdf?.let { Archivos.abrirPdf(ctx, it) } else fotoActual?.let { Archivos.verImagen(ctx, it) }
            }) { Text(t("Abrir completo", "Open full")) }
            // ⋮ las mismas opciones que al mantener presionada la foto o la prueba
            Box {
                IconButton(onClick = { menu = true }) { Icon(Icons.Default.MoreVert, t("Opciones", "Options"), tint = Color.DarkGray) }
                DropdownMenu(menu, onDismissRequest = { menu = false }) {
                    val f = fotoActual
                    if (!verPdf && f != null) {
                        DropdownMenuItem(text = { Text(t("Girar 90° ↻", "Rotate 90° ↻")) }, onClick = { menu = false; onFoto("girar", f) })
                        DropdownMenuItem(text = { Text(t("Cambiar nombre (unidad / página)…", "Rename (unit / page)…")) },
                            onClick = { menu = false; onFoto("renombrar", f) })
                        HorizontalDivider()
                        DropdownMenuItem(text = { Text(t("Eliminar foto", "Delete photo"), color = Color(0xFFB91C1C)) },
                            onClick = { menu = false; onFoto("eliminar", f) })
                    } else {
                        DropdownMenuItem(text = { Text(t("Editar la prueba…", "Edit the test…")) }, onClick = { menu = false; onAbrirPrueba(idx) })
                        DropdownMenuItem(text = { Text(t("Generar este PDF (para enviar)", "Generate this PDF (to send)")) },
                            onClick = { menu = false; onGenerar(idx) })
                    }
                }
            }
        }
    }
}
