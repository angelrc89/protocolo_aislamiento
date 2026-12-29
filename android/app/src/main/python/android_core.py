"""Puente entre la app de Android (Kotlin) y la lógica de llenar_protocolo.py.

Toda la lógica (lectura de la respuesta de claude.ai, agrupación por unidad, coherencia,
llenado del PDF) es la MISMA que en la versión de Windows: este módulo solo guarda el estado
de las pruebas en un archivo y devuelve/recibe JSON para la interfaz nativa.
"""
import json
import re
import shutil
from pathlib import Path

import llenar_protocolo as L
from es import es as _a_espanol

_IDIOMA = {"codigo": "es"}


def poner_idioma(codigo):
    """«es» o «en»: idioma de los textos que se muestran (la app recuerda la última selección)."""
    _IDIOMA["codigo"] = "en" if str(codigo).lower().startswith("en") else "es"


def _espanol():
    return _IDIOMA["codigo"] == "es"


def es(texto):
    """Texto del núcleo (en inglés) en el idioma elegido."""
    return _a_espanol(texto) if _espanol() else texto


def _m(es_txt, en_txt):
    return es_txt if _espanol() else en_txt

_TRABAJO = {"dir": None}
_ESTADO = {"pruebas": [], "pendiente": None, "lote": None}


# ----------------------------------------------------------------------------
# Estado persistente (sobrevive a que Android cierre la app)
# ----------------------------------------------------------------------------
def _archivo_estado():
    return Path(_TRABAJO["dir"]) / "estado.json"


