package com.angel.protocolo

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import android.os.Bundle
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.calculatePan
import androidx.compose.foundation.gestures.calculateZoom
import androidx.compose.ui.input.pointer.positionChanged
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ArrowBack
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

private val Azul = Color(0xFF1E3A8A)
private val ColorDuda = Color(0xFFFECACA)
private val ColorOk = Color(0xFFDCFCE7)
private val ColorEstimado = Color(0xFFFEF9C3)

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            MaterialTheme(colorScheme = lightColorScheme(primary = Azul, secondary = Color(0xFF2563EB))) {
                Surface(Modifier.fillMaxSize(), color = Color(0xFFF8FAFC)) { App() }
            }
        }
    }
}

/** Estado de la pantalla principal (los datos de las pruebas viven en Python). */
class Estado {
    var listo by mutableStateOf(false)
    var version by mutableStateOf("")
    var campos by mutableStateOf<JSONObject?>(null)
    var fotos by mutableStateOf<List<File>>(emptyList())
    var pruebas by mutableStateOf<List<JSONObject>>(emptyList())
    var ocupado by mutableStateOf<String?>(null)
    var error by mutableStateOf<String?>(null)
    var pendiente by mutableStateOf<JSONObject?>(null)
    var esperandoRespuesta by mutableStateOf(false)
    var ultimaRespuesta by mutableStateOf("")
    var pdfs by mutableStateOf<List<File>>(emptyList())
    var irAPdf by mutableStateOf(false)  // al terminar la revisión: ir a «PDF y correo»
}

@Composable
fun App() {
    val ctx = LocalContext.current
    val est = remember { Estado() }
    val scope = rememberCoroutineScope()
    var pantalla by rememberSaveable { mutableStateOf("inicio") }
    var indice by rememberSaveable { mutableIntStateOf(-1) }

    fun refrescar() {
        est.fotos = Archivos.fotos(ctx)
        est.pruebas = Py.lista("resumen").objetos()
    }

    fun trabajo(texto: String, bloque: suspend () -> Unit) {
        scope.launch {
            est.ocupado = texto
            try {
                bloque()
            } catch (e: Throwable) {
                est.error = Py.mensaje(e)
            } finally {
                est.ocupado = null
            }
        }
    }

    LaunchedEffect(Unit) {
        try {
            withContext(Dispatchers.IO) {
                est.version = Py.iniciar(ctx)
                Idioma.cargar(ctx)
                Py.llamar("poner_idioma", Idioma.codigo())
                Py.llamar("poner_auto_aceptar",
                    ctx.getSharedPreferences("ajustes", Context.MODE_PRIVATE).getBoolean("auto_aceptar", true))
                est.campos = Py.obj("campos")
            }
            val borrados = withContext(Dispatchers.IO) { Py.texto("limpieza_semanal").toIntOrNull() ?: 0 }
            if (borrados > 0) {
                est.pdfs = emptyList()
                Toast.makeText(ctx, t("Limpieza semanal (viernes): se borraron las fotos, pruebas y PDF de la semana " +
                        "pasada. Las copias en Descargas/Protocolos se conservan.",
                    "Weekly cleanup (Friday): last week's photos, tests and PDFs were deleted. " +
                        "The copies in Downloads/Protocolos are kept."), Toast.LENGTH_LONG).show()
            }
            refrescar()
            est.listo = true
        } catch (e: Throwable) {
            est.error = t("No se pudo iniciar la app: ", "Could not start the app: ") + Py.mensaje(e)
        }
    }

    if (!est.listo) {
        Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                CircularProgressIndicator()
                Spacer(Modifier.height(12.dp))
                Text(t("Iniciando… (la primera vez tarda unos segundos)", "Starting… (the first time takes a few seconds)"))
                est.error?.let { Text(it, color = Color.Red, modifier = Modifier.padding(16.dp)) }
            }
        }
        return
    }

    when (pantalla) {
        "prueba" -> PantallaPrueba(est, indice, onVolver = { refrescar(); pantalla = "inicio" },
            onDudas = { pantalla = "dudas" }, trabajo = ::trabajo)
        "dudas" -> PantallaDudas(est, indice, onVolver = { pantalla = "prueba" },
            onTerminar = { refrescar(); est.irAPdf = true; pantalla = "inicio" })
        else -> PantallaInicio(est, ::refrescar, ::trabajo, onAbrir = { indice = it; pantalla = "prueba" })
    }

    est.ocupado?.let { mensaje ->
        DialogoEspera {
            Row(verticalAlignment = Alignment.CenterVertically) {
                CircularProgressIndicator(Modifier.size(28.dp)); Spacer(Modifier.width(16.dp)); Text(mensaje)
            }
        }
    }
    est.error?.let { msg ->
        AlertDialog(onDismissRequest = { est.error = null },
            confirmButton = { TextButton(onClick = { est.error = null }) { Text("OK") } },
            title = { Text(msg.substringBefore(": ", t("Aviso", "Notice"))) },
            text = { Text(if (msg.contains(": ")) msg.substringAfter(": ") else msg) })
    }
}

@Composable
fun DialogoEspera(contenido: @Composable () -> Unit) {
    AlertDialog(onDismissRequest = {}, confirmButton = {}, text = { contenido() })
}

// ---------------------------------------------------------------------------------------------
// Pantalla principal: fotos → claude.ai → pruebas → PDF
// ---------------------------------------------------------------------------------------------
@OptIn(ExperimentalMaterial3Api::class, ExperimentalFoundationApi::class,
    androidx.compose.foundation.layout.ExperimentalLayoutApi::class)
@Composable
fun PantallaInicio(est: Estado, refrescar: () -> Unit, trabajo: (String, suspend () -> Unit) -> Unit,
                   onAbrir: (Int) -> Unit) {
    val ctx = LocalContext.current
    val prefs = remember { ctx.getSharedPreferences("ajustes", Context.MODE_PRIVATE) }
    var doble by rememberSaveable { mutableStateOf(prefs.getBoolean("doble", false)) }
    var notasClaude by rememberSaveable { mutableStateOf(prefs.getBoolean("notas_claude_pdf", false)) }
    var autoAceptar by rememberSaveable { mutableStateOf(prefs.getBoolean("auto_aceptar", true)) }
    val pdfElegido = remember { mutableStateMapOf<String, Boolean>() }  // qué PDF se mandan por correo
    var para by rememberSaveable {
        mutableStateOf(prefs.getString("para", null) ?: est.campos?.optString("correo_defecto") ?: "")
    }
    var menu by remember { mutableStateOf(false) }
    var confirmarBorrar by remember { mutableStateOf(false) }
    var nuevaPrueba by remember { mutableStateOf(false) }
    val listaEstado = rememberLazyListState()
    var fotoAccion by remember { mutableStateOf<Pair<String, File>?>(null) }   // (acción, foto) del menú
    var pruebaAccion by remember { mutableStateOf<Pair<String, Int>?>(null) }  // (acción, prueba)
    var historial by remember {
        mutableStateOf(try { JSONArray(prefs.getString("correos", "[]")).textos() } catch (e: Exception) { emptyList() })
    }
    var avisoGenerar by remember { mutableStateOf<JSONObject?>(null) }
    var actualizacion by remember { mutableStateOf<Actualizar.Nueva?>(null) }
    val scopeAct = rememberCoroutineScope()
    LaunchedEffect(Unit) { actualizacion = Actualizar.buscar() }   // en silencio al abrir
    actualizacion?.let { DialogoActualizacion(it) { actualizacion = null } }

    // acciones de una foto (menú ⋮, clic sostenido y vista previa)
    fun accionFoto(accion: String, f: File) {
        when (accion) {
            "ver" -> Archivos.verImagen(ctx, f)
            "girar" -> trabajo(t("Girando…", "Rotating…")) {
                withContext(Dispatchers.IO) { Py.llamar("girar_foto", f.absolutePath, 90) }
                refrescar()
            }
            else -> fotoAccion = Pair(accion, f)
        }
    }

    fun enviarPdfs(lista: List<File>) {
        if (lista.isEmpty()) { est.error = t("Sin PDF: Marca al menos un PDF para enviar.", "No PDFs: Tick at least one PDF to send."); return }
        val c = Py.obj("correo")
        // los correos usados quedan guardados (el último «Enviar a» queda por defecto)
        val usados = para.split(';', ',', ' ').map { it.trim() }.filter { "@" in it }
        historial = (usados + historial.filter { h -> usados.none { it.equals(h, true) } }).take(15)
        prefs.edit().putString("correos", JSONArray(historial).toString()).apply()
        Archivos.enviarCorreo(ctx, lista, para.trim(), c.getString("asunto"), c.getString("cuerpo"))
    }

    fun quitarPdf(pdf: File) {
        est.pdfs = est.pdfs.filter { it != pdf }; pdfElegido.remove(pdf.name); pdf.delete()
    }

    fun pruebaDePdf(pdf: File): Int? = est.pruebas.firstOrNull { it.optString("archivo") == pdf.name }?.getInt("indice")
    val lifecycle = LocalLifecycleOwner.current.lifecycle

    // ---- cámara y galería
    val camara = rememberLauncherForActivityResult(ActivityResultContracts.TakePicture()) { ok ->
        val tmp = Archivos.archivoTemporalCamara(ctx)
        if (ok && tmp.exists()) {
            // sin preguntar: Claude dice qué unidad y qué hoja es, y la app la endereza y la nombra
            tmp.renameTo(Archivos.carpetaFotos(ctx).resolve("photo_${System.currentTimeMillis()}.jpg"))
            refrescar()
        }
    }
    val galeria = rememberLauncherForActivityResult(ActivityResultContracts.PickMultipleVisualMedia(12)) { uris ->
        trabajo(t("Agregando fotos…", "Adding photos…")) {
            withContext(Dispatchers.IO) {
                uris.forEachIndexed { n, uri: Uri ->
                    // se conserva el nombre (si ya es UXX_testY se respeta); si no, Claude lo asigna
                    val nombre = Archivos.nombreMostrado(ctx, uri).substringBeforeLast('.')
                        .replace(Regex("[^A-Za-z0-9_-]"), "_").ifBlank { "photo_$n" }
                    var destino = Archivos.carpetaFotos(ctx).resolve("$nombre.jpg")
                    var k = 2
                    while (destino.exists()) { destino = Archivos.carpetaFotos(ctx).resolve("${nombre}_$k.jpg"); k++ }
                    Archivos.copiarDesde(ctx, uri, destino)
                }
            }
            refrescar()
        }
    }

    fun generarUno(idx: Int) {
        trabajo(t("Generando PDF…", "Generating PDF…")) {
            val pdf = withContext(Dispatchers.IO) {
                File(Py.texto("generar_uno", idx, Archivos.carpetaPdf(ctx).resolve("uno").absolutePath,
                    prefs.getBoolean("notas_claude_pdf", false))).also { Archivos.guardarEnDescargas(ctx, it) }
            }
            est.pdfs = est.pdfs.filter { it.name != pdf.name } + pdf
            Toast.makeText(ctx, t("PDF generado: ", "PDF generated: ") + pdf.name, Toast.LENGTH_SHORT).show()
            est.irAPdf = true
        }
    }

    fun procesar(texto: String) {
        trabajo(t("Leyendo la respuesta de Claude…", "Reading Claude's answer…")) {
            est.pendiente = withContext(Dispatchers.IO) { Py.obj("procesar_respuesta", texto) }
            est.ultimaRespuesta = texto
        }
    }

    // ---- al volver de la app de Claude: si se copió la respuesta, se toma sola
    val reanudado = remember { mutableIntStateOf(0) }
    DisposableEffect(lifecycle) {
        val obs = LifecycleEventObserver { _, ev -> if (ev == Lifecycle.Event.ON_RESUME) reanudado.intValue++ }
        lifecycle.addObserver(obs)
        onDispose { lifecycle.removeObserver(obs) }
    }
    LaunchedEffect(reanudado.intValue) {
        if (!est.esperandoRespuesta || est.pendiente != null || est.ocupado != null) return@LaunchedEffect
        delay(700) // Android solo deja leer el portapapeles con la ventana ya enfocada
        val copiado = Archivos.leerPortapapeles(ctx)
        if (copiado.isNotBlank() && copiado != est.ultimaRespuesta && Py.bool("es_respuesta", copiado)) procesar(copiado)
    }

    Scaffold(topBar = {
        TopAppBar(title = { Text(t("Protocolo aislamiento · v${est.version}", "Insulation protocol · v${est.version}"), fontSize = 17.sp, maxLines = 1) },
            colors = TopAppBarDefaults.topAppBarColors(containerColor = Azul, titleContentColor = Color.White,
                actionIconContentColor = Color.White),
            actions = {
                // ES / EN: cambia el idioma de toda la app (se recuerda la última selección)
                TextButton(onClick = {
                    Idioma.cambiar(ctx, !Idioma.espanol)
                    Py.llamar("poner_idioma", Idioma.codigo())
                    est.campos = Py.obj("campos")
                    refrescar()
                }) {
                    Text(if (Idioma.espanol) "ES | en" else "es | EN", color = Color.White, fontWeight = FontWeight.Bold)
                }
                IconButton(onClick = { menu = true }) { Icon(Icons.Default.MoreVert, t("Menú", "Menu")) }
                DropdownMenu(menu, onDismissRequest = { menu = false }) {
                    DropdownMenuItem(text = { Text((if (Idioma.espanol) "✓ " else "    ") + "Español") }, onClick = {
                        menu = false; Idioma.cambiar(ctx, true); Py.llamar("poner_idioma", "es")
                        est.campos = Py.obj("campos"); refrescar()
                    })
                    DropdownMenuItem(text = { Text((if (!Idioma.espanol) "✓ " else "    ") + "English") }, onClick = {
                        menu = false; Idioma.cambiar(ctx, false); Py.llamar("poner_idioma", "en")
                        est.campos = Py.obj("campos"); refrescar()
                    })
                    HorizontalDivider()
                    DropdownMenuItem(text = { Text(t("Buscar actualizaciones", "Check for updates")) }, onClick = {
                        menu = false
                        if (!Actualizar.activo) {
                            est.error = t("Sin actualizaciones: Esta copia se compiló en la PC. Instala la de GitHub (Releases) para recibir actualizaciones.",
                                "No updates: This copy was built on the PC. Install the one from GitHub (Releases) to get updates.")
                        } else scopeAct.launch {
                            try {
                                val n = Actualizar.buscar(avisarErrores = true)
                                if (n == null) Toast.makeText(ctx, t("Ya tienes la versión más reciente (v${BuildConfig.VERSION_NAME}).",
                                    "You already have the latest version (v${BuildConfig.VERSION_NAME})."), Toast.LENGTH_LONG).show()
                                actualizacion = n
                            } catch (e: Exception) {
                                est.error = t("Sin conexión: No pude consultar GitHub. ", "No connection: Could not reach GitHub. ") + (e.message ?: "")
                            }
                        }
                    })
                    DropdownMenuItem(text = { Text(t("Empezar de nuevo (borrar fotos y pruebas)", "Start over (delete photos and tests)")) },
                        onClick = { menu = false; confirmarBorrar = true })
                }
            })
    }) { pad ->
        LaunchedEffect(est.irAPdf) {
            if (est.irAPdf) {
                delay(250)
                listaEstado.animateScrollToItem(est.fotos.size + 3)
                est.irAPdf = false
            }
        }
        LazyColumn(Modifier.padding(pad).fillMaxSize(), state = listaEstado, contentPadding = PaddingValues(12.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp)) {

            // ---------------- 1. Fotos
            item {
                Tarjeta(t("1. Fotos de las hojas", "1. Photos of the sheets")) {
                    Text(t("Agrega las 3 hojas de cada unidad en cualquier orden y posición. Después de leerlas, ", "Add the 3 sheets of each unit in any order and orientation. After reading, ") +
                            t("la app las endereza y las nombra U11_test1 (protocolo del estator), ", "the app straightens them and names them U11_test1 (stator protocol), ") +
                            t("U11_test2 (resultados a 10 min) y U11_test3 (protocolo del rotor).", "U11_test2 (10-min results) and U11_test3 (rotor protocol)."),
                        fontSize = 13.sp, color = Color.Gray)
                    Spacer(Modifier.height(8.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button(onClick = {
                            val tmp = Archivos.archivoTemporalCamara(ctx); tmp.delete()
                            camara.launch(Archivos.uri(ctx, tmp))
                        }, modifier = Modifier.weight(1f)) { Text(t("Tomar foto", "Take photo")) }
                        OutlinedButton(onClick = {
                            galeria.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly))
                        }, modifier = Modifier.weight(1f)) { Text(t("De la galería", "From gallery")) }
                    }
                }
            }
            items(est.fotos, key = { it.name }) { f ->
                FilaFoto(f, onAccion = { accion -> accionFoto(accion, f) })
            }

            // ---------------- 2. claude.ai
            item {
                Tarjeta(t("2. Leer con Claude (gratis)", "2. Read with Claude (free)")) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Checkbox(doble, onCheckedChange = { doble = it; prefs.edit().putBoolean("doble", it).apply() })
                        Text(t("Pedir doble lectura (más segura, respuesta más larga)", "Ask for a double reading (safer, longer answer)"), fontSize = 14.sp)
                    }
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Checkbox(autoAceptar, onCheckedChange = {
                            autoAceptar = it; prefs.edit().putBoolean("auto_aceptar", it).apply()
                            Py.llamar("poner_auto_aceptar", it)
                        })
                        Text(t("Aceptar solos los valores dudosos que cuadran con la curva y el IP",
                            "Accept doubtful values that fit the curve and the IP automatically"), fontSize = 14.sp)
                    }
                    Button(onClick = {
                        if (est.fotos.isEmpty()) { est.error = t("Sin fotos: Primero toma o agrega las fotos.", "No photos: Take or add the photos first."); return@Button }
                        trabajo(t("Preparando las fotos…", "Preparing the photos…")) {
                            val r = withContext(Dispatchers.IO) {
                                Py.obj("preparar_lote", JSONArray(est.fotos.map { it.absolutePath }).toString(), doble)
                            }
                            val instr = r.getString("instrucciones")
                            Archivos.copiarTexto(ctx, t("Instrucciones", "Instructions"), instr)
                            est.esperandoRespuesta = true
                            Archivos.enviarAClaude(ctx, r.getJSONArray("copias").textos().map { File(it) }, instr)
                        }
                    }, Modifier.fillMaxWidth()) { Text(t("Enviar ${est.fotos.size} foto(s) a Claude", "Send ${est.fotos.size} photo(s) to Claude")) }
                    Text(t("En Claude: si las instrucciones no aparecen en el mensaje, mantén presionado el cuadro y ", "In Claude: if the instructions are not in the message, long-press the box and ") +
                            t("Pegar (ya están copiadas). Envía. Cuando Claude responda, toca Copiar debajo de su ", "Paste (they are already copied). Send. When Claude answers, tap Copy under its ") +
                            t("respuesta y regresa: la app la toma sola.", "answer and come back: the app takes it automatically."),
                        fontSize = 13.sp, color = Color.Gray, modifier = Modifier.padding(vertical = 6.dp))
                    OutlinedButton(onClick = {
                        val copiado = Archivos.leerPortapapeles(ctx)
                        if (!Py.bool("es_respuesta", copiado))
                            est.error = t("No encontré la respuesta: El portapapeles no tiene la respuesta de Claude. ", "Answer not found: The clipboard does not have Claude's answer. ") +
                                    t("En Claude toca Copiar debajo de la respuesta (el bloque que empieza con ```json).", "In Claude tap Copy under the answer (the block that starts with ```json).")
                        else procesar(copiado)
                    }, Modifier.fillMaxWidth()) { Text(t("Pegar la respuesta de Claude", "Paste Claude's answer")) }
                }
            }

            // ---------------- 3. Pruebas
            item {
                Tarjeta(t("3. Pruebas (un PDF cada una)", "3. Tests (one PDF each)")) {
                    if (est.pruebas.isEmpty())
                        Text(t("Aún no hay pruebas. Lee las fotos con Claude o crea una prueba vacía para escribir ", "No tests yet. Read the photos with Claude, or create an empty test to type ") +
                                t("los valores a mano.", "the values by hand."), fontSize = 13.sp, color = Color.Gray)
                    est.pruebas.forEach { p ->
                        val rev = p.optInt("por_revisar")
                        val idx = p.getInt("indice")
                        var menuPrueba by remember(idx) { mutableStateOf(false) }
                        Box {
                        Card(Modifier.fillMaxWidth().padding(vertical = 4.dp)
                            .combinedClickable(onClick = { onAbrir(idx) }, onLongClick = { menuPrueba = true }),
                            colors = CardDefaults.cardColors(containerColor = Color.White)) {
                            Column(Modifier.padding(start = 12.dp, bottom = 12.dp, top = 4.dp)) {
                                Row(verticalAlignment = Alignment.CenterVertically) {
                                    Text(p.getString("titulo"), fontWeight = FontWeight.Bold, fontSize = 16.sp, modifier = Modifier.weight(1f))
                                    IconButton(onClick = { menuPrueba = true }) { Icon(Icons.Default.MoreVert, t("Opciones", "Options"), tint = Color.DarkGray) }
                                }
                                val conf = if (p.isNull("confiabilidad")) "" else t("  ·  confiabilidad ${p.getInt("confiabilidad")} %", "  ·  reliability ${p.getInt("confiabilidad")} %")
                                Text(t("${p.getInt("valores")} valores de la tabla$conf  ·  ${p.getJSONArray("fotos").length()} foto(s)", "${p.getInt("valores")} table values$conf  ·  ${p.getJSONArray("fotos").length()} photo(s)"),
                                    fontSize = 13.sp, color = Color.DarkGray)
                                if (rev > 0) Text(t("⚠ $rev valor(es) por revisar", "⚠ $rev value(s) to review"), color = Color(0xFFB91C1C), fontSize = 13.sp)
                                Text(p.getString("archivo"), fontSize = 11.sp, color = Color.Gray)
                            }
                        }
                        DropdownMenu(menuPrueba, onDismissRequest = { menuPrueba = false }) {
                            DropdownMenuItem(text = { Text(t("Abrir / editar", "Open / edit")) },
                                onClick = { menuPrueba = false; onAbrir(idx) })
                            DropdownMenuItem(text = { Text(t("Cambiar unidad…", "Change unit…")) },
                                onClick = { menuPrueba = false; pruebaAccion = Pair("unidad", idx) })
                            DropdownMenuItem(text = { Text(t("Generar solo este PDF", "Generate only this PDF")) },
                                onClick = { menuPrueba = false; generarUno(idx) })
                            HorizontalDivider()
                            DropdownMenuItem(text = { Text(t("Eliminar prueba", "Delete test"), color = Color(0xFFB91C1C)) },
                                onClick = { menuPrueba = false; pruebaAccion = Pair("eliminar", idx) })
                        }
                        }
                    }
                    if (est.pruebas.isNotEmpty()) VistaPrevia(est, notasClaude, onFoto = { a, f -> accionFoto(a, f) },
                        onGenerar = { generarUno(it) }, onAbrirPrueba = onAbrir)
                    if (est.pruebas.isNotEmpty())
                        Text(t("⋮ o mantén presionada una prueba para más opciones.", "⋮ or long-press a test for more options."),
                            fontSize = 12.sp, color = Color.Gray)
                    TextButton(onClick = { nuevaPrueba = true }) { Text(t("+ Prueba nueva vacía (escribir a mano)", "+ New empty test (type by hand)")) }
                }
            }

            // ---------------- 4. PDF y correo
            item {
                Tarjeta(t("4. PDF y correo", "4. PDFs and email")) {
                    Button(onClick = {
                        trabajo(t("Revisando…", "Checking…")) {
                            val a = withContext(Dispatchers.IO) { Py.obj("avisos_generar") }
                            if (a.getInt("pruebas") == 0) est.error = t("Sin datos: No hay ninguna prueba con mediciones.", "No data: There is no test with measurements.")
                            else avisoGenerar = a
                        }
                    }, Modifier.fillMaxWidth()) { Text(t("Generar PDF", "Generate PDF(s)")) }
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Checkbox(notasClaude, onCheckedChange = {
                            notasClaude = it; prefs.edit().putBoolean("notas_claude_pdf", it).apply()
                        })
                        Text(t("Incluir las notas de Claude en «Observaciones» del PDF",
                            "Include Claude's notes in the PDF «Remarks»"), fontSize = 14.sp)
                    }
                    if (est.pdfs.isNotEmpty())
                        Text(t("Marca los PDF que se envían por correo:", "Tick the PDFs to send by email:"),
                            fontSize = 13.sp, color = Color.DarkGray, modifier = Modifier.padding(top = 6.dp))
                    est.pdfs.forEach { pdf ->
                        var menuPdf by remember(pdf.name) { mutableStateOf(false) }
                        Box {
                            Row(Modifier.fillMaxWidth().combinedClickable(onClick = { Archivos.abrirPdf(ctx, pdf) },
                                onLongClick = { menuPdf = true }), verticalAlignment = Alignment.CenterVertically) {
                                Checkbox(pdfElegido[pdf.name] ?: true, onCheckedChange = { pdfElegido[pdf.name] = it })
                                Text(pdf.name, fontSize = 12.sp, modifier = Modifier.weight(1f))
                                IconButton(onClick = { menuPdf = true }) { Icon(Icons.Default.MoreVert, t("Opciones", "Options"), tint = Color.DarkGray) }
                            }
                            DropdownMenu(menuPdf, onDismissRequest = { menuPdf = false }) {
                                DropdownMenuItem(text = { Text(t("Abrir", "Open")) }, onClick = { menuPdf = false; Archivos.abrirPdf(ctx, pdf) })
                                DropdownMenuItem(text = { Text(t("Enviar solo este", "Send only this one")) },
                                    onClick = { menuPdf = false; enviarPdfs(listOf(pdf)) })
                                pruebaDePdf(pdf)?.let { idx ->
                                    DropdownMenuItem(text = { Text(t("Editar su prueba…", "Edit its test…")) },
                                        onClick = { menuPdf = false; onAbrir(idx) })
                                    DropdownMenuItem(text = { Text(t("Volver a generar", "Generate again")) },
                                        onClick = { menuPdf = false; generarUno(idx) })
                                }
                                HorizontalDivider()
                                DropdownMenuItem(text = { Text(t("Quitar de la lista", "Remove from the list"), color = Color(0xFFB91C1C)) },
                                    onClick = { menuPdf = false; quitarPdf(pdf) })
                            }
                        }
                    }
                    if (est.pdfs.isNotEmpty())
                        Text(t("También se guardaron en Descargas/Protocolos (quitar aquí no los borra de ahí).",
                            "Also saved in Downloads/Protocolos (removing here does not delete them there)."),
                            fontSize = 12.sp, color = Color.Gray)
                    Spacer(Modifier.height(8.dp))
                    OutlinedTextField(para, onValueChange = { para = it; prefs.edit().putString("para", it).apply() },
                        label = { Text(t("Enviar a", "Send to")) }, singleLine = true, modifier = Modifier.fillMaxWidth(),
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email))
                    if (historial.isNotEmpty()) {
                        Text(t("Correos usados (toca para agregar o quitar; varios se separan con «;»):",
                            "Used addresses (tap to add or remove; separate several with «;»):"),
                            fontSize = 12.sp, color = Color.Gray, modifier = Modifier.padding(top = 4.dp))
                        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                            historial.forEach { c ->
                                val lista = para.split(';', ',').map { it.trim() }.filter { it.isNotEmpty() }
                                val puesto = lista.any { it.equals(c, true) }
                                FilterChip(selected = puesto, onClick = {
                                    val nueva = if (puesto) lista.filterNot { it.equals(c, true) } else lista + c
                                    para = nueva.joinToString("; ")
                                    prefs.edit().putString("para", para).apply()
                                }, label = { Text(c, fontSize = 12.sp) })
                            }
                        }
                    }
                    OutlinedButton(onClick = {
                        if (est.pdfs.isEmpty()) { est.error = t("Sin PDF: Primero genera los PDF.", "No PDFs: Generate the PDFs first."); return@OutlinedButton }
                        enviarPdfs(est.pdfs.filter { pdfElegido[it.name] ?: true })
                    }, Modifier.fillMaxWidth()) { Text(t("Enviar por correo / compartir", "Send by email / share")) }
                }
            }
        }
    }

    // ---------------- diálogos
    fotoAccion?.let { (accion, f) ->
        when (accion) {
            "renombrar" -> DialogoUnidad(est.campos, t("Cambiar nombre de la foto", "Rename photo"),
                unidadInicial = Archivos.unidadDe(f.name).takeIf { it != "99" } ?: "", conPagina = true,
                onListo = { u, pag ->
                    fotoAccion = null
                    try { Py.texto("renombrar_foto", f.absolutePath, u, pag); refrescar() }
                    catch (e: Throwable) { est.error = Py.mensaje(e) }
                }, onCancelar = { fotoAccion = null })
            "eliminar" -> AlertDialog(onDismissRequest = { fotoAccion = null },
                title = { Text(t("¿Eliminar esta foto?", "Delete this photo?")) },
                text = { Text(f.nameWithoutExtension) },
                confirmButton = { TextButton(onClick = {
                    fotoAccion = null; Py.llamar("eliminar_foto", f.absolutePath); refrescar()
                }) { Text(t("Eliminar", "Delete"), color = Color(0xFFB91C1C)) } },
                dismissButton = { TextButton(onClick = { fotoAccion = null }) { Text(t("Cancelar", "Cancel")) } })
            else -> fotoAccion = null
        }
    }

    pruebaAccion?.let { (accion, idx) ->
        when (accion) {
            "unidad" -> DialogoUnidad(est.campos, t("Unidad de esta prueba", "Unit of this test"),
                unidadInicial = est.pruebas.firstOrNull { it.getInt("indice") == idx }?.optString("unidad") ?: "",
                conPagina = false,
                onListo = { u, _ ->
                    pruebaAccion = null
                    Py.texto("poner_valor", idx, "unidad", u); est.campos = Py.obj("campos"); refrescar()
                }, onCancelar = { pruebaAccion = null })
            "eliminar" -> AlertDialog(onDismissRequest = { pruebaAccion = null },
                title = { Text(t("¿Eliminar esta prueba?", "Delete this test?")) },
                text = { Text(t("No se generará su PDF. Las fotos se conservan.", "Its PDF will not be generated. The photos are kept.")) },
                confirmButton = { TextButton(onClick = {
                    pruebaAccion = null; Py.llamar("quitar_prueba", idx); refrescar()
                }) { Text(t("Eliminar", "Delete"), color = Color(0xFFB91C1C)) } },
                dismissButton = { TextButton(onClick = { pruebaAccion = null }) { Text(t("Cancelar", "Cancel")) } })
            else -> pruebaAccion = null
        }
    }

    est.pendiente?.let { r ->
        val faltan = r.getJSONArray("faltan")
        AlertDialog(onDismissRequest = {},
            title = { Text(t("Autoevaluación de la lectura", "Reading self-evaluation")) },
            text = {
                Column(Modifier.verticalScroll(rememberScrollState())) {
                    Text(t("Respuestas recibidas: ${r.getInt("recibidas")} de ${r.getInt("total")} foto(s).", "Answers received: ${r.getInt("recibidas")} of ${r.getInt("total")} photo(s).") +
                            (if (faltan.length() > 0) t(" Faltan las fotos: ${faltan.join(", ")} — pídeselas a Claude ", " Missing photos: ${faltan.join(", ")} — ask Claude for them ") +
                                    t("con el mismo formato y vuelve a pegar.", "with the same format and paste again.") else ""))
                    Spacer(Modifier.height(8.dp))
                    r.getJSONArray("evaluacion").textos().forEach { Text("• $it", fontSize = 14.sp) }
                    val pend = r.getInt("por_revisar")
                    val auto = r.optInt("auto")
                    if (auto > 0) Text(t("✓ $auto valor(es) dudoso(s) cuadran con la curva y el IP: se aceptaron solos (verde).",
                        "✓ $auto doubtful value(s) fit the curve and the IP: accepted automatically (green)."),
                        fontSize = 14.sp, color = Color(0xFF15803D), modifier = Modifier.padding(top = 6.dp))
                    Spacer(Modifier.height(8.dp))
                    Text(if (pend > 0) t("Hay $pend valor(es) por confirmar: quedarán marcados en rojo.", "There are $pend value(s) to confirm: they will be marked in red.")
                    else t("Todos los valores se confirmaron.", "All values were confirmed."), fontWeight = FontWeight.Bold)
                    val g = r.optString("general")
                    if (g.isNotBlank()) Text(t("\nNota: $g", "\nNote: $g"), fontSize = 13.sp, color = Color(0xFF92400E))
                    Text(t("\n¿Cargar estos valores en el protocolo?", "\nLoad these values into the protocol?"))
                }
            },
            confirmButton = {
                TextButton(onClick = {
                    val sinDudas = r.optInt("por_revisar") == 0
                    est.pendiente = null
                    trabajo(t("Cargando…", "Loading…")) {
                        withContext(Dispatchers.IO) { Py.texto("aplicar_pendiente") }
                        est.esperandoRespuesta = false
                        refrescar()
                        Toast.makeText(ctx, t("Valores cargados. Abre cada prueba para revisarlos.", "Values loaded. Open each test to check them."), Toast.LENGTH_LONG).show()
                        if (sinDudas) est.irAPdf = true
                    }
                }) { Text(t("Cargar", "Load")) }
            },
            dismissButton = {
                TextButton(onClick = { Py.llamar("descartar_pendiente"); est.pendiente = null }) { Text(t("Descartar", "Discard")) }
            })
    }

    avisoGenerar?.let { a ->
        val sin = a.getJSONArray("sin_unidad_o_fecha").textos()
        val rev = a.getInt("por_revisar")
        AlertDialog(onDismissRequest = { avisoGenerar = null },
            title = { Text(t("Generar ${a.getInt("pruebas")} PDF(s)", "Generate ${a.getInt("pruebas")} PDF(s)")) },
            text = {
                Column {
                    if (rev > 0) Text(t("⚠ Aún hay $rev valor(es) en rojo por revisar.", "⚠ There are still $rev value(s) in red to review."))
                    if (sin.isNotEmpty()) Text(t("⚠ Sin unidad o fecha (el nombre del archivo llevará XX o no-date): ", "⚠ Without unit or date (the file name will have XX or no-date): ") +
                            sin.joinToString(", "))
                    if (rev == 0 && sin.isEmpty()) Text(t("Todo está listo.", "Everything is ready."))
                }
            },
            confirmButton = {
                TextButton(onClick = {
                    avisoGenerar = null
                    trabajo(t("Generando PDF…", "Generating PDFs…")) {
                        val rutas = withContext(Dispatchers.IO) {
                            Py.lista("generar_pdfs", Archivos.carpetaPdf(ctx).absolutePath, notasClaude).textos().map { File(it) }
                                .also { l -> l.forEach { Archivos.guardarEnDescargas(ctx, it) } }
                        }
                        est.pdfs = rutas
                        Toast.makeText(ctx, t("${rutas.size} PDF(s) generado(s)", "${rutas.size} PDF(s) generated"), Toast.LENGTH_SHORT).show()
                    }
                }) { Text(t("Generar", "Generate")) }
            },
            dismissButton = { TextButton(onClick = { avisoGenerar = null }) { Text(t("Cancelar", "Cancel")) } })
    }

    if (nuevaPrueba) {
        AlertDialog(onDismissRequest = { nuevaPrueba = false }, title = { Text(t("Prueba nueva vacía", "New empty test")) },
            text = {
                Column {
                    Text(t("Unidad:", "Unit:"))
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        unidades(est.campos).forEach { u ->
                            Button(onClick = {
                                nuevaPrueba = false
                                val i = Py.texto("nueva_prueba", u).toInt(); refrescar(); onAbrir(i)
                            }) { Text(u) }
                        }
                    }
                    var otra by remember { mutableStateOf("") }
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        OutlinedTextField(otra, onValueChange = { otra = it.filter { ch -> ch.isDigit() }.take(3) },
                            label = { Text(t("Otra unidad", "Other unit")) }, singleLine = true,
                            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                            modifier = Modifier.width(140.dp))
                        Spacer(Modifier.width(8.dp))
                        Button(enabled = otra.isNotBlank(), onClick = {
                            nuevaPrueba = false
                            val i = Py.texto("nueva_prueba", otra).toInt(); est.campos = Py.obj("campos"); refrescar(); onAbrir(i)
                        }) { Text(t("Crear", "Create")) }
                    }
                }
            }, confirmButton = {}, dismissButton = { TextButton(onClick = { nuevaPrueba = false }) { Text(t("Cancelar", "Cancel")) } })
    }

    if (confirmarBorrar) {
        AlertDialog(onDismissRequest = { confirmarBorrar = false }, title = { Text(t("¿Empezar de nuevo?", "Start over?")) },
            text = { Text(t("Se borrarán de la app todas las fotos, pruebas y PDF generados. ", "All photos, tests and generated PDFs in the app will be deleted. ") +
                    t("(Las copias en Descargas/Protocolos se conservan.)", "(Copies in Downloads/Protocolos are kept.)")) },
            confirmButton = {
                TextButton(onClick = {
                    confirmarBorrar = false
                    Archivos.carpetaFotos(ctx).listFiles()?.forEach { it.delete() }
                    Archivos.carpetaPdf(ctx).listFiles()?.forEach { it.delete() }
                    Py.llamar("borrar_todo"); est.pdfs = emptyList(); est.esperandoRespuesta = false; refrescar()
                }) { Text(t("Borrar", "Delete")) }
            },
            dismissButton = { TextButton(onClick = { confirmarBorrar = false }) { Text(t("Cancelar", "Cancel")) } })
    }
}