def _a_json(o):
    if isinstance(o, dict):
        return {str(k): _a_json(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_a_json(v) for v in o]
    if isinstance(o, Path):
        return str(o)
    return o


def _claves_int(dic):
    return {int(k): v for k, v in (dic or {}).items()}


def _zona(z):
    return tuple(z) if isinstance(z, list) else z


def _reparar(pr):
    """Tras leer el JSON: claves numéricas y zonas como tuplas (lo que espera el núcleo)."""
    pr["secciones"] = {int(k): {n: _zona(z) for n, z in v.items()}
                       for k, v in (pr.get("secciones") or {}).items()}
    pr["tiempos_foto"] = _claves_int(pr.get("tiempos_foto"))
    pr["giros"] = _claves_int(pr.get("giros"))
    pr["hojas"] = _claves_int(pr.get("hojas"))
    pr["hojas_ok"] = _claves_int(pr.get("hojas_ok"))
    pr["zonas_fila"] = {t: (v[0], _zona(v[1])) for t, v in (pr.get("zonas_fila") or {}).items()}
    for p in pr.get("problemas", []):
        p["zona"] = _zona(p.get("zona"))
        p["zona_car"] = _zona(p.get("zona_car"))
    pr.setdefault("corregidos", [])
    pr.setdefault("estimados", {})
    return pr


def _guardar():
    if not _TRABAJO["dir"]:
        return
    datos = {"pruebas": _ESTADO["pruebas"], "lote": _ESTADO["lote"]}
    tmp = _archivo_estado().with_suffix(".tmp")
    tmp.write_text(json.dumps(_a_json(datos), ensure_ascii=False), encoding="utf-8")
    tmp.replace(_archivo_estado())


def iniciar(carpeta_trabajo):
    """Se llama al abrir la app. Devuelve la versión."""
    _TRABAJO["dir"] = str(carpeta_trabajo)
    Path(carpeta_trabajo).mkdir(parents=True, exist_ok=True)
    try:
        datos = json.loads(_archivo_estado().read_text(encoding="utf-8"))
        _ESTADO["pruebas"] = [_reparar(p) for p in datos.get("pruebas", [])]
        _ESTADO["lote"] = datos.get("lote")
    except Exception:
        _ESTADO["pruebas"], _ESTADO["lote"] = [], None
    return L.VERSION


def _plantilla():
    return L.PLANTILLA_DEFECTO


def _base():
    return L.datos_vacios(_plantilla())


def _tiene_mediciones(d):
    return any(d.get(k) for k in L.claves_tabla() + [f"pi_{c}" for c in L.COLUMNAS] + ["rot_r1min"])


# ----------------------------------------------------------------------------
# Descripción de los campos para armar la interfaz
# ----------------------------------------------------------------------------
def campos():
    gen = [{"clave": k, "etiqueta": es(e)} for k, e in L.CAMPOS_GENERALES]
    enc = [{"clave": k, "etiqueta": es(e)} for k, e in L.CAMPOS_ENCABEZADO if k != "unidad"]
    return json.dumps({
        "version": L.VERSION,
        "unidades": L.unidades_conocidas(pr["datos"].get("unidad", "") for pr in _ESTADO["pruebas"]),
        "generales": gen,
        "encabezado": enc,
        "tiempos": [{"codigo": t, "texto": L.t_legible(t)} for t in L.TIEMPOS],
        "columnas": [{"codigo": c, "texto": es(L.NOMBRES_FASE.get(c, c).split(" (")[0])} for c in L.COLUMNAS],
        "correo_defecto": L.CORREO_DESTINO,
    }, ensure_ascii=False)


# ----------------------------------------------------------------------------
# Fotos y claude.ai
# ----------------------------------------------------------------------------
def unidad_pagina(nombre):
    u, p = L.unidad_pagina_de_nombre(nombre)
    return json.dumps({"unidad": u or "", "pagina": p or 0})


def preparar_lote(fotos_json, doble):
    """Copias con la franja «PHOTO n of N · nombre» + instrucciones para claude.ai."""
    fotos = json.loads(fotos_json)
    carpeta = Path(_TRABAJO["dir"]) / "para_claude"
    shutil.rmtree(carpeta, ignore_errors=True)
    carpeta, franjas, giros = L.preparar_fotos_lote(fotos, carpeta)
    copias = sorted(str(p) for p in Path(carpeta).glob("Foto_*.jpg"))
    _ESTADO["lote"] = {"fotos": fotos, "franjas": franjas, "giros": giros}
    _guardar()
    instr = L.instrucciones_chat_lote(len(fotos), bool(doble))
    # en el teléfono las explicaciones de Claude se piden en español
    if _espanol():  # las explicaciones de Claude, en el idioma de la app
        instr = instr.replace("short explanation in English", "short explanation in SPANISH")
        instr += ("\n\nIMPORTANT: write «motivo» and «problema_general» in SPANISH "
                  "(the user reads them in Spanish).")
    return json.dumps({"copias": copias, "instrucciones": instr},
                      ensure_ascii=False)


def es_respuesta(texto):
    """¿Lo copiado parece la respuesta de claude.ai (y no las instrucciones)?"""
    t = str(texto or "")
    if not t or L.MARCA_INSTRUCCIONES in t:
        return False
    return '"lectura"' in t or '"estator"' in t


def _error_es(ex):
    if isinstance(ex, L.ErrorLectura):
        return L.ErrorLectura(es(ex.titulo), es(ex.texto))
    return ex


def procesar_respuesta(texto):
    try:
        return _procesar_respuesta(texto)
    except L.ErrorLectura as ex:
        raise _error_es(ex) from None


def _procesar_respuesta(texto):
    """Interpreta la respuesta de claude.ai. NO la aplica todavía: devuelve el resumen
    de la autoevaluación para que el usuario confirme (igual que en Windows)."""
    lote = _ESTADO.get("lote") or {}
    fotos = lote.get("fotos") or []
    if not fotos:
        raise L.ErrorLectura(_m("Sin fotos", "No photos"),
                             _m("Agrega las fotos y mándalas primero a Claude.",
                                "Add the photos and send them to Claude first."))
    n = len(fotos)
    nombres = [L.nombre_en_franja(f) for f in fotos]
    resultado = L.lecturas_lote_desde_chat(texto, n, lote.get("franjas"), nombres,
                                           lote.get("giros"), fotos) if '"fotos"' in texto else {}
    if not resultado:
        # respuesta de una sola foto (sin la lista "fotos")
        d, info, nlect = L.lectura_desde_chat(texto)
        resultado = {0: (d, info, nlect)}
    validos = [(i, resultado[i][0], resultado[i][1]) for i in sorted(resultado)]
    pruebas = L.agrupar_en_pruebas(validos, fotos)
    for pr in pruebas:
        pr["fotos"] = [f for f in pr["fotos"] if f]
        pr.setdefault("corregidos", [])
    _ESTADO["pendiente"] = pruebas
    faltan = [i + 1 for i in range(n) if i not in resultado]
    pend = sum(1 for pr in pruebas for p in pr["problemas"] if p.get("clave") and p.get("estado") == "pendiente")
    auto = sum(1 for pr in pruebas for p in pr["problemas"] if p.get("estado") == "auto")
    return json.dumps({
        "recibidas": len(resultado), "total": n, "faltan": faltan,
        "pruebas": [es(L.titulo_prueba(pr["datos"])) + f" ({len(pr['fotos'])} " + _m("foto/s)", "photo/s)") for pr in pruebas],
        "evaluacion": [es(L.resumen_evaluacion(pr)) for pr in pruebas],
        "por_revisar": pend,
        "auto": auto,
        "general": es(" ".join(pr["general"] for pr in pruebas if pr.get("general"))),
    }, ensure_ascii=False)


def aplicar_pendiente():
    """Carga las pruebas leídas. Una prueba de la misma unidad y fecha (o con las mismas fotos)
    se reemplaza; las demás se conservan."""
    nuevas = _ESTADO.get("pendiente") or []
    _ESTADO["pendiente"] = None
    base = _base()
    carpeta_fotos = Path(_TRABAJO["dir"]).parent / "fotos"
    for pr in nuevas:
        # fotos derechas y con el nombre de su hoja: U11_test1 (estator), _test2 (10 min), _test3 (rotor)
        try:
            cambios = L.enderezar_y_asignar(pr, carpeta_fotos)
        except Exception:
            cambios = {}
        for vieja, nueva in cambios.items():
            if vieja != nueva and Path(vieja).parent == carpeta_fotos:
                Path(vieja).unlink(missing_ok=True)  # en el teléfono las fotos ya eran copias de la app
        datos = dict(base)
        datos.update({k: v for k, v in pr["datos"].items() if v})
        pr["datos"] = datos
        d = pr["datos"]
        reemplazar = None
        for j, otra in enumerate(_ESTADO["pruebas"]):
            od = otra["datos"]
            misma = (d.get("unidad") and d.get("unidad") == od.get("unidad")
                     and L.parse_fecha(d.get("fecha")) == L.parse_fecha(od.get("fecha")))
            if misma or set(otra.get("fotos", [])) & set(pr["fotos"]):
                reemplazar = j
                break
        if reemplazar is None:
            _ESTADO["pruebas"].append(pr)
        else:
            _ESTADO["pruebas"][reemplazar] = pr
    _ESTADO["pruebas"].sort(key=lambda p: (p["datos"].get("unidad") or "99",
                                           L.parse_fecha(p["datos"].get("fecha")) or L.date.min))
    _guardar()
    return resumen()


def descartar_pendiente():
    _ESTADO["pendiente"] = None


# ----------------------------------------------------------------------------
# Pruebas y valores
# ----------------------------------------------------------------------------
def resumen():
    out = []
    for i, pr in enumerate(_ESTADO["pruebas"]):
        d = pr["datos"]
        pend = [p for p in pr["problemas"] if p.get("clave") and p.get("estado") == "pendiente"]
        ev = pr.get("evaluacion") or {}
        out.append({"indice": i, "titulo": es(L.titulo_prueba(d)), "unidad": d.get("unidad", ""),
                    "fecha": d.get("fecha", ""), "fotos": pr.get("fotos", []),
                    "valores": sum(1 for k in L.claves_tabla() if d.get(k)),
                    "confiabilidad": ev.get("puntaje"), "por_revisar": len(pend),
                    "archivo": L.nombre_protocolo(d) + ".pdf"})
    return json.dumps(out, ensure_ascii=False)


def _colores_y_notas(pr):
    colores, notas = {}, {}
    for k, txt in (pr.get("estimados") or {}).items():
        colores[k] = "estimado"
        notas[k] = _m("≈ Valor estimado\n", "≈ Estimated value\n") + es(str(txt))
    for p in pr.get("problemas", []):
        k = p.get("clave")
        if not k:
            continue
        if p.get("estado") == "auto":  # cuadra con la curva y el IP: aceptada sola
            colores[k] = "ok"
            notas[k] = _m("✓ Aceptado automáticamente: el valor cuadra con la curva y el IP.",
                          "✓ Accepted automatically: the value fits the curve and the IP.")
            continue
        if p.get("estado") == "pendiente":
            colores[k] = "duda"
        lineas = []
        ub = L.ubicacion_campo(k)
        if ub:
            lineas.append(f"⏱ {ub[0]} · {ub[1]}")
        if p.get("caracteres"):
            lineas.append(_m("Carácter dudoso", "Doubtful character") + f": «{p['caracteres']}»")
        if p.get("motivo"):
            lineas.append(p["motivo"])
        ops = list(dict.fromkeys(v for v in [p.get("valor"), *p.get("alternativas", [])] if v))
        if ops:
            lineas.append(_m("Posibles: ", "Possible: ") + "  /  ".join(ops))
        notas[k] = es("\n".join(lineas))
    for k in pr.get("corregidos", []):
        colores[k] = "ok"
    return colores, notas


def prueba(i):
    pr = _ESTADO["pruebas"][int(i)]
    colores, notas = _colores_y_notas(pr)
    ev = pr.get("evaluacion") or {}
    return json.dumps({"datos": pr["datos"], "colores": colores, "notas": notas,
                       "titulo": es(L.titulo_prueba(pr["datos"])), "fotos": pr.get("fotos", []),
                       "por_revisar": sum(1 for p in pr["problemas"]
                                          if p.get("clave") and p.get("estado") == "pendiente"),
                       "confiabilidad": ev.get("puntaje"),
                       "evaluacion": es(L.resumen_evaluacion(pr)), "general": es(pr.get("general", ""))},
                      ensure_ascii=False)


def poner_valor(i, clave, valor):
    pr = _ESTADO["pruebas"][int(i)]
    valor = str(valor).strip()
    if clave == "unidad":
        valor = L.normalizar_unidad(valor)  # cualquier número: «1» → «01», «U-35» → «35»
    if clave.startswith(("tab_", "rot_r1min")) and valor:
        # los campos están en MΩ; «2.2G» o «805M» se convierten, un número solo se deja igual
        convertido, error = L.interpretar_resistencia(valor, unidad_defecto="M")
        if convertido and not error:
            valor = convertido
    anterior = pr["datos"].get(clave, "")
    pr["datos"][clave] = valor
    if valor != anterior:
        for p in pr["problemas"]:
            if p.get("clave") == clave and p.get("estado") == "pendiente":
                p["estado"] = "ok"
        if clave not in pr["corregidos"]:
            pr["corregidos"].append(clave)
        pr.get("estimados", {}).pop(clave, None)
    _guardar()
    return valor


def nueva_prueba(unidad):
    d = _base()
    d["unidad"] = L.normalizar_unidad(unidad)
    _ESTADO["pruebas"].append({"datos": d, "problemas": [], "estimados": {}, "general": "",
                               "fotos": [], "giros": {}, "corregidos": [], "secciones": {},
                               "tiempos_foto": {}, "zonas_fila": {}, "origen": {}})
    _guardar()
    return len(_ESTADO["pruebas"]) - 1


def quitar_prueba(i):
    _ESTADO["pruebas"].pop(int(i))
    _guardar()


def poner_auto_aceptar(activo):
    L.AUTO_ACEPTAR = bool(activo)


def aceptar_todas(i):
    """Acepta tal como están todas las dudas pendientes de la prueba i."""
    pr = _ESTADO["pruebas"][int(i)]
    n = L.aceptar_todas(pr)
    for p in pr.get("problemas", []):
        if p.get("estado") == "ok" and p.get("clave") and p["clave"] not in pr["corregidos"]:
            pr["corregidos"].append(p["clave"])
    _guardar()
    return n


def borrar_todo():
    _ESTADO["pruebas"], _ESTADO["lote"], _ESTADO["pendiente"] = [], None, None
    _guardar()


def calcular_pi(i, todos=False):
    pr = _ESTADO["pruebas"][int(i)]
    hechos = L.calcular_pi_faltantes(pr["datos"], bool(todos))
    for c in hechos:
        if f"pi_{c}" not in pr["corregidos"]:
            pr["corregidos"].append(f"pi_{c}")
    _guardar()
    return json.dumps(hechos)


# ----------------------------------------------------------------------------
# Vista previa: la parte de la foto de cada casilla
# ----------------------------------------------------------------------------
def recorte(i, clave, salida_png):
    """Guarda en salida_png la parte de la foto con el valor de la casilla. Devuelve el título
    (o "" si no hay foto)."""
    pr = _ESTADO["pruebas"][int(i)]
    img, titulo = L.imagen_seccion(pr, pr.get("problemas"), clave)
    if img is None:
        return ""
    img.save(salida_png, "PNG")
    return es(titulo)


# ----------------------------------------------------------------------------
# Revisión de valores dudosos
# ----------------------------------------------------------------------------
def dudas(i):
    pr = _ESTADO["pruebas"][int(i)]
    out = []
    for n, p in enumerate(pr["problemas"]):
        if not p.get("clave"):
            continue
        ub = L.ubicacion_campo(p["clave"])
        out.append({"n": n, "clave": p["clave"],
                    "etiqueta": es(f"{ub[0]} · {ub[1]}" if ub else p.get("etiqueta", p["clave"])),
                    "motivo": es(p.get("motivo", "")), "caracteres": p.get("caracteres", ""),
                    "valor": pr["datos"].get(p["clave"], ""),
                    "opciones": list(dict.fromkeys(v for v in [p.get("valor"), *p.get("alternativas", [])] if v)),
                    "estado": p.get("estado", "pendiente")})
    return json.dumps(out, ensure_ascii=False)


def resolver(i, n, valor, vacio):
    pr = _ESTADO["pruebas"][int(i)]
    p = pr["problemas"][int(n)]
    k = p["clave"]
    if vacio:
        pr["datos"][k] = ""
        p["estado"] = "vacio"
    else:
        poner_valor(i, k, valor)
        p["estado"] = "ok"
    if k not in pr["corregidos"]:
        pr["corregidos"].append(k)
    _guardar()


# ----------------------------------------------------------------------------
# PDF y correo
# ----------------------------------------------------------------------------
def avisos_generar():
    lista = [pr["datos"] for pr in _ESTADO["pruebas"] if _tiene_mediciones(pr["datos"])]
    sin = [es(L.titulo_prueba(d)) for d in lista if not d.get("unidad") or not d.get("fecha")]
    pend = sum(1 for pr in _ESTADO["pruebas"] for p in pr["problemas"]
               if p.get("clave") and p.get("estado") == "pendiente")
    return json.dumps({"pruebas": len(lista), "sin_unidad_o_fecha": sin, "por_revisar": pend},
                      ensure_ascii=False)


def generar_pdfs(carpeta_salida, incluir_notas_claude=False):
    lista = [L.datos_para_pdf(pr, bool(incluir_notas_claude))
             for pr in _ESTADO["pruebas"] if _tiene_mediciones(pr["datos"])]
    if not lista:
        raise L.ErrorLectura(_m("Sin datos", "No data"),
                             _m("No hay ninguna prueba con mediciones para generar.",
                                "There is no test with measurements to generate."))
    carpeta = Path(carpeta_salida)
    shutil.rmtree(carpeta, ignore_errors=True)
    rutas = L.generar_lote(lista, _plantilla(), carpeta)
    return json.dumps([str(r) for r in rutas])


def indice_foto_casilla(i, clave):
    """Índice de la foto que se muestra para esa casilla (-1 si ninguna)."""
    pr = _ESTADO["pruebas"][int(i)]
    u = L.ubicar_en_foto(pr, pr.get("problemas"), clave) if clave else None
    return u[0] if u else -1


def foto_completa(i, j, salida_png):
    """Guarda la foto j completa y derecha (para recorrerlas con las flechas). Devuelve el título."""
    pr = _ESTADO["pruebas"][int(i)]
    fotos = pr.get("fotos") or []
    j = int(j)
    img = L.foto_girada(fotos[j], (pr.get("giros") or {}).get(j, 0)).copy()
    img.thumbnail((1600, 1600))
    img.convert("RGB").save(salida_png, "PNG")
    hoja = (pr.get("hojas") or {}).get(j, 0)
    nombre_hoja = {1: _m("protocolo del estator", "stator protocol"), 2: _m("resultados a 10 min", "10-min results"),
                   3: _m("protocolo del rotor", "rotor protocol")}.get(hoja, "")
    return (_m("Foto", "Photo") + f" {j + 1} " + _m("de", "of") + f" {len(fotos)} · {L.Path(fotos[j]).name}"
            + (f" · {nombre_hoja}" if nombre_hoja else ""))


def fotos_prueba(i):
    """Fotos de la prueba con la hoja que la app cree que es cada una (para corregir a mano)."""
    pr = _ESTADO["pruebas"][int(i)]
    hojas = pr.get("hojas") or {}
    return json.dumps([{"indice": j, "ruta": f, "hoja": hojas.get(j, 0)}
                       for j, f in enumerate(pr.get("fotos") or []) if f])


def reasignar(i, paginas_json):
    """paginas_json: {"índice_foto": hoja}. Mueve las imágenes para que cada hoja muestre su foto."""
    pr = _ESTADO["pruebas"][int(i)]
    try:
        n = L.reasignar_paginas(pr, {int(k): int(v) for k, v in json.loads(paginas_json).items()})
    except L.ErrorLectura as ex:
        raise L.ErrorLectura(_m("Páginas repetidas", ex.titulo),
                             _m("Cada página (1, 2, 3) solo puede ser de una foto.", ex.texto)) from None
    _guardar()
    return n


# ----------------------------------------------------------------------------
# Limpieza semanal, menú de fotos y de pruebas (mantener presionado)
# ----------------------------------------------------------------------------
def limpieza_semanal():
    """Cada viernes (la primera vez que se abre la app ese día o después): borra fotos, pruebas y PDF
    de la app para empezar la semana desde cero. Las copias en Descargas/Protocolos NO se tocan.
    Devuelve cuántos archivos borró (0 si no tocaba)."""
    import time as _t
    marca = Path(_TRABAJO["dir"]) / "limpieza.json"
    try:
        ultima = json.loads(marca.read_text(encoding="utf-8")).get("ultima")
    except Exception:
        ultima = None
    n = 0
    if ultima is not None and L.toca_limpieza_semanal(ultima):
        base = Path(_TRABAJO["dir"]).parent
        n = L.limpiar_carpetas([base / "fotos", base / "pdf", Path(_TRABAJO["dir"]) / "para_claude"])
        borrar_todo()
        n = max(n, 1)
    if ultima is None or n:
        marca.write_text(json.dumps({"ultima": _t.time()}), encoding="utf-8")
    return n


def _usos_de_foto(ruta):
    ruta = str(ruta)
    return [(pr, j) for pr in _ESTADO["pruebas"] for j, f in enumerate(pr.get("fotos") or []) if str(f) == ruta]


def eliminar_foto(ruta):
    Path(ruta).unlink(missing_ok=True)
    for pr, j in _usos_de_foto(ruta):
        pr["fotos"][j] = ""  # el índice se conserva (las zonas de las otras fotos no cambian)
    _guardar()


def girar_foto(ruta, grados):
    """Gira el archivo de la foto (90 = sentido horario). Si ya es parte de una prueba, también
    gira sus zonas para que la vista previa siga cuadrando."""
    g = int(grados) % 360
    if not g:
        return
    img = L.girar_imagen(L.abrir_imagen(ruta), g)
    img.save(ruta, "JPEG", quality=92)
    for pr, j in _usos_de_foto(ruta):
        for p in pr.get("problemas", []):
            if p.get("foto") == j:
                p["zona"] = L.girar_zona(p.get("zona"), g)
                p["zona_car"] = L.girar_zona(p.get("zona_car"), g)
        secs = pr.get("secciones") or {}
        if j in secs:
            secs[j] = {k: L.girar_zona(z, g) for k, z in secs[j].items()}
        zf = pr.get("zonas_fila") or {}
        for t, (lc, z) in list(zf.items()):
            if lc == j:
                zf[t] = (lc, L.girar_zona(z, g))
    _guardar()


def renombrar_foto(ruta, unidad, pagina):
    """Cambia el nombre a U{unidad}_test{pagina}.jpg (si existe, agrega _2, _3…). Devuelve la ruta nueva."""
    vieja = Path(ruta)
    u = L.normalizar_unidad(unidad) or "XX"
    base = f"U{u}_test{int(pagina)}" if str(pagina).strip() not in ("", "0") else f"U{u}_photo"
    nueva, n = vieja.with_name(base + vieja.suffix.lower()), 2
    while nueva.exists() and nueva != vieja:
        nueva, n = vieja.with_name(f"{base}_{n}{vieja.suffix.lower()}"), n + 1
    vieja.rename(nueva)
    for pr, j in _usos_de_foto(vieja):
        pr["fotos"][j] = str(nueva)
    _guardar()
    return str(nueva)


def generar_uno(i, carpeta_salida, incluir_notas_claude=False):
    """Genera solo el PDF de la prueba i. Devuelve la ruta."""
    pr = _ESTADO["pruebas"][int(i)]
    if not _tiene_mediciones(pr["datos"]):
        raise L.ErrorLectura(_m("Sin datos", "No data"), _m("Esta prueba no tiene mediciones.",
                                                            "This test has no measurements."))
    carpeta = Path(carpeta_salida)
    carpeta.mkdir(parents=True, exist_ok=True)
    rutas = L.generar_lote([L.datos_para_pdf(pr, bool(incluir_notas_claude))], _plantilla(), carpeta)
    return str(rutas[0])


def paginas_foto(i):
    """Índices de las fotos de la prueba en orden de página (1 estator, 2 tabla, 3 rotor; sin página al final)."""
    pr = _ESTADO["pruebas"][int(i)]
    hojas = pr.get("hojas") or {}
    js = [j for j, f in enumerate(pr.get("fotos") or []) if f]
    return json.dumps(sorted(js, key=lambda j: (hojas.get(j) or 99, j)))


def hojas_en_orden(i):
    """Página (1, 2, 3; 0 = sin página) de cada foto, en el mismo orden que paginas_foto."""
    hojas = _ESTADO["pruebas"][int(i)].get("hojas") or {}
    return json.dumps([int(hojas.get(j) or 0) for j in json.loads(paginas_foto(i))])


def firma_prueba(i, incluir_notas_claude=False):
    """Cambia cuando cambia algo de lo que sale en el PDF (para no regenerar la vista previa de más)."""
    import hashlib
    pr = _ESTADO["pruebas"][int(i)]
    base = {"d": L.datos_para_pdf(pr, bool(incluir_notas_claude)), "p": str(_plantilla()), "idioma": _espanol()}
    return hashlib.md5(json.dumps(base, sort_keys=True, default=str).encode()).hexdigest()


def vista_previa_pdf(i, carpeta_salida, incluir_notas_claude=False):
    """PDF de la prueba i en una carpeta temporal (no va a Descargas ni a la lista de PDF). Devuelve la ruta."""
    pr = _ESTADO["pruebas"][int(i)]
    carpeta = Path(carpeta_salida)
    if carpeta.exists():
        for f in carpeta.glob("*.pdf"):
            f.unlink()
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = L.generar_lote([L.datos_para_pdf(pr, bool(incluir_notas_claude))], _plantilla(), carpeta)[0]
    try:
        _aplanar(ruta)   # el visor de Android no dibuja los campos del formulario
    except Exception as ex:
        L.registrar_envio(f"vista previa: no se pudo aplanar: {ex}")
    return str(ruta)


def _aplanar(ruta):
    """Pega la apariencia de cada campo en el contenido de la página y quita el formulario."""
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import (ArrayObject, DecodedStreamObject, DictionaryObject, IndirectObject,
                               NameObject)
    w = PdfWriter(clone_from=PdfReader(str(ruta)))
    for page in w.pages:
        annots = page.get("/Annots")
        if not annots:
            continue
        res = page["/Resources"].get_object()
        if "/XObject" not in res:
            res[NameObject("/XObject")] = DictionaryObject()
        xo = res["/XObject"].get_object()
        ops, quedan = [], ArrayObject()
        for k, ref in enumerate(annots.get_object()):
            a = ref.get_object()
            if a.get("/Subtype") != "/Widget":
                quedan.append(ref)
                continue
            if int(a.get("/F", 0)) & 2:   # oculto
                continue
            ap = a.get("/AP")
            if ap is None:
                continue
            ap = ap.get_object()
            n_ref = ap.raw_get("/N") if "/N" in ap else None
            n = n_ref.get_object() if n_ref is not None else None
            if n is not None and "/BBox" not in n:   # casillas: un estado por apariencia
                st = a.get("/AS")
                if not st or st not in n:
                    continue
                n_ref = n.raw_get(st)
                n = n_ref.get_object()
            if n is None or "/BBox" not in n:
                continue
            if not isinstance(n_ref, IndirectObject):
                n_ref = w._add_object(n)
            rect = [float(x) for x in a["/Rect"]]
            bb = [float(x) for x in n["/BBox"]]
            sx = (rect[2] - rect[0]) / ((bb[2] - bb[0]) or 1)
            sy = (rect[3] - rect[1]) / ((bb[3] - bb[1]) or 1)
            nombre = f"/Aplanado{k}"
            xo[NameObject(nombre)] = n_ref
            ops.append(f"q {sx:.5f} 0 0 {sy:.5f} {rect[0] - bb[0] * sx:.3f} {rect[1] - bb[1] * sy:.3f} cm {nombre} Do Q")
        cont = page.get_contents()
        datos = (b"q\n" + (cont.get_data() if cont is not None else b"") + b"\nQ\n" + "\n".join(ops).encode())
        nuevo = DecodedStreamObject()
        nuevo.set_data(datos)
        page.replace_contents(nuevo)
        page[NameObject("/Annots")] = quedan
    if "/AcroForm" in w._root_object:
        del w._root_object["/AcroForm"]
    with open(ruta, "wb") as f:
        w.write(f)


def correo():
    lista = [pr["datos"] for pr in _ESTADO["pruebas"] if _tiene_mediciones(pr["datos"])]
    unidades = sorted({d.get("unidad") for d in lista if d.get("unidad")})
    fechas = sorted({L.fecha_archivo(d.get("fecha", "")) for d in lista if d.get("fecha")})
    u = (" – Units " if len(unidades) > 1 else " – Unit ") + ", ".join(unidades) if unidades else ""
    if _espanol():
        u = u.replace(" – Units ", " – Unidades ").replace(" – Unit ", " – Unidad ")
    asunto = (_m("Protocolo de resistencia de aislamiento", "Insulation resistance protocol")
              + f"{u} – {', '.join(fechas)}").rstrip(" –")
    cuerpo = "\n\n".join(L.resumen_resultados(d) for d in lista)
    cuerpo = es(cuerpo).replace("\n\nSe adjunta el protocolo en PDF.", "").replace(
        "\n\nThe protocol is attached as PDF.", "")
    cuerpo += _m(f"\n\nSe adjunta(n) {len(lista)} protocolo(s) en PDF.",
                 f"\n\n{len(lista)} protocol(s) attached as PDF.")
    return json.dumps({"asunto": asunto, "cuerpo": cuerpo}, ensure_ascii=False)