fun unidades(campos: JSONObject?): List<String> =
    campos?.optJSONArray("unidades")?.textos() ?: listOf("10", "11", "12")

@Composable
fun Tarjeta(titulo: String, contenido: @Composable ColumnScope.() -> Unit) {
    Card(Modifier.fillMaxWidth(), colors = CardDefaults.cardColors(containerColor = Color.White),
        elevation = CardDefaults.cardElevation(2.dp)) {
        Column(Modifier.padding(14.dp)) {
            Text(titulo, fontWeight = FontWeight.Bold, fontSize = 17.sp, color = Azul)
            Spacer(Modifier.height(6.dp))
            contenido()
        }
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
fun FilaFoto(f: File, onAccion: (String) -> Unit) {
    var mini by remember(f.name, f.lastModified()) { mutableStateOf<Bitmap?>(null) }
    var menu by remember { mutableStateOf(false) }
    LaunchedEffect(f.name, f.lastModified()) { mini = withContext(Dispatchers.IO) { Archivos.miniatura(f, 160) } }
    Box {
        Row(Modifier.fillMaxWidth().background(Color.White, RoundedCornerShape(8.dp))
            .combinedClickable(onClick = { onAccion("ver") }, onLongClick = { menu = true }).padding(6.dp),
            verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(56.dp).clip(RoundedCornerShape(6.dp)).background(Color(0xFFE2E8F0))) {
                mini?.let { Image(it.asImageBitmap(), null, contentScale = ContentScale.Crop, modifier = Modifier.fillMaxSize()) }
            }
            Spacer(Modifier.width(10.dp))
            Column(Modifier.weight(1f)) {
                Text(f.nameWithoutExtension, fontWeight = FontWeight.Medium)
                Text(t("⋮ o mantén presionada: más opciones", "⋮ or long-press: more options"), fontSize = 11.sp, color = Color.Gray)
            }
            IconButton(onClick = { menu = true }) { Icon(Icons.Default.MoreVert, t("Opciones", "Options"), tint = Color.DarkGray) }
        }
        DropdownMenu(menu, onDismissRequest = { menu = false }) {
            DropdownMenuItem(text = { Text(t("Ver foto", "View photo")) }, onClick = { menu = false; onAccion("ver") })
            DropdownMenuItem(text = { Text(t("Girar 90° ↻", "Rotate 90° ↻")) }, onClick = { menu = false; onAccion("girar") })
            DropdownMenuItem(text = { Text(t("Cambiar nombre (unidad / página)…", "Rename (unit / page)…")) },
                onClick = { menu = false; onAccion("renombrar") })
            HorizontalDivider()
            DropdownMenuItem(text = { Text(t("Eliminar", "Delete"), color = Color(0xFFB91C1C)) },
                onClick = { menu = false; onAccion("eliminar") })
        }
    }
}

/** Elegir una unidad (de la lista o escrita: 01, 21, 35…) y, si se pide, la página (1, 2, 3). */
@OptIn(ExperimentalMaterial3Api::class, androidx.compose.foundation.layout.ExperimentalLayoutApi::class)
@Composable
fun DialogoUnidad(campos: JSONObject?, titulo: String, unidadInicial: String, conPagina: Boolean,
                  onListo: (String, Int) -> Unit, onCancelar: () -> Unit) {
    var unidad by remember { mutableStateOf(unidadInicial) }
    var pagina by remember { mutableIntStateOf(1) }
    AlertDialog(onDismissRequest = onCancelar, title = { Text(titulo) },
        text = {
            Column {
                Text(t("Unidad", "Unit"), fontSize = 13.sp, color = Color.DarkGray)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    unidades(campos).forEach { u -> FilterChip(selected = unidad == u, onClick = { unidad = u }, label = { Text(u) }) }
                }
                OutlinedTextField(unidad, onValueChange = { unidad = it.filter { ch -> ch.isDigit() }.take(3) },
                    label = { Text(t("u otra (01, 21, 35…)", "or another (01, 21, 35…)")) }, singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number), modifier = Modifier.width(200.dp))
                if (conPagina) {
                    Spacer(Modifier.height(8.dp))
                    Text(t("Página", "Page"), fontSize = 13.sp, color = Color.DarkGray)
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        listOf(1 to t("Estator", "Stator"), 2 to t("Resultados 10 min", "10-min results"), 3 to t("Rotor", "Rotor"))
                            .forEach { (n, nombre) ->
                                FilterChip(selected = pagina == n, onClick = { pagina = n }, label = { Text("$n · $nombre") })
                            }
                    }
                }
            }
        },
        confirmButton = { TextButton(enabled = unidad.isNotBlank(), onClick = { onListo(unidad, pagina) }) { Text(t("Aceptar", "OK")) } },
        dismissButton = { TextButton(onClick = onCancelar) { Text(t("Cancelar", "Cancel")) } })
}

// ---------------------------------------------------------------------------------------------
// Una prueba: casillas por pestaña + la parte de la foto de la casilla tocada
// ---------------------------------------------------------------------------------------------
@OptIn(ExperimentalMaterial3Api::class, androidx.compose.foundation.layout.ExperimentalLayoutApi::class)
@Composable
fun PantallaPrueba(est: Estado, i: Int, onVolver: () -> Unit, onDudas: () -> Unit,
                   trabajo: (String, suspend () -> Unit) -> Unit) {
    val ctx = LocalContext.current
    val campos = est.campos ?: return
    var datos by remember { mutableStateOf(Py.obj("prueba", i)) }
    val valores = remember { mutableStateMapOf<String, String>() }
    var enfocada by remember { mutableStateOf<String?>(null) }
    var vista by remember { mutableStateOf<Bitmap?>(null) }
    var tituloVista by remember { mutableStateOf("") }
    var pestana by rememberSaveable { mutableIntStateOf(0) }
    var menu by remember { mutableStateOf(false) }
    var confirmarQuitar by remember { mutableStateOf(false) }
    var corregirPaginas by remember { mutableStateOf(false) }
    var recalcularPi by remember { mutableStateOf(false) }
    var fotoManual by remember { mutableStateOf<Int?>(null) }
    var versionFotos by remember { mutableIntStateOf(0) }

    fun recargar() {
        datos = Py.obj("prueba", i)
        val d = datos.getJSONObject("datos")
        d.keys().forEach { k -> valores[k] = d.optString(k) }
    }
    LaunchedEffect(i) { recargar() }

    fun confirmar(k: String) {
        val v = valores[k] ?: return
        if (v == datos.getJSONObject("datos").optString(k)) return
        val nuevo = Py.texto("poner_valor", i, k, v)
        valores[k] = nuevo
        recargar()
    }

    LaunchedEffect(enfocada, versionFotos) {
        fotoManual = null
        val k = enfocada ?: return@LaunchedEffect
        val r = withContext(Dispatchers.IO) {
            val png = File(ctx.cacheDir, "vista_${System.nanoTime()}.png")
            val t = Py.texto("recorte", i, k, png.absolutePath)
            val b = if (t.isNotEmpty()) BitmapFactory.decodeFile(png.absolutePath) else null
            png.delete(); Pair(t, b)
        }
        tituloVista = r.first; vista = r.second
    }

    LaunchedEffect(fotoManual) {
        val j = fotoManual ?: return@LaunchedEffect
        val r = withContext(Dispatchers.IO) {
            val png = File(ctx.cacheDir, "foto_${System.nanoTime()}.png")
            val tit = Py.texto("foto_completa", i, j, png.absolutePath)
            val b = BitmapFactory.decodeFile(png.absolutePath)
            png.delete(); Pair(tit, b)
        }
        tituloVista = r.first; vista = r.second
    }

    BackHandler { enfocada?.let { confirmar(it) }; onVolver() }
    val colores = datos.optJSONObject("colores") ?: JSONObject()
    val notas = datos.optJSONObject("notas") ?: JSONObject()

    fun fondo(k: String) = when (colores.optString(k)) {
        "duda" -> ColorDuda; "ok" -> ColorOk; "estimado" -> ColorEstimado; else -> Color.White
    }

    @Composable
    fun Casilla(k: String, modifier: Modifier = Modifier, numerico: Boolean = true, alinear: TextAlign = TextAlign.End) {
        BasicTextField(value = valores[k] ?: "", onValueChange = { valores[k] = it },
            singleLine = true, textStyle = TextStyle(fontSize = 15.sp, textAlign = alinear),
            keyboardOptions = KeyboardOptions(
                keyboardType = if (numerico) KeyboardType.Decimal else KeyboardType.Text, imeAction = ImeAction.Next),
            modifier = modifier
                .background(fondo(k), RoundedCornerShape(4.dp))
                .border(if (enfocada == k) 2.dp else 1.dp,
                    if (colores.optString(k) == "duda") Color(0xFFDC2626) else if (enfocada == k) Azul else Color(0xFFCBD5E1),
                    RoundedCornerShape(4.dp))
                .padding(horizontal = 6.dp, vertical = 8.dp)
                .onFocusChanged { st ->
                    if (st.isFocused) enfocada = k else if (enfocada == k) confirmar(k)
                })
    }

    @Composable
    fun FilaCampo(k: String, etiqueta: String) {
        Column(Modifier.padding(vertical = 4.dp)) {
            Text(etiqueta, fontSize = 13.sp, color = Color.DarkGray)
            val numerico = !(k.endsWith("notas") || k == "fecha" || k in listOf("kennwort", "planta", "tipo", "orden")
                    || k.startsWith("megger_") || k.startsWith("termo_"))
            Casilla(k, Modifier.fillMaxWidth(), numerico, TextAlign.Start)
        }
    }

    Scaffold(topBar = {
        TopAppBar(title = { Text(datos.optString("titulo"), fontSize = 18.sp) },
            navigationIcon = {
                IconButton(onClick = { enfocada?.let { confirmar(it) }; onVolver() }) { Icon(Icons.Default.ArrowBack, t("Atrás", "Back")) }
            },
            colors = TopAppBarDefaults.topAppBarColors(containerColor = Azul, titleContentColor = Color.White,
                navigationIconContentColor = Color.White, actionIconContentColor = Color.White),
            actions = {
                IconButton(onClick = { menu = true }) { Icon(Icons.Default.MoreVert, t("Menú", "Menu")) }
                DropdownMenu(menu, onDismissRequest = { menu = false }) {
                    DropdownMenuItem(text = { Text(t("Calcular PI faltantes (R10/R1)", "Calculate missing PI (R10/R1)")) }, onClick = {
                        menu = false
                        val h = Py.lista("calcular_pi", i).textos()
                        recargar()
                        Toast.makeText(ctx, if (h.isEmpty()) t("No hay PI faltantes que se puedan calcular.", "No missing PI can be calculated.") else
                            t("PI calculado para: ", "PI calculated for: ") + h.joinToString(), Toast.LENGTH_SHORT).show()
                    })
                    DropdownMenuItem(text = { Text(t("Corregir páginas de las fotos", "Fix photo pages")) },
                        onClick = { menu = false; corregirPaginas = true })
                    DropdownMenuItem(text = { Text(t("Quitar esta prueba", "Remove this test")) }, onClick = { menu = false; confirmarQuitar = true })
                }
            })
    }) { pad ->
        Column(Modifier.padding(pad).fillMaxSize().imePadding()) {
            // ---- vista de la foto
            val nFotos = datos.optJSONArray("fotos")?.length() ?: 0
            VistaFoto(vista, tituloVista, enfocada != null, nFotos) { paso ->
                val base = fotoManual ?: Py.texto("indice_foto_casilla", i, enfocada ?: "").toIntOrNull() ?: -1
                fotoManual = if (base < 0) (if (paso > 0) 0 else nFotos - 1) else ((base + paso) % nFotos + nFotos) % nFotos
            }
            enfocada?.let { k -> notas.optString(k).takeIf { it.isNotBlank() }?.let { n ->
                Text(n, fontSize = 12.sp, color = Color(0xFF7C2D12),
                    modifier = Modifier.fillMaxWidth().background(Color(0xFFFFF7ED)).padding(8.dp))
            } }
            val rev = datos.optInt("por_revisar")
            if (rev > 0) {
                Button(onClick = { enfocada?.let { confirmar(it) }; onDudas() },
                    colors = ButtonDefaults.buttonColors(containerColor = Color(0xFFB91C1C)),
                    modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 4.dp)) {
                    Text(t("Revisar $rev valor(es) dudoso(s)", "Review $rev uncertain value(s)"))
                }
                TextButton(onClick = {
                    enfocada?.let { confirmar(it) }
                    val n = Py.texto("aceptar_todas", i).toIntOrNull() ?: 0
                    recargar()
                    Toast.makeText(ctx, t("$n valor(es) aceptados tal como se leyeron", "$n value(s) accepted as read"), Toast.LENGTH_SHORT).show()
                }, modifier = Modifier.padding(horizontal = 12.dp)) {
                    Text(t("✓ Aceptar todos como están", "✓ Accept all as they are"))
                }
            }
            TabRow(selectedTabIndex = pestana) {
                listOf(t("Condiciones y rotor", "Conditions & rotor"), t("Tabla del estator", "Stator table"), t("Encabezado", "Header")).forEachIndexed { n, t ->
                    Tab(selected = pestana == n, onClick = { enfocada?.let { confirmar(it) }; pestana = n },
                        text = { Text(t, fontSize = 13.sp) })
                }
            }
            Column(Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(12.dp)) {
                when (pestana) {
                    0 -> {
                        Text(t("Unidad de ESTA prueba", "Unit of THIS test"), fontSize = 13.sp, color = Color.DarkGray)
                        // cualquier unidad: las de la lista o escrita a mano (01, 21, 35…)
                        val todas = (unidades(campos) + listOfNotNull(valores["unidad"]?.takeIf { it.isNotBlank() }))
                            .distinct().sortedBy { it.toIntOrNull() ?: 999 }
                        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            todas.forEach { u ->
                                FilterChip(selected = valores["unidad"] == u, onClick = {
                                    valores["unidad"] = u; Py.texto("poner_valor", i, "unidad", u); recargar()
                                }, label = { Text(u) })
                            }
                        }
                        var otraUnidad by remember { mutableStateOf("") }
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            OutlinedTextField(otraUnidad, onValueChange = { otraUnidad = it.filter { ch -> ch.isDigit() }.take(3) },
                                label = { Text(t("Otra unidad", "Other unit")) }, singleLine = true,
                                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                                modifier = Modifier.width(140.dp))
                            Spacer(Modifier.width(8.dp))
                            TextButton(enabled = otraUnidad.isNotBlank(), onClick = {
                                valores["unidad"] = Py.texto("poner_valor", i, "unidad", otraUnidad); otraUnidad = ""; recargar()
                            }) { Text(t("Poner", "Set")) }
                        }
                        campos.getJSONArray("generales").objetos().forEach { c ->
                            FilaCampo(c.getString("clave"), c.getString("etiqueta"))
                        }
                    }
                    1 -> {
                        Text(t("Resistencia de aislamiento del estator en MΩ (escribe 2.2G para GΩ)", "Stator insulation resistance in MΩ (type 2.2G for GΩ)"), fontSize = 13.sp, color = Color.DarkGray)
                        val cols = campos.getJSONArray("columnas").objetos()
                        Row(Modifier.padding(vertical = 4.dp)) {
                            Text(t("Tiempo", "Time"), Modifier.width(48.dp), fontSize = 12.sp, fontWeight = FontWeight.Bold)
                            cols.forEach { c ->
                                Text(c.getString("texto").replace("Devanado total", "Total").replace("Total winding", "Total"), Modifier.weight(1f),
                                    fontSize = 12.sp, fontWeight = FontWeight.Bold, textAlign = TextAlign.Center)
                            }
                        }
                        campos.getJSONArray("tiempos").objetos().forEach { t ->
                            Row(Modifier.padding(vertical = 2.dp), verticalAlignment = Alignment.CenterVertically) {
                                Text(t.getString("texto"), Modifier.width(48.dp), fontSize = 13.sp)
                                cols.forEach { c ->
                                    Casilla("tab_${t.getString("codigo")}_${c.getString("codigo")}",
                                        Modifier.weight(1f).padding(horizontal = 2.dp))
                                }
                            }
                        }
                        Row(Modifier.padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                            Text("PI", Modifier.width(48.dp), fontWeight = FontWeight.Bold)
                            cols.forEach { c -> Casilla("pi_${c.getString("codigo")}", Modifier.weight(1f).padding(horizontal = 2.dp)) }
                        }
                        OutlinedButton(onClick = {
                            enfocada?.let { confirmar(it) }
                            val h = Py.lista("calcular_pi", i, false).textos()
                            if (h.isEmpty()) recalcularPi = true
                            else {
                                recargar()
                                Toast.makeText(ctx, t("PI calculado para: ", "PI calculated for: ") + h.joinToString(), Toast.LENGTH_SHORT).show()
                            }
                        }, modifier = Modifier.fillMaxWidth().padding(top = 6.dp)) { Text(t("Calcular PI (R10/R1)", "Calculate PI (R10/R1)")) }
                        Text(t("Rojo = dudoso · Verde = corregido · Amarillo = estimado", "Red = doubtful · Green = corrected · Yellow = estimated"), fontSize = 12.sp,
                            color = Color.Gray, modifier = Modifier.padding(top = 8.dp))
                    }
                    else -> campos.getJSONArray("encabezado").objetos().forEach { c ->
                        FilaCampo(c.getString("clave"), c.getString("etiqueta"))
                    }
                }
                Spacer(Modifier.height(80.dp))
            }
        }
    }

    if (recalcularPi) {
        AlertDialog(onDismissRequest = { recalcularPi = false },
            title = { Text(t("Calcular PI", "Calculate PI")) },
            text = { Text(t("No falta ningún PI. ¿Recalcular TODOS como R10/R1 (reemplaza los escritos)?",
                "No PI is missing. Recalculate ALL of them as R10/R1 (replacing the written ones)?")) },
            confirmButton = { TextButton(onClick = {
                recalcularPi = false
                val h = Py.lista("calcular_pi", i, true).textos()
                recargar()
                Toast.makeText(ctx, if (h.isEmpty()) t("Faltan las lecturas de 1 y 10 min.", "The 1 and 10 min readings are missing.")
                    else t("PI recalculado para: ", "PI recalculated for: ") + h.joinToString(), Toast.LENGTH_SHORT).show()
            }) { Text(t("Recalcular", "Recalculate")) } },
            dismissButton = { TextButton(onClick = { recalcularPi = false }) { Text(t("Cancelar", "Cancel")) } })
    }

    if (corregirPaginas) {
        DialogoPaginas(i, onListo = { n ->
            corregirPaginas = false
            recargar(); versionFotos++
            Toast.makeText(ctx, if (n > 0) t("Páginas corregidas ($n foto/s)", "Pages fixed ($n photo/s)")
                else t("Las fotos ya estaban en su página", "The photos were already on their pages"), Toast.LENGTH_SHORT).show()
        }, onCancelar = { corregirPaginas = false }, onError = { est.error = it })
    }

    if (confirmarQuitar) {
        AlertDialog(onDismissRequest = { confirmarQuitar = false }, title = { Text(t("¿Quitar esta prueba?", "Remove this test?")) },
            text = { Text(t("No se generará su PDF. Las fotos se conservan.", "Its PDF will not be generated. The photos are kept.")) },
            confirmButton = {
                TextButton(onClick = { confirmarQuitar = false; Py.llamar("quitar_prueba", i); onVolver() }) { Text(t("Quitar", "Remove")) }
            },
            dismissButton = { TextButton(onClick = { confirmarQuitar = false }) { Text(t("Cancelar", "Cancel")) } })
    }
}

/** Corrección manual: qué hoja es cada foto de la prueba. */
@OptIn(ExperimentalMaterial3Api::class, androidx.compose.foundation.layout.ExperimentalLayoutApi::class)
@Composable
fun DialogoPaginas(i: Int, onListo: (Int) -> Unit, onCancelar: () -> Unit, onError: (String) -> Unit) {
    val fotos = remember { Py.lista("fotos_prueba", i).objetos() }
    val paginas = remember { mutableStateMapOf<Int, Int>().apply { fotos.forEach { put(it.getInt("indice"), it.getInt("hoja")) } } }
    val nombres = mapOf(1 to t("Estator", "Stator"), 2 to t("Resultados 10 min", "10-min results"), 3 to t("Rotor", "Rotor"))
    AlertDialog(onDismissRequest = onCancelar,
        title = { Text(t("¿Qué hoja es cada foto?", "Which sheet is each photo?")) },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState())) {
                Text(t("Elige la hoja que REALMENTE es cada foto. La app acomoda las imágenes para que cada " +
                        "página muestre su foto.", "Choose the sheet each photo REALLY is. The app moves the images " +
                        "so that each page shows its own photo."), fontSize = 13.sp, color = Color.Gray)
                fotos.forEach { f ->
                    val j = f.getInt("indice")
                    var mini by remember(j) { mutableStateOf<Bitmap?>(null) }
                    LaunchedEffect(j) { mini = withContext(Dispatchers.IO) { Archivos.miniatura(File(f.getString("ruta")), 400) } }
                    Row(Modifier.padding(vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                        Box(Modifier.size(96.dp).background(Color(0xFFE2E8F0))) {
                            mini?.let { Image(it.asImageBitmap(), null, contentScale = ContentScale.Fit, modifier = Modifier.fillMaxSize()) }
                        }
                        Spacer(Modifier.width(8.dp))
                        Column {
                            Text(File(f.getString("ruta")).nameWithoutExtension, fontSize = 12.sp, color = Color.DarkGray)
                            FlowRow(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                                (1..3).forEach { h ->
                                    FilterChip(selected = paginas[j] == h, onClick = { paginas[j] = h },
                                        label = { Text("$h · ${nombres[h]}", fontSize = 12.sp) })
                                }
                            }
                        }
                    }
                }
            }
        },
        confirmButton = {
            TextButton(onClick = {
                try {
                    val json = JSONObject().apply { paginas.forEach { (k, v) -> if (v in 1..3) put(k.toString(), v) } }
                    onListo(Py.texto("reasignar", i, json.toString()).toIntOrNull() ?: 0)
                } catch (e: Throwable) {
                    onError(Py.mensaje(e))
                }
            }) { Text(t("Aplicar", "Apply")) }
        },
        dismissButton = { TextButton(onClick = onCancelar) { Text(t("Cancelar", "Cancel")) } })
}

/** La parte de la foto de la casilla tocada; se puede ampliar con dos dedos. */
@Composable
fun VistaFoto(bmp: Bitmap?, titulo: String, hayCasilla: Boolean, nFotos: Int = 0,
             alto: androidx.compose.ui.unit.Dp = 200.dp, vacio: String? = null, fondo: Color = Color(0xFF0F172A),
             onFlecha: ((Int) -> Unit)? = null) {
    var escala by remember(bmp) { mutableFloatStateOf(1f) }
    var dx by remember(bmp) { mutableFloatStateOf(0f) }
    var dy by remember(bmp) { mutableFloatStateOf(0f) }
    Column(Modifier.fillMaxWidth().background(fondo)) {
        if (titulo.isNotBlank())
            Text(titulo, color = Color.White, fontSize = 12.sp, modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp))
        Box(Modifier.fillMaxWidth().height(alto).clip(RoundedCornerShape(0.dp))
            .pointerInput(bmp) {
                // pellizco para ampliar; con un dedo y sin zoom no captura nada (la lista sigue deslizando)
                awaitEachGesture {
                    awaitFirstDown(requireUnconsumed = false)
                    do {
                        val ev = awaitPointerEvent()
                        if (ev.changes.size > 1 || escala > 1f) {
                            escala = (escala * ev.calculateZoom()).coerceIn(1f, 6f)
                            if (escala > 1f) { val p = ev.calculatePan(); dx += p.x; dy += p.y } else { dx = 0f; dy = 0f }
                            ev.changes.forEach { if (it.positionChanged()) it.consume() }
                        }
                    } while (ev.changes.any { it.pressed })
                }
            }, contentAlignment = Alignment.Center) {
            if (bmp != null) {
                Image(bmp.asImageBitmap(), t("Foto", "Photo"), contentScale = ContentScale.Fit,
                    modifier = Modifier.fillMaxSize().graphicsLayer(scaleX = escala, scaleY = escala,
                        translationX = dx, translationY = dy))
            } else {
                Text(vacio ?: if (hayCasilla) t("Esta casilla no tiene foto (escrita a mano o no encontrada).", "No photo for this box (typed by hand or not found).")
                else t("Toca una casilla para ver esa parte de la foto.", "Tap a box to see that part of the photo."), color = Color(0xFFCBD5E1), fontSize = 13.sp,
                    textAlign = TextAlign.Center, modifier = Modifier.padding(16.dp))
            }
            // flechas: recorren todas las fotos de la prueba; después de la última vuelve a la primera
            if (onFlecha != null && nFotos > 1) {
                listOf(-1 to Alignment.CenterStart, 1 to Alignment.CenterEnd).forEach { (paso, lado) ->
                    Box(Modifier.align(lado).padding(6.dp).size(44.dp)
                        .background(Color(0x99000000), RoundedCornerShape(22.dp))
                        .clickable { onFlecha(paso) }, contentAlignment = Alignment.Center) {
                        Text(if (paso < 0) "◀" else "▶", color = Color.White, fontSize = 20.sp)
                    }
                }
            }
        }
    }
}

// ---------------------------------------------------------------------------------------------
// Revisión de valores dudosos, uno por uno
// ---------------------------------------------------------------------------------------------
@OptIn(ExperimentalMaterial3Api::class, androidx.compose.foundation.layout.ExperimentalLayoutApi::class)
@Composable
fun PantallaDudas(est: Estado, i: Int, onVolver: () -> Unit, onTerminar: () -> Unit) {
    val ctx = LocalContext.current
    val dudas = remember { mutableStateOf(Py.lista("dudas", i).objetos()) }
    val pendientes = dudas.value.filter { it.optString("estado") == "pendiente" }
    var pos by remember { mutableIntStateOf(0) }
    BackHandler { onVolver() }
    if (pendientes.isEmpty()) {
        LaunchedEffect(Unit) {
            Toast.makeText(ctx, t("Revisión terminada: ya puedes generar el PDF", "Review finished: you can generate the PDF now"),
                Toast.LENGTH_SHORT).show()
            onTerminar()
        }
        return
    }
    val d = pendientes[pos.coerceIn(0, pendientes.size - 1)]
    var valor by remember(d.getInt("n")) { mutableStateOf(d.optString("valor")) }
    var vista by remember(d.getInt("n")) { mutableStateOf<Bitmap?>(null) }
    var titulo by remember(d.getInt("n")) { mutableStateOf("") }
    LaunchedEffect(d.getInt("n")) {
        val r = withContext(Dispatchers.IO) {
            val png = File(ctx.cacheDir, "duda_${System.nanoTime()}.png")
            val t = Py.texto("recorte", i, d.getString("clave"), png.absolutePath)
            val b = if (t.isNotEmpty()) BitmapFactory.decodeFile(png.absolutePath) else null
            png.delete(); Pair(t, b)
        }
        titulo = r.first; vista = r.second
    }
    val nFotos = remember { Py.obj("prueba", i).optJSONArray("fotos")?.length() ?: 0 }
    var fotoManual by remember(d.getInt("n")) { mutableStateOf<Int?>(null) }
    LaunchedEffect(fotoManual) {
        val j = fotoManual ?: return@LaunchedEffect
        val r = withContext(Dispatchers.IO) {
            val png = File(ctx.cacheDir, "foto_${System.nanoTime()}.png")
            val tit = Py.texto("foto_completa", i, j, png.absolutePath)
            val b = BitmapFactory.decodeFile(png.absolutePath)
            png.delete(); Pair(tit, b)
        }
        titulo = r.first; vista = r.second
    }
    fun siguiente() {
        dudas.value = Py.lista("dudas", i).objetos()
        val quedan = dudas.value.count { it.optString("estado") == "pendiente" }
        if (pos >= quedan) pos = 0
    }

    Scaffold(topBar = {
        TopAppBar(title = { Text(t("Valor dudoso ${pos + 1} de ${pendientes.size}", "Uncertain value ${pos + 1} of ${pendientes.size}"), fontSize = 18.sp) },
            navigationIcon = { IconButton(onClick = onVolver) { Icon(Icons.Default.ArrowBack, t("Atrás", "Back")) } },
            colors = TopAppBarDefaults.topAppBarColors(containerColor = Color(0xFFB91C1C),
                titleContentColor = Color.White, navigationIconContentColor = Color.White))
    }) { pad ->
        Column(Modifier.padding(pad).fillMaxSize().imePadding().verticalScroll(rememberScrollState())) {
            VistaFoto(vista, titulo, true, nFotos) { paso ->
                val base = fotoManual ?: Py.texto("indice_foto_casilla", i, d.getString("clave")).toIntOrNull() ?: -1
                fotoManual = if (base < 0) (if (paso > 0) 0 else nFotos - 1) else ((base + paso) % nFotos + nFotos) % nFotos
            }
            Column(Modifier.padding(14.dp)) {
                Text(d.getString("etiqueta"), fontWeight = FontWeight.Bold, fontSize = 17.sp)
                if (d.optString("caracteres").isNotBlank())
                    Text(t("Carácter dudoso: «${d.getString("caracteres")}»", "Doubtful character: «${d.getString("caracteres")}»"), color = Color(0xFFB91C1C))
                Text(d.optString("motivo"), fontSize = 14.sp, modifier = Modifier.padding(vertical = 6.dp))
                val ops = d.getJSONArray("opciones").textos()
                if (ops.isNotEmpty()) {
                    Text(t("Claude cree que puede ser:", "Claude thinks it could be:"), fontSize = 13.sp, color = Color.DarkGray)
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        ops.forEach { o -> FilterChip(selected = valor == o, onClick = { valor = o }, label = { Text(o) }) }
                    }
                }
                OutlinedTextField(valor, onValueChange = { valor = it }, label = { Text(t("Valor (MΩ, o 2.2G para GΩ)", "Value (MΩ, or 2.2G for GΩ)")) },
                    singleLine = true, modifier = Modifier.fillMaxWidth().padding(vertical = 8.dp),
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton(onClick = { pos = (pos - 1).coerceAtLeast(0) }, enabled = pos > 0) { Text("◀") }
                    OutlinedButton(onClick = { Py.llamar("resolver", i, d.getInt("n"), "", true); siguiente() }) { Text(t("Dejar vacío", "Leave empty")) }
                    Button(onClick = { Py.llamar("resolver", i, d.getInt("n"), valor, false); siguiente() },
                        modifier = Modifier.weight(1f)) { Text(t("Confirmar ✓", "Confirm ✓")) }
                }
                TextButton(onClick = { pos = (pos + 1) % pendientes.size }) { Text(t("Saltar por ahora ▶", "Skip for now ▶")) }
                OutlinedButton(onClick = { Py.texto("aceptar_todas", i); onTerminar() }, modifier = Modifier.fillMaxWidth()) {
                    Text(t("✓ Aceptar los ${pendientes.size} restantes como están", "✓ Accept the remaining ${pendientes.size} as they are"))
                }
            }
        }
    }
}
