#!/usr/bin/env python3
"""
Fills in the Insulation Resistance protocol (Siemens Energy, stator + rotor)
from photos of handwritten notes or of the hand-filled protocol sheets.

Workflow:
  1. Add the photos (from file or pasting them with Ctrl+V). Name them UXX_testY
     (XX = unit, Y = page) so each unit's sheets become one report.
  2. "Read photos": with your claude.ai chat (free, copy and paste) or with the
     offline assisted entry. (Reading with an API key is disabled during the
     trial: USAR_API = False.)
  3. If some values are hard to read, "Review uncertain readings" opens:
     it shows the enlarged crop of each one so you can correct it.
  4. Check / correct the values in the window (all in MΩ). Hovering over a box
     shows that part of the photo.
  5. "Generate PDF(s)": fills in the template and saves the protocols.

If a value does not appear in the notes, the field is left empty.

Usage:
  python llenar_protocolo.py                                  # opens the window
  python llenar_protocolo.py U11_test1.jpg U11_test2.jpg -o folder   # no window (needs API key)
  python llenar_protocolo.py --json a.json b.json -o folder   # from already reviewed data

Each test (unit + date) produces one PDF:
  CL_Preservation_Geno_EN_XXMKA_dd-mm-yyyy.pdf

Requires: pip install anthropic pypdf pillow
Version: see VERSION below (shown in the window title).
"""

import argparse
import base64
import io
import json
import math
import os
import sys
from datetime import date
from pathlib import Path

from pypdf import PdfReader, PdfWriter
from pypdf.generic import NameObject, BooleanObject

# ----------------------------------------------------------------------------
# Configuración
# ----------------------------------------------------------------------------
if getattr(sys, "frozen", False):  # ejecutable generado con PyInstaller
    CARPETA = Path(sys.executable).resolve().parent
    _INTERNA = Path(getattr(sys, "_MEIPASS", CARPETA)) / "plantilla.pdf"
else:
    CARPETA = Path(__file__).resolve().parent
    _INTERNA = CARPETA / "plantilla.pdf"
# Una plantilla.pdf junto al .exe tiene prioridad sobre la incluida.
PLANTILLA_DEFECTO = CARPETA / "plantilla.pdf" if (CARPETA / "plantilla.pdf").exists() else _INTERNA
# Versión de la entrega: se sube +1 en cada entrega nueva (también va en el nombre del .zip)
VERSION = "1.10"
# Repositorio de GitHub (owner/repo) de donde salen las actualizaciones; GitHub Actions lo rellena al compilar.
REPO_GITHUB = ""
MODELO = os.environ.get("CLAUDE_MODEL", "claude-opus-5-5")

# Clave de API de Claude. Si la pegas aquí (antes de correr build_exe.bat),
# el programa y el .exe nunca la piden. Si la dejas vacía, se busca en la
# variable ANTHROPIC_API_KEY o en api_key.txt junto al programa.
CLAVE_API = ""

# Instrumentos fijos (mismo megger y medidor de temperatura/humedad siempre)
INSTRUMENTOS = {
    "megger_marca": "Megger",
    "megger_tipo": "MIT515",
    "megger_serie": "102439703",
    "termo_marca": "Steren",
    "termo_tipo": "TER-150",
    "termo_serie": "49585",
}

TIEMPOS = ["0015", "0030", "0045", "0100", "0130", "0200", "0230",
           "0300", "0400", "0500", "0600", "0700", "0800", "0900", "1000"]
COLUMNAS = {  # clave interna -> prefijo del campo en el PDF
    "total": "Gesamte Wicklung Total Winding",
    "U": "Phase U Phase U",
    "V": "Phase V Phase V",
    "W": "Phase W Phase W",
}
PI_CAMPOS = {"total": "PIGes", "U": "PIU", "V": "PIV", "W": "PIW"}


def t_legible(t):
    return f"{t[:2]}:{t[2:]}"


# ----------------------------------------------------------------------------
# Datos planos (clave -> texto). Todo lo que se ve/edita en la ventana.
# ----------------------------------------------------------------------------
def claves_tabla():
    return [f"tab_{t}_{c}" for t in TIEMPOS for c in COLUMNAS]


CAMPOS_GENERALES = [
    # clave, etiqueta
    ("fecha", "Test date (dd/mm/yyyy)"),
    ("est_temp", "Stator – Ambient temperature (°C)"),
    ("est_hum", "Stator – Relative humidity (%)"),
    ("est_rocio", "Stator – Dew point (°C)"),
    ("est_voltaje", "Stator – Test voltage (V)"),
    ("est_tdev", "Stator – Winding temperature (°C)"),
    ("est_notas", "Stator – Remarks"),
    ("rot_temp", "Rotor – Ambient temperature (°C)"),
    ("rot_hum", "Rotor – Relative humidity (%)"),
    ("rot_rocio", "Rotor – Dew point (°C)"),
    ("rot_voltaje", "Rotor – Test voltage (V)"),
    ("rot_tdev", "Rotor – Winding temperature (°C)"),
    ("rot_r1min", "Rotor – Resistance at 1 min (MΩ)"),
    ("rot_notas", "Rotor – Remarks"),
]

# Unidades que se sugieren en las listas. Se acepta CUALQUIER número de unidad (01, 02, 21, 35…):
# la app lo lee de la hoja y lo agrega a las listas.
UNIDADES = ["10", "11", "12"]


def normalizar_unidad(texto):
    """«U-11», «Unidad 1», «TV-35», «02» → «11», «01», «35», «02» (2 dígitos). «» si no hay número."""
    import re
    m = re.search(r"\d{1,3}", str(texto or ""))
    if not m:
        return ""
    n = int(m.group())
    return f"{n:02d}" if n < 100 else str(n)


def es_unidad(u):
    import re
    return bool(re.fullmatch(r"\d{2,3}", str(u or "")))


def unidades_conocidas(extra=()):
    """Las sugeridas + las que ya aparecen en las pruebas, ordenadas."""
    us = {u for u in list(UNIDADES) + list(extra) if es_unidad(u)}
    return sorted(us, key=lambda u: int(u))

# Nombre del campo de la plantilla para el número de unidad ("Text1" en la
# plantilla actual). Si no existe en la plantilla, el programa lo busca solo (un campo cuyo nombre contenga "unidad", "unit",
# "einheit", "block" o "system"/"titel").
CAMPO_UNIDAD = "Text1"

CAMPOS_ENCABEZADO = [
    ("unidad", "Unit number (10, 11 or 12)"),
    ("kennwort", "Kennwort / Code word"),
    ("planta", "Kraftwerk code / Plant code"),
    ("tipo", "Typ/Teil / Type/Part"),
    ("orden", "Auftrags-Nr. / Order No."),
    ("megger_marca", "Megger – Brand"),
    ("megger_tipo", "Megger – Type"),
    ("megger_serie", "Megger – Serial"),
    ("termo_marca", "Thermo-hygrometer – Brand"),
    ("termo_tipo", "Thermo-hygrometer – Type"),
    ("termo_serie", "Thermo-hygrometer – Serial"),
]


def datos_vacios(plantilla: Path):
    d = {k: "" for k, _ in CAMPOS_GENERALES + CAMPOS_ENCABEZADO}
    d.update({k: "" for k in claves_tabla()})
    d.update({f"pi_{c}": "" for c in COLUMNAS})
    d.update(INSTRUMENTOS)
    # El encabezado del proyecto se toma de la plantilla
    try:
        f = PdfReader(str(plantilla)).get_fields() or {}
        val = lambda n: str(f.get(n, {}).get("/V") or "")
        d["kennwort"] = val("Kennwort")
        d["planta"] = val("KraftwerkCode")
        d["tipo"] = val("Teil_2")
        d["orden"] = val("MK-No-02")
        for n in campos_unidad(plantilla):
            if es_unidad(normalizar_unidad(val(n))) and val(n).strip().isdigit():
                d["unidad"] = normalizar_unidad(val(n))
                break
    except Exception:
        pass
    return d


def campos_unidad(plantilla):
    """Nombres de los campos de la plantilla donde va el número de unidad."""
    import re
    try:
        nombres = list((PdfReader(str(plantilla)).get_fields() or {}).keys())
    except Exception:
        return []
    if CAMPO_UNIDAD.strip() and CAMPO_UNIDAD.strip() in nombres:
        return [CAMPO_UNIDAD.strip()]
    patron = re.compile(r"unidad|unit\b|unit[ _-]?n|einheit|block|system ?/? ?tit|^system|titel", re.I)
    excluir = re.compile(r"messger|measurement|device|temperatur|wicklung|bemerk|remark", re.I)
    encontrados = [n for n in nombres if patron.search(n) and not excluir.search(n)]
    # Campos con nombre genérico ("Text1", "Texto2"…) cuyo valor actual es una unidad
    try:
        campos = PdfReader(str(plantilla)).get_fields() or {}
    except Exception:
        campos = {}
    genericos = re.compile(r"^(text|texto|textfield|campo|field)[ _-]?\d*$", re.I)
    for n in nombres:
        if n not in encontrados and genericos.match(n) and str(campos[n].get("/V") or "").strip().isdigit() \
                and es_unidad(normalizar_unidad(campos[n].get("/V"))):
            encontrados.append(n)
    return encontrados


# ----------------------------------------------------------------------------
# Lectura de fotos con Claude
# ----------------------------------------------------------------------------
# Las 3 hojas de cada unidad (orden fijo del protocolo)
HOJAS = {1: "stator protocol", 2: "stator 10-min results", 3: "rotor protocol"}
# Carpeta donde se guardan los PDF por defecto (se puede cambiar en la app)
CARPETA_PDF_DEFECTO = r"C:\Users\angel\OneDrive\SharedHost"


# Partes de la foto que se muestran al pasar el mouse sobre cada casilla
SECCIONES = ["unidad", "fecha", "encabezado", "condiciones_estator", "tabla_estator", "pi", "rotor",
             "instrumentos"]
NOMBRES_SECCION = {"unidad": "Unit", "fecha": "Date", "encabezado": "Header",
                   "condiciones_estator": "Stator conditions", "tabla_estator": "Stator table",
                   "pi": "Polarization index", "rotor": "Rotor", "instrumentos": "Instruments"}


def seccion_de_campo(k):
    if k in ("unidad", "fecha"):
        return k
    if k.startswith("est_"):
        return "condiciones_estator"
    if k.startswith("tab_"):
        return "tabla_estator"
    if k.startswith("pi_"):
        return "pi"
    if k.startswith("rot_"):
        return "rotor"
    if k.startswith(("megger_", "termo_")):
        return "instrumentos"
    return "encabezado"


PROMPT = """You are an assistant that transcribes handwritten field notes from an
insulation resistance test (megger) on a generator. The photos are of a
notebook or of the printed protocol sheets filled in by hand. Transcribe ONLY what is written; if a value
does not appear or is not legible, return null. Do not invent or calculate values (except the unit
conversion indicated). The notes are usually in Spanish.

Stator column mapping (the notes often use phases A/B/C or 1/2/3):
- Phase U = phase A  (e.g. "ΦA vs ΦB ΦC + tierra")
- Phase V = phase B  (e.g. "ΦB vs ΦC ΦA + tierra")
- Phase W = phase C  (e.g. "ΦC vs ΦA ΦB + tierra")
- total  = complete winding (e.g. "ΦABC vs tierra")

Units: ALL resistances must be returned in MΩ.
- GΩ → multiply by 1000 (1.83 GΩ = 1830).  kΩ → divide by 1000.
- The unit written in a cell applies to the following cells of the same
  column (marked with ✓ or without a unit) until another unit appears.
  E.g.: "715 MΩ" then "1.60 GΩ" → 715 and 1600.

NEVER INVENT OR INTERPOLATE VALUES. Transcribe ONLY the time rows that
exist written in the photo. Many formats have no 1:30 or 2:30 rows (or other
times): in that case do NOT return readings for those times. An empty cell
or one crossed out without a legible value is null. In "tiempos_en_notas" write the list of
the times that appear as rows in the table of the photo, in mm:ss format.

Valid table times: 00:15, 00:30, 00:45, 01:00, 01:30, 02:00, 02:30,
03:00, 04:00, 05:00, 06:00, 07:00, 08:00, 09:00, 10:00.

The polarization index may appear as "IP" or "PI". Do NOT confuse it with
"IAR"/"DAR" (dielectric absorption ratio, 1 min/30 s): that one is not in the protocol.
The photo may be rotated (90° or 180°): read it in the correct orientation. The zones
("zona", "zona_caracteres") are ALWAYS in coordinates of the image as it is
received (not rotated).
In "giro_lectura" state how many degrees (0, 90, 180 or 270) the photo must be rotated
CLOCKWISE for the text to be upright.
Phases may be noted by color: Rojo/Red = A (U), Blanco/White = B (V), Negro/Black = C (W).
Times may be written "15 s", "1,30 m", "2:30", "10 m", etc.
A rotor value may be noted in the margin (e.g. "rotor 11.57 GΩ").
The rotor test is usually at 500 VDC, 1 minute.
If the ambient temperature/humidity is noted only once, assign it to the stator;
also put it on the rotor only if the notes indicate it applies to the rotor.
TEST DATE: return it as YYYY-MM-DD. In Mexico the day is written first
(DD/MM/YY or DD/MM/YYYY), sometimes with the month in letters (Spanish) or with the weekday:
"Jueves 08/oct/26", "MIÉRCOLES 07/octubre/2026", "7 de oct. 2026" -> 2026-10-07.
IGNORE the camera or phone marks overlaid on the photo (e.g.
"Galaxy A26 5G  12 de octubre de 2026 11:28 a.m."): that is the date the photo was
taken, NOT the test date. If no test date is written, return null and
report it in "problemas" with field "fecha".

READING PROBLEMS (very important, the handwriting can be difficult):
For each value you cannot read with confidence (confusing digit such as 1/7, 3/8,
5/6 or 0/6, doubtful decimal point, cross-outs, blurry, cut off, doubtful unit) or that
should be there and you cannot find, add an item to "problemas":
- campo: the field code (list below).
- valor_sugerido: your best reading, in the field's units (MΩ for
  resistances), as text; null if you have none.
- alternativas: other possible readings, in the same units, as text.
- motivo: short explanation in English (e.g. "the second digit looks like 1 or 7").
- foto: number of the photo where it is (1, 2, …).
- zona: approximate rectangle of THAT whole number in the photo, as fractions
  0–1 of the width/height (x0,y0 top-left corner; x1,y1 bottom-right),
  with some margin. If you do not know where it is, omit it.
- caracteres_dudosos: ONLY the character(s) you cannot make out (e.g. "8" of
  "16.87", or "." if you doubt the decimal point).
- zona_caracteres: rectangle fitted ONLY to those doubtful characters, same
  format as "zona". Omit it if the doubt is about the whole number.
In the normal field put your best reading anyway; leave it null only if it
truly cannot be read. Do not report fields that simply were not noted (for
example the dew point if it was never measured).
PRINTED PROTOCOL SHEETS (Siemens Energy) FILLED IN BY HAND: usually 3 sheets per
unit. Ignore the printed header text (Kennwort, Order No., Plant code…).
- Stator sheet 1/2 «Ständer-Isolationswiderstandsmessung»: STATOR conditions
  (Temperatur = temp_ambiente, Rel. Luftfeuchtigkeit = humedad, Taupunkt/Dew point =
  punto_rocio), Prüfspannung/Test Voltage = voltaje, Wicklungstemperatur = temp_devanado.
- Stator sheet 2/2: the table. «Gesamte Wicklung / Total Winding» = total; Phase U/V/W =
  U/V/W. PI_Ges = pi.total, PI_U/PI_V/PI_W = pi.U/V/W (copy them exactly as written).
- Rotor 1/1 «Rotor-Isolationswiderstandsmessung»: ROTOR conditions, voltage,
  temp_devanado and «Isolationswiderstand nach 1 min» = rotor resistance at 1 min (MΩ).
«Verwendete Messgeräte / Measurement Devices» goes in "instrumentos": Widerstandsmessgerät =
megger_*, Temperaturmessgerät (and Taupunktmessgerät) = termo_* (brand, type, serial as written).
If they are not written, leave them null.
The «Temperatur/Temperature» row is ALWAYS in °C even if «%» was written by hand. The unit and
the date are usually handwritten next to the title («GEN. ELECT. U-11») and in «Datum/Date».
The three sheets belong to the same test: do not report as a problem what is on another sheet.
PARTIAL PHOTO: the photo may show only part of the test (e.g. only the
table, only the rotor or only the ambient conditions). Transcribe what you see and
do NOT report as a problem what simply does not appear in this photo.

SEVERAL TESTS: if the photos are from different tests (different date, equipment or
generator, e.g. "TV-10" and "U-10"), do NOT mix data: use ONLY the
test of Photo 1 (and the other photos of that same test) and explain it
in "problema_general" stating which photo belongs to which test (equipment and date), so
the user can read each test separately.

If there is a general problem (blurry, shaken or dark photo, table cut off, you
cannot find the table or the notes are not from this test), explain it in
"problema_general" with a concrete suggestion for taking a better photo.

UNIT: number of the unit/generator in the notes (e.g. "Gen. Elect TV-10", "U-10", "U12",
"Unidad 11", "U-01", "U-35" -> "10", "12", "11", "01", "35"). Any unit number is valid: return
only its digits with 2 digits (01, 02, 10, 21, 35…). If it does not appear or cannot be understood,
return null and report it in "problemas" with field "unidad", your best reading in valor_sugerido
and its "zona".

SHEET TYPE: in "hoja" say which sheet the photo is: 1 = stator protocol (Ständer… sheet 1/2:
ambient conditions, test voltage, winding temperature, measurement devices), 2 = stator 10-minute
results (sheet 2/2: the table of times 00:15…10:00 and the PIs), 3 = rotor protocol
(Rotor-Isolationswiderstandsmessung). Use 0 for a notebook page or anything else.

LOCATION OF THE SECTIONS (the user compares the photo with the captured values): in "secciones"
give the rectangle (fractions 0–1 of the image as received, same format as "zona") of
each part that appears in THIS photo; null if it does not appear in it:
- unidad: where the unit is written; fecha: where the test date is written;
- encabezado: project data (Kennwort, Plant code, Order No…);
- condiciones_estator: stator temperature, humidity, dew point, voltage and winding temperature;
- tabla_estator: ONLY the data rows of the table, from the top edge of the first time
  row to the bottom edge of the last one (WITHOUT the title row), full width including the
  time column;
- pi: the polarization indexes (IP/PI);
- rotor: rotor data (conditions, voltage, resistance at 1 min);
- instrumentos: table of measurement devices (Verwendete Messgeräte).

Field codes: unidad; fecha; estator.temp_ambiente, estator.humedad,
estator.punto_rocio, estator.temp_devanado, estator.voltaje;
tabla.MM:SS.total | .U | .V | .W  (e.g.: tabla.09:00.W);
pi.total, pi.U, pi.V, pi.W; rotor.temp_ambiente, rotor.humedad,
rotor.punto_rocio, rotor.temp_devanado, rotor.voltaje, rotor.resistencia_1min.

Call the registrar_protocolo tool with the data."""

_num = {"type": ["number", "null"]}
HERRAMIENTA = {
    "name": "registrar_protocolo",
    "description": "Records the values transcribed from the notes.",
    "input_schema": {
        "type": "object",
        "properties": {
            "fecha": {"type": ["string", "null"]},
            "unidad": {"type": ["string", "null"], "description": "Unit number, 2 digits (01, 10, 35…)"},
            "estator": {
                "type": "object",
                "properties": {
                    "temp_ambiente_c": _num,
                    "humedad_relativa_pct": _num,
                    "punto_rocio_c": _num,
                    "temp_devanado_c": _num,
                    "voltaje_prueba_v": _num,
                    "lecturas": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "tiempo": {"type": "string", "description": "mm:ss"},
                                "total_mohm": _num,
                                "fase_u_mohm": _num,
                                "fase_v_mohm": _num,
                                "fase_w_mohm": _num,
                            },
                            "required": ["tiempo"],
                        },
                    },
                    "pi_total": _num, "pi_u": _num, "pi_v": _num, "pi_w": _num,
                    "observaciones": {"type": ["string", "null"]},
                },
            },
            "rotor": {
                "type": "object",
                "properties": {
                    "temp_ambiente_c": _num,
                    "humedad_relativa_pct": _num,
                    "punto_rocio_c": _num,
                    "temp_devanado_c": _num,
                    "voltaje_prueba_v": _num,
                    "resistencia_1min_mohm": _num,
                    "observaciones": {"type": ["string", "null"]},
                },
            },
            "instrumentos": {
                "type": "object",
                "description": "Only if they are written on the sheet (Verwendete Messgeräte).",
                "properties": {k: {"type": ["string", "null"]} for k in (
                    "megger_marca", "megger_tipo", "megger_serie",
                    "termo_marca", "termo_tipo", "termo_serie")},
            },
            "problemas": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "campo": {"type": "string"},
                        "valor_sugerido": {"type": ["string", "null"]},
                        "alternativas": {"type": "array", "items": {"type": "string"}},
                        "motivo": {"type": "string"},
                        "foto": {"type": ["integer", "null"]},
                        "caracteres_dudosos": {"type": ["string", "null"]},
                        "zona_caracteres": {
                            "type": ["object", "null"],
                            "properties": {"x0": {"type": "number"}, "y0": {"type": "number"},
                                           "x1": {"type": "number"}, "y1": {"type": "number"}},
                        },
                        "zona": {
                            "type": ["object", "null"],
                            "properties": {"x0": {"type": "number"}, "y0": {"type": "number"},
                                           "x1": {"type": "number"}, "y1": {"type": "number"}},
                        },
                    },
                    "required": ["campo", "motivo"],
                },
            },
            "problema_general": {"type": ["string", "null"]},
            "secciones": {
                "type": "object",
                "description": "Rectangle of each section in this photo (null if it does not appear).",
                "properties": {n: {"type": ["object", "null"],
                                   "properties": {c: {"type": "number"} for c in ("x0", "y0", "x1", "y1")}}
                               for n in SECCIONES},
            },
            "tiempos_en_notas": {"type": "array", "items": {"type": "string"},
                                 "description": "Times (mm:ss) that exist as rows in the table of the photo."},
            "hoja": {"type": ["integer", "null"],
                     "description": "1 stator protocol, 2 stator 10-min results, 3 rotor protocol, 0 other."},
            "giro_lectura": {"type": ["integer", "null"],
                             "description": "Degrees (0, 90, 180 or 270) the photo must be rotated "
                                            "clockwise to read it upright."},
        },
        "required": ["estator", "rotor"],
    },
}


class ErrorLectura(Exception):
    """Error con un mensaje claro para el usuario (titulo, explicación)."""

    def __init__(self, titulo, texto):
        super().__init__(f"{titulo}: {texto}")
        self.titulo, self.texto = titulo, texto


def abrir_imagen(ruta):
    """Abre una foto con la orientación correcta (EXIF) en RGB."""
    from PIL import Image, ImageOps
    try:
        try:  # soporte opcional para fotos .heic de iPhone
            import pillow_heif
            pillow_heif.register_heif_opener()
        except Exception:
            pass
        return ImageOps.exif_transpose(Image.open(ruta)).convert("RGB")
    except Exception as ex:
        raise ErrorLectura("A photo could not be opened",
                           f"«{Path(ruta).name}» could not be opened ({ex}). "
                           "Try saving it as JPG or PNG.") from ex


def preparar_imagen(ruta, lado_max=2200):
    """Corrige orientación, reduce tamaño y codifica en JPEG base64."""
    img = abrir_imagen(ruta)
    img.thumbnail((lado_max, lado_max))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    return base64.standard_b64encode(buf.getvalue()).decode()


ARCHIVO_CLAVE = CARPETA / "api_key.txt"


# Mientras estamos en prueba la app NO usa la clave de API (lectura gratis con claude.ai o
# captura asistida). Para volver a mostrar la clave y el asistente de 4 pasos: USAR_API = True
USAR_API = False
CLAVE_PRUEBA = "prueba"  # valor por defecto: modo prueba con datos de ejemplo


def _archivo_clave_usuario():
    """Copia persistente en la carpeta del usuario (funciona aunque el .exe esté
    en una carpeta sin permiso de escritura, p. ej. Archivos de programa)."""
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    return Path(base) / "ProtocoloAislamiento" / "api_key.txt"


def obtener_api_key():
    """Clave de API: CLAVE_API, variable ANTHROPIC_API_KEY o la clave guardada.
    Si no hay ninguna devuelve "prueba" (modo prueba)."""
    k = CLAVE_API.strip() or os.environ.get("ANTHROPIC_API_KEY", "").strip()
    for archivo in (ARCHIVO_CLAVE, _archivo_clave_usuario()):
        if k:
            break
        try:
            if archivo.exists():
                k = archivo.read_text(encoding="utf-8").strip()
        except OSError:
            pass
    return k or CLAVE_PRUEBA


def es_modo_prueba(clave=None):
    clave = obtener_api_key() if clave is None else clave
    return clave.strip().lower() in ("", CLAVE_PRUEBA)


def guardar_api_key(clave):
    """Guarda la clave para que no se vuelva a pedir. Devuelve dónde quedó."""
    clave = clave.strip() or CLAVE_PRUEBA
    os.environ["ANTHROPIC_API_KEY"] = "" if clave == CLAVE_PRUEBA else clave
    guardado = None
    for archivo in (ARCHIVO_CLAVE, _archivo_clave_usuario()):
        try:
            archivo.parent.mkdir(parents=True, exist_ok=True)
            archivo.write_text(clave, encoding="utf-8")
            guardado = guardado or archivo
        except OSError:
            pass
    return guardado


# Datos de ejemplo del modo prueba (notas del generador TV-10, 08/oct/2026)
def lectura_de_prueba():
    G = lambda xs: [round(v * 1000) for v in xs]
    U = G([1.83, 3.69, 5.48, 7.08, 9.92, 12.42, 14.77, 16.94, 21.0, 24.8, 28.2, 31.4, 34.5, 37.5, 40.4])
    V = G([1.74, 3.45, 5.07, 6.49, 8.99, 11.18, 13.25, 15.14, 18.57, 21.6, 24.4, 27.2, 29.5, 31.6, 33.8])
    W = G([1.88, 3.80, 5.61, 7.19, 10.0, 12.45, 14.75, 16.87, 20.8, 24.2, 27.4, 30.4, 33.5, 36.1, 38.5])
    T = [715] + G([1.60, 2.37, 3.0, 4.31, 5.52, 6.63, 7.70, 9.58, 11.26, 12.77, 14.14, 15.42, 16.56, 17.71])
    lect = [{"tiempo": t_legible(t), "total_mohm": a, "fase_u_mohm": b, "fase_v_mohm": c, "fase_w_mohm": e}
            for t, a, b, c, e in zip(TIEMPOS, T, U, V, W)]
    lect[13]["fase_w_mohm"] = None  # para mostrar cómo se pide un valor no encontrado
    return {
        "fecha": "2026-10-08",
        "unidad": "10",
        "estator": {"temp_ambiente_c": 30.9, "humedad_relativa_pct": 68.5, "voltaje_prueba_v": 5000,
                    "lecturas": lect, "pi_total": 5.90, "pi_u": 5.71, "pi_v": 5.21, "pi_w": 5.36,
                    "observaciones": "TEST MODE – sample data"},
        "rotor": {"voltaje_prueba_v": 500, "resistencia_1min_mohm": 4510},
        "problemas": [
            {"campo": "tabla.03:00.W", "valor_sugerido": "16870", "alternativas": ["16670"],
             "motivo": "(Example) The third digit looks like 8 or 6.", "foto": 1,
             "caracteres_dudosos": "8"},
            {"campo": "estator.punto_rocio", "valor_sugerido": "24.4", "alternativas": [],
             "motivo": "(Example) There is a loose «24.4» without a label; it could be the dew point.", "foto": 1},
        ],
        "problema_general": "TEST MODE: this is sample data, your photos were NOT read. "
                            "Set up your key with the «API key wizard» to read your notes.",
    }


# ----------------------------------------------------------------------------
# Asistente de clave API: 4 pasos y prueba de la clave
# ----------------------------------------------------------------------------
URL_CONSOLA = "https://platform.claude.com/"
URL_SALDO = "https://platform.claude.com/settings/billing"
URL_CLAVES = "https://platform.claude.com/settings/keys"

PASOS_CLAVE = [
    ("Go to the Claude console",
     "Sign in (or create an account) in the Claude developer console. "
     "It is different from claude.ai: a claude.ai subscription does not include API usage.",
     "Open console", URL_CONSOLA),
    ("Add credit",
     "In «Billing» add a payment method and buy credits. Each photo reading "
     "uses a small amount of that balance.",
     "Open billing", URL_SALDO),
    ("Create the key",
     "In «API Keys» click «Create Key», give it a name (e.g. «Protocols») and copy the "
     "whole key (it starts with «sk-ant-»). It is shown only once.",
     "Open API Keys", URL_CLAVES),
    ("Paste it here and test it",
     "Paste the key in the box and click «Test key». It is saved on this computer automatically.",
     None, None),
]


def probar_clave(clave):
    """Prueba la clave con una llamada mínima. Devuelve (ok, paso_a_revisar 1-4 o None, título, texto)."""
    clave = (clave or "").strip()
    if es_modo_prueba(clave):
        return (False, 1, "No key",
                "You do not have a key set up yet. Follow steps 1 to 4.")
    if not clave.startswith("sk-ant-"):
        return (False, 3, "That does not look like an API key",
                "Keys start with «sk-ant-». Copy the whole key again (step 3) "
                "or create a new one if you no longer have it.")
    try:
        import anthropic
        anthropic.Anthropic(api_key=clave).messages.create(
            model=MODELO, max_tokens=1, messages=[{"role": "user", "content": "ok"}])
        return (True, None, "Key ready ✓", "The key works. You can now read your photos with Claude.")
    except Exception as ex:
        nombre, msg = type(ex).__name__, str(ex).lower()
        if nombre in ("AuthenticationError", "PermissionDeniedError"):
            return (False, 3, "The key is not valid",
                    "The key was rejected (copied wrong, deleted or expired). Create a new one in "
                    "step 3 and paste it in step 4.")
        if "credit" in msg or "balance" in msg or "billing" in msg:
            return (False, 2, "No credit",
                    "The key is correct but the account has no credits. Add credit in step 2 "
                    "and test again (you do not need another key).")
        if nombre in ("APIConnectionError", "APITimeoutError"):
            return (False, None, "No connection",
                    "Could not connect to the internet or to Claude. Check your connection and test again. "
                    "Without internet you can keep filling in the protocol by hand.")
        err = traducir_error(ex)
        paso = 2 if nombre == "RateLimitError" else None
        return (False, paso, err.titulo, err.texto)


class LecturaCancelada(Exception):
    """La lectura se canceló a petición del usuario."""


class Cancelacion:
    """Señal de cancelación compartida entre la ventana y el hilo de lectura."""

    def __init__(self):
        import threading
        self._evento = threading.Event()
        self.streams = set()  # una conexión por foto que se está leyendo

    def cancelar(self):
        self._evento.set()
        for s in list(self.streams):  # corta las conexiones aunque Claude aún no responda
            try:
                s.close()
            except Exception:
                pass

    @property
    def activa(self):
        return self._evento.is_set()

    def revisar(self):
        if self.activa:
            raise LecturaCancelada()


def leer_fotos(rutas, progreso=None, cancelacion=None, completar=True):
    """Envía las fotos a Claude y devuelve (datos_planos_parciales, dudas).

    progreso(fraccion, texto): callback opcional. fraccion=None significa
    "esperando, sin avance medible" (barra en movimiento continuo).
    cancelacion: objeto Cancelacion opcional; si se activa lanza LecturaCancelada.
    """
    avisar = progreso or (lambda f, t: None)
    cancel = cancelacion or Cancelacion()
    clave = obtener_api_key()
    if es_modo_prueba(clave):
        raise ErrorLectura("Test mode",
                           "Set it up with the «API key wizard» (left panel).")
    import anthropic
    client = anthropic.Anthropic(api_key=clave)

    # Etapa 1 (0–15 %): preparar imágenes
    contenido = []
    for i, r in enumerate(rutas, 1):
        cancel.revisar()
        avisar(0.15 * (i - 1) / len(rutas), f"Preparing photo {i} of {len(rutas)}…")
        contenido.append({"type": "text", "text": f"Photo {i}:"})
        contenido.append({"type": "image", "source": {
            "type": "base64", "media_type": "image/jpeg", "data": preparar_imagen(r)}})
    contenido.append({"type": "text", "text": PROMPT})

    # Etapa 2: enviar y esperar a que Claude empiece a responder
    avisar(None, "Sending photos and waiting for Claude…")

    # Etapa 3 (20–98 %): recibir datos; avanza con cada fila de la tabla recibida
    cancel.revisar()
    stream_actual = [None]
    try:
        with client.messages.stream(
            model=MODELO, max_tokens=16000,
            tools=[HERRAMIENTA],
            tool_choice={"type": "tool", "name": "registrar_protocolo"},
            messages=[{"role": "user", "content": contenido}],
        ) as stream:
            stream_actual[0] = stream
            cancel.streams.add(stream)
            cancel.revisar()
            resp = _recibir(stream, avisar, cancel)
    except LecturaCancelada:
        raise
    except Exception as ex:
        if cancel.activa:  # el error vino de cerrar la conexión al cancelar
            raise LecturaCancelada()
        raise traducir_error(ex) from ex
    finally:
        cancel.streams.difference_update([s_ for s_ in list(cancel.streams) if s_ is stream_actual[0]])
    cancel.revisar()
    avisar(0.97, "Data received")
    bloque = next((b for b in resp.content if b.type == "tool_use"), None)
    if bloque is None:
        raise ErrorLectura("Claude returned no data",
                           "I could not interpret the photos. Try again or use clearer photos.")
    d, info = extraccion_a_planos(bloque.input, completar=completar)
    if getattr(resp, "stop_reason", "") == "max_tokens":
        info["general"] = (info["general"] + " " if info["general"] else "") + \
            "The response was cut off before finishing; some values may be missing."
    leidos = sum(1 for k in claves_tabla() if d.get(k))
    if completar and leidos < 8 and not info["general"]:
        info["general"] = (f"I only found {leidos} values of the stator table. "
                           "Check that the photo shows the whole table, straight on, "
                           "with good light and no glare.")
    return d, info


def traducir_error(ex):
    """Convierte errores técnicos de la API en un mensaje claro."""
    if isinstance(ex, ErrorLectura):
        return ex
    nombre = type(ex).__name__
    msg = str(ex)
    tabla = {
        "AuthenticationError": ("Invalid API key",
                                "The key was not accepted. Open the «API key wizard» (step 3 of 4)."),
        "PermissionDeniedError": ("No permission",
                                  "The key does not have permission to use this model."),
        "RateLimitError": ("Too many requests or no credit",
                           "Wait a minute and try again. If it persists, check the balance "
                           "of your API account."),
        "APIConnectionError": ("No connection",
                               "Could not connect to Claude. Check your internet connection "
                               "or the network proxy/firewall."),
        "APITimeoutError": ("Timed out",
                            "Claude took too long to respond. Try again, perhaps with fewer photos."),
        "InternalServerError": ("Claude service failing",
                                "Temporary service failure. Try again in a few minutes."),
        "OverloadedError": ("Claude service overloaded",
                            "The service is overloaded. Try again in a few minutes."),
        "NotFoundError": ("Model not available",
                          f"The model «{MODELO}» is not available for your key."),
    }
    if nombre in tabla:
        return ErrorLectura(*tabla[nombre])
    if nombre == "BadRequestError":
        if "image" in msg.lower():
            return ErrorLectura("Problem with an image",
                                "A photo was not accepted (too large or unusual format). "
                                "Remove it or save it as JPG.")
        if "credit" in msg.lower() or "balance" in msg.lower():
            return ErrorLectura("No credit", "Your API account does not have enough credit.")
        return ErrorLectura("Request rejected", msg[:300])
    if "overloaded" in msg.lower():
        return ErrorLectura(*tabla["OverloadedError"])
    return ErrorLectura("Unexpected error", f"{nombre}: {msg[:300]}")


def _recibir(stream, avisar, cancel):
    """Consume el stream de Claude actualizando el progreso por cada fila recibida."""
    recibido = ""
    etapa_vista = None
    for ev in stream:
        cancel.revisar()
        if getattr(ev, "type", "") != "input_json":
            continue
        recibido += getattr(ev, "partial_json", "") or ""
        filas = min(recibido.count('"tiempo"'), len(TIEMPOS))
        etapa = (filas, '"rotor"' in recibido)
        if etapa == etapa_vista:
            continue
        etapa_vista = etapa
        if etapa[1]:
            avisar(0.95, "Reading rotor data…")
        elif filas == 0:
            avisar(0.2, "Reading ambient conditions…")
        else:
            avisar(0.2 + 0.72 * filas / len(TIEMPOS),
                   f"Reading stator table: row {filas} of {len(TIEMPOS)}…")
    return stream.get_final_message()


# ----------------------------------------------------------------------------
# Captura asistida (sin internet)
# ----------------------------------------------------------------------------
TIEMPOS_FORMATO = [t for t in TIEMPOS if t not in ("0130", "0230")]  # formato impreso: 13 filas


def interpretar_resistencia(texto, unidad_defecto="G"):
    """'2.22' -> 2220 (MΩ, con GΩ por defecto); '805M' -> 805; '1,779 G' -> 1779; '500k' -> 0.5.
    Devuelve (valor_en_MΩ como texto, None) o ("", mensaje de error)."""
    import re
    t = str(texto or "").strip().replace(",", ".").replace(" ", "")
    if not t:
        return "", None
    m = re.fullmatch(r"(\d+(?:\.\d+)?|\.\d+)\s*([gGmMkK]?)[ΩΩohmOHM]*", t)
    if not m:
        return "", f"I do not understand «{texto}». Type a number, e.g. 2.22 (GΩ) or 805M (MΩ)."
    num, u = float(m.group(1)), (m.group(2) or unidad_defecto).upper()
    factor = {"G": 1000, "M": 1, "K": 0.001}[u]
    return fmt(round(num * factor, 3)), None


def franja_fila(calib, k, n):
    """Zona (fracciones de la imagen ya girada) de la fila k de n, a partir de la calibración
    {'y1': centro de la primera fila, 'y2': centro de la última, 'x0', 'x1'}."""
    y1, y2 = calib["y1"], calib["y2"]
    paso = (y2 - y1) / (n - 1) if n > 1 else 0.03
    y = y1 + paso * k
    media = abs(paso) * 0.55 or 0.015
    return (calib.get("x0", 0.0), max(0.0, y - media), calib.get("x1", 1.0), min(1.0, y + media))


def fmt(v):
    """Número -> texto limpio ('' si no hay valor)."""
    if v is None or v == "":
        return ""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v).strip()
    return str(int(f)) if f == int(f) else f"{f:g}"


# Código de campo que usa Claude -> (clave interna, descripción legible)
def _mapa_codigos():
    m = {"fecha": ("fecha", "Date"), "unidad": ("unidad", "Unit number")}
    for pref, nom, sec in (("est", "estator", "Stator"), ("rot", "rotor", "Rotor")):
        for suf, cod, txt in (("temp", "temp_ambiente", "ambient temperature"),
                              ("hum", "humedad", "relative humidity"),
                              ("rocio", "punto_rocio", "dew point"),
                              ("tdev", "temp_devanado", "winding temperature"),
                              ("voltaje", "voltaje", "test voltage")):
            m[f"{nom}.{cod}"] = (f"{pref}_{suf}", f"{sec} – {txt}")
    m["rotor.resistencia_1min"] = ("rot_r1min", "Rotor – resistance at 1 min (MΩ)")
    nombres = {"total": "Total winding", "U": "Phase U (A)", "V": "Phase V (B)", "W": "Phase W (C)"}
    for c, n in nombres.items():
        m[f"pi.{c.lower()}"] = (f"pi_{c}", f"PI – {n}")
        for t in TIEMPOS:
            m[f"tabla.{t_legible(t)}.{c.lower()}"] = (f"tab_{t}_{c}", f"{n} at {t_legible(t)} (MΩ)")
    return m


MAPA_CODIGOS = _mapa_codigos()
ETIQUETAS = {clave: txt for clave, txt in MAPA_CODIGOS.values()}


def codigo_a_clave(codigo):
    c = str(codigo).strip().lower().replace(" ", "")
    if c in MAPA_CODIGOS:
        return MAPA_CODIGOS[c][0]
    # tolera "tabla.9:00.W" o "tabla.0900.w"
    partes = c.split(".")
    if len(partes) == 3 and partes[0] == "tabla":
        t = "".join(ch for ch in partes[1] if ch.isdigit()).zfill(4)
        return MAPA_CODIGOS.get(f"tabla.{t_legible(t)}.{partes[2]}", (None,))[0]
    return None


NOMBRES_FASE = {"total": "Total winding (ΦABC vs ground)", "U": "Phase U (A)",
                "V": "Phase V (B)", "W": "Phase W (C)"}


def ubicacion_campo(clave):
    """Para una celda de la tabla devuelve (tiempo, fase) legibles; si no, None."""
    if clave and clave.startswith("tab_"):
        _, t, c = clave.split("_")
        return t_legible(t), NOMBRES_FASE.get(c, c)
    if clave and clave.startswith("pi_"):
        return "Polarization index", NOMBRES_FASE.get(clave[3:], clave[3:])
    return None


def girar_zona(z, grados):
    """Convierte una zona (fracciones 0–1) de la foto original a la foto girada
    `grados` en sentido horario (0, 90, 180, 270)."""
    if not z:
        return z
    x0, y0, x1, y1 = z
    g = grados % 360
    if g == 90:
        return (1 - y1, x0, 1 - y0, x1)
    if g == 180:
        return (1 - x1, 1 - y1, 1 - x0, 1 - y0)
    if g == 270:
        return (y0, 1 - x1, y1, 1 - x0)
    return z


def girar_imagen(img, grados):
    return img.rotate(-(grados % 360), expand=True) if grados % 360 else img


def _zona(z):
    try:
        x0, y0, x1, y1 = (min(max(float(z[k]), 0.0), 1.0) for k in ("x0", "y0", "x1", "y1"))
        if x1 - x0 > 0.005 and y1 - y0 > 0.005:
            return (x0, y0, x1, y1)
    except (TypeError, KeyError, ValueError):
        pass
    return None


# ----------------------------------------------------------------------------
# Orientación y tipo de hoja detectados en la propia foto (sin internet, ~0.05 s por foto)
# ----------------------------------------------------------------------------
HOJA_DE_SECCION = {"condiciones_estator": 1, "instrumentos": 1, "encabezado": 1,
                   "tabla_estator": 2, "pi": 2, "rotor": 3}
_CACHE_RASGOS = {}


def _rasgos_foto(ruta):
    """(giro_para_enderezar, hoja) de una hoja impresa, mirando sus líneas y renglones de texto.
    giro: grados en sentido horario (0 si no hay seguridad). hoja: 2 = la tabla grande de resultados
    a 10 min, -1 = otra hoja (estator o rotor), 0 = no se reconoce. Sin numpy devuelve (0, 0)."""
    try:
        clave = (str(ruta), Path(ruta).stat().st_mtime)
    except OSError:
        return 0, 0
    if clave in _CACHE_RASGOS:
        return _CACHE_RASGOS[clave]
    try:
        import numpy as np
        from PIL import ImageFilter
        g = abrir_imagen(ruta).convert("L")
        g.thumbnail((1200, 1200))
        a = np.asarray(g, dtype=np.float32)
        b = np.asarray(g.filter(ImageFilter.BoxBlur(15)), dtype=np.float32)
        m = a < b - 15

        def corridas(mat):  # por fila: largo de la corrida oscura más larga, y las corridas
            r = np.zeros((mat.shape[0], mat.shape[1] + 2), np.int8)
            r[:, 1:-1] = mat
            d = np.diff(r, axis=1)
            filas = []
            for y in range(mat.shape[0]):
                st, en = np.flatnonzero(d[y] == 1), np.flatnonzero(d[y] == -1)
                filas.append((st, en))
            return filas

        def lineas(mat, frac=0.3):
            largos = np.array([(en - st).max() if len(st) else 0 for st, en in corridas(mat)])
            f = np.flatnonzero(largos >= frac * mat.shape[1])
            return int((np.diff(f) > 3).sum() + (1 if len(f) else 0))

        def sin_lineas(mat):
            out = mat.copy()
            for vista in (out, out.T):
                for y, (st, en) in enumerate(corridas(vista)):
                    for s_, e_ in zip(st, en):
                        if e_ - s_ > 40:
                            vista[y, s_:e_] = False
            return out

        def nitidez(mat):
            p = mat.sum(1).astype(float)
            return float((np.diff(p) ** 2).mean() / (p.mean() ** 2 + 1e-6))

        def asimetria(mat):  # >0: renglones al derecho (la tinta se carga hacia la base del renglón)
            p = mat.sum(1).astype(float)
            if not (p > 0).any():
                return 0.0
            on = p > max(2, np.percentile(p[p > 0], 30)) * 0.5
            tot = w = 0.0
            y, H = 0, len(p)
            while y < H:
                if on[y]:
                    s_ = y
                    while y < H and on[y]:
                        y += 1
                    if 6 <= y - s_ <= 60:
                        seg = p[s_:y]
                        c = (seg * np.arange(y - s_)).sum() / seg.sum()
                        tot += (c - (y - s_ - 1) / 2) / (y - s_) * seg.sum()
                        w += seg.sum()
                else:
                    y += 1
            return tot / w if w else 0.0

        lh, lv = lineas(m), lineas(m.T)
        t = sin_lineas(m)
        nh, nv = nitidez(t), nitidez(t.T)
        if max(lh, lv) >= 8 and (lh >= 2 * lv or lv >= 2 * lh):
            vertical = lv > lh  # hoja con tabla: los renglones de la tabla mandan
        elif max(nh, nv) >= 1.8 * min(nh, nv):
            vertical = nv > nh
        else:
            vertical = None  # no hay seguridad (p. ej. cuaderno cuadriculado): no se gira
        if vertical is None:
            giro = 0
        elif vertical:
            giro = 90 if asimetria(np.rot90(t, k=-1)) > 0 else 270
        else:
            giro = 0 if asimetria(t) >= -0.004 else 180
        filas, cols = max(lh, lv), min(lh, lv)
        if filas >= 12 and cols >= 2:
            hoja = 2   # tabla grande de resultados a 10 min (muchos renglones y columnas largas)
        elif filas <= 9 or cols <= 1:
            hoja = -1  # otra hoja (protocolo de estator o de rotor): sin la tabla grande
        else:
            hoja = 0   # no se sabe
        res = (giro, hoja)
    except Exception:
        res = (0, 0)
    _CACHE_RASGOS[clave] = res
    return res


def giro_local(ruta):
    return _rasgos_foto(ruta)[0]


def hoja_local(ruta):
    return _rasgos_foto(ruta)[1]


def _cuadra(hoja, clase):
    """¿La hoja que dijo Claude es compatible con lo que se ve en la foto? (None = no se sabe)"""
    if not clase or hoja not in HOJAS:
        return None
    return (hoja == 2) == (clase == 2)


def corregir_asignacion(lecturas, rutas):
    """Si claude.ai confundió qué foto era cuál (la lectura del rotor quedó en la foto de la tabla,
    p. ej.), intercambia las lecturas para que cada una quede con la foto de SU hoja.
    lecturas: {índice_foto: (datos, info, n)}. Solo actúa con hojas impresas que se reconocen con
    seguridad en la foto. Devuelve cuántos intercambios hizo."""
    if not any(info.get("hoja") in HOJAS for _, info, _ in lecturas.values()):
        return 0  # cuaderno u otro formato: no se toca
    idx = list(range(len(rutas)))
    clase = {i: hoja_local(rutas[i]) if rutas[i] else 0 for i in idx}

    def hoja(i):
        return lecturas[i][1].get("hoja") if i in lecturas else None
    cambios, hubo = 0, True
    while hubo:
        hubo = False
        for a_ in idx:
            for b_ in idx:
                if a_ >= b_ or not clase[a_] or not clase[b_] or (a_ not in lecturas and b_ not in lecturas):
                    continue
                ha, hb = hoja(a_), hoja(b_)
                antes = bool(_cuadra(ha, clase[a_])) + bool(_cuadra(hb, clase[b_]))
                despues = bool(_cuadra(ha, clase[b_])) + bool(_cuadra(hb, clase[a_]))
                if despues > antes:
                    la, lb = lecturas.pop(a_, None), lecturas.pop(b_, None)
                    if lb is not None:
                        lecturas[a_] = lb
                    if la is not None:
                        lecturas[b_] = la
                    cambios += 1
                    hubo = True
    if cambios:
        registrar_envio(f"lectura: {cambios} intercambio(s) foto↔lectura corregidos por la hoja detectada")
    return cambios


def confirmar_hojas(validos, rutas):
    """Marca si la hoja que dijo Claude coincide con la que se ve en la foto."""
    for i, d, info in validos:
        if info.get("hoja") in HOJAS and i < len(rutas) and rutas[i]:
            info["hoja_confirmada"] = bool(_cuadra(info["hoja"], hoja_local(rutas[i])))


def hoja_de_lectura(valor, d):
    """Qué hoja es (1 estator, 2 resultados a 10 min, 3 rotor, 0 otra): la que dijo Claude o,
    si no la dijo, la que se deduce de lo que trae la foto."""
    try:
        h = int(str(valor).strip()) if valor not in (None, "") else None
    except ValueError:
        h = None
    if h in (0, 1, 2, 3):
        return h
    tabla = any(d.get(k) for k in claves_tabla())
    rotor = any(d.get(k) for k in ("rot_r1min", "rot_temp", "rot_hum", "rot_voltaje", "rot_tdev"))
    estator = any(d.get(k) for k in ("est_temp", "est_hum", "est_rocio", "est_voltaje", "est_tdev"))
    if tabla and (rotor or estator):
        return 0  # trae de todo: página de cuaderno
    if tabla:
        return 2
    if rotor and not estator:
        return 3
    if estator:
        return 1
    return 0


def extraccion_a_planos(x, completar=True):
    d, e, r = {}, x.get("estator") or {}, x.get("rotor") or {}
    d["fecha"] = fecha_texto(x.get("fecha") or "")
    d["unidad"] = normalizar_unidad(x.get("unidad"))
    for pref, s in (("est", e), ("rot", r)):
        d[f"{pref}_temp"] = fmt(s.get("temp_ambiente_c"))
        d[f"{pref}_hum"] = fmt(s.get("humedad_relativa_pct"))
        d[f"{pref}_rocio"] = fmt(s.get("punto_rocio_c"))
        d[f"{pref}_voltaje"] = fmt(s.get("voltaje_prueba_v"))
        d[f"{pref}_tdev"] = fmt(s.get("temp_devanado_c"))
        d[f"{pref}_notas"] = s.get("observaciones") or ""
    d["rot_r1min"] = fmt(r.get("resistencia_1min_mohm"))
    ins = x.get("instrumentos") if isinstance(x.get("instrumentos"), dict) else {}
    for k in ("megger_marca", "megger_tipo", "megger_serie", "termo_marca", "termo_tipo", "termo_serie"):
        v = str(ins.get(k) or "").strip()
        if v and v.lower() not in ("null", "none", "texto"):
            d[k] = v  # solo si está escrito; si no, quedan los instrumentos de siempre
    for c in ("total", "U", "V", "W"):
        v = e.get(f"pi_{c.lower()}")
        d[f"pi_{c}"] = f"{float(v):.2f}" if isinstance(v, (int, float)) else fmt(v)
    def _t(v):
        return "".join(ch for ch in str(v) if ch.isdigit()).zfill(4)
    existentes = {_t(v) for v in (x.get("tiempos_en_notas") or [])}
    for lect in e.get("lecturas") or []:
        t = _t(lect.get("tiempo", ""))
        if t not in TIEMPOS:
            continue
        if existentes and t not in existentes:
            continue  # la foto no tiene esa fila: no se agrega un valor que no existe
        for c, k in (("total", "total_mohm"), ("U", "fase_u_mohm"),
                     ("V", "fase_v_mohm"), ("W", "fase_w_mohm")):
            d[f"tab_{t}_{c}"] = fmt(lect.get(k))

    problemas = []
    for p in x.get("problemas") or []:
        clave = codigo_a_clave(p.get("campo", ""))
        foto = p.get("foto")
        problemas.append({
            "clave": clave,
            "etiqueta": ETIQUETAS.get(clave, str(p.get("campo", "field?"))),
            "valor": fmt(p.get("valor_sugerido")),
            "alternativas": [fmt(a) for a in (p.get("alternativas") or []) if fmt(a)],
            "motivo": str(p.get("motivo") or ""),
            "foto": int(foto) - 1 if isinstance(foto, int) and foto >= 1 else None,
            "zona": _zona(p.get("zona")),
            "zona_car": _zona(p.get("zona_caracteres")),
            "caracteres": str(p.get("caracteres_dudosos") or "").strip(),
            "estado": "pendiente",
        })
    for txt in x.get("dudas") or []:  # compatibilidad con respuestas antiguas
        problemas.append({"clave": None, "etiqueta": "Note", "valor": "", "alternativas": [],
                          "motivo": str(txt), "foto": None, "zona": None, "estado": "pendiente"})
    estimados = finalizar_prueba(d, problemas) if completar else {}
    try:
        giro = int(x.get("giro_lectura") or 0) % 360
    except (TypeError, ValueError):
        giro = 0
    sec = x.get("secciones") if isinstance(x.get("secciones"), dict) else {}
    secciones = {n: _zona(sec.get(n)) for n in SECCIONES if _zona(sec.get(n))}
    hoja = hoja_de_lectura(x.get("hoja"), d)
    tiempos = [t for t in TIEMPOS if t in existentes] or \
        [t for t in TIEMPOS if any(d.get(f"tab_{t}_{c}") for c in COLUMNAS)]
    return d, {"problemas": problemas, "general": str(x.get("problema_general") or "").strip(),
               "giro": giro if giro in (0, 90, 180, 270) else 0,
               "estimados": estimados, "secciones": secciones, "tiempos": tiempos, "hoja": hoja}


ORDEN_CAMPOS = ["unidad", "fecha", "est_temp", "est_hum", "est_rocio", "est_voltaje", "est_tdev",
                *claves_tabla(), *[f"pi_{c}" for c in COLUMNAS],
                "rot_temp", "rot_hum", "rot_rocio", "rot_voltaje", "rot_tdev", "rot_r1min"]


def finalizar_prueba(d, problemas):
    """Completa temperaturas/humedad, detecta faltantes y ordena los problemas."""
    estimados = completar_temperaturas(d)
    agregar_no_encontrados(d, problemas)
    orden = {k: n for n, k in enumerate(ORDEN_CAMPOS)}
    problemas.sort(key=lambda p: orden.get(p["clave"], len(orden)))
    return estimados


# ----------------------------------------------------------------------------
# Varias fotos -> varias pruebas
# ----------------------------------------------------------------------------
# ----------------------------------------------------------------------------
# Doble lectura de verificación
# ----------------------------------------------------------------------------
PROMPT_VERIFICACION = """Independent verification. This is a photo of notes from an
insulation resistance test (megger) on a generator. Transcribe AGAIN, very carefully and
digit by digit, the handwritten values. Pay special attention to: 1/7, 3/8, 5/6, 0/6/8,
4/9, the decimal point, crossed-out or overwritten numbers and the unit (GΩ, MΩ, kΩ).

Rules:
- All resistances in MΩ (GΩ x 1000; kΩ / 1000). A unit written in a cell applies to
  the following ones in the same column until another appears.
- Columns: phase A (U) = "ØA vs ØB ØC + tierra" or color Red; phase B (V) = White; phase C (W) =
  Black; total = "ØA ØB ØC vs tierra" (Total Winding).
- Only the rows that EXIST in the photo; do NOT invent or interpolate. Illegible -> null.
- IP/PI is the polarization index (not IAR/DAR).
- For each row give "zona": the rectangle of that whole row in the photo (fractions 0–1 of the
  image as received: x0, y0, x1, y1). The same for the IP row ("zona_ip") and for the
  rotor value ("zona_rotor").
- The date is the test date written on the sheet (YYYY-MM-DD), not the camera mark.
Call the verificar_valores tool."""

_zona_schema = {"type": ["object", "null"], "properties": {k: {"type": "number"} for k in ("x0", "y0", "x1", "y1")}}
HERRAMIENTA_VERIFICACION = {
    "name": "verificar_valores",
    "description": "Second independent transcription of the values.",
    "input_schema": {"type": "object", "properties": {
        "unidad": {"type": ["string", "null"]},
        "fecha": {"type": ["string", "null"]},
        "filas": {"type": "array", "items": {"type": "object", "properties": {
            "tiempo": {"type": "string"}, "total": _num, "fase_u": _num, "fase_v": _num, "fase_w": _num,
            "zona": _zona_schema}, "required": ["tiempo"]}},
        "ip_total": _num, "ip_u": _num, "ip_v": _num, "ip_w": _num, "zona_ip": _zona_schema,
        "rotor_1min_mohm": _num, "zona_rotor": _zona_schema,
        "temp_ambiente_c": _num, "humedad_relativa_pct": _num},
        "required": ["filas"]},
}


def verificar_foto(ruta, cancel=None, avisar=None):
    """Segunda lectura ciega de una foto. Devuelve (datos_planos, zonas) para comparar."""
    import anthropic
    cancel = cancel or Cancelacion()
    avisar = avisar or (lambda f, t: None)
    clave = obtener_api_key()
    client = anthropic.Anthropic(api_key=clave)
    contenido = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                               "data": preparar_imagen(ruta)}},
                 {"type": "text", "text": PROMPT_VERIFICACION}]
    cancel.revisar()
    stream_actual = [None]
    try:
        with client.messages.stream(model=MODELO, max_tokens=8000, tools=[HERRAMIENTA_VERIFICACION],
                                    tool_choice={"type": "tool", "name": "verificar_valores"},
                                    messages=[{"role": "user", "content": contenido}]) as stream:
            stream_actual[0] = stream
            cancel.streams.add(stream)
            filas = -1
            recibido = ""
            for ev in stream:
                cancel.revisar()
                if getattr(ev, "type", "") == "input_json":
                    recibido += getattr(ev, "partial_json", "") or ""
                    n = min(recibido.count('"tiempo"'), len(TIEMPOS))
                    if n != filas:
                        filas = n
                        avisar(0.62 + 0.33 * n / len(TIEMPOS), f"Verifying (2nd reading): row {n}…")
            resp = stream.get_final_message()
    except LecturaCancelada:
        raise
    except Exception as ex:
        if cancel.activa:
            raise LecturaCancelada()
        raise traducir_error(ex) from ex
    finally:
        cancel.streams.difference_update([s_ for s_ in list(cancel.streams) if s_ is stream_actual[0]])
    bloque = next((b for b in resp.content if b.type == "tool_use"), None)
    x = bloque.input if bloque else {}
    d, zonas = {}, {}
    d["unidad"] = normalizar_unidad(x.get("unidad"))
    d["fecha"] = fecha_texto(x.get("fecha") or "")
    d["est_temp"] = fmt(x.get("temp_ambiente_c"))
    d["est_hum"] = fmt(x.get("humedad_relativa_pct"))
    d["rot_r1min"] = fmt(x.get("rotor_1min_mohm"))
    for c in ("total", "U", "V", "W"):
        v = x.get(f"ip_{c.lower()}")
        d[f"pi_{c}"] = f"{float(v):.2f}" if isinstance(v, (int, float)) else ""
    for fila in x.get("filas") or []:
        t = "".join(ch for ch in str(fila.get("tiempo", "")) if ch.isdigit()).zfill(4)
        if t not in TIEMPOS:
            continue
        for c, k in (("total", "total"), ("U", "fase_u"), ("V", "fase_v"), ("W", "fase_w")):
            d[f"tab_{t}_{c}"] = fmt(fila.get(k))
        if _zona(fila.get("zona")):
            zonas[t] = _zona(fila.get("zona"))
    if _zona(x.get("zona_ip")):
        for c in COLUMNAS:
            zonas[f"pi_{c}"] = _zona(x.get("zona_ip"))
    if _zona(x.get("zona_rotor")):
        zonas["rot_r1min"] = _zona(x.get("zona_rotor"))
    return d, zonas


CAMPOS_VERIFICADOS = (["unidad", "fecha", "est_temp", "est_hum", "rot_r1min"] + claves_tabla()
                      + [f"pi_{c}" for c in COLUMNAS])


def comparar_lecturas(d1, d2):
    """{clave: ("ok"|"difiere"|"falta", valor_de_la_2a_lectura)} para los campos con algún valor."""
    res = {}
    for k in CAMPOS_VERIFICADOS:
        a, b = (d1.get(k) or "").strip(), (d2.get(k) or "").strip()
        if not a and not b:
            continue
        if not a or not b:
            res[k] = ("falta" if not a else "difiere", b)
            continue
        if k == "fecha":
            igual = parse_fecha(a) == parse_fecha(b)
        elif k == "unidad":
            igual = a == b
        else:
            x, y = _numero(a), _numero(b)
            igual = x is not None and y is not None and abs(x - y) <= max(abs(x), abs(y)) * 0.005
        res[k] = ("ok" if igual else "difiere", b)
    return res


# ----------------------------------------------------------------------------
# Lectura con el chat de Claude (claude.ai): sin costo de API, copiando y pegando
# ----------------------------------------------------------------------------
FORMATO_CHAT = {
    "unidad": "10 | 11 | 12 | null",
    "fecha": "YYYY-MM-DD | null",
    "hoja": "1 | 2 | 3 | 0",
    "giro_lectura": 0,
    "tiempos_en_notas": ["00:15", "00:30", "…only the times that exist as rows…"],
    "estator": {
        "temp_ambiente_c": None, "humedad_relativa_pct": None, "punto_rocio_c": None,
        "temp_devanado_c": None, "voltaje_prueba_v": None,
        "lecturas": [{"tiempo": "00:15", "total_mohm": None, "fase_u_mohm": None,
                      "fase_v_mohm": None, "fase_w_mohm": None}],
        "pi_total": None, "pi_u": None, "pi_v": None, "pi_w": None, "observaciones": None},
    "rotor": {"temp_ambiente_c": None, "humedad_relativa_pct": None, "punto_rocio_c": None,
              "temp_devanado_c": None, "voltaje_prueba_v": None, "resistencia_1min_mohm": None,
              "observaciones": None},
    "instrumentos": {"megger_marca": None, "megger_tipo": None, "megger_serie": None,
                     "termo_marca": None, "termo_tipo": None, "termo_serie": None},
    "secciones": {n: ({"x0": 0.0, "y0": 0.0, "x1": 0.0, "y1": 0.0} if n == "tabla_estator" else "zona | null")
                  for n in SECCIONES},
    "problemas": [{"campo": "tabla.09:00.W", "valor_sugerido": "texto", "alternativas": ["texto"],
                   "motivo": "texto", "caracteres_dudosos": "texto", "foto": 1,
                   "zona": {"x0": 0.0, "y0": 0.0, "x1": 0.0, "y1": 0.0}}],
    "problema_general": None,
}


MARCA_INSTRUCCIONES = "INSTRUCCIONES-PROTOCOLO-AISLAMIENTO"


def instrucciones_chat_lote(n, doble=False):
    """Instrucciones para mandar n fotos en UN solo mensaje y recibir UNA sola respuesta."""
    reglas = PROMPT.replace("Call the registrar_protocolo tool with the data.", "").rstrip()
    segunda = (', "segunda_lectura": { …same format, transcribed again from scratch, digit by '
               'digit, without copying the first one… }' if doble else "")
    return (f"[{MARCA_INSTRUCCIONES}]\n" + reglas + "\n\n"
            f"PHOTOS: I am attaching {n} photo(s) in this same message. Each photo has a white band "
            "at the top with the text «PHOTO 1 of N · file_name», «PHOTO 2 of N · …», etc. Identify each photo "
            "by THAT band, not by the order in which you receive them (it may be different): put its "
            "number in \"foto\" and copy the file name of the band EXACTLY in \"archivo\". "
            "Each photo may be from a different unit or date: "
            "treat them separately. The zones are in coordinates of the whole image you receive "
            "(including the band).\n\n"
            "RESPONSE FORMAT: reply ONLY with ONE ```json``` block like this:\n"
            '```json\n{"fotos": [ {"foto": 1, "archivo": "name written in the band of PHOTO 1", "lectura": { …format below… }' + segunda + " }, "
            '{"foto": 2, …} ]}\n```\n'
            "Format of each reading (the nulls and texts are placeholders; resistances in MΩ, numbers "
            "without units; null if there is no value):\n```json\n"
            + json.dumps(FORMATO_CHAT, ensure_ascii=False, indent=1) + "\n```\n"
            "Do not add explanations outside the JSON block.")


def preparar_fotos_lote(fotos, carpeta=None):
    """Copias DERECHAS de las fotos con una franja «PHOTO n of N · nombre» arriba, para mandarlas juntas
    a claude.ai. Devuelve (carpeta, [fracción de la altura de la franja], [giro aplicado a cada copia])."""
    import tempfile
    from PIL import ImageDraw, ImageFont
    carpeta = Path(carpeta or tempfile.mkdtemp(prefix="fotos_para_claude_"))
    carpeta.mkdir(parents=True, exist_ok=True)
    franjas, giros = [], []
    for i, r in enumerate(fotos, 1):
        g = giro_local(r)  # se manda la foto ya derecha (Claude lee mejor y el usuario la ve bien)
        img = girar_imagen(abrir_imagen(r), g)
        img.thumbnail((2000, 2000))
        giros.append(g)
        alto = max(60, img.height // 12)
        nueva = Image_new_rgb(img.width, img.height + alto)
        nueva.paste(img, (0, alto))
        dib = ImageDraw.Draw(nueva)
        texto = f"PHOTO {i} of {len(fotos)} · {nombre_en_franja(r)}"
        tam = int(alto * 0.6)
        while True:  # se achica la letra si el nombre es largo, para que quepa completo
            fuente = None
            # Windows, Linux y Android (Roboto) — la primera que exista
            for nombre_fuente in ("arialbd.ttf", "DejaVuSans-Bold.ttf", "/system/fonts/Roboto-Bold.ttf",
                                  "/system/fonts/Roboto-Regular.ttf", "/system/fonts/DroidSans-Bold.ttf"):
                try:
                    fuente = ImageFont.truetype(nombre_fuente, tam)
                    break
                except Exception:
                    continue
            if fuente is None:
                fuente = ImageFont.load_default()
                break
            if tam <= 12 or dib.textlength(texto, font=fuente) <= img.width - alto * 2 // 3:
                break
            tam = int(tam * 0.9)
        dib.text((alto // 3, (alto - tam) // 2), texto, fill=(200, 0, 0), font=fuente)
        # número con ceros para que el Explorador las ordene igual (01, 02 … 10)
        nueva.save(carpeta / f"Foto_{i:02d}_{nombre_en_franja(r)}.jpg", "JPEG", quality=90)
        franjas.append(alto / nueva.height)
    return carpeta, franjas, giros


def nombre_en_franja(ruta):
    """Nombre corto y seguro del archivo para escribirlo en la franja (p. ej. «U11_test2»)."""
    import re
    return re.sub(r"[^A-Za-z0-9_\-]+", "_", Path(str(ruta)).stem)[:40] or "foto"


def _normalizar_nombre(t):
    import re
    t = re.sub(r"(?i)^foto_\d+_", "", Path(str(t or "")).stem)
    return re.sub(r"[^a-z0-9]", "", t.lower())


def Image_new_rgb(w, h):
    from PIL import Image
    return Image.new("RGB", (w, h), "white")


def _quitar_franja(z, b):
    """Zona medida sobre la imagen con franja (b = fracción de altura) -> zona sobre la foto original."""
    if not z:
        return z
    x0, y0, x1, y1 = z
    f = lambda y: min(1.0, max(0.0, (y - b) / (1 - b)))
    return (x0, f(y0), x1, f(y1))


def lecturas_lote_desde_chat(texto, n, franjas=None, nombres=None, giros=None, rutas=None):
    """Lee la respuesta única de claude.ai con varias fotos.
    Si se dan las rutas, comprueba en cada foto qué hoja es (tabla, rotor, estator) y corrige las
    lecturas que claude.ai haya puesto en la foto equivocada.
    Devuelve {índice_de_foto (0..n-1): (datos, info, número_de_lecturas)}."""
    franjas = franjas or [0.0] * n
    resultado = {}
    for x in extraer_jsons(texto):
        items = x.get("fotos") if isinstance(x.get("fotos"), list) else None
        if items is None:
            continue
        for it in items:
            try:
                i = int(it.get("foto")) - 1
            except (TypeError, ValueError):
                i = -1
            # El nombre del archivo escrito en la franja manda sobre el número: así cada lectura
            # queda con SU foto aunque claude.ai haya numerado las fotos en otro orden.
            if nombres:
                buscado = _normalizar_nombre(it.get("archivo"))
                coinciden = [j for j, nm in enumerate(nombres) if buscado and _normalizar_nombre(nm) == buscado]
                if len(coinciden) == 1:
                    i = coinciden[0]
            lect = it.get("lectura") or {}
            if not 0 <= i < n or not isinstance(lect, dict):
                continue
            d, info = extraccion_a_planos(lect, completar=False)
            nlect = 1
            seg = it.get("segunda_lectura")
            if isinstance(seg, dict) and seg:
                d2, _ = extraccion_a_planos(seg, completar=False)
                info["verificacion"] = comparar_lecturas(d, d2)
                info["zonas_fila"] = {}
                nlect = 2
            resultado[i] = (d, info, nlect)
    if rutas:
        corregir_asignacion(resultado, rutas)
    for i, (d, info, nlect) in resultado.items():
        b = franjas[i] if i < len(franjas) else 0.0
        for p in info["problemas"]:
            p["zona"] = _quitar_franja(p.get("zona"), b)
            p["zona_car"] = _quitar_franja(p.get("zona_car"), b)
        info["secciones"] = {k: _quitar_franja(z, b) for k, z in info.get("secciones", {}).items()}
        g = (giros[i] if giros and i < len(giros) else 0) % 360
        if g:  # la copia iba girada g: zonas a la foto original y giro total
            inv = (360 - g) % 360
            for p in info["problemas"]:
                p["zona"] = girar_zona(p.get("zona"), inv)
                p["zona_car"] = girar_zona(p.get("zona_car"), inv)
            info["secciones"] = {k: girar_zona(z, inv) for k, z in info["secciones"].items()}
            info["giro"] = (g + info.get("giro", 0)) % 360
    return resultado


def instrucciones_chat(varias=False, doble=False):
    """Texto para pegar en claude.ai (mismas reglas que la lectura por API).
    varias: se enviarán varias fotos en el mismo chat, de una en una.
    doble: por cada foto se piden dos transcripciones independientes (doble lectura)."""
    reglas = PROMPT.replace("Call the registrar_protocolo tool with the data.", "").rstrip()
    reglas = reglas.replace("The photos are of a\nnotebook.", "The photos are of a\nnotebook or of test sheets.")
    if varias:
        cuantos = ("TWO ```json``` blocks per photo: the first with your reading and the second with a "
                   "second transcription made from scratch, digit by digit, without copying the first "
                   "(used for verification)" if doble else "ONE ```json``` block per photo")
        flujo = ("\n\nHOW WE WILL WORK: I will send you the photos one by one in this same chat (each photo "
                 "may be from a different unit or date; treat each photo separately and in \"foto\" "
                 f"always use 1). For each photo reply ONLY with {cuantos}. "
                 "To this first message reply only: «Ready, send the first photo».")
    else:
        flujo = ""
    return (f"[{MARCA_INSTRUCCIONES}]\n" + reglas + flujo + "\n\n"
            "RESPONSE FORMAT: reply ONLY with a ```json``` block with this structure "
            "(the nulls and texts are placeholders; put the values you read, numbers "
            "without units and resistances in MΩ; use null if there is no value; \"problemas\" may be empty):\n"
            "```json\n" + json.dumps(FORMATO_CHAT, ensure_ascii=False, indent=1) + "\n```\n"
            "Do not add explanations outside the JSON block.")


def copiar_imagen_al_portapapeles(ruta):
    """Copia la foto al portapapeles para pegarla en claude.ai con Ctrl+V. Devuelve True si se pudo
    (Windows con pywin32; en otros sistemas devuelve False y se usa arrastrar el archivo)."""
    if sys.platform != "win32":
        return False
    try:
        import win32clipboard
        img = abrir_imagen(ruta)
        img.thumbnail((2200, 2200))
        buf = io.BytesIO()
        img.convert("RGB").save(buf, "BMP")
        datos = buf.getvalue()[14:]  # sin la cabecera BMP: formato DIB
        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardData(win32clipboard.CF_DIB, datos)
        finally:
            win32clipboard.CloseClipboard()
        return True
    except Exception:
        return False


def extraer_jsons(texto):
    """Encuentra uno o varios objetos JSON en el texto pegado (con o sin ```json```, con texto
    alrededor, comillas tipográficas o comas sobrantes). Devuelve una lista de dicts."""
    import re
    t = str(texto or "")
    if MARCA_INSTRUCCIONES in t:
        return []
    t = t.replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'")
    bloques = re.findall(r"```(?:json)?\s*(.*?)```", t, flags=re.S | re.I)
    resto = re.sub(r"```(?:json)?\s*.*?```", " ", t, flags=re.S | re.I)  # JSON pegado sin bloque
    if True:
        nivel, inicio = 0, None
        for i, ch in enumerate(resto):
            if ch == "{":
                if nivel == 0:
                    inicio = i
                nivel += 1
            elif ch == "}" and nivel:
                nivel -= 1
                if nivel == 0 and inicio is not None:
                    bloques.append(resto[inicio:i + 1])
    salida = []
    for b in bloques:
        b = re.sub(r",\s*([}\]])", r"\1", b.strip())  # comas sobrantes
        b = re.sub(r"\bNone\b", "null", b)
        try:
            x = json.loads(b)
        except ValueError:
            continue
        if isinstance(x, dict) and ("estator" in x or "rotor" in x or "unidad" in x or "fotos" in x):
            salida.append(x)
    return salida


def lectura_desde_chat(texto, indice_foto=0):
    """Convierte lo pegado desde claude.ai en (datos, info) como una lectura de la API.
    Si hay dos respuestas, la segunda se usa como doble lectura de verificación."""
    respuestas = [r for r in extraer_jsons(texto) if "fotos" not in r]
    if not respuestas:
        raise ErrorLectura("Reading not found",
                           "I did not find a valid JSON block in what you pasted. Copy the whole "
                           "response from Claude (the block that starts with ```json).")
    d, info = extraccion_a_planos(respuestas[0], completar=False)
    if len(respuestas) > 1:
        d2, _ = extraccion_a_planos(respuestas[1], completar=False)
        info["verificacion"] = comparar_lecturas(d, d2)
        info["zonas_fila"] = {}
    return d, info, len(respuestas)


def leer_lote(rutas, progreso=None, cancelacion=None, max_paralelo=3, doble=True, pasos=None):
    """Lee cada foto en paralelo y las agrupa en pruebas (unidad + fecha).
    Devuelve (pruebas, avisos). Cada prueba: {datos, problemas, estimados, general, fotos}."""
    import threading
    from concurrent.futures import ThreadPoolExecutor
    avisar = progreso or (lambda f, t: None)
    cancel = cancelacion or Cancelacion()
    paso = pasos or (lambda i, n_paso, texto, unidad="": None)  # avance por foto: paso n de 4
    n = len(rutas)
    avance = [0.0] * n
    listas = [False] * n
    candado = threading.Lock()

    def progreso_foto(i):
        def _p(f, t):
            with candado:
                if f is not None:
                    avance[i] = f
                if n == 1:
                    avisar(f, t)
                    return
                total = sum(max(a, 0.15) for a in avance) / n
                hechas = sum(listas)
                esperando = all(a < 0.2 for a in avance)
                avisar(None if esperando else min(total, 0.96),
                       f"Reading {n} photos in parallel · {hechas} of {n} ready")
        return _p

    def leer_una(i):
        try:
            p = progreso_foto(i)
            paso(i, 1, "preparing the photo")
            escala = (lambda f, t: p(None if f is None else f * (0.6 if doble else 1), t))
            paso(i, 2, "reading (1st reading)")
            r = leer_fotos([rutas[i]], progreso=escala, cancelacion=cancel, completar=False)
            u = r[0].get("unidad", "")
            paso(i, 3, "verifying (2nd reading)" if doble else "no verification (skipped)", u)
            if doble:
                p(0.62, "Verifying with a second reading…")
                try:
                    d2, zonas = verificar_foto(rutas[i], cancel, p)
                    r[1]["verificacion"] = comparar_lecturas(r[0], d2)
                    r[1]["zonas_fila"] = zonas
                except LecturaCancelada:
                    raise
                except Exception as ex:  # si falla la verificación, la lectura sigue valiendo
                    r[1]["general"] = (r[1]["general"] + " " if r[1]["general"] else "") + \
                        f"The second verification reading could not be done ({traducir_error(ex).titulo})."
            paso(i, 4, "ready ✓", u)
            return r, None
        except LecturaCancelada:
            raise
        except Exception as ex:
            err = traducir_error(ex)
            paso(i, 4, f"✖ {err.titulo}")
            return None, err
        finally:
            with candado:
                listas[i] = True
                avance[i] = 1.0

    with ThreadPoolExecutor(max_workers=max(1, min(max_paralelo, n))) as ex:
        resultados = list(ex.map(leer_una, range(n)))
    cancel.revisar()

    avisos = []
    validos = []
    for i, (r, err) in enumerate(resultados):
        if err is not None:
            avisos.append(f"Photo {i + 1} ({Path(rutas[i]).name}): {err.titulo} – {err.texto}")
        else:
            validos.append((i, r[0], r[1]))
    if not validos:
        primero = next(e for _, e in resultados if e is not None)
        raise primero
    avisar(0.97, "Grouping the photos by test…")
    return agrupar_en_pruebas(validos, rutas), avisos


def _compatibles(grupo, u, f):
    """Dos fotos son de la misma prueba solo si tienen la MISMA unidad y la MISMA fecha.
    Coincidir solo en la fecha (o solo en la unidad) no basta."""
    gu, gf = grupo["unidad"], grupo["fecha"]
    if not u or not gu or u != gu:
        return False
    # sin fecha en alguna de las dos no se puede saber si es la misma prueba: se dejan separadas
    return bool(f and gf and parse_fecha(f) is not None and parse_fecha(f) == parse_fecha(gf))


def _es_continuacion(d):
    """Hoja sin encabezado y sin tabla del estator (p. ej. solo rotor o solo condiciones)."""
    return (not d.get("unidad") and not d.get("fecha")
            and not any(d.get(k) for k in claves_tabla()))


def enderezar_y_asignar(prueba, carpeta):
    """Guarda en `carpeta` una copia DERECHA de cada foto de la prueba (según el giro que indicó
    Claude) con el nombre de la hoja que es: U11_test1 (estator), U11_test2 (resultados a 10 min),
    U11_test3 (rotor). Las zonas se pasan a la foto derecha. Las fotos originales no se tocan.
    Devuelve {ruta_original: ruta_nueva}."""
    carpeta = Path(carpeta)
    carpeta.mkdir(parents=True, exist_ok=True)
    d = prueba["datos"]
    u = d.get("unidad") or "XX"
    f = fecha_archivo(d.get("fecha", ""))
    giros = prueba.setdefault("giros", {})
    hojas = prueba.get("hojas") or {}
    cambios, usados, plan = {}, set(), []
    for local, ruta in enumerate(list(prueba.get("fotos", []))):
        if not ruta:
            continue
        g = giros.get(local, 0) % 360
        _, pag = unidad_pagina_de_nombre(ruta)
        # la hoja confirmada en la foto manda; si no, la del nombre del archivo; si no, la de Claude
        h = (hojas.get(local) if (prueba.get("hojas_ok") or {}).get(local) else None) \
            or pag or hojas.get(local, 0) or 0
        base = f"U{u}_test{h}" if h else f"U{u}_photo{local + 1}"
        if f and f not in base:
            base += f"_{f}"
        nombre, n = base, 2
        while nombre.lower() in usados:
            nombre, n = f"{base}_{n}", n + 1
        usados.add(nombre.lower())
        nueva = carpeta / f"{nombre}.jpg"
        try:
            # primero se leen TODAS (una foto puede ocupar el nombre que otra deja libre)
            img = girar_imagen(abrir_imagen(ruta), g) if (Path(ruta).resolve() != nueva.resolve() or g) else None
        except Exception:
            continue  # si no se puede abrir, se queda la original
        plan.append((local, ruta, g, nueva, img))
    for local, ruta, g, nueva, img in plan:
        try:
            if img is not None:
                img.save(nueva, "JPEG", quality=92)
        except Exception:
            continue
        if g:
            for p in prueba.get("problemas", []):
                if p.get("foto") == local:
                    p["zona"] = girar_zona(p.get("zona"), g)
                    p["zona_car"] = girar_zona(p.get("zona_car"), g)
            secs = prueba.get("secciones") or {}
            if local in secs:
                secs[local] = {k: girar_zona(z, g) for k, z in secs[local].items()}
            zf = prueba.get("zonas_fila") or {}
            for t, (lc, z) in list(zf.items()):
                if lc == local:
                    zf[t] = (lc, girar_zona(z, g))
            giros.pop(local, None)
        prueba["fotos"][local] = str(nueva)
        cambios[ruta] = str(nueva)
    return cambios


def reasignar_paginas(prueba, paginas):
    """Corrección manual: paginas = {índice_foto: hoja (1, 2, 3)} según lo que el usuario ve en cada
    foto. Reacomoda las IMÁGENES para que cada lectura (y sus zonas) quede con la foto de su hoja;
    los archivos conservan su nombre (U11_test1 = estator, _test2 = resultados, _test3 = rotor).
    Devuelve cuántas fotos cambiaron."""
    fotos = prueba.get("fotos") or []
    hojas = {int(k): v for k, v in (prueba.get("hojas") or {}).items()}
    paginas = {int(k): int(v) for k, v in paginas.items()}
    # imagen que debe ir en cada posición: la que el usuario dijo que es la hoja de esa lectura
    origen_de = {}
    for k in range(len(fotos)):
        h = hojas.get(k)
        fuentes = [j for j, p in paginas.items() if p == h and j < len(fotos)]
        if h in HOJAS and len(fuentes) == 1:
            origen_de[k] = fuentes[0]
    if sorted(origen_de.values()) != sorted(set(origen_de.values())):
        raise ErrorLectura("Pages repeated", "Each page (1, 2, 3) can be assigned to only one photo.")
    datos = {j: Path(fotos[j]).read_bytes() for j in set(origen_de.values())}
    cambios = 0
    for k, j in origen_de.items():
        if j != k:
            Path(fotos[k]).write_bytes(datos[j])
            cambios += 1
    ok = prueba.setdefault("hojas_ok", {})
    for k in origen_de:
        ok[k] = True
    return cambios


def datos_para_pdf(prueba, incluir_notas_claude=True):
    """Datos que van al PDF. Sin las notas de Claude en «Remarks», salvo que el usuario las haya
    escrito o cambiado (entonces son suyas y sí van)."""
    d = dict(prueba["datos"])
    if not incluir_notas_claude:
        for k, txt in (prueba.get("notas_claude") or {}).items():
            if d.get(k, "").strip() == str(txt).strip():
                d[k] = ""
    return d


def toca_limpieza_semanal(ultima_ts, ahora=None):
    """¿Ya pasó un viernes (00:00) desde la última limpieza? La primera vez solo se anota la fecha."""
    from datetime import datetime, time as _hora, timedelta
    ahora = ahora or datetime.now()
    viernes = ahora.date() - timedelta(days=(ahora.weekday() - 4) % 7)
    inicio = datetime.combine(viernes, _hora.min).timestamp()
    return ultima_ts is not None and float(ultima_ts) < inicio <= ahora.timestamp()


def limpiar_carpetas(carpetas):
    """Borra los ARCHIVOS dentro de las carpetas (no las carpetas). Devuelve cuántos borró."""
    n = 0
    for c in carpetas:
        c = Path(c)
        if not c.is_dir():
            continue
        for f in sorted(c.rglob("*"), key=lambda x: len(x.parts), reverse=True):
            try:
                if f.is_file():
                    f.unlink()
                    n += 1
                elif f.is_dir() and not any(f.iterdir()):
                    f.rmdir()
            except OSError:
                pass
    return n


def limpieza_semanal_windows():
    """Cada viernes: borra las copias de las fotos y los archivos temporales de la app para empezar la
    lectura de la semana desde cero. NO toca tus fotos originales ni los PDF ya generados."""
    import tempfile
    import time as _t
    ajustes = cargar_ajustes()
    ultima = ajustes.get("ultima_limpieza")
    if ultima is None:
        guardar_ajustes({"ultima_limpieza": _t.time()})
        return 0
    if not toca_limpieza_semanal(ultima):
        return 0
    tmp = Path(tempfile.gettempdir())
    temporales = [d for patron in ("fotos_para_claude_*", "protocolo_correo_*", "correo_protocolo_*",
                                   "protocolo_pegadas_*", "notas_*")
                  for d in tmp.glob(patron) if d.is_dir()]
    n = limpiar_carpetas([carpeta_datos() / "fotos", *temporales])
    for d in temporales:
        try:
            d.rmdir()
        except OSError:
            pass
    guardar_ajustes({"ultima_limpieza": _t.time()})
    return n


def carpeta_datos():
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    return Path(base) / "ProtocoloAislamiento"


def cargar_ajustes():
    try:
        return json.loads((carpeta_datos() / "ajustes.json").read_text(encoding="utf-8"))
    except Exception:
        return {}


def guardar_ajustes(cambios):
    try:
        a = cargar_ajustes()
        a.update(cambios)
        carpeta_datos().mkdir(parents=True, exist_ok=True)
        (carpeta_datos() / "ajustes.json").write_text(json.dumps(a, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def carpeta_pdf():
    """Carpeta donde se guardan los PDF: la elegida en la app o, si no, CARPETA_PDF_DEFECTO."""
    return Path(cargar_ajustes().get("carpeta_pdf") or CARPETA_PDF_DEFECTO)


def unidad_pagina_de_nombre(ruta):
    """Lee la unidad y la página del nombre del archivo: «U11_test2.jpg» -> ("11", 2).
    También acepta U11-2, U11_hoja3, U11 prueba 1, u11_p2… Si no hay patrón: (None, None)."""
    import re
    m = re.search(r"(?i)(?<![a-z0-9])u[\s_-]?(\d{1,2})(?!\d)"
                  r"(?:[\s_-]*(?:test|prueba|p[aá]g(?:ina)?|hoja|p)?[\s_-]*(\d{1,2})(?!\d))?",
                  Path(str(ruta)).stem)
    if not m:
        return None, None
    return f"{int(m.group(1)):02d}", (int(m.group(2)) if m.group(2) else None)


def agrupar_en_pruebas(validos, rutas):
    """validos: [(índice_de_foto, datos, info)] en el orden en que se subieron.
    Si el archivo se llama UXX_testY, todas las fotos UXX forman UNA prueba (la unidad XX)
    y se ordenan por página Y."""
    confirmar_hojas(validos, rutas)
    grupos, diferidas = [], []
    for i, d, info in validos:
        nu, pag = unidad_pagina_de_nombre(rutas[i]) if i < len(rutas) else (None, None)
        if nu:
            leida = d.get("unidad", "")
            if leida and leida != nu:
                info["problemas"].append({
                    "clave": "unidad", "etiqueta": ETIQUETAS.get("unidad", "Unit"), "valor": nu,
                    "alternativas": [leida], "foto": 0, "zona": None, "estado": "pendiente",
                    "motivo": f"The file «{Path(str(rutas[i])).name}» says U{nu}, but on the sheet "
                              f"U{leida} was read. The one in the file name is used; correct it if that is wrong."})
            d["unidad"] = nu
            destino = next((g for g in grupos if g.get("por_nombre") == nu), None)
            if destino is None:
                destino = {"unidad": nu, "fecha": d.get("fecha", ""), "fotos": [], "por_nombre": nu,
                           "paginas": {}}
                grupos.append(destino)
            destino["paginas"][i] = (info["hoja"] if info.get("hoja_confirmada")
                                     else pag if pag is not None else (info.get("hoja") or 99))
            destino["fecha"] = destino["fecha"] or d.get("fecha", "")
            destino["fotos"].append((i, d, info))
            continue
        u, f = d.get("unidad", ""), d.get("fecha", "")
        h = info.get("hoja") or 0
        if not u and h in HOJAS:
            diferidas.append((i, d, info))  # hoja sin unidad escrita: se acomoda al final
            continue
        if u and h in HOJAS:
            # Hoja impresa (1 estator, 2 resultados a 10 min, 3 rotor) de una unidad conocida: se junta
            # con las otras hojas de esa unidad (misma fecha, o sin fecha en alguna de las dos).
            def cabe(g):
                if g.get("por_hoja") != u or h in g["paginas"].values():
                    return False
                pf, gf = parse_fecha(f), parse_fecha(g["fecha"])
                return not (pf and gf and pf != gf)
            destino = next((g for g in grupos if cabe(g)), None)
            if destino is None:
                destino = {"unidad": u, "fecha": f, "fotos": [], "por_hoja": u, "paginas": {}}
                grupos.append(destino)
            destino["paginas"][i] = h
            destino["fecha"] = destino["fecha"] or f
            destino["fotos"].append((i, d, info))
            continue
        destino = None
        if grupos and _es_continuacion(d):
            destino = grupos[-1]  # hoja de continuación: se une a la foto anterior
        else:
            destino = next((g for g in grupos if _compatibles(g, u, f)), None)
        if destino is None:
            destino = {"unidad": u, "fecha": f, "fotos": []}
            grupos.append(destino)
        destino["unidad"] = destino["unidad"] or u
        destino["fecha"] = destino["fecha"] or f
        destino["fotos"].append((i, d, info))

    # Hojas sin unidad escrita (p. ej. la tabla de resultados a 10 min): van con la unidad a la que
    # le falta esa hoja y tiene la misma fecha; si hay varias, con la de la foto más cercana.
    for i, d, info in diferidas:
        h, f = info.get("hoja"), d.get("fecha", "")

        def compatible(g):
            if not g.get("por_hoja") or h in g["paginas"].values():
                return False
            pf, gf = parse_fecha(f), parse_fecha(g["fecha"])
            return not (pf and gf and pf != gf)
        candidatos = [g for g in grupos if compatible(g)]
        if candidatos:
            destino = min(candidatos, key=lambda g: min(abs(j - i) for j, _, _ in g["fotos"]))
            d["unidad"] = destino["unidad"]
        else:
            destino = {"unidad": "", "fecha": f, "fotos": [], "paginas": {}}
            grupos.append(destino)
        destino["paginas"][i] = h
        destino["fecha"] = destino["fecha"] or f
        destino["fotos"].append((i, d, info))
    for g in grupos:
        if g.get("paginas"):
            g["fotos"].sort(key=lambda t: g["paginas"].get(t[0], 99))
    pruebas = []
    for g in grupos:
        datos, problemas, generales, origen = {}, [], [], {}
        fotos = [rutas[i] for i, _, _ in g["fotos"]]
        for local, (i, d, info) in enumerate(g["fotos"]):
            for p in info["problemas"]:
                p["foto"] = local  # cada lectura fue de una sola foto
            problemas += info["problemas"]
            if info["general"]:
                generales.append(f"Photo {i + 1}: {info['general']}" if len(validos) > 1 else info["general"])
            for k, v in d.items():
                if not v:
                    continue
                if k in ("est_notas", "rot_notas"):
                    datos[k] = (datos[k] + " / " + v) if datos.get(k) and v not in datos[k] else v
                elif not datos.get(k):
                    datos[k] = v
                    origen[k] = local
                elif datos[k] != v and not any(p["clave"] == k for p in problemas):
                    problemas.append({
                        "clave": k, "etiqueta": ETIQUETAS.get(k, k), "valor": datos[k],
                        "alternativas": [v], "foto": local, "zona": None, "estado": "pendiente",
                        "motivo": f"Two photos of this test have different values: "
                                  f"{datos[k]} and {v}. Which one is correct?"})
        for k in ORDEN_CAMPOS + ["est_notas", "rot_notas"]:
            datos.setdefault(k, "")
        # verificación: por cada campo, la de la foto de la que salió el valor final
        verificacion, zonas_fila, hubo_doble = {}, {}, False
        for local, (i, d, info) in enumerate(g["fotos"]):
            if "verificacion" in info:
                hubo_doble = True
                for k, (est, alt) in info["verificacion"].items():
                    if k not in verificacion or (d.get(k) and d.get(k) == datos.get(k)):
                        verificacion[k] = (est, alt)
                for t, z in info.get("zonas_fila", {}).items():
                    zonas_fila.setdefault(t, (local, z))
        estimados = finalizar_prueba(datos, problemas)
        leidos = sum(1 for k in claves_tabla() if datos.get(k))
        if leidos < 8:
            generales.append(f"I only found {leidos} values of the stator table in this test. "
                             "Check that the photo shows the whole table, straight on and with good light.")
        giros = {local: info.get("giro", 0) for local, (i, d, info) in enumerate(g["fotos"])
                 if info.get("giro")}
        prueba = {"datos": datos, "problemas": problemas, "estimados": estimados,
                  "general": " ".join(generales), "fotos": fotos, "giros": giros,
                  "verificacion": verificacion if hubo_doble else None, "zonas_fila": zonas_fila,
                  "origen": origen,
                  "secciones": {local: info.get("secciones", {}) for local, (i, d, info) in enumerate(g["fotos"])},
                  "tiempos_foto": {local: info.get("tiempos", []) for local, (i, d, info) in enumerate(g["fotos"])},
                  "hojas": {local: info.get("hoja", 0) for local, (i, d, info) in enumerate(g["fotos"])},
                  "hojas_ok": {local: bool(info.get("hoja_confirmada"))
                               for local, (i, d, info) in enumerate(g["fotos"])},
                  "notas_claude": {k: datos[k] for k in ("est_notas", "rot_notas") if datos.get(k)}}
        autoevaluar(prueba)
        _dudas_a_su_hoja(prueba)
        aceptar_coherentes(prueba)
        pruebas.append(prueba)
    pruebas.sort(key=lambda p: (p["datos"].get("unidad") or "99",
                                parse_fecha(p["datos"].get("fecha")) or date.min))
    return pruebas


MESES = {"ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6, "jul": 7, "ago": 8,
         "sep": 9, "set": 9, "oct": 10, "nov": 11, "dic": 12}


def parse_fecha(texto):
    """Convierte '07/10/2026', '7-10-26', '2026-10-07' o '07/octubre/2026' en date (o None)."""
    import re
    t = str(texto or "").strip().lower()
    if not t:
        return None
    try:
        return date.fromisoformat(t)
    except ValueError:
        pass
    partes = re.findall(r"\d+|[a-záéíóú]+", t)
    nums = []
    for p in partes:
        if p.isdigit():
            nums.append(int(p))
        elif p[:3] in MESES and len(nums) == 1:
            nums.append(MESES[p[:3]])
    if len(nums) < 3:
        return None
    d, m, a = nums[:3]
    if d > 31 and a <= 31:  # aaaa/mm/dd
        d, a = a, d
    if a < 100:
        a += 2000
    try:
        return date(a, m, d)
    except ValueError:
        return None


def fecha_texto(valor):
    """Fecha para mostrar en la ventana: dd/mm/aaaa."""
    f = parse_fecha(valor)
    return f"{f.day:02d}/{f.month:02d}/{f.year}" if f else str(valor or "").strip()


# ----------------------------------------------------------------------------
# Autoevaluación: coherencia física de los valores leídos
# ----------------------------------------------------------------------------
def _numero(v):
    try:
        return float(str(v).replace(",", "."))
    except (TypeError, ValueError):
        return None


def _segundos(t):
    return int(t[:2]) * 60 + int(t[2:])


def evaluar_coherencia(d):
    """Revisa que los valores tengan sentido físico. Devuelve [(clave, motivo, valor_esperado)].
    - La resistencia de aislamiento sube con el tiempo y sigue una curva suave (log-log).
    - El IP escrito debe cuadrar con R10/R1.
    - El devanado total (ABC vs tierra) es menor que cada fase.
    - Temperatura, humedad y voltajes en rangos razonables."""
    import math
    hallazgos = []
    nombres = {"total": "total winding", "U": "phase U (A)", "V": "phase V (B)", "W": "phase W (C)"}
    for c in COLUMNAS:
        serie = [(t, _numero(d.get(f"tab_{t}_{c}"))) for t in TIEMPOS]
        serie = [(t, v) for t, v in serie if v and v > 0]
        marcados = set()
        # 1) descensos: la resistencia no debería bajar con el tiempo
        for (t0, v0), (t1, v1) in zip(serie, serie[1:]):
            if v1 < v0 * 0.97:
                hallazgos.append((f"tab_{t1}_{c}",
                                  f"Drops relative to {t_legible(t0)} ({fmt(v0)} → {fmt(v1)} MΩ) in "
                                  f"{nombres[c]}; resistance normally rises with time.", None))
                marcados.add(t1)
        # 2) fuera de tendencia: comparación con la curva de sus vecinos (log R vs log t)
        for i, (t, v) in enumerate(serie):
            if t in marcados:
                continue
            if 0 < i < len(serie) - 1:
                (ta, va), (tb, vb) = serie[i - 1], serie[i + 1]
                tol = 0.10  # tus curvas reales se desvían hasta ~7 %
            elif i == 0 and len(serie) >= 3:
                (ta, va), (tb, vb) = serie[1], serie[2]
                tol = 0.22  # el primer punto (15 s) varía más (~17 %)
            elif i == len(serie) - 1 and len(serie) >= 3:
                (ta, va), (tb, vb) = serie[-3], serie[-2]
                tol = 0.09  # el último punto es muy estable (~6 %)
            else:
                continue
            xa, xb, x = (math.log(_segundos(q)) for q in (ta, tb, t))
            if xa == xb:
                continue
            ya, yb = math.log(va), math.log(vb)
            esperado = math.exp(ya + (yb - ya) * (x - xa) / (xb - xa))
            if abs(v / esperado - 1) > tol:
                hallazgos.append((f"tab_{t}_{c}",
                                  f"Out of the trend of {nombres[c]}: expected ≈ "
                                  f"{fmt(round(esperado, -1 if esperado > 100 else 0))} MΩ and {fmt(v)} MΩ was read.",
                                  round(esperado)))
        # 3) IP escrito contra R10/R1
        pi, r1, r10 = _numero(d.get(f"pi_{c}")), _numero(d.get(f"tab_0100_{c}")), _numero(d.get(f"tab_1000_{c}"))
        if pi and r1 and r10:
            calc = r10 / r1
            if abs(pi / calc - 1) > 0.05:
                hallazgos.append((f"pi_{c}",
                                  f"The written IP ({fmt(pi)}) does not match R10/R1 = {fmt(r10)}/{fmt(r1)} = "
                                  f"{calc:.2f}. Check the IP or the 1 and 10 min values of {nombres[c]}.",
                                  round(calc, 2)))
                for t_, nombre_t in (("1000", "10 min"), ("0100", "1 min")):
                    hallazgos.append((f"tab_{t_}_{c}",
                                      f"The written IP ({fmt(pi)}) does not match R10/R1 ({calc:.2f}) in "
                                      f"{nombres[c]}: check the value at {nombre_t}.", None))
    # 4) el devanado total es menor que cada fase
    for t in TIEMPOS:
        tot = _numero(d.get(f"tab_{t}_total"))
        fases = [x for x in (_numero(d.get(f"tab_{t}_{c}")) for c in ("U", "V", "W")) if x]
        if tot and fases and tot > min(fases) * 1.05:
            hallazgos.append((f"tab_{t}_total",
                              f"The total winding ({fmt(tot)} MΩ) is higher than one phase ({fmt(min(fases))} MΩ) "
                              f"at {t_legible(t)}; it is normally lower.", None))
    # 5) rangos
    for k, lo, hi, txt in (("est_temp", 0, 60, "°C"), ("rot_temp", 0, 60, "°C"),
                           ("est_hum", 1, 100, "%"), ("rot_hum", 1, 100, "%")):
        v = _numero(d.get(k))
        if v is not None and not lo <= v <= hi:
            hallazgos.append((k, f"Value out of range ({fmt(v)} {txt}).", None))
    for k, validos in (("est_voltaje", {500, 1000, 2500, 5000, 10000}), ("rot_voltaje", {250, 500, 1000})):
        v = _numero(d.get(k))
        if v is not None and v not in validos:
            hallazgos.append((k, f"Unusual test voltage ({fmt(v)} V).", None))
    f = parse_fecha(d.get("fecha"))
    if f and (f > date.today() or (date.today() - f).days > 400):
        hallazgos.append(("fecha", f"Unlikely date ({fecha_texto(d['fecha'])}).", None))
    # una sola entrada por campo
    vistos, unicos = set(), []
    for h in hallazgos:
        if h[0] not in vistos:
            vistos.add(h[0])
            unicos.append(h)
    return unicos


CAMPOS_EVALUADOS = (["unidad", "fecha", "est_temp", "est_hum", "est_voltaje"] + claves_tabla()
                    + [f"pi_{c}" for c in COLUMNAS] + ["rot_voltaje", "rot_r1min", "rot_temp", "rot_hum"])


def _incoherencias_de(d, k):
    """Cuántos hallazgos de coherencia tocan al campo k (su columna, su IP, su total)."""
    col = k.split("_")[-1] if k.startswith(("tab_", "pi_")) else None
    n = 0
    for clave, _, _ in evaluar_coherencia(d):
        if clave == k or (col and clave.startswith(("tab_", "pi_")) and clave.split("_")[-1] == col):
            n += 1
    return n


def autoevaluar(prueba):
    """Puntaje de confiabilidad de una prueba recién leída.
    1) Si las dos lecturas no coinciden, se elige el valor que cuadra con la curva y el IP.
    2) Se revisa la coherencia física con los valores ya resueltos.
    3) Un valor cuenta como confirmado si ambas lecturas coinciden y es coherente.
    Los valores sospechosos se agregan como problemas para la revisión."""
    d = prueba["datos"]
    verif = prueba.get("verificacion")  # {clave: ("ok"|"difiere"|"falta", valor_segunda_lectura)}
    problemas = prueba["problemas"]
    zonas = prueba.get("zonas_fila", {})

    def zona_de(k):
        z = zonas.get(k.split("_")[1]) if k.startswith("tab_") else zonas.get(k)
        return z if z else (0, None)

    def agregar(k, motivo, alternativas, valor=None):
        existente = next((p for p in problemas if p["clave"] == k), None)
        if existente:
            if motivo not in existente["motivo"]:
                existente["motivo"] = (motivo + " " + existente["motivo"]).strip()
            for a in alternativas:
                if a and a not in existente["alternativas"] and a != existente["valor"]:
                    existente["alternativas"].insert(0, a)
            if valor is not None:
                existente["valor"] = valor
        else:
            foto_z, z = zona_de(k)
            problemas.append({"clave": k, "etiqueta": ETIQUETAS.get(k, k),
                              "valor": d.get(k, "") if valor is None else valor,
                              "alternativas": [a for a in alternativas if a], "foto": foto_z, "zona": z,
                              "estado": "pendiente", "motivo": motivo})

    # 1) discrepancias entre lecturas: decide con la coherencia física
    discrepancias = []
    if verif is not None:
        for k, (estado_v, alt) in verif.items():
            v1 = d.get(k, "")
            if estado_v not in ("difiere", "falta") or v1 == alt:
                continue
            discrepancias.append((k, v1, alt))
            if v1 and alt and k.startswith(("tab_", "pi_")):
                d_alt = dict(d, **{k: alt})
                n1, n2 = _incoherencias_de(d, k), _incoherencias_de(d_alt, k)
            else:
                n1 = n2 = 0
            if n2 < n1:
                d[k] = alt  # la segunda lectura es la coherente: queda como valor por defecto
                agregar(k, f"Two independent readings do not match: {v1} and {alt}. {alt} was kept "
                           f"because it fits the curve and the IP; confirm it in the photo.", [v1], valor=alt)
            elif not v1:
                d[k] = alt
                agregar(k, f"Only the second reading found this value ({alt}); confirm it in the photo.",
                        [], valor=alt)
            else:
                agregar(k, f"Two independent readings do not match: {v1 or 'empty'} and {alt or 'empty'}.", [alt])

    # 2) coherencia con los valores ya resueltos
    incoh = evaluar_coherencia(d)
    for k, motivo, esperado in incoh:
        agregar(k, "Consistency check: " + motivo, [fmt(esperado)] if esperado else [])
    orden = {k: n for n, k in enumerate(ORDEN_CAMPOS)}
    problemas.sort(key=lambda p: orden.get(p["clave"], len(orden)))

    # 3) puntaje
    presentes = [k for k in CAMPOS_EVALUADOS if d.get(k) and k not in prueba.get("estimados", {})]
    dudosos = {p["clave"] for p in problemas}
    confirmados = [k for k in presentes if k not in dudosos
                   and (verif is None or k not in CAMPOS_VERIFICADOS or verif.get(k, ("ok",))[0] == "ok")]
    total = len(presentes)
    prueba["evaluacion"] = {
        "puntaje": round(100 * len(confirmados) / total) if total else 0, "total": total,
        "confirmados": len(confirmados), "discrepancias": discrepancias, "incoherencias": incoh,
        "doble": verif is not None, "dudosos": len([k for k in presentes if k in dudosos]),
    }
    return prueba["evaluacion"]


# Dudas que se aceptan solas si el valor cuadra con la curva y el IP (se puede apagar en la app)
AUTO_ACEPTAR = True


def aceptar_coherentes(prueba):
    """Acepta solas las dudas cuyo valor está escrito y cuadra físicamente (curva de 10 min, IP,
    total < fases, rangos): quedan en verde con la nota «aceptado automáticamente». Siguen para
    revisar a mano: valores vacíos, fuera de tendencia, lecturas dobles que no coinciden, unidad o
    fecha que no se entienden. Devuelve cuántas aceptó."""
    if not AUTO_ACEPTAR:
        return 0
    d = prueba["datos"]
    incoherentes = {k for k, _, _ in evaluar_coherencia(d)}
    discrepantes = {k for k, _, _ in (prueba.get("evaluacion") or {}).get("discrepancias", [])}
    n = 0
    for p in prueba.get("problemas", []):
        k = p.get("clave")
        if not k or p.get("estado") != "pendiente":
            continue
        v = str(d.get(k, "")).strip()
        if not v or k in incoherentes or k in discrepantes:
            continue
        motivo = p.get("motivo", "")
        if motivo.startswith(("Consistency check", "Two independent", "Only the second", "I did not find")):
            continue
        if k == "unidad" and not es_unidad(v):
            continue
        if k == "fecha" and not parse_fecha(v):
            continue
        if k.startswith(("tab_", "pi_", "rot_r1min")):
            try:
                float(v)
            except ValueError:
                continue
        p["estado"] = "auto"
        n += 1
    return n


def aceptar_todas(prueba):
    """«Aceptar todos»: las dudas pendientes que tienen valor quedan aceptadas tal como están."""
    n = 0
    for p in prueba.get("problemas", []):
        if p.get("clave") and p.get("estado") == "pendiente" and str(prueba["datos"].get(p["clave"], "")).strip():
            p["estado"] = "ok"
            n += 1
    return n


def resumen_evaluacion(prueba):
    ev = prueba.get("evaluacion")
    if not ev:
        return ""
    d = prueba["datos"]
    if "TEST MODE" in d.get("est_notas", ""):
        return f"{titulo_prueba(d)}: SAMPLE DATA (no photo was read)."
    partes = [f"{titulo_prueba(d)}: reliability {ev['puntaje']} % — {ev['confirmados']} of {ev['total']} "
              f"values confirmed" + (" by double reading" if ev["doble"] else " (no double reading)")]
    if ev["discrepancias"]:
        partes.append(f"{len(ev['discrepancias'])} do not match between readings ("
                      + ", ".join(ETIQUETAS.get(k, k).replace(" (MΩ)", "") for k, _, _ in ev["discrepancias"][:4])
                      + ("…" if len(ev["discrepancias"]) > 4 else "") + ")")
    if ev["incoherencias"]:
        partes.append(f"{len(ev['incoherencias'])} out of trend or inconsistent ("
                      + ", ".join(ETIQUETAS.get(k, k).replace(" (MΩ)", "") for k, _, _ in ev["incoherencias"][:4])
                      + ("…" if len(ev["incoherencias"]) > 4 else "") + ")")
    return "; ".join(partes) + "."


def fecha_archivo(valor):
    f = parse_fecha(valor)
    return f"{f.day:02d}-{f.month:02d}-{f.year}" if f else ""


def nombre_protocolo(d):
    """CL_Preservation_Geno_EN_XXMKA_dd-mm-yyyy"""
    u = d.get("unidad") or "XX"
    f = fecha_archivo(d.get("fecha", "")) or "no-date"
    return f"CL_Preservation_Geno_EN_{u}MKA_{f}"


def titulo_prueba(d):
    u = f"Unit {d['unidad']}" if d.get("unidad") else "Unit ?"
    f = fecha_archivo(d.get("fecha", "")) or "no date"
    return f"{u} · {f}"


def completar_temperaturas(d):
    """Temperatura del devanado del estator y del rotor: si no está escrita
    explícitamente en las notas, se usa la temperatura ambiente redondeada hacia
    abajo (30.9 °C -> 30 °C). Para el rotor se usa su ambiente o, si no tiene,
    la del estator. Devuelve {clave: explicación} de los valores estimados."""
    estimados = {}
    # Temperatura ambiente del rotor: si no está escrita, la misma del estator
    rotor_amb_copiada = False
    if not d.get("rot_temp") and d.get("est_temp"):
        d["rot_temp"] = d["est_temp"]
        rotor_amb_copiada = True
        estimados["rot_temp"] = (f"Not written in the notes: the ambient temperature "
                                 f"of the stator was used ({d['est_temp']} °C).")
    for clave, fuentes in (("est_tdev", ["est_temp"]), ("rot_tdev", ["rot_temp", "est_temp"])):
        if d.get(clave):
            continue  # escrita explícitamente: se respeta
        for f in fuentes:
            try:
                amb = float(str(d.get(f, "")).replace(",", "."))
            except ValueError:
                continue
            d[clave] = str(math.floor(amb))
            origen = "of the stator" if f == "est_temp" or rotor_amb_copiada else "of the rotor"
            estimados[clave] = (f"Not written in the notes: the ambient temperature {origen} was used "
                                f"({fmt(amb)} °C) rounded down = {d[clave]} °C.")
            break
    # Humedad relativa del rotor: si no está escrita, la misma del estator
    if not d.get("rot_hum") and d.get("est_hum"):
        d["rot_hum"] = d["est_hum"]
        estimados["rot_hum"] = (f"Not written in the notes: the relative humidity "
                                f"of the stator was used ({d['est_hum']} %).")
    return estimados


def agregar_no_encontrados(d, problemas):
    """Agrega como problema las celdas que deberían tener valor y quedaron vacías:
    celdas vacías en un tiempo que sí tiene otras lecturas, y PI faltante de una
    columna con lecturas. Así se te pide el valor aunque Claude no lo haya reportado."""
    ya = {p["clave"] for p in problemas}
    if not parse_fecha(d.get("fecha")) and "fecha" not in ya:
        problemas.append({"clave": "fecha", "etiqueta": "Test date", "valor": d.get("fecha", ""),
                          "alternativas": [], "foto": 0, "zona": None, "estado": "pendiente",
                          "motivo": "I did not find the test date in the notes. Type it as "
                                    "dd/mm/yyyy (the camera date does not count)."})
    if not d.get("unidad") and "unidad" not in ya:
        problemas.append({"clave": "unidad", "etiqueta": "Unit number", "valor": "",
                          "alternativas": list(UNIDADES), "foto": 0, "zona": None,
                          "estado": "pendiente",
                          "motivo": "I did not find the unit number in the notes. Type it (e.g. 10, 01, 35)."})

    def zona_vecina(t, c):
        # usa la zona de otro problema del mismo tiempo o columna como referencia
        for p in problemas:
            k = p.get("clave") or ""
            if p.get("zona") and k.startswith("tab_") and (k.startswith(f"tab_{t}_") or k.endswith(f"_{c}")):
                return p["foto"], None
        return None, None

    for t in TIEMPOS:
        fila = {c: d.get(f"tab_{t}_{c}") for c in COLUMNAS}
        if not any(fila.values()):
            continue  # ese tiempo no se anotó: se deja vacío sin preguntar
        for c, v in fila.items():
            k = f"tab_{t}_{c}"
            if not v and k not in ya:
                foto, zona = zona_vecina(t, c)
                problemas.append({"clave": k, "etiqueta": ETIQUETAS.get(k, k), "valor": "",
                                  "alternativas": [], "foto": foto if foto is not None else 0,
                                  "zona": zona, "estado": "pendiente",
                                  "motivo": "I did not find this value in the notes, although the rest "
                                            "of that time is there. Look for it in the photo."})
    for c in COLUMNAS:
        k = f"pi_{c}"
        if not d.get(k) and k not in ya and any(d.get(f"tab_{t}_{c}") for t in TIEMPOS):
            problemas.append({"clave": k, "etiqueta": ETIQUETAS.get(k, k), "valor": "",
                              "alternativas": [], "foto": 0, "zona": None, "estado": "pendiente",
                              "motivo": "I did not find the polarization index (IP/PI) of this column."})


cache_fotos = {}  # (ruta, giro) -> imagen ya girada y reducida

def foto_girada(ruta, g):
    try:
        clave = (ruta, g, Path(ruta).stat().st_mtime)
    except OSError:
        clave = (ruta, g, 0)
    if clave not in cache_fotos:
        img = abrir_imagen(ruta)
        img.thumbnail((2400, 2400))
        cache_fotos[clave] = girar_imagen(img, g)
        if len(cache_fotos) > 12:
            cache_fotos.pop(next(iter(cache_fotos)))
    return cache_fotos[clave]

def _foto_de_hoja(pr, h):
    """Índice de la foto que es la hoja h (1 estator, 2 resultados, 3 rotor) o None."""
    hojas = {int(j): x for j, x in (pr.get("hojas") or {}).items()}
    ok = {int(j): x for j, x in (pr.get("hojas_ok") or {}).items()}
    candidatos = [j for j, x in hojas.items() if x == h and j < len(pr.get("fotos") or [])]
    if not candidatos:
        return None
    confirmados = [j for j in candidatos if ok.get(j)]
    return (confirmados or candidatos)[0]


def _dudas_a_su_hoja(pr):
    """Cada duda se muestra en la foto de la hoja donde está ese dato (rotor → hoja 3, tabla → hoja 2…)."""
    for p in pr.get("problemas", []):
        k = p.get("clave")
        if not k:
            continue
        h = HOJA_DE_SECCION.get(seccion_de_campo(k))
        j = _foto_de_hoja(pr, h) if h else None
        if j is None or p.get("foto") == j:
            continue
        actual = (pr.get("hojas") or {}).get(p.get("foto"))
        if actual in HOJAS and actual != h:
            p["foto"] = j
            p["zona"] = (pr.get("secciones") or {}).get(j, {}).get(seccion_de_campo(k))
            p["zona_car"] = None


def ubicar_en_foto(pr, problemas, k):
    """¿Dónde está el valor de la casilla k? -> (índice_foto, zona_a_mostrar, zona_a_resaltar)."""
    if not pr:
        return None
    fotos = pr.get("fotos") or []
    if not fotos:
        return None
    secs = pr.get("secciones") or {}
    sec = seccion_de_campo(k)
    local = pr.get("origen", {}).get(k)
    # hojas impresas: cada sección va SIEMPRE en la foto de su hoja (1 estator, 2 resultados, 3 rotor)
    hoja_sec = HOJA_DE_SECCION.get(sec)
    propia = _foto_de_hoja(pr, hoja_sec) if hoja_sec else None
    if propia is not None:
        local = propia
    resalte = None
    # 1) zona exacta de una duda para esta casilla
    p = next((p for p in problemas or [] if p.get("clave") == k and p.get("zona")), None)
    if p is not None and p.get("foto") is not None and p["foto"] < len(fotos) \
            and (propia is None or p["foto"] == propia):
        local, resalte = p["foto"], p["zona"]
    # 2) fila de la tabla (lectura de verificación o captura asistida)
    if k.startswith("tab_") and resalte is None:
        t = k.split("_")[1]
        zf = (pr.get("zonas_fila") or {}).get(t)
        if zf and zf[1] and zf[0] < len(fotos) and (propia is None or zf[0] == propia):
            local, resalte = zf
        elif local is not None and secs.get(local, {}).get("tabla_estator"):
            tiempos = (pr.get("tiempos_foto") or {}).get(local) or []
            if t in tiempos:
                x0, y0, x1, y1 = secs[local]["tabla_estator"]
                h = (y1 - y0) / len(tiempos)
                i = tiempos.index(t)
                resalte = (x0, y0 + i * h, x1, y0 + (i + 1) * h)
    # 3) la sección en la foto de donde salió el valor (o en la primera que la tenga)
    if propia is None and (local is None or not secs.get(local, {}).get(sec)):
        con_seccion = [j for j in sorted(secs) if secs[j].get(sec) and j < len(fotos)]
        if local is None and con_seccion:
            local = con_seccion[0]
        elif local is not None and not secs.get(local, {}).get(sec) and resalte is None and con_seccion:
            local = con_seccion[0]
    if local is None:
        if len(fotos) != 1:
            return None
        local = 0
    zona = secs.get(local, {}).get(sec)
    if zona is None and resalte is not None:  # solo se conoce el valor: se muestra con contexto
        x0, y0, x1, y1 = resalte
        zona = (0.0, max(0.0, y0 - 0.12), 1.0, min(1.0, y1 + 0.12))
    return local, zona, resalte

def imagen_seccion(pr, problemas, k):
    """Recorte de la foto (ya derecho) con la sección de la casilla k y su valor resaltado."""
    from PIL import Image, ImageDraw
    u = ubicar_en_foto(pr, problemas, k)
    if u is None:
        return None, ""
    local, zona, resalte = u
    ruta = pr["fotos"][local]
    g = (pr.get("giros") or {}).get(local, 0)
    try:
        img = foto_girada(ruta, g)
    except Exception:
        return None, ""
    W, H = img.size
    if zona:
        x0, y0, x1, y1 = girar_zona(zona, g)
        mx, my = 0.03, 0.03
        caja = (max(0.0, x0 - mx), max(0.0, y0 - my), min(1.0, x1 + mx), min(1.0, y1 + my))
    else:
        caja = (0.0, 0.0, 1.0, 1.0)
    px = tuple(int(round(v)) for v in (caja[0] * W, caja[1] * H, caja[2] * W, caja[3] * H))
    if px[2] - px[0] < 10 or px[3] - px[1] < 10:
        return None, ""
    rec = img.crop(px).convert("RGBA")
    esc = min(620 / rec.width, 420 / rec.height, 3.0)
    rec = rec.resize((max(1, int(rec.width * esc)), max(1, int(rec.height * esc))), Image.LANCZOS)
    if resalte:
        rx0, ry0, rx1, ry1 = girar_zona(resalte, g)
        a = lambda fx, fy: ((fx * W - px[0]) * esc, (fy * H - px[1]) * esc)
        capa = Image.new("RGBA", rec.size, (0, 0, 0, 0))
        dib = ImageDraw.Draw(capa)
        dib.rectangle([*a(rx0, ry0), *a(rx1, ry1)], fill=(220, 38, 38, 60), outline=(220, 38, 38, 255),
                      width=2)
        rec = Image.alpha_composite(rec, capa)
    nombre = Path(ruta).name
    titulo = f"{NOMBRES_SECCION.get(seccion_de_campo(k), '')} · {nombre}"
    ub = ubicacion_campo(k) if k.startswith(("tab_", "pi_")) else None
    if ub:
        titulo += f"  ·  {ub[0]} {ub[1]}" if k.startswith("tab_") else f"  ·  PI {ub[1]}"
    if not zona:
        titulo += "\n(it is not known where in the photo it is: the whole photo is shown)"
    clase = hoja_local(ruta)
    sec = seccion_de_campo(k)
    if (sec in ("tabla_estator", "pi") and clase == -1) or \
            (HOJA_DE_SECCION.get(sec) in (1, 3) and clase == 2):
        titulo += "\n⚠ This photo does not look like this page: use «Fix photo pages»."
    return rec.convert("RGB"), titulo



def releer_zona(ruta, zona, etiqueta, valor_actual=""):
    """Vuelve a leer con Claude solo una zona recortada y ampliada de una foto."""
    clave = obtener_api_key()
    if es_modo_prueba(clave):
        raise ErrorLectura("Test mode", "To re-read with Claude set up your key with the «API key wizard».")
    import anthropic
    img = abrir_imagen(ruta)
    W, H = img.size
    x0, y0, x1, y1 = zona
    mx, my = (x1 - x0) * 0.35 + 0.01, (y1 - y0) * 0.35 + 0.01
    caja = (int(max(0, x0 - mx) * W), int(max(0, y0 - my) * H),
            int(min(1, x1 + mx) * W), int(min(1, y1 + my) * H))
    rec = img.crop(caja)
    escala = max(1.0, 1200 / max(rec.size))
    if escala > 1:
        rec = rec.resize((int(rec.width * escala), int(rec.height * escala)))
    buf = io.BytesIO()
    rec.save(buf, "JPEG", quality=92)
    herramienta = {
        "name": "lectura_zona",
        "description": "Records the reading of the value in the crop.",
        "input_schema": {"type": "object", "properties": {
            "valor": {"type": ["string", "null"]},
            "alternativas": {"type": "array", "items": {"type": "string"}},
            "motivo": {"type": "string"}}, "required": ["motivo"]},
    }
    prompt = (f"This is an enlarged crop of handwritten notes from a megger test. "
              f"I am looking for the value of: {etiqueta}. Previous reading: «{valor_actual or 'none'}». "
              "Read the digits and the decimal point very carefully. If a unit is written "
              "(GΩ, MΩ, kΩ), convert it to MΩ (GΩ×1000) when the field is a resistance. "
              "Give your best reading in 'valor', other possible ones in 'alternativas' and explain "
              "briefly in 'motivo' (in English).")
    try:
        resp = anthropic.Anthropic(api_key=clave).messages.create(
            model=MODELO, max_tokens=800, tools=[herramienta],
            tool_choice={"type": "tool", "name": "lectura_zona"},
            messages=[{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                             "data": base64.standard_b64encode(buf.getvalue()).decode()}},
                {"type": "text", "text": prompt}]}])
    except Exception as ex:
        raise traducir_error(ex) from ex
    b = next((b for b in resp.content if b.type == "tool_use"), None)
    x = b.input if b else {}
    return {"valor": fmt(x.get("valor")),
            "alternativas": [fmt(a) for a in x.get("alternativas") or [] if fmt(a)],
            "motivo": str(x.get("motivo") or "")}


def calcular_pi_faltantes(d, todos=False):
    """Si falta un PI pero hay lecturas de 1 y 10 min, lo calcula (R10/R1).
    todos=True recalcula también los que ya tienen valor."""
    calculados = []
    for c in COLUMNAS:
        if d.get(f"pi_{c}") and not todos:
            continue
        try:
            r1, r10 = float(d[f"tab_0100_{c}"]), float(d[f"tab_1000_{c}"])
            d[f"pi_{c}"] = f"{r10 / r1:.2f}"
            calculados.append(c)
        except (KeyError, ValueError, ZeroDivisionError):
            pass
    return calculados


# ----------------------------------------------------------------------------
# Llenado del PDF
# ----------------------------------------------------------------------------
def fecha_pdf(texto):
    """'07/10/2026' -> '10/7/26' (formato de la plantilla). Si no se entiende, se deja igual."""
    f = parse_fecha(texto)
    return f"{f.month}/{f.day}/{f.year % 100:02d}" if f else str(texto).strip()


def temp(v):
    return f"{v}C" if v else ""


def valores_por_pagina(d, plantilla=None):
    enc = {"Kennwort": d["kennwort"], "KraftwerkCode": d["planta"],
           "Teil_2": d["tipo"], "MK-No-02": d["orden"]}
    f = fecha_pdf(d["fecha"]) if d["fecha"] else ""

    def instrumentos(suf=""):
        R = "Widerstandsmessgerät Resistance Measurement Device" + suf
        T = "Temperaturmessgerät Temperature Measurement Device" + suf
        P = "Taupunktmessgerät Dew Point Measurement Device" + suf
        return {
            f"Hersteller Manufacturer{R}": d["megger_marca"],
            f"Typ Type{R}": d["megger_tipo"],
            f"Seriennummer Serial Number{R}": d["megger_serie"],
            f"Hersteller Manufacturer{T}": d["termo_marca"],
            f"Typ Type{T}": d["termo_tipo"],
            f"Seriennummer Serial Number{T}": d["termo_serie"],
            f"Hersteller Manufacturer{P}": d["termo_marca"],
            f"Typ Type{P}": d["termo_tipo"],
            f"Seriennummer Serial Number{P}": d["termo_serie"],
        }

    p0 = {**enc, **instrumentos(),
          "Temperatur  Temperature": temp(d["est_temp"]),
          "undefined": d["est_hum"],
          "Taupunkt  Dew point": temp(d["est_rocio"]),
          "V": d["est_voltaje"],
          "Wicklungstemperatur Winding Temperature": temp(d["est_tdev"]),
          "Bemerkungen  Remarks": d["est_notas"],
          "Date1": f}
    p1 = {"MK-No-02": d["orden"], "Date2": f, "Bemerkungen  Remarks_2": ""}
    for t in TIEMPOS:
        for c, pref in COLUMNAS.items():
            p1[f"{pref}{t}"] = d[f"tab_{t}_{c}"]
    for c, campo in PI_CAMPOS.items():
        p1[campo] = d[f"pi_{c}"]
    p2 = {**enc, **instrumentos("_3"),
          "Temperatur  Temperature_3": temp(d["rot_temp"]),
          "Rel Luftfeuchtigkeit  Rel humidity": d["rot_hum"],
          "Taupunkt  Dew point_5": temp(d["rot_rocio"]),
          "Prüfspannung  Test Voltage": d["rot_voltaje"],
          "Wicklungstemperatur Winding Temperature_3": temp(d["rot_tdev"]),
          "Isolationswiderstand nach 1 min Isolation Resistance after 1 min": d["rot_r1min"],
          "Bemerkungen  Remarks_5": d["rot_notas"],
          "Date3": f}
    if plantilla is not None and d.get("unidad"):
        for n in campos_unidad(plantilla):
            for p in (p0, p1, p2):
                p[n] = d["unidad"]  # pypdf solo escribe en la página donde existe el campo
    return [p0, p1, p2]


# ----------------------------------------------------------------------------
# Envío por correo
# ----------------------------------------------------------------------------
CORREO_DESTINO = "angel.rc89@gmail.com"  # destinatario por defecto


def _archivo_config_correo():
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    return Path(base) / "ProtocoloAislamiento" / "correo.json"


def cargar_config_correo():
    cfg = {"para": CORREO_DESTINO, "cc": "", "metodo": "smtp", "remitente": "",
           "contrasena": "", "servidor": "smtp.gmail.com", "puerto": "587", "recordar": True}
    try:
        cfg.update(json.loads(_archivo_config_correo().read_text(encoding="utf-8")))
    except Exception:
        pass
    return cfg


def correos_de(texto):
    """«a@x.com; b@y.com, c@z.com» → ['a@x.com', 'b@y.com', 'c@z.com']"""
    import re
    return [c.strip() for c in re.split(r"[;,\s]+", str(texto or "")) if "@" in c]


def recordar_correos(cfg, *textos):
    """Agrega al historial los correos usados (el más reciente primero, máx. 15). El último «Para»
    y «CC» usados quedan como los de por defecto."""
    hist = [c for c in cfg.get("historial", []) if "@" in c]
    for t in textos:
        for c in reversed(correos_de(t)):
            hist = [c] + [h for h in hist if h.lower() != c.lower()]
    cfg["historial"] = hist[:15]
    return cfg


def guardar_config_correo(cfg):
    try:
        f = _archivo_config_correo()
        f.parent.mkdir(parents=True, exist_ok=True)
        datos = dict(cfg)
        if not datos.get("recordar"):
            datos["contrasena"] = ""
        f.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def resumen_resultados(d):
    """Texto con los resultados principales para el cuerpo del correo."""
    def v(k, suf=""):
        return f"{d[k]}{suf}" if d.get(k) else "—"
    lineas = [
        "Insulation resistance protocol – Generator",
        f"Unit: {v('unidad')}    Test date: {v('fecha')}",
        f"Project: {v('kennwort')}  ({v('planta')})",
        "",
        f"STATOR ({v('est_voltaje', ' V')}, 10 min)",
        f"  Ambient temp.: {v('est_temp', ' °C')}   Humidity: {v('est_hum', ' %')}   "
        f"Winding temp.: {v('est_tdev', ' °C')}",
        "  R at 1 min / 10 min (MΩ) and polarization index:",
    ]
    for c, n in (("total", "Total winding"), ("U", "Phase U (A)"), ("V", "Phase V (B)"), ("W", "Phase W (C)")):
        lineas.append(f"    {n:<15} {v(f'tab_0100_{c}'):>8} / {v(f'tab_1000_{c}'):>8}    PI = {v(f'pi_{c}')}")
    lineas += [
        "",
        f"ROTOR ({v('rot_voltaje', ' V')}, 1 min)",
        f"  Insulation resistance: {v('rot_r1min', ' MΩ')}",
        f"  Ambient temp.: {v('rot_temp', ' °C')}   Humidity: {v('rot_hum', ' %')}",
        "",
        "The protocol is attached as PDF.",
    ]
    return "\n".join(lineas)


def preparar_fotos_para_correo(rutas, carpeta):
    """Copias reducidas (JPEG, 1800 px) para no pasar el límite de tamaño del correo."""
    salida = []
    for i, r in enumerate(rutas, 1):
        try:
            img = abrir_imagen(r)
            img.thumbnail((1800, 1800))
            destino = Path(carpeta) / f"nota_{i}.jpg"
            img.save(destino, "JPEG", quality=85)
            salida.append(destino)
        except Exception:
            pass
    return salida


def enviar_correo_smtp(cfg, para, cc, asunto, cuerpo, adjuntos):
    """Envía directo por SMTP (Gmail: smtp.gmail.com, 587, contraseña de aplicación)."""
    import mimetypes
    import smtplib
    import ssl
    from email.message import EmailMessage
    msg = EmailMessage()
    msg["From"] = cfg["remitente"]
    msg["To"] = para
    if cc:
        msg["Cc"] = cc
    msg["Subject"] = asunto
    msg.set_content(cuerpo)
    for ruta in adjuntos:
        ruta = Path(ruta)
        tipo = mimetypes.guess_type(ruta.name)[0] or "application/octet-stream"
        principal, sub = tipo.split("/", 1)
        msg.add_attachment(ruta.read_bytes(), maintype=principal, subtype=sub, filename=ruta.name)
    destinatarios = [x.strip() for x in (para + "," + cc).replace(";", ",").split(",") if x.strip()]
    puerto = int(cfg.get("puerto") or 587)
    contexto = ssl.create_default_context()
    try:
        if puerto == 465:
            with smtplib.SMTP_SSL(cfg["servidor"], puerto, context=contexto, timeout=60) as srv:
                srv.login(cfg["remitente"], cfg["contrasena"])
                srv.send_message(msg, to_addrs=destinatarios)
        else:
            with smtplib.SMTP(cfg["servidor"], puerto, timeout=60) as srv:
                srv.starttls(context=contexto)
                srv.login(cfg["remitente"], cfg["contrasena"])
                srv.send_message(msg, to_addrs=destinatarios)
    except smtplib.SMTPAuthenticationError as ex:
        raise ErrorLectura("Could not sign in to the email account",
                           "Check the sender address and the password. In Gmail you need an "
                           "«app password» (Google Account → Security → "
                           "2-Step Verification → App passwords).") from ex
    except (OSError, smtplib.SMTPException) as ex:
        raise ErrorLectura("Could not send the email",
                           f"{ex}. Check the internet connection and the server/port.") from ex


def outlook_disponible():
    """En Windows siempre se ofrece: hay tres formas de abrir el correo (pywin32, PowerShell o .eml)."""
    return sys.platform == "win32"


def crear_borrador_eml(para, cc, asunto, cuerpo, adjuntos, carpeta=None):
    """Borrador de correo (.eml) con los adjuntos. Con «X-Unsent: 1» Outlook lo abre como correo
    nuevo listo para enviar."""
    import mimetypes
    import tempfile
    from email.message import EmailMessage
    msg = EmailMessage()
    msg["To"] = para
    if cc:
        msg["Cc"] = cc
    msg["Subject"] = asunto
    msg["X-Unsent"] = "1"
    msg.set_content(cuerpo)
    for ruta in adjuntos:
        ruta = Path(ruta)
        tipo = mimetypes.guess_type(ruta.name)[0] or "application/octet-stream"
        principal, sub = tipo.split("/", 1)
        msg.add_attachment(ruta.read_bytes(), maintype=principal, subtype=sub, filename=ruta.name)
    carpeta = Path(carpeta or tempfile.mkdtemp(prefix="correo_protocolo_"))
    archivo = carpeta / "Protocolos_resistencia_aislamiento.eml"
    archivo.write_bytes(bytes(msg))
    return archivo


_PS_OUTLOOK = r"""
$d = Get-Content -Raw -Encoding UTF8 $args[0] | ConvertFrom-Json
$o = New-Object -ComObject Outlook.Application
$m = $o.CreateItem(0)
$m.To = $d.para
$m.CC = $d.cc
$m.Subject = $d.asunto
$m.Body = $d.cuerpo
foreach ($a in $d.adjuntos) { [void]$m.Attachments.Add($a) }
if ($d.enviar) { $m.Send() } else { $m.Display() }
Write-Output ("OK Outlook " + $o.Version)
"""


def preparar_en_outlook(para, cc, asunto, cuerpo, adjuntos, enviar=False):
    """Abre un correo nuevo con los adjuntos para revisarlo y enviarlo. Intenta, en orden:
    1) Outlook clásico con pywin32, 2) Outlook clásico con PowerShell (no necesita pywin32),
    3) un borrador .eml que se abre en el programa de correo predeterminado.
    Devuelve "outlook" o "eml" (y la ruta del .eml en ese caso)."""
    import subprocess
    import tempfile
    adjuntos = [str(Path(a).resolve()) for a in adjuntos]
    fallos = []
    try:
        import win32com.client
        app = win32com.client.Dispatch("Outlook.Application")
        mail = app.CreateItem(0)
        mail.To, mail.CC, mail.Subject, mail.Body = para, cc, asunto, cuerpo
        for ruta in adjuntos:
            mail.Attachments.Add(ruta)
        if enviar:
            mail.Send()
        else:
            mail.Display()
        return "outlook", None
    except Exception as ex:
        fallos.append(f"pywin32: {ex}")
    if sys.platform == "win32":
        try:
            tmp = Path(tempfile.mkdtemp(prefix="outlook_"))
            (tmp / "datos.json").write_text(json.dumps({"para": para, "cc": cc, "asunto": asunto,
                                                        "cuerpo": cuerpo, "adjuntos": adjuntos,
                                                        "enviar": bool(enviar)},
                                                       ensure_ascii=False), encoding="utf-8")
            (tmp / "abrir.ps1").write_text(_PS_OUTLOOK, encoding="utf-8-sig")
            r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                                str(tmp / "abrir.ps1"), str(tmp / "datos.json")],
                               capture_output=True, text=True, timeout=90,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if r.returncode == 0 and "OK Outlook" in r.stdout:
                return "outlook", None
            fallos.append(f"PowerShell: {(r.stderr or r.stdout).strip()[:200]}")
        except Exception as ex:
            fallos.append(f"PowerShell: {ex}")
    if enviar:
        registrar_envio("Automatic sending with Outlook failed: " + " | ".join(fallos))
        raise ErrorLectura("Outlook did not allow automatic sending",
                           "The app could not control Outlook to send the email. This happens with the "
                           "«new Outlook» for Windows or if Outlook is not installed.\n\nDetails:\n"
                           + "\n".join(fallos) + "\n\nUse «Open it in Outlook» (opens a draft with the PDFs) "
                           "or «Direct sending (Gmail…)». The «Email diagnostics» button shows more details.")
    eml = crear_borrador_eml(para, cc, asunto, cuerpo, adjuntos)
    try:
        if sys.platform == "win32":
            os.startfile(str(eml))  # noqa
        else:
            import webbrowser
            webbrowser.open(eml.as_uri())
    except OSError as ex:
        fallos.append(f".eml: {ex}")
        raise ErrorLectura("Could not open the email",
                           "Could not open Outlook or the email draft.\n" + "\n".join(fallos)
                           + f"\n\nThe draft with the PDFs is in: {eml}") from ex
    registrar_envio("Outlook not available for automation (" + " | ".join(fallos) + "); .eml was opened")
    return "eml", eml


def abrir_cliente_correo(para, cc, asunto, cuerpo, carpeta):
    """mailto: no permite adjuntos; abre el correo y la carpeta de los PDF para adjuntarlos a mano.
    Windows no abre enlaces mailto de más de ~2000 caracteres, así que si el mensaje es largo se
    manda uno corto y el texto completo se deja para pegar. Devuelve True si el texto completo
    no cupo (hay que pegarlo con Ctrl+V)."""
    import subprocess
    import webbrowser
    from urllib.parse import quote

    def armar(c):
        u = f"mailto:{quote(para, safe='@,')}?subject={quote(asunto)}&body={quote(c)}"
        return u + (f"&cc={quote(cc, safe='@,')}" if cc else "")

    url = armar(cuerpo)
    recortado = len(url) > 1800
    if recortado:
        url = armar("(Paste the summary here with Ctrl+V: it is already copied.)\n\n"
                    "The protocols are attached as PDF.")
    if sys.platform == "win32":
        try:
            os.startfile(url)  # noqa  # más confiable que el navegador para mailto en Windows
        except OSError as ex:
            raise ErrorLectura("No email program configured",
                               "Windows has no default email program to open the "
                               "message. Use «Direct sending (Gmail…)» or set a default email app "
                               f"in Windows. ({ex})") from ex
    else:
        webbrowser.open(url)
    try:
        if sys.platform == "win32":
            os.startfile(str(carpeta))  # noqa
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(carpeta)])
        else:
            subprocess.Popen(["xdg-open", str(carpeta)])
    except Exception:
        pass
    return recortado


def diagnostico_correo():
    """Revisa en este equipo qué opciones de correo funcionan. Devuelve texto para mostrar/copiar."""
    import platform
    import subprocess
    lineas = [f"System: {platform.platform()}", f"Program: {'.exe' if getattr(sys, 'frozen', False) else 'script'}"]
    if sys.platform != "win32":
        return "\n".join(lineas + ["(The Outlook diagnostics only apply on Windows.)"])
    sin_ventana = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    def ps(cmd):
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", cmd],
                               capture_output=True, text=True, timeout=60, creationflags=sin_ventana)
            return (r.stdout.strip() or r.stderr.strip() or f"(code {r.returncode})")[:300]
        except Exception as ex:
            return f"could not run PowerShell: {ex}"
    try:
        import win32com.client  # noqa
        lineas.append("pywin32 (library for Outlook): included ✓")
        try:
            app = win32com.client.Dispatch("Outlook.Application")
            lineas.append(f"Classic Outlook via pywin32: available ✓ (version {app.Version})")
        except Exception as ex:
            lineas.append(f"Classic Outlook via pywin32: NOT available ✖ ({ex})")
    except Exception as ex:
        lineas.append(f"pywin32 (library for Outlook): NOT included ✖ ({ex}) — build the .exe again")
    lineas.append("Classic Outlook via PowerShell: "
                  + ps("$o = New-Object -ComObject Outlook.Application; 'available, version ' + $o.Version"))
    lineas.append("New Outlook installed: "
                  + (ps("(Get-AppxPackage -Name Microsoft.OutlookForWindows).Version") or "no"))
    lineas.append("Program that opens .eml files: " + ps("cmd /c assoc .eml; cmd /c ftype (cmd /c assoc .eml).Split('=')[1]"))
    try:
        import winreg
        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                           r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\mailto\UserChoice")
        lineas.append(f"Program for email links (mailto): {winreg.QueryValueEx(k, 'ProgId')[0]}")
    except Exception:
        lineas.append("Program for email links (mailto): not configured")
    texto = "\n".join(lineas)
    registrar_envio("diagnostics\n" + texto)
    return texto


def registrar_envio(texto):
    """Bitácora del envío de correos (sin contraseñas) para poder diagnosticar."""
    try:
        from datetime import datetime
        with open(CARPETA / "errores.log", "a", encoding="utf-8") as fh:
            fh.write(f"[{datetime.now():%Y-%m-%d %H:%M}] email: {texto}\n")
    except OSError:
        pass


def generar_lote(lista_datos, plantilla, carpeta, guardar_json=False):
    """Un PDF por prueba en `carpeta`, con nombre CL_Preservation_Geno_EN_XXMKA_dd-mm-yyyy.pdf.
    Si dos pruebas darían el mismo nombre, se agrega _2, _3… Devuelve la lista de rutas."""
    carpeta = Path(carpeta)
    carpeta.mkdir(parents=True, exist_ok=True)
    usados, rutas = set(), []
    for d in lista_datos:
        base = nombre_protocolo(d)
        nombre, n = base, 2
        while nombre.lower() in usados:
            nombre, n = f"{base}_{n}", n + 1
        usados.add(nombre.lower())
        ruta = carpeta / f"{nombre}.pdf"
        generar_pdf(d, plantilla, ruta)
        if guardar_json:
            ruta.with_suffix(".json").write_text(json.dumps(d, ensure_ascii=False, indent=2),
                                                 encoding="utf-8")
        rutas.append(ruta)
    return rutas


def generar_pdf(d, plantilla: Path, salida: Path):
    w = PdfWriter(clone_from=str(plantilla))
    for i, vals in enumerate(valores_por_pagina(d, plantilla)):
        if i < len(w.pages):
            w.update_page_form_field_values(w.pages[i], vals, auto_regenerate=False)
    w._root_object["/AcroForm"][NameObject("/NeedAppearances")] = BooleanObject(True)
    with open(salida, "wb") as fh:
        w.write(fh)
    return salida


# ----------------------------------------------------------------------------
# Ventana (tkinter)
# ----------------------------------------------------------------------------
# ----------------------------------------------------------------------------
# Actualizaciones desde GitHub Releases (Windows .exe)
# ----------------------------------------------------------------------------
def _version_mayor(remota: str, local: str) -> bool:
    def nums(v):
        return [int("".join(c for c in x if c.isdigit()) or 0) for x in v.strip().lstrip("vV").split(".")]
    a, b = nums(remota), nums(local)
    n = max(len(a), len(b))
    return a + [0] * (n - len(a)) > b + [0] * (n - len(b))


def buscar_actualizacion(timeout: float = 8):
    """(versión, url_del_exe, notas) si en GitHub hay una versión más nueva; None si ya está al día."""
    if "/" not in REPO_GITHUB:
        return None
    import urllib.error
    import urllib.request
    req = urllib.request.Request(f"https://api.github.com/repos/{REPO_GITHUB}/releases/latest",
                                 headers={"Accept": "application/vnd.github+json",
                                          "User-Agent": "ProtocoloAislamiento"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            j = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 404:   # todavía no hay versiones publicadas
            return None
        raise
    tag = j.get("tag_name") or ""
    if not _version_mayor(tag, VERSION):
        return None
    for a in j.get("assets") or []:
        if str(a.get("name", "")).lower().endswith(".exe"):
            return tag.lstrip("vV"), a["browser_download_url"], j.get("body") or ""
    return None


def instalar_actualizacion_windows(url: str, progreso=None) -> Path:
    """Descarga el .exe nuevo junto al actual y deja un .bat que lo reemplaza al cerrar la app."""
    import subprocess
    import tempfile
    import urllib.request
    actual = Path(sys.executable).resolve()
    nuevo = actual.with_name(actual.stem + ".new.exe")
    req = urllib.request.Request(url, headers={"User-Agent": "ProtocoloAislamiento"})
    with urllib.request.urlopen(req, timeout=60) as r, open(nuevo, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        leido = 0
        while True:
            bloque = r.read(256 * 1024)
            if not bloque:
                break
            f.write(bloque)
            leido += len(bloque)
            if progreso and total:
                progreso(leido / total)
    bat = Path(tempfile.gettempdir()) / "actualizar_protocolo.bat"
    bat.write_text(
        "@echo off\r\n"
        "set /a n=0\r\n"
        ":espera\r\n"
        "timeout /t 1 /nobreak >nul\r\n"
        "set /a n+=1\r\n"
        f'move /y "{nuevo}" "{actual}" >nul 2>nul || (if %n% lss 60 goto espera)\r\n'
        f'start "" "{actual}"\r\n'
        'del "%~f0"\r\n', encoding="mbcs" if os.name == "nt" else "utf-8")
    subprocess.Popen(["cmd", "/c", str(bat)], creationflags=0x08000000 | 0x00000008)  # sin ventana, desligado
    return nuevo


def abrir_ventana(plantilla: Path):
    import threading
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox

    import queue
    import traceback

    raiz = tk.Tk()

    # Los hilos de lectura no tocan la ventana: dejan tareas en esta cola y la
    # ventana las ejecuta en su propio hilo.
    cola = queue.Queue()

    def en_ventana(func, *args):
        cola.put((func, args))

    def revisar_cola():
        try:
            while True:
                func, args = cola.get_nowait()
                func(*args)
        except queue.Empty:
            pass
        raiz.after(100, revisar_cola)

    raiz.after(100, revisar_cola)

    # Ningún error queda oculto: se muestra y se guarda en errores.log
    def error_inesperado(tipo, valor, tb):
        texto = "".join(traceback.format_exception(tipo, valor, tb))
        try:
            with open(CARPETA / "errores.log", "a", encoding="utf-8") as fh:
                fh.write(f"\n--- {date.today().isoformat()} ---\n{texto}")
        except OSError:
            pass
        try:
            reactivar_botones()
            mostrar_progreso(0, "Unexpected error")
        except Exception:
            pass
        messagebox.showerror("Unexpected error",
                             f"{valor}\n\nThe details were saved in errores.log next to the program.")

    raiz.report_callback_exception = error_inesperado
    raiz.title(f"Insulation resistance protocol – Generator  ·  v{VERSION}")
    raiz.geometry("1100x760")

    estado = {"plantilla": plantilla, "fotos": []}
    vars_ = {k: tk.StringVar(value=v) for k, v in datos_vacios(plantilla).items()}

    # --- Panel izquierdo: fotos y acciones ---
    izq = ttk.Frame(raiz, padding=10)
    izq.pack(side="left", fill="y")
    marco_unidad = ttk.Frame(izq)
    marco_unidad.pack(fill="x", pady=(0, 8))
    ttk.Label(marco_unidad, text="View unit:", font=("", 11, "bold")).pack(side="left")
    var_nav_unidad = tk.StringVar(value=vars_["unidad"].get())
    cmb_nav_unidad = ttk.Combobox(marco_unidad, textvariable=var_nav_unidad, values=UNIDADES, width=5,
                                  state="readonly", font=("", 11))
    cmb_nav_unidad.pack(side="left", padx=6)
    cmb_nav_unidad.bind("<<ComboboxSelected>>", lambda e: navegar_unidad(var_nav_unidad.get()))
    lbl_unidades = ttk.Label(marco_unidad, text="", foreground="gray")
    lbl_unidades.pack(side="left")
    # muestra siempre la unidad de la prueba que está en pantalla
    vars_["unidad"].trace_add("write", lambda *_: var_nav_unidad.set(vars_["unidad"].get()))
    marco_fecha = ttk.Frame(izq)
    marco_fecha.pack(fill="x", pady=(0, 6))
    ttk.Label(marco_fecha, text="Test date:", font=("", 11, "bold")).pack(side="left")
    tk.Entry(marco_fecha, textvariable=vars_["fecha"], width=12, font=("", 11), relief="solid", bd=1
             ).pack(side="left", padx=6)
    ttk.Label(marco_fecha, text="dd/mm/yyyy", foreground="gray").pack(side="left")
    lbl_campo_unidad = ttk.Label(izq, text="", wraplength=230, foreground="gray")
    lbl_campo_unidad.pack(anchor="w", pady=(0, 6))
    ttk.Label(izq, text="Photos of the notes", font=("", 11, "bold")).pack(anchor="w")
    lista = tk.Listbox(izq, width=34, height=6, selectmode="extended", exportselection=False)
    lista.pack(fill="x", pady=4)
    ttk.Label(izq, text="All the photos in the list are sent to claude.ai together.\n"
                        "Right-click a photo: open / remove. Ctrl+V pastes an image.",
              foreground="gray", justify="left").pack(anchor="w")
    nombres_pegadas = {}

    def refrescar_lista_fotos():
        """Cada foto con la prueba a la que pertenece, p. ej. «foto.jpg → U12 · 07-10-2026»."""
        sel = lista.curselection()
        lista.delete(0, "end")
        for r in estado["fotos"]:
            nombre = nombres_pegadas.get(r, Path(r).name)
            pr = next((p for p in estado.get("pruebas", []) if r in p.get("fotos", [])), None)
            en_curso = estado.get("pasos_foto", {}).get(r)
            if en_curso:
                nombre += f"  —  {en_curso}"
            elif pr is not None:
                d = pr["datos"] if pr is not estado["pruebas"][estado["actual"]] else datos_actuales()
                u = d.get("unidad") or "?"
                nombre += f"  →  U{u} · {fecha_archivo(d.get('fecha', '')) or 'no date'}"
            lista.insert("end", nombre)
        for i in sel:
            if i < lista.size():
                lista.selection_set(i)

    def agregar_fotos():
        rutas = filedialog.askopenfilenames(
            title="Select the photos",
            filetypes=[("Images", "*.jpg *.jpeg *.png *.webp *.heic *.bmp"), ("All", "*.*")])
        nuevas = [r for r in rutas if r not in estado["fotos"]]
        estado["fotos"].extend(nuevas)
        lista.selection_clear(0, "end")  # sin selección: se leen TODAS las fotos
        refrescar_lista_fotos()

    def quitar_foto():
        for i in reversed(lista.curselection()):
            estado["fotos"].pop(i)
        lista.selection_clear(0, "end")
        refrescar_lista_fotos()

    def quitar_todas():
        estado["fotos"].clear()
        lista.selection_clear(0, "end")
        refrescar_lista_fotos()

    def menu_foto(ev):
        """Clic derecho (o mantener presionado en pantalla táctil) sobre una foto: abrir / quitar."""
        i = lista.nearest(ev.y)
        if i < 0 or i >= len(estado["fotos"]):
            return
        lista.selection_clear(0, "end")
        lista.selection_set(i)
        m = tk.Menu(raiz, tearoff=0)
        m.add_command(label="Open photo", command=lambda: abrir_carpeta(estado["fotos"][i]))
        m.add_command(label="Show in folder", command=lambda: abrir_carpeta(Path(estado["fotos"][i]).parent))
        m.add_separator()
        m.add_command(label="Remove from the list", command=quitar_foto)
        try:
            m.tk_popup(ev.x_root, ev.y_root)
        finally:
            m.grab_release()

    lista.bind("<Button-3>", menu_foto)

    EXT_IMG = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff", ".heic"}
    carpeta_pegadas = {"ruta": None}

    def pegar_imagen(evento=None, avisar=True):
        """Pega desde el portapapeles una imagen (captura, foto copiada de WhatsApp,
        etc.) o archivos de imagen copiados en el Explorador."""
        try:
            from PIL import ImageGrab
            contenido = ImageGrab.grabclipboard()
        except Exception as ex:
            if avisar:
                messagebox.showerror("Could not paste", f"Could not read the clipboard:\n{ex}")
            return
        if contenido is None:
            if avisar:
                messagebox.showinfo("Clipboard", "There is no image in the clipboard.")
            return
        if isinstance(contenido, list):  # archivos copiados
            agregados = 0
            for r in contenido:
                if Path(r).suffix.lower() in EXT_IMG and r not in estado["fotos"]:
                    estado["fotos"].append(r)
                    agregados += 1
            refrescar_lista_fotos()
            if not agregados and avisar:
                messagebox.showinfo("Clipboard", "The copied files are not images.")
            return "break" if agregados else None
        # Imagen en memoria: se guarda como PNG en una carpeta temporal
        import tempfile
        from datetime import datetime
        if carpeta_pegadas["ruta"] is None:
            carpeta_pegadas["ruta"] = Path(tempfile.mkdtemp(prefix="protocolo_pegadas_"))
        n = sum(1 for f in estado["fotos"] if Path(f).parent == carpeta_pegadas["ruta"]) + 1
        ruta = carpeta_pegadas["ruta"] / f"pegada_{n}_{datetime.now():%H%M%S}.png"
        contenido.convert("RGB").save(ruta, "PNG")
        estado["fotos"].append(str(ruta))
        nombres_pegadas[str(ruta)] = f"Pasted image {n}"
        lista.selection_clear(0, "end")  # sin selección: se leen TODAS las fotos
        refrescar_lista_fotos()
        return "break"

    def pegar_con_teclado(evento):
        # Ctrl+V dentro de un campo de texto sigue pegando texto normalmente;
        # solo se agrega una foto si lo que hay en el portapapeles es una imagen.
        silencioso = isinstance(evento.widget, (tk.Entry, ttk.Entry, tk.Text))
        return pegar_imagen(avisar=not silencioso)

    for tecla in ("<Control-v>", "<Control-V>", "<Command-v>"):
        try:
            raiz.bind_all(tecla, pegar_con_teclado, add="+")
        except tk.TclError:
            pass

    ttk.Button(izq, text="Add photos…", command=agregar_fotos).pack(fill="x")
    ttk.Button(izq, text="Paste image (Ctrl+V)", command=pegar_imagen).pack(fill="x", pady=2)
    marco_quitar = ttk.Frame(izq)
    marco_quitar.pack(fill="x", pady=(2, 12))
    ttk.Button(marco_quitar, text="Remove selected", command=quitar_foto).pack(side="left", fill="x", expand=True)
    ttk.Button(marco_quitar, text="Remove all", command=quitar_todas).pack(side="left", padx=(4, 0))

    MODOS = ["Automatic (recommended)", "Claude online", "No internet: assisted entry",
             "Claude.ai free (copy and paste)"]
    marco_modo = ttk.Frame(izq)
    marco_modo.pack(fill="x", pady=(0, 2))
    ttk.Label(marco_modo, text="Reading:").pack(side="left")
    modos_visibles = MODOS if USAR_API else [MODOS[3], MODOS[2]]
    var_modo = tk.StringVar(value=modos_visibles[0])
    ttk.Combobox(marco_modo, textvariable=var_modo, values=modos_visibles, state="readonly", width=28).pack(
        side="left", padx=4, fill="x", expand=True)
    marco_leer = ttk.Frame(izq)
    marco_leer.pack(fill="x")
    TEXTO_LEER = "Read photos with Claude" if USAR_API else "Read photos"
    btn_leer = ttk.Button(marco_leer, text=TEXTO_LEER)
    btn_leer.pack(side="left", fill="x", expand=True)
    btn_cancelar = ttk.Button(marco_leer, text="Cancel (Esc)", state="disabled")
    btn_cancelar.pack(side="left", padx=(4, 0))
    var_doble = tk.BooleanVar(value=True)
    ttk.Checkbutton(izq, text=("Double verification reading (safer, ~2× cost)" if USAR_API
                               else "Double verification reading (safer)"),
                    variable=var_doble).pack(anchor="w", pady=(4, 0))
    barra_lectura = ttk.Progressbar(izq, mode="determinate", maximum=100)
    barra_lectura.pack(fill="x", pady=(4, 0))
    lbl_lectura = ttk.Label(izq, text="", foreground="gray", wraplength=230)
    lbl_lectura.pack(anchor="w", pady=(0, 6))
    if USAR_API:
        marco_chat = ttk.LabelFrame(izq, text="No API cost: with your claude.ai chat", padding=4)
        marco_chat.pack(fill="x", pady=(4, 4))
        ttk.Button(marco_chat, text="Read with Claude.ai (free)…",
                   command=lambda: abrir_guia_chat()).pack(fill="x")
        ttk.Button(marco_chat, text="Paste response manually…",
                   command=lambda: pegar_lectura_chat()).pack(fill="x", pady=(2, 0))
        ttk.Button(izq, text="Assisted entry (no internet)…",
                   command=lambda: abrir_captura()).pack(fill="x", pady=(0, 2))
    else:
        ttk.Button(izq, text="Paste claude.ai response manually…",
                   command=lambda: pegar_lectura_chat()).pack(fill="x", pady=(0, 2))
    btn_revisar = ttk.Button(izq, text="Review uncertain readings", state="disabled",
                             command=lambda: abrir_revision())
    btn_revisar.pack(fill="x", pady=(0, 2))
    ttk.Button(izq, text="Calculate missing PI (R10/R1)",
               command=lambda: calc_pi()).pack(fill="x", pady=2)
    ttk.Button(izq, text="Clear measurements", command=lambda: limpiar()).pack(fill="x", pady=2)
    ttk.Separator(izq).pack(fill="x", pady=10)
    btn_generar = ttk.Button(izq, text="Generate PDF(s)", command=lambda: guardar())
    btn_generar.pack(fill="x")
    marco_carpeta = ttk.Frame(izq)
    marco_carpeta.pack(fill="x", pady=(2, 0))
    lbl_carpeta = ttk.Label(marco_carpeta, text=f"PDFs → {carpeta_pdf()}", foreground="gray", wraplength=180,
                            justify="left")
    lbl_carpeta.pack(side="left", fill="x", expand=True)
    ttk.Button(marco_carpeta, text="Change…", width=9, command=lambda: cambiar_carpeta_pdf()).pack(side="right")
    var_auto = tk.BooleanVar(value=bool(cargar_ajustes().get("auto_aceptar", True)))
    globals()["AUTO_ACEPTAR"] = var_auto.get()

    def cambiar_auto():
        globals()["AUTO_ACEPTAR"] = var_auto.get()
        guardar_ajustes({"auto_aceptar": var_auto.get()})
    ttk.Checkbutton(izq, text="Accept doubtful values that fit the curve automatically",
                    variable=var_auto, command=cambiar_auto).pack(anchor="w")
    var_notas_claude = tk.BooleanVar(value=bool(cargar_ajustes().get("notas_claude_pdf", False)))
    ttk.Checkbutton(izq, text="Include Claude's notes in the PDF «Remarks»", variable=var_notas_claude,
                    command=lambda: guardar_ajustes({"notas_claude_pdf": var_notas_claude.get()})
                    ).pack(anchor="w")
    ttk.Button(izq, text="Send by email…", command=lambda: abrir_envio()).pack(fill="x", pady=2)
    ttk.Button(izq, text="Change template…", command=lambda: cambiar_plantilla()).pack(fill="x", pady=2)
    ttk.Button(izq, text="Check for updates", command=lambda: revisar_actualizacion(manual=True)).pack(fill="x", pady=2)
    marco_clave = ttk.Frame(izq)
    if USAR_API:
        marco_clave.pack(fill="x", pady=(8, 0))
    var_clave = tk.StringVar(value=obtener_api_key())
    lbl_clave = tk.Label(marco_clave, text="", wraplength=230, justify="left", anchor="w",
                         font=("", 10, "bold"))
    lbl_clave.pack(fill="x")
    ttk.Button(marco_clave, text="API key wizard (4 steps)…",
               command=lambda: abrir_asistente_clave()).pack(fill="x", pady=(2, 0))
    lbl_plant = ttk.Label(izq, text=f"Template: {plantilla.name}", wraplength=230)
    lbl_plant.pack(anchor="w", pady=4)

    ttk.Label(izq, text="Notices / reading doubts:", font=("", 10, "bold")).pack(anchor="w", pady=(12, 0))
    avisos = tk.Text(izq, width=34, height=14, wrap="word", font=("", 9))
    avisos.pack(fill="both", expand=True)

    def aviso(txt, limpiar_antes=False):
        if limpiar_antes:
            avisos.delete("1.0", "end")
        avisos.insert("end", txt + "\n")
        avisos.see("end")

    # --- Panel derecho: completud + pestañas con los campos ---
    der = ttk.Frame(raiz)
    der.pack(side="left", fill="both", expand=True, padx=(0, 10), pady=10)
    franja_ejemplo = tk.Label(
        der, bg="#facc15", fg="#422006", font=("", 12, "bold"), justify="left", padx=10, pady=6,
        text="⚠ TEST MODE – THIS IS SAMPLE DATA, YOUR PHOTOS WERE NOT READ.\n"
             "Paste your key with the «API key wizard» button (left) and click «Read photos with Claude» again.")
    marco_sel = ttk.Frame(der)
    marco_sel.pack(fill="x", pady=(0, 6))
    ttk.Label(marco_sel, text="Test:", font=("", 11, "bold")).pack(side="left")
    cmb_prueba = ttk.Combobox(marco_sel, state="readonly", width=48, font=("", 11))
    cmb_prueba.pack(side="left", padx=6)
    ttk.Button(marco_sel, text="Remove this test", command=lambda: quitar_prueba()).pack(side="left")
    lbl_pruebas = ttk.Label(marco_sel, text="", foreground="gray")
    lbl_pruebas.pack(side="left", padx=6)
    marco_comp = ttk.Frame(der)
    marco_comp.pack(fill="x", pady=(0, 6))
    ttk.Label(marco_comp, text="Protocol complete:", font=("", 10, "bold")).pack(side="left")
    barra_comp = ttk.Progressbar(marco_comp, mode="determinate", maximum=100, length=300)
    barra_comp.pack(side="left", fill="x", expand=True, padx=8)
    lbl_comp = ttk.Label(marco_comp, text="")
    lbl_comp.pack(side="left")
    lbl_confianza = tk.Label(marco_comp, text="", font=("", 10, "bold"), padx=8)
    lbl_confianza.pack(side="left", padx=(10, 0))
    lbl_faltan = ttk.Label(der, text="", foreground="gray", wraplength=780, justify="left")
    lbl_faltan.pack(fill="x", pady=(0, 6))
    var_vista_foto = tk.BooleanVar(value=True)
    fila_vista = ttk.Frame(der)
    fila_vista.pack(fill="x", pady=(0, 4))
    ttk.Checkbutton(fila_vista, text="When hovering over a box, show that part of the photo",
                    variable=var_vista_foto).pack(side="left")
    ttk.Button(fila_vista, text="Fix photo pages…", command=lambda: abrir_paginas()).pack(side="right")
    tabs = ttk.Notebook(der)
    tabs.pack(fill="both", expand=True)

    # Entradas coloreables: rojo claro = dudoso, verde claro = corregido por ti
    COLOR_NORMAL, COLOR_DUDA, COLOR_OK, COLOR_ESTIMADO = "white", "#fecaca", "#dcfce7", "#fef9c3"
    entradas = {}  # clave -> tk.Entry
    notas_celda = {}  # clave -> texto de la ayuda emergente

    def entrada(padre, k, **kw):
        e = tk.Entry(padre, textvariable=vars_[k], relief="solid", bd=1, bg=COLOR_NORMAL,
                     highlightthickness=1, highlightbackground="#cbd5e1", **kw)
        entradas[k] = e
        e.bind("<Enter>", lambda ev, k=k: mostrar_ayuda(ev, k))
        e.bind("<Leave>", lambda ev: ocultar_ayuda())
        e.bind("<KeyRelease>", lambda ev, k=k: editado_a_mano(k))
        return e

    ayuda = {"win": None, "tarea": None, "img": None}
    def mostrar_ayuda(ev, k):
        ocultar_ayuda()
        # pequeña espera para no parpadear al cruzar varias casillas con el mouse
        ayuda["tarea"] = raiz.after(250, lambda: abrir_ayuda(ev.x_root, ev.y_root, k))

    def abrir_ayuda(x, y, k):
        ayuda["tarea"] = None
        texto = notas_celda.get(k)
        try:
            pr = estado["pruebas"][estado["actual"]] if estado.get("pruebas") else None
            img, titulo = imagen_seccion(pr, estado.get("problemas"), k) if var_vista_foto.get() else (None, "")
        except Exception:
            img, titulo = None, ""
        if not texto and img is None:
            return
        w = tk.Toplevel(raiz)
        w.wm_overrideredirect(True)
        try:
            w.attributes("-topmost", True)
        except tk.TclError:
            pass
        marco = tk.Frame(w, bg="#7c2d12" if texto else "#334155", bd=0, padx=1, pady=1)
        marco.pack()
        if img is not None:
            from PIL import ImageTk
            ayuda["img"] = ImageTk.PhotoImage(img)
            tk.Label(marco, text=titulo, bg="#334155", fg="white", font=("", 9, "bold"), justify="left",
                     anchor="w", padx=6, pady=2).pack(fill="x")
            tk.Label(marco, image=ayuda["img"], bd=0, bg="white").pack()
        if texto:
            tk.Label(marco, text=texto, justify="left", bg="#fff7ed", fg="#7c2d12",
                     padx=8, pady=5, wraplength=max(360, img.width - 16) if img is not None else 360
                     ).pack(fill="x")
        w.update_idletasks()
        ancho, alto = w.winfo_reqwidth(), w.winfo_reqheight()
        sw, sh = w.winfo_screenwidth(), w.winfo_screenheight()
        px = x + 16 if x + 16 + ancho < sw else max(0, x - ancho - 16)
        py = y + 18 if y + 18 + alto < sh else max(0, y - alto - 18)
        w.wm_geometry(f"+{px}+{py}")
        ayuda["win"] = w

    def ocultar_ayuda():
        if ayuda.get("tarea") is not None:
            try:
                raiz.after_cancel(ayuda["tarea"])
            except Exception:
                pass
            ayuda["tarea"] = None
        if ayuda["win"] is not None:
            ayuda["win"].destroy()
            ayuda["win"] = None

    valor_marcado = {}

    def editado_a_mano(k):
        if entradas[k].cget("bg") == COLOR_DUDA and vars_[k].get() != valor_marcado.get(k):
            marcar_celda(k, "ok")

    def marcar_celda(k, como, p=None):
        """como: 'duda' (rojo), 'ok' (verde) o 'normal'."""
        e = entradas.get(k)
        if e is None:
            return
        if como == "duda":
            valor_marcado[k] = vars_[k].get()
        e.config(bg={"duda": COLOR_DUDA, "ok": COLOR_OK}.get(como, COLOR_NORMAL),
                 highlightbackground="#dc2626" if como == "duda" else "#cbd5e1")
        if p is not None:
            ub = ubicacion_campo(k)
            lineas = [f"⏱ {ub[0]}   ·   {ub[1]}" if ub else p["etiqueta"]]
            if p.get("caracteres"):
                lineas.append(f"Doubtful character: «{p['caracteres']}»")
            if p.get("motivo"):
                lineas.append(p["motivo"])
            opciones = list(dict.fromkeys(v for v in [p.get("valor"), *p.get("alternativas", [])] if v))
            if opciones:
                lineas.append("Possible: " + "  /  ".join(opciones))
            notas_celda[k] = "\n".join(lineas)
        if como == "normal":
            notas_celda.pop(k, None)
        elif como == "ok" and k in notas_celda and not notas_celda[k].startswith("✓"):
            notas_celda[k] = "✓ Corrected\n" + notas_celda[k]
        actualizar_resumen_dudas()

    def actualizar_resumen_dudas():
        dudosas = [k for k, e in entradas.items() if e.cget("bg") == COLOR_DUDA]
        if not dudosas:
            lbl_dudas.config(text="")
            return
        partes = []
        for k in dudosas:
            ub = ubicacion_campo(k)
            partes.append(f"{ub[0]} {ub[1].split(' (')[0]}" if ub and ub[0][0].isdigit()
                          else (f"PI {ub[1].split(' (')[0]}" if ub else ETIQUETAS.get(k, k)))
        lbl_dudas.config(text=f"⚠ {len(dudosas)} doubtful value(s) in red: " + ",  ".join(partes))

    combos_unidad = []

    def formulario(padre, campos):
        f = ttk.Frame(padre, padding=12)
        for fila, (k, etiqueta) in enumerate(campos):
            ttk.Label(f, text=etiqueta).grid(row=fila, column=0, sticky="w", pady=3, padx=(0, 10))
            if k == "unidad":
                c = ttk.Combobox(f, textvariable=vars_[k], values=UNIDADES, width=6, font=("", 11))
                c.grid(row=fila, column=1, sticky="w")
                combos_unidad.append(c)
                c.bind("<<ComboboxSelected>>", lambda e: confirmar_unidad())
                c.bind("<Return>", lambda e: confirmar_unidad())
                c.bind("<FocusOut>", lambda e: confirmar_unidad() if normalizar_unidad(vars_["unidad"].get())
                       != estado["pruebas"][estado["actual"]]["datos"].get("unidad", "") else None)
                c.bind("<Enter>", lambda ev, k=k: mostrar_ayuda(ev, k))
                c.bind("<Leave>", lambda ev: ocultar_ayuda())
                continue
            entrada(f, k, width=50).grid(row=fila, column=1, sticky="we", ipady=2)
        f.columnconfigure(1, weight=1)
        return f

    tabs.add(formulario(tabs, [("unidad", "Unit number of THIS test")] + CAMPOS_GENERALES),
             text="Conditions and rotor")

    ft = ttk.Frame(tabs, padding=12)
    ttk.Label(ft, text="Stator insulation resistance in MΩ  (5000 VDC, 10 min)").grid(
        row=0, column=0, columnspan=5, sticky="w", pady=(0, 8))
    for j, h in enumerate(["Time", "Total winding", "Phase U (A)", "Phase V (B)", "Phase W (C)"]):
        ttk.Label(ft, text=h, font=("", 10, "bold")).grid(row=1, column=j, padx=4)
    for i, t in enumerate(TIEMPOS, start=2):
        ttk.Label(ft, text=t_legible(t)).grid(row=i, column=0, padx=4, pady=1)
        for j, c in enumerate(COLUMNAS, start=1):
            entrada(ft, f"tab_{t}_{c}", width=14, justify="right").grid(
                row=i, column=j, padx=4, pady=1, ipady=1)
    fila_pi = len(TIEMPOS) + 2
    ttk.Label(ft, text="PI", font=("", 10, "bold")).grid(row=fila_pi, column=0, pady=(8, 0))
    for j, c in enumerate(COLUMNAS, start=1):
        entrada(ft, f"pi_{c}", width=14, justify="right").grid(
            row=fila_pi, column=j, padx=4, pady=(8, 0), ipady=1)
    ttk.Button(ft, text="Calculate PI", command=lambda: calc_pi(preguntar=True)).grid(
        row=fila_pi, column=len(COLUMNAS) + 1, padx=(8, 0), pady=(8, 0))
    lbl_dudas = tk.Label(ft, text="", fg="#b91c1c", justify="left", wraplength=620, anchor="w")
    lbl_dudas.grid(row=fila_pi + 1, column=0, columnspan=5, sticky="we", pady=(10, 0))
    tk.Label(ft, text="Red = doubtful   ·   Green = corrected by you   ·   Yellow = estimated   ·   "
                      "Hover over a cell to see the detail and the photo",
             fg="gray").grid(row=fila_pi + 2, column=0, columnspan=5, sticky="w", pady=(4, 0))
    tabs.add(ft, text="Stator table")

    tabs.add(formulario(tabs, [c for c in CAMPOS_ENCABEZADO if c[0] != "unidad"]),
             text="Header and instruments")

    # --- Completud: cuántos campos de medición tienen valor ---
    # (las observaciones no cuentan; son opcionales)
    secciones = {
        "Stator conditions": ["fecha", "est_temp", "est_hum", "est_rocio", "est_voltaje", "est_tdev"],
        "Stator table": claves_tabla(),
        "PI": [f"pi_{c}" for c in COLUMNAS],
        "Rotor": ["rot_temp", "rot_hum", "rot_rocio", "rot_voltaje", "rot_tdev", "rot_r1min"],
        "Header/instruments": [k for k, _ in CAMPOS_ENCABEZADO],
    }
    total_campos = sum(len(v) for v in secciones.values())
    pendiente = {"id": None}

    def actualizar_completud():
        pendiente["id"] = None
        llenos, faltan = 0, []
        for nombre, claves in secciones.items():
            n = sum(1 for k in claves if vars_[k].get().strip())
            llenos += n
            if n < len(claves):
                faltan.append(f"{nombre} ({len(claves) - n})")
        barra_comp["value"] = 100 * llenos / total_campos
        lbl_comp.config(text=f"{llenos}/{total_campos} fields  ({100 * llenos / total_campos:.0f} %)")
        lbl_faltan.config(text=("Empty: " + ", ".join(faltan)) if faltan else "All fields have a value.")

    def programar_completud(*_):
        # agrupa muchos cambios seguidos (p. ej. al cargar la lectura) en una sola actualización
        if pendiente["id"] is None:
            pendiente["id"] = raiz.after(50, actualizar_completud)

    for v in vars_.values():
        v.trace_add("write", programar_completud)
    actualizar_completud()

    # --- Progreso de la lectura ---
    def mostrar_progreso(fraccion, texto, pasos_linea=""):
        if fraccion is None:  # esperando respuesta: barra en movimiento
            if str(barra_lectura["mode"]) != "indeterminate":
                barra_lectura.config(mode="indeterminate")
                barra_lectura.start(12)
        else:
            if str(barra_lectura["mode"]) != "determinate":
                barra_lectura.stop()
                barra_lectura.config(mode="determinate")
            barra_lectura["value"] = 100 * fraccion
        lbl_lectura.config(text=texto + (f"\n{pasos_linea}" if pasos_linea else ""))

    # --- Acciones ---
    def datos_actuales():
        return {k: v.get().strip() for k, v in vars_.items()}

    def aplicar(d):
        for k, v in d.items():
            if k in vars_:
                vars_[k].set(v)

    def limpiar():
        for k in list(entradas):
            entradas[k].config(bg=COLOR_NORMAL, highlightbackground="#cbd5e1")
        notas_celda.clear()
        actualizar_resumen_dudas()
        base = datos_vacios(estado["plantilla"])
        fijos = {k for k, _ in CAMPOS_ENCABEZADO}
        aplicar({k: v for k, v in base.items() if k not in fijos})

    def calc_pi(preguntar=False):
        """Calcula los PI faltantes (R10/R1). Desde el botón de la tabla, si no falta ninguno,
        ofrece recalcularlos todos."""
        d = datos_actuales()
        hechos = calcular_pi_faltantes(d)
        if not hechos and preguntar and messagebox.askyesno(
                "Calculate PI", "No PI is missing.\n\nRecalculate ALL the PIs as R10/R1 "
                                "(replacing the written ones)?"):
            hechos = calcular_pi_faltantes(d, todos=True)
        aplicar(d)
        for c in hechos:
            marcar_celda(f"pi_{c}", "ok")
        aviso(f"PI calculated for: {', '.join(hechos)}" if hechos else
              "There are no PIs that can be calculated (R1 and R10 are needed).")

    # ------------------------------------------------------------------
    # Varias pruebas: cada una tiene sus datos, colores, dudas y fotos
    # ------------------------------------------------------------------
    def prueba_vacia():
        d = datos_actuales()
        base = datos_vacios(estado["plantilla"])
        fijos = {k for k, _ in CAMPOS_ENCABEZADO}
        datos = {k: (d.get(k, "") if k in fijos else v) for k, v in base.items()}
        return {"datos": datos, "problemas": [], "estimados": {}, "general": "", "fotos": [],
                "colores": {}, "notas": {}}

    def guardar_prueba_actual():
        pr = estado["pruebas"][estado["actual"]]
        pr["datos"] = datos_actuales()
        pr["colores"] = {k: e.cget("bg") for k, e in entradas.items() if e.cget("bg") != COLOR_NORMAL}
        pr["notas"] = dict(notas_celda)
        pr["problemas"] = estado.get("problemas", pr["problemas"])

    def abrir_paginas():
        """Corrección manual: qué hoja es cada foto de ESTA prueba."""
        from PIL import ImageTk
        if not estado.get("pruebas"):
            return
        pr = estado["pruebas"][estado["actual"]]
        fotos = pr.get("fotos") or []
        if len([f for f in fotos if f]) < 2:
            messagebox.showinfo("Fix photo pages", "This test has fewer than 2 photos.")
            return
        top = tk.Toplevel(raiz)
        top.title(f"Fix photo pages – {titulo_prueba(pr['datos'])}")
        top.transient(raiz)
        ttk.Label(top, text="Choose which sheet each photo REALLY is. The app moves the images so that each "
                            "page of the protocol shows its own photo (preview and review).",
                  wraplength=760, justify="left").pack(padx=12, pady=(10, 6), anchor="w")
        fila = ttk.Frame(top)
        fila.pack(padx=12, pady=6)
        opciones = [f"{h} – {HOJAS[h]}" for h in HOJAS]
        hojas = {int(k): v for k, v in (pr.get("hojas") or {}).items()}
        vars_p, imgs = {}, []
        for j, f in enumerate(fotos):
            if not f:
                continue
            col = ttk.Frame(fila)
            col.grid(row=0, column=j, padx=8)
            try:
                im = foto_girada(f, (pr.get("giros") or {}).get(j, 0)).copy()
                im.thumbnail((230, 300))
                imgs.append(ImageTk.PhotoImage(im))
                tk.Label(col, image=imgs[-1], bd=1, relief="solid").pack()
            except Exception:
                ttk.Label(col, text="(cannot open)").pack()
            ttk.Label(col, text=Path(f).name, foreground="gray").pack()
            v = tk.StringVar(value=next((o for o in opciones if o.startswith(f"{hojas.get(j)} ")), ""))
            ttk.Combobox(col, textvariable=v, values=opciones, state="readonly", width=26).pack(pady=4)
            vars_p[j] = v
        top.imgs = imgs

        def aplicar():
            try:
                paginas = {j: int(v.get().split(" ")[0]) for j, v in vars_p.items() if v.get()}
                n = reasignar_paginas(pr, paginas)
            except ErrorLectura as ex:
                messagebox.showerror(ex.titulo, ex.texto, parent=top)
                return
            except Exception as ex:
                messagebox.showerror("Could not fix the pages", str(ex), parent=top)
                return
            top.destroy()
            cargar_prueba(estado["actual"], guardar_antes=False)
            aviso(f"Photo pages fixed ({n} photo/s moved)." if n else "The photos were already on their pages.")
        pie = ttk.Frame(top)
        pie.pack(fill="x", padx=12, pady=(4, 10))
        ttk.Button(pie, text="Apply", command=aplicar).pack(side="right")
        ttk.Button(pie, text="Cancel", command=top.destroy).pack(side="right", padx=6)

    def cargar_prueba(i, guardar_antes=True):
        if guardar_antes and estado.get("pruebas"):
            guardar_prueba_actual()
        estado["actual"] = i
        pr = estado["pruebas"][i]
        for k, e in entradas.items():
            e.config(bg=COLOR_NORMAL, highlightbackground="#cbd5e1")
        notas_celda.clear()
        aplicar(pr["datos"])
        for k, color in pr.get("colores", {}).items():
            if k in entradas:
                entradas[k].config(bg=color, highlightbackground="#dc2626" if color == COLOR_DUDA else "#cbd5e1")
                if color == COLOR_DUDA:
                    valor_marcado[k] = vars_[k].get()
        notas_celda.update(pr.get("notas", {}))
        estado["problemas"] = pr["problemas"]
        estado["general"] = pr["general"]
        estado["fotos_leidas"] = pr["fotos"]
        estado["giros"] = pr.setdefault("giros", {})
        ev = pr.get("evaluacion")
        if ev and "TEST MODE" not in pr["datos"].get("est_notas", ""):
            color = "#15803d" if ev["puntaje"] >= 95 else ("#b45309" if ev["puntaje"] >= 80 else "#b91c1c")
            lbl_confianza.config(text=f"Reading reliability: {ev['puntaje']} %"
                                      + ("" if ev["doble"] else " (no double reading)"), fg=color)
        else:
            lbl_confianza.config(text="Reliability: sample data" if ev else "", fg="#b45309")
        actualizar_resumen_dudas()
        actualizar_boton_revision()
        actualizar_selector()
        refrescar_lista_fotos()

    def es_ejemplo(d):
        return "TEST MODE" in (d.get("est_notas", "") + d.get("rot_notas", ""))

    def actualizar_selector():
        prs = estado.get("pruebas", [])
        titulos = []
        for n, pr in enumerate(prs, 1):
            d = pr["datos"] if n - 1 != estado["actual"] else datos_actuales()
            fot = f" · {len(pr['fotos'])} photo(s)" if pr["fotos"] else ""
            ej = "  [SAMPLE]" if es_ejemplo(d) else ""
            ev = pr.get("evaluacion")
            conf = f" · {ev['puntaje']} %" if ev and not ej else ""
            titulos.append(f"{n}. {titulo_prueba(d)}{fot}{conf}{ej}")
        cmb_prueba.config(values=titulos)
        if any(es_ejemplo(pr["datos"] if n != estado["actual"] else datos_actuales())
               for n, pr in enumerate(prs)):
            franja_ejemplo.pack(fill="x", pady=(0, 6), before=marco_sel)
        else:
            franja_ejemplo.pack_forget()
        if prs:
            cmb_prueba.current(estado["actual"])
        lbl_pruebas.config(text=f"{len(prs)} test(s) → {len(prs)} PDF(s)" if len(prs) > 1 else "")
        con_datos = sorted({(pr["datos"] if n != estado["actual"] else datos_actuales()).get("unidad")
                            for n, pr in enumerate(prs)} - {"", None})
        lbl_unidades.config(text=("with data: " + " · ".join(con_datos)) if con_datos else "no data yet")
        conocidas = unidades_conocidas(pr["datos"].get("unidad", "") for pr in estado["pruebas"])
        cmb_nav_unidad["values"] = conocidas
        for c in combos_unidad:
            c["values"] = conocidas

    # ------------------------------------------------------------------
    # Captura asistida sin internet: foto ampliada fila por fila + tabla para teclear
    # ------------------------------------------------------------------
    def abrir_captura():
        from PIL import Image, ImageTk, ImageDraw
        if not estado["fotos"]:
            messagebox.showinfo("Assisted entry", "First add or paste the photo of the notes.")
            return
        sel = lista.curselection()
        foto = estado["fotos"][sel[0]] if sel else estado["fotos"][0]
        try:
            original = abrir_imagen(foto)
        except ErrorLectura as ex:
            messagebox.showerror(ex.titulo, ex.texto)
            return
        # prueba de esa foto (si ya existe se actualiza; si no, se crea al guardar)
        guardar_prueba_actual()
        idx_prueba = next((n for n, pr in enumerate(estado["pruebas"]) if foto in pr["fotos"]), None)
        base = (estado["pruebas"][idx_prueba]["datos"] if idx_prueba is not None else prueba_vacia()["datos"])
        calibs = estado.setdefault("calibraciones", {})
        cal = dict(calibs.get(foto, {}))
        giro = {"g": cal.get("giro", (estado["pruebas"][idx_prueba].get("giros", {}).get(0, 0)
                                      if idx_prueba is not None else 0))}

        top = tk.Toplevel(raiz)
        top.title(f"Assisted entry (no internet) – {Path(foto).name}")
        top.geometry("1280x800")
        top.transient(raiz)
        top.grab_set()
        CW, CH = 760, 560
        refs, cache = {}, {}

        # ---------- izquierda: visor ----------
        izq_c = ttk.Frame(top, padding=8)
        izq_c.pack(side="left", fill="both")
        lbl_guia = tk.Label(izq_c, text="", font=("", 11, "bold"), fg="white", bg="#2563eb", anchor="w",
                            justify="left", padx=8, pady=4, wraplength=CW - 20)
        lbl_guia.pack(fill="x")
        lienzo = tk.Canvas(izq_c, width=CW, height=CH, bg="#222", highlightthickness=0, cursor="crosshair")
        lienzo.pack(pady=4)
        bz = ttk.Frame(izq_c)
        bz.pack(fill="x")
        ttk.Button(bz, text="Zoom in (+)", command=lambda: zoom(1.25)).pack(side="left")
        ttk.Button(bz, text="Zoom out (−)", command=lambda: zoom(0.8)).pack(side="left", padx=4)
        ttk.Button(bz, text="View whole photo", command=lambda: encuadrar(None)).pack(side="left")
        ttk.Button(bz, text="Rotate ↻", command=lambda: girar()).pack(side="left", padx=(10, 0))
        ttk.Button(bz, text="Recalibrate rows", command=lambda: iniciar_calibracion()).pack(side="left", padx=10)
        ttk.Label(izq_c, text="Wheel: zoom  •  Drag: move  •  Enter: next cell  •  ↑/↓: previous/next row",
                  foreground="gray").pack(anchor="w")

        # ---------- derecha: datos ----------
        der_c = ttk.Frame(top, padding=8)
        der_c.pack(side="left", fill="both", expand=True)
        var_u = tk.StringVar(value="G")
        fu = ttk.Frame(der_c)
        fu.pack(fill="x")
        ttk.Label(fu, text="Values without unit are in:", font=("", 10, "bold")).pack(side="left")
        ttk.Radiobutton(fu, text="GΩ", value="G", variable=var_u).pack(side="left", padx=4)
        ttk.Radiobutton(fu, text="MΩ", value="M", variable=var_u).pack(side="left")
        ttk.Label(der_c, text="For the other unit add the letter: 805M = 805 MΩ, 2.22G = 2220 MΩ.",
                  foreground="gray").pack(anchor="w")
        fil = ttk.Frame(der_c)
        fil.pack(fill="x", pady=(4, 0))
        ttk.Label(fil, text="Rows on the sheet:").pack(side="left")
        tiene = {t: tk.BooleanVar(value=bool(any(base.get(f"tab_{t}_{c}") for c in COLUMNAS))
                                  or t in TIEMPOS_FORMATO and not any(base.get(f"tab_{x}_{c}")
                                                                      for x in ("0130", "0230") for c in COLUMNAS))
                 for t in TIEMPOS}
        if not any(base.get(k) for k in claves_tabla()):
            for t in TIEMPOS:
                tiene[t].set(t in TIEMPOS_FORMATO)
        for t in ("0130", "0230"):
            ttk.Checkbutton(fil, text=t_legible(t), variable=tiene[t],
                            command=lambda: (reconstruir(), mostrar_campo(actual["k"]))).pack(side="left", padx=3)

        gen = ttk.Frame(der_c)
        gen.pack(fill="x", pady=(6, 4))
        vals = {}
        campos_gen = [("unidad", "Unit"), ("fecha", "Date (dd/mm/yyyy)"), ("est_temp", "Ambient temp. °C"),
                      ("est_hum", "Humidity %"), ("est_voltaje", "Stator voltage V"),
                      ("rot_voltaje", "Rotor voltage V"), ("rot_r1min", "Rotor R 1 min")]
        entradas_c = {}
        for n, (k, et) in enumerate(campos_gen):
            ttk.Label(gen, text=et).grid(row=n // 2, column=(n % 2) * 2, sticky="w", padx=(0, 4), pady=1)
            vals[k] = tk.StringVar(value=base.get(k, "") or {"est_voltaje": "5000", "rot_voltaje": "500"}.get(k, ""))
            e = tk.Entry(gen, textvariable=vals[k], width=14, relief="solid", bd=1, font=("", 11))
            e.grid(row=n // 2, column=(n % 2) * 2 + 1, sticky="w", padx=(0, 14), pady=1)
            entradas_c[k] = e

        tabla = ttk.Frame(der_c)
        tabla.pack(fill="x", pady=(6, 0))
        lbl_msg = tk.Label(der_c, text="", fg="#b91c1c", wraplength=430, justify="left", anchor="w",
                           font=("", 10, "bold"))
        lbl_msg.pack(fill="x", pady=(6, 0))
        pie = ttk.Frame(der_c)
        pie.pack(fill="x", side="bottom", pady=8)
        ttk.Button(pie, text="Save to the protocol", command=lambda: guardar_captura()).pack(side="right")
        ttk.Button(pie, text="Cancel", command=top.destroy).pack(side="right", padx=6)
        lbl_conf = tk.Label(pie, text="", font=("", 10, "bold"))
        lbl_conf.pack(side="left")

        orden = []  # [(clave, tiempo|None)] en el orden de captura
        # valores que ya están en MΩ (convertidos o traídos de la prueba): no se vuelven a convertir
        en_mohm = {k: v for k, v in base.items() if k.startswith("tab_") or k == "rot_r1min"}
        actual = {"k": 0}
        vista = {"cx": 0, "cy": 0, "esc": 1.0}
        nombres_col = {"U": "A (U)", "V": "B (V)", "W": "C (W)", "total": "Total"}

        def tiempos_activos():
            return [t for t in TIEMPOS if tiene[t].get()]

        def reconstruir():
            for w in tabla.winfo_children():
                w.destroy()
            ttk.Label(tabla, text="Time", font=("", 9, "bold")).grid(row=0, column=0)
            for j, c in enumerate(("U", "V", "W", "total"), 1):
                ttk.Label(tabla, text=nombres_col[c], font=("", 9, "bold")).grid(row=0, column=j)
            orden.clear()
            orden.extend((k, None) for k, _ in campos_gen[:4])
            for i, t in enumerate(tiempos_activos(), 1):
                ttk.Label(tabla, text=t_legible(t)).grid(row=i, column=0, padx=4)
                for j, c in enumerate(("U", "V", "W", "total"), 1):
                    k = f"tab_{t}_{c}"
                    vals.setdefault(k, tk.StringVar(value=base.get(k, "")))
                    e = tk.Entry(tabla, textvariable=vals[k], width=10, justify="right", relief="solid", bd=1)
                    e.grid(row=i, column=j, padx=2, pady=1)
                    entradas_c[k] = e
                    orden.append((k, t))
            fila_ip = len(tiempos_activos()) + 1
            ttk.Label(tabla, text="IP", font=("", 9, "bold")).grid(row=fila_ip, column=0, pady=(4, 0))
            for j, c in enumerate(("U", "V", "W", "total"), 1):
                k = f"pi_{c}"
                vals.setdefault(k, tk.StringVar(value=base.get(k, "")))
                e = tk.Entry(tabla, textvariable=vals[k], width=10, justify="right", relief="solid", bd=1)
                e.grid(row=fila_ip, column=j, padx=2, pady=(4, 0))
                entradas_c[k] = e
                orden.append((k, "ip"))
            orden.extend((k, None) for k, _ in campos_gen[4:])
            for n, (k, _) in enumerate(orden):
                e = entradas_c[k]
                e.bind("<FocusIn>", lambda ev, n=n: mostrar_campo(n, enfocar=False))
                e.bind("<Return>", lambda ev, n=n: (confirmar(n), mostrar_campo(n + 1)) and "break")
                e.bind("<KP_Enter>", lambda ev, n=n: (confirmar(n), mostrar_campo(n + 1)) and "break")
                e.bind("<Down>", lambda ev, n=n: saltar_fila(n, +1))
                e.bind("<Up>", lambda ev, n=n: saltar_fila(n, -1))
            revisar_todo()

        def saltar_fila(n, d):
            k, t = orden[n]
            if t in (None, "ip"):
                return mostrar_campo(n + d)
            col = k.split("_")[-1]
            destino = [m for m, (kk, tt) in enumerate(orden) if kk.endswith("_" + col) and tt not in (None,)]
            pos = destino.index(n) + d if n in destino else None
            if pos is not None and 0 <= pos < len(destino):
                confirmar(n)
                mostrar_campo(destino[pos])
            return "break"

        # ---------- valores y coherencia ----------
        def datos_captura():
            d = dict(base)
            for k, v in vals.items():
                d[k] = v.get().strip()
            for t in TIEMPOS:
                if not tiene[t].get():
                    for c in COLUMNAS:
                        d[f"tab_{t}_{c}"] = ""
            return d

        def confirmar(n):
            if not 0 <= n < len(orden):
                return
            k, _ = orden[n]
            texto = vals[k].get().strip()
            if k.startswith("tab_") or k == "rot_r1min":
                if texto and texto == en_mohm.get(k):
                    revisar_todo()  # ya estaba en MΩ: no se multiplica otra vez
                    return
                v, err = interpretar_resistencia(texto, var_u.get())
                if err:
                    lbl_msg.config(text="✖ " + err)
                    return
                vals[k].set(v)
                en_mohm[k] = v
            elif k == "fecha" and texto:
                vals[k].set(fecha_texto(texto))
            elif k == "unidad" and texto:
                u = normalizar_unidad(texto)
                vals[k].set(u or texto)
            elif texto:
                vals[k].set(texto.replace(",", "."))
            revisar_todo()

        def revisar_todo():
            d = datos_captura()
            hall = {k: m for k, m, _ in evaluar_coherencia(d)}
            if d.get("unidad") and not es_unidad(d["unidad"]):
                hall["unidad"] = "The unit must be a number (e.g. 10, 01, 35)."
            estado["captura_hallazgos"] = hall
            for k, e in entradas_c.items():
                if k in hall:
                    e.config(bg="#fecaca")
                elif vals.get(k) and vals[k].get().strip():
                    e.config(bg="#dcfce7")
                else:
                    e.config(bg="white")
            llenos = sum(1 for k, _ in orden if vals[k].get().strip())
            lbl_conf.config(text=f"{llenos} of {len(orden)} fields · {len(hall)} to review",
                            fg="#b91c1c" if hall else "#15803d")
            k = orden[actual["k"]][0] if orden else None
            lbl_msg.config(text=("⚠ " + hall[k]) if k in hall else
                           (f"⚠ There are {len(hall)} value(s) in red that do not fit." if hall else ""))

        # ---------- visor ----------
        def imagen():
            g = giro["g"]
            if g not in cache:
                cache[g] = girar_imagen(original, g)
            return cache[g]

        def render(zona=None):
            img = imagen()
            esc = vista["esc"]
            w, h = CW / esc, CH / esc
            caja = (vista["cx"] - w / 2, vista["cy"] - h / 2, vista["cx"] + w / 2, vista["cy"] + h / 2)
            rec = img.crop(tuple(int(round(v)) for v in caja)).resize(
                (CW, CH), Image.LANCZOS if esc < 1 else Image.BICUBIC).convert("RGBA")
            zona = zona or vista.get("zona")
            if zona:
                W, H = img.size
                x0, y0, x1, y1 = zona
                r = [(x0 * W - caja[0]) * esc, (y0 * H - caja[1]) * esc,
                     (x1 * W - caja[0]) * esc, (y1 * H - caja[1]) * esc]
                capa = Image.new("RGBA", rec.size, (0, 0, 0, 0))
                dib = ImageDraw.Draw(capa)
                dib.rectangle(r, fill=(250, 204, 21, 70))
                dib.rectangle(r, outline=(220, 38, 38, 255), width=2)
                rec = Image.alpha_composite(rec, capa)
            for (cx, cy) in vista.get("marcas", []):
                W, H = img.size
                px, py = (cx * W - caja[0]) * esc, (cy * H - caja[1]) * esc
                ImageDraw.Draw(rec).line([(0, py), (CW, py)], fill=(37, 99, 235, 255), width=2)
            refs["img"] = ImageTk.PhotoImage(rec)
            lienzo.delete("all")
            lienzo.create_image(0, 0, anchor="nw", image=refs["img"])

        def encuadrar(zona):
            img = imagen()
            W, H = img.size
            vista["zona"] = zona
            if zona:
                x0, y0, x1, y1 = zona
                vista["cx"], vista["cy"] = (x0 + x1) / 2 * W, (y0 + y1) / 2 * H
                ancho, alto = max((x1 - x0) * W, 50), max((y1 - y0) * H, 10)
                vista["esc"] = max(0.05, min(CW / ancho, CH / (alto * 6), 4.0))
            else:
                vista["cx"], vista["cy"] = W / 2, H / 2
                vista["esc"] = min(CW / W, CH / H)
            render()

        def zoom(f, x=None, y=None):
            x = CW / 2 if x is None else x
            y = CH / 2 if y is None else y
            px = vista["cx"] + (x - CW / 2) / vista["esc"]
            py = vista["cy"] + (y - CH / 2) / vista["esc"]
            vista["esc"] = max(0.05, min(vista["esc"] * f, 8.0))
            vista["cx"] = px - (x - CW / 2) / vista["esc"]
            vista["cy"] = py - (y - CH / 2) / vista["esc"]
            render()

        def girar():
            giro["g"] = (giro["g"] + 90) % 360
            cal.clear()
            iniciar_calibracion()

        arr = {}

        def press(e):
            arr.update(x=e.x, y=e.y, x0=e.x, y0=e.y)

        def drag(e):
            if "x" not in arr:
                return
            vista["cx"] -= (e.x - arr["x"]) / vista["esc"]
            vista["cy"] -= (e.y - arr["y"]) / vista["esc"]
            arr.update(x=e.x, y=e.y)
            render()

        def release(e):
            if "x0" in arr and abs(e.x - arr["x0"]) < 4 and abs(e.y - arr["y0"]) < 4 and calibrando["paso"]:
                W, H = imagen().size
                fx = (vista["cx"] + (e.x - CW / 2) / vista["esc"]) / W
                fy = (vista["cy"] + (e.y - CH / 2) / vista["esc"]) / H
                clic_calibracion(fx, fy)
            arr.clear()

        lienzo.bind("<ButtonPress-1>", press)
        lienzo.bind("<B1-Motion>", drag)
        lienzo.bind("<ButtonRelease-1>", release)
        lienzo.bind("<MouseWheel>", lambda e: zoom(1.25 if e.delta > 0 else 0.8, e.x, e.y))
        lienzo.bind("<Button-4>", lambda e: zoom(1.25, e.x, e.y))
        lienzo.bind("<Button-5>", lambda e: zoom(0.8, e.x, e.y))

        # ---------- calibración en 2 clics ----------
        calibrando = {"paso": 0}

        def iniciar_calibracion():
            calibrando["paso"] = 1
            vista["marcas"] = []
            primera = t_legible(tiempos_activos()[0]) if tiempos_activos() else "15 s"
            lbl_guia.config(text=f"Calibrate rows · click 1 of 2: click on the {primera} row "
                                 "(the first row of values). Use the wheel to zoom in if needed.",
                            bg="#2563eb")
            encuadrar(None)

        def clic_calibracion(fx, fy):
            if calibrando["paso"] == 1:
                cal.update(y1=fy, giro=giro["g"])
                vista["marcas"] = [(fx, fy)]
                calibrando["paso"] = 2
                ultima = t_legible(tiempos_activos()[-1]) if tiempos_activos() else "10 min"
                lbl_guia.config(text=f"Calibrate rows · click 2 of 2: now click on the {ultima} row "
                                     "(the last row of values).")
                render()
            elif calibrando["paso"] == 2:
                cal.update(y2=fy, x0=0.0, x1=1.0, giro=giro["g"])
                calibs[foto] = dict(cal)
                calibrando["paso"] = 0
                vista["marcas"] = []
                lbl_guia.config(text="Rows calibrated ✓. Type the values; the photo follows the row "
                                     "you are on.", bg="#16a34a")
                mostrar_campo(actual["k"])

        # ---------- navegación ----------
        def mostrar_campo(n, enfocar=True):
            if not orden:
                return
            n = max(0, min(n, len(orden) - 1))
            actual["k"] = n
            k, t = orden[n]
            for kk, e in entradas_c.items():
                e.config(highlightthickness=2 if kk == k else 0, highlightbackground="#2563eb",
                         highlightcolor="#2563eb")
            if enfocar:
                entradas_c[k].focus_set()
                try:
                    entradas_c[k].select_range(0, "end")
                except Exception:
                    pass
            if calibrando["paso"]:
                return
            activos = tiempos_activos()
            if t not in (None, "ip") and "y1" in cal and t in activos:
                encuadrar(franja_fila(cal, activos.index(t), len(activos)))
                lbl_guia.config(text=f"Row {t_legible(t)} · {nombres_col[k.split('_')[-1]]}", bg="#2563eb")
            elif t == "ip" and "y1" in cal and activos:
                paso_y = (cal["y2"] - cal["y1"]) / max(len(activos) - 1, 1)
                encuadrar(franja_fila(dict(cal, y1=cal["y2"] + paso_y, y2=cal["y2"] + 2 * paso_y), 0, 2))
                lbl_guia.config(text=f"Polarization index (IP) · {nombres_col[k.split('_')[-1]]}", bg="#2563eb")
            else:
                encuadrar(None)
                lbl_guia.config(text=f"{dict(campos_gen).get(k, k)} · look for it in the photo (wheel to zoom)",
                                bg="#475569")
            revisar_todo()

        # ---------- guardar ----------
        def guardar_captura():
            if orden:
                confirmar(actual["k"])
            d = datos_captura()
            hall = estado.get("captura_hallazgos", {})
            if hall and not messagebox.askyesno(
                    "Values that do not fit", f"There are {len(hall)} value(s) in red that do not fit the curve "
                    "or the IP. Save anyway? (they will stay marked for review)", parent=top):
                return
            nonlocal idx_prueba
            if idx_prueba is None:
                pr = prueba_vacia()
                pr["fotos"] = [foto]
                # la prueba en blanco con la que arranca la ventana se reemplaza
                estado["pruebas"] = [p for p in estado["pruebas"]
                                     if p["fotos"] or tiene_mediciones(p["datos"])]
                estado["pruebas"].append(pr)
                idx_prueba = len(estado["pruebas"]) - 1
            pr = estado["pruebas"][idx_prueba]
            pr["datos"].update({k: v for k, v in d.items() if k in pr["datos"] or k in ORDEN_CAMPOS})
            pr["giros"] = {0: giro["g"]} if giro["g"] else {}
            pr["problemas"], pr["verificacion"], pr["zonas_fila"] = [], None, {}
            activos = tiempos_activos()
            if "y1" in cal and activos:
                pr["zonas_fila"] = {}
                for i, t in enumerate(activos):
                    zr = girar_zona(franja_fila(cal, i, len(activos)), (360 - giro["g"]) % 360)
                    pr["zonas_fila"][t] = (0, zr)
            pr["estimados"] = completar_temperaturas(pr["datos"])
            autoevaluar(pr)
            pr["evaluacion"]["captura"] = True
            pintar_prueba(pr)
            cargar_prueba(idx_prueba, guardar_antes=False)
            aviso(f"Assisted entry saved: {titulo_prueba(pr['datos'])} "
                  f"({len(pr['problemas'])} value(s) marked for review).")
            top.grab_release()
            top.destroy()

        reconstruir()
        if "y1" in cal:
            calibrando["paso"] = 0
            mostrar_campo(0)
        else:
            iniciar_calibracion()
            mostrar_campo(0, enfocar=True)

    # ------------------------------------------------------------------
    # Lectura con el chat de claude.ai (copiar instrucciones / pegar respuesta)
    # ------------------------------------------------------------------
    PASOS_CHAT = ("Step 1 of 4: open claude.ai and start a new chat.\n"
                  "Step 2 of 4: attach ONE photo of the notes and paste (Ctrl+V) the instructions, "
                  "which are already copied.\n"
                  "Step 3 of 4: copy Claude's whole response (the ```json``` block). "
                  "Optional and recommended: write to it «read the photo again from scratch with the same "
                  "format» and copy that second response too (it works as a double reading).\n"
                  "Step 4 of 4: in this app click «2. Paste Claude.ai reading…», choose the photo and paste.")

    def copiar_instrucciones():
        import webbrowser
        raiz.clipboard_clear()
        raiz.clipboard_append(instrucciones_chat())
        aviso("Instructions for Claude.ai copied to the clipboard.")
        if messagebox.askyesno("Instructions copied",
                               "The instructions are already copied.\n\n" + PASOS_CHAT +
                               "\n\nOpen claude.ai now?"):
            webbrowser.open("https://claude.ai/new")

    def abrir_guia_chat():
        """Guía flotante para leer con claude.ai: la app copia las instrucciones y cada foto al
        portapapeles y detecta sola la respuesta cuando pulsas «Copiar» en claude.ai."""
        import webbrowser
        if not estado["fotos"]:
            messagebox.showwarning("No photos", "First add or paste the photos of the notes.")
            return
        if estado.get("guia_chat") and estado["guia_chat"].winfo_exists():
            estado["guia_chat"].lift()
            return
        # claude.ai lee SIEMPRE todas las fotos de la lista (las 3 hojas de cada unidad juntas)
        fotos_ses = list(estado["fotos"])
        lista.selection_set(0, "end")
        M = len(fotos_ses)
        top = tk.Toplevel(raiz)
        estado["guia_chat"] = top
        top.title("Read with Claude.ai (free)")
        try:
            top.attributes("-topmost", True)  # siempre visible sobre el navegador
        except Exception:
            pass
        f = ttk.Frame(top, padding=12)
        f.pack(fill="both", expand=True)
        tk.Label(f, text=f"Read {M} photo(s) with your claude.ai chat", font=("", 12, "bold")).pack(anchor="w")
        var_lote = tk.BooleanVar(value=M > 1)
        ttk.Checkbutton(f, text="All photos in ONE message and ONE response (faster)", variable=var_lote,
                        command=lambda: copiar_instrucciones_guia()).pack(anchor="w", pady=(2, 0))
        var_doble_c = tk.BooleanVar(value=True)
        ttk.Checkbutton(f, text="Ask for double reading (safer; longer response)", variable=var_doble_c,
                        command=lambda: copiar_instrucciones_guia()).pack(anchor="w", pady=(0, 6))
        lbl_paso = tk.Label(f, text="", font=("", 11), wraplength=420, justify="left", fg="white",
                            bg="#2563eb", padx=8, pady=6)
        lbl_paso.pack(fill="x")
        lbl_estado = tk.Label(f, text="", wraplength=420, justify="left", fg="#334155")
        lbl_estado.pack(fill="x", pady=(6, 0))
        lista_rec = tk.Label(f, text="", wraplength=420, justify="left", fg="#15803d", font=("", 10, "bold"))
        lista_rec.pack(fill="x", pady=(4, 0))
        botones_g = ttk.Frame(f)
        botones_g.pack(fill="x", pady=(10, 0))
        btn_foto = ttk.Button(botones_g, text="", command=lambda: copiar_foto())
        btn_foto.pack(fill="x")
        fila_b = ttk.Frame(botones_g)
        fila_b.pack(fill="x", pady=(4, 0))
        ttk.Button(fila_b, text="Copy instructions again",
                   command=lambda: copiar_instrucciones_guia()).pack(side="left")
        ttk.Button(fila_b, text="Skip photo", command=lambda: saltar()).pack(side="left", padx=4)
        ttk.Button(fila_b, text="Finish and load", command=lambda: terminar()).pack(side="right")
        ttk.Button(fila_b, text="Open the photo's folder", command=lambda: abrir_carpeta()).pack(side="left")

        st = {"i": 0, "clip": None, "activa": True, "foto_copiada": False, "carpeta": None, "franjas": None}
        recibido = {}

        def nombre(i):
            return nombres_pegadas.get(fotos_ses[i], Path(fotos_ses[i]).name)

        def leer_portapapeles():
            try:
                return top.clipboard_get()
            except Exception:
                return None  # vacío o con una imagen

        def copiar_instrucciones_guia():
            if var_lote.get():
                pendientes = [i for i in range(M) if i not in recibido]
                if st["carpeta"] is None:
                    try:
                        st["carpeta"], st["franjas"], st["giros"] = preparar_fotos_lote(fotos_ses)
                    except ErrorLectura as ex:
                        lbl_estado.config(text=f"✖ {ex.titulo}: {ex.texto}")
                        return
                texto = instrucciones_chat_lote(M, doble=var_doble_c.get())
                top.clipboard_clear()
                top.clipboard_append(texto)
                st["clip"] = texto
                lbl_paso.config(text=f"① Instructions copied: paste them (Ctrl+V) in a NEW claude.ai chat.\n"
                                     f"② In the folder that opened, select the {M} photos (Ctrl+A) and drag them "
                                     "into the same message. Send.\n"
                                     "③ When Claude responds, click «Copy» on its response: the app splits the "
                                     "readings automatically." + (f"\n(Missing: photos {', '.join(str(i + 1) for i in pendientes)})"
                                                         if recibido else ""))
                btn_foto.config(text=f"Open the folder with the {M} photos selected", command=abrir_carpeta_lote)
                abrir_carpeta_lote()
                return
            texto = instrucciones_chat(varias=True, doble=var_doble_c.get())
            top.clipboard_clear()
            top.clipboard_append(texto)
            st["clip"] = texto
            st["foto_copiada"] = False
            btn_foto.config(command=lambda: copiar_foto())
            lbl_paso.config(text="① Instructions copied. In claude.ai paste them (Ctrl+V) in a new chat and "
                                 "send them. When Claude says «Ready», click the button below.")
            actualizar_boton()

        def abrir_carpeta_lote():
            import subprocess
            if not st["carpeta"]:
                return
            try:
                if sys.platform == "win32":
                    os.startfile(str(st["carpeta"]))  # noqa
                elif sys.platform == "darwin":
                    subprocess.Popen(["open", str(st["carpeta"])])
                else:
                    subprocess.Popen(["xdg-open", str(st["carpeta"])])
            except Exception:
                pass

        def actualizar_boton():
            if st["i"] < M:
                btn_foto.config(text=f"Copy photo {st['i'] + 1} of {M}  ({nombre(st['i'])})")
            else:
                btn_foto.config(text="All photos received ✓")

        def copiar_foto():
            if st["i"] >= M:
                return
            ok = copiar_imagen_al_portapapeles(fotos_ses[st["i"]])
            st["clip"] = leer_portapapeles()
            st["foto_copiada"] = True
            if ok:
                lbl_paso.config(text=f"② Photo {st['i'] + 1} of {M} copied. Paste it (Ctrl+V) in the same "
                                     "claude.ai chat and send.\n③ When it responds, click «Copy» on its response: "
                                     "the app detects it automatically.")
            else:
                lbl_paso.config(text=f"② Drag photo {st['i'] + 1} of {M} («{nombre(st['i'])}») into the "
                                     "claude.ai chat and send (button «Open the photo's folder»).\n③ When it responds, "
                                     "click «Copy» on its response: the app detects it automatically.")
            actualizar_boton()

        def abrir_carpeta():
            import subprocess
            r = fotos_ses[min(st["i"], M - 1)]
            try:
                if sys.platform == "win32":
                    subprocess.Popen(["explorer", "/select,", str(Path(r))])
                elif sys.platform == "darwin":
                    subprocess.Popen(["open", "-R", str(r)])
                else:
                    subprocess.Popen(["xdg-open", str(Path(r).parent)])
            except Exception:
                pass

        def saltar():
            if st["i"] < M:
                lbl_estado.config(text=f"Photo {st['i'] + 1} skipped.")
                st["i"] += 1
                siguiente()

        def resumen_recibido():
            lineas = []
            for i in sorted(recibido):
                d, info, n = recibido[i]
                u = f"U{d['unidad']}" if d.get("unidad") else "U?"
                lineas.append(f"✓ Photo {i + 1}: {u} · {d.get('fecha') or 'no date'} · "
                              f"{sum(1 for k in claves_tabla() if d.get(k))} values"
                              + (" · double reading" if n > 1 else ""))
            lista_rec.config(text="\n".join(lineas))

        def siguiente():
            actualizar_boton()
            if st["i"] >= M:
                return terminar()
            copiar_foto()  # deja lista la siguiente foto en el portapapeles

        def vigilar():
            if not st["activa"] or not top.winfo_exists():
                return
            clip = leer_portapapeles()
            if clip and clip != st["clip"]:
                st["clip"] = clip
                lote = lecturas_lote_desde_chat(clip, M, st["franjas"],
                                                [nombre_en_franja(f) for f in fotos_ses],
                                                st.get("giros"), fotos_ses) if '"fotos"' in clip else {}
                if lote:
                    for i, val in lote.items():
                        recibido[i] = val
                    resumen_recibido()
                    faltan = [i + 1 for i in range(M) if i not in recibido]
                    if not faltan:
                        lbl_estado.config(text=f"Response received with the {M} photos ✓")
                        return terminar()
                    lbl_estado.config(text=f"Received {len(recibido)} of {M}. Missing photos "
                                           f"{', '.join(map(str, faltan))}: ask Claude «photos "
                                           f"{', '.join(map(str, faltan))} are missing, same format» and copy its response, "
                                           "or click «Finish and load».")
                elif extraer_jsons(clip) and st["i"] < M:
                    try:
                        d, info, n = lectura_desde_chat(clip)
                        recibido[st["i"]] = (d, info, n)
                        lbl_estado.config(text=f"Response for photo {st['i'] + 1} received.")
                        resumen_recibido()
                        st["i"] += 1
                        siguiente()
                    except ErrorLectura as ex:
                        lbl_estado.config(text=f"✖ {ex.titulo}: {ex.texto}")
            raiz.after(700, vigilar)

        def terminar():
            if not st["activa"]:
                return
            st["activa"] = False
            try:
                top.destroy()
            except Exception:
                pass
            if not recibido:
                aviso("Reading with claude.ai cancelled (no response was received).")
                return
            validos = [(i, recibido[i][0], recibido[i][1]) for i in sorted(recibido)]
            pruebas = agrupar_en_pruebas(validos, fotos_ses)
            cancel = Cancelacion()
            estado["lectura"] = cancel
            estado["modo_lectura"] = "chat"
            aviso(f"Readings received from claude.ai: {len(recibido)} of {M} photo(s).", limpiar_antes=True)
            terminado(cancel, (pruebas, []), None, [fotos_ses[i] for i in recibido], False)

        top.protocol("WM_DELETE_WINDOW", terminar)
        copiar_instrucciones_guia()
        try:
            webbrowser.open("https://claude.ai/new")
        except Exception:
            pass
        raiz.after(700, vigilar)

    def pegar_lectura_chat():
        top = tk.Toplevel(raiz)
        top.title("Paste Claude.ai reading")
        top.transient(raiz)
        top.grab_set()
        f = ttk.Frame(top, padding=12)
        f.pack(fill="both", expand=True)
        tk.Label(f, text=PASOS_CHAT, justify="left", wraplength=640, fg="#334155").pack(anchor="w")
        fila = ttk.Frame(f)
        fila.pack(fill="x", pady=(10, 4))
        ttk.Label(fila, text="Photo it belongs to:", font=("", 10, "bold")).pack(side="left")
        nombres = [nombres_pegadas.get(r, Path(r).name) for r in estado["fotos"]] + ["(no photo)"]
        sel = lista.curselection()
        var_f = tk.StringVar(value=nombres[sel[0]] if sel else nombres[0])
        ttk.Combobox(fila, textvariable=var_f, values=nombres, state="readonly", width=40).pack(side="left", padx=6)
        ttk.Label(f, text="Paste Claude's response here (one or two readings):",
                  font=("", 10, "bold")).pack(anchor="w", pady=(6, 2))
        txt = tk.Text(f, width=90, height=18, font=("Consolas", 9))
        txt.pack(fill="both", expand=True)
        try:
            portapapeles = raiz.clipboard_get()
            if portapapeles and extraer_jsons(portapapeles):
                txt.insert("1.0", portapapeles)
        except Exception:
            pass
        lbl = tk.Label(f, text="", fg="#b91c1c", wraplength=640, justify="left")
        lbl.pack(anchor="w", pady=(4, 0))
        pie = ttk.Frame(f)
        pie.pack(fill="x", pady=(8, 0))

        def pegar():
            try:
                txt.delete("1.0", "end")
                txt.insert("1.0", raiz.clipboard_get())
            except Exception:
                lbl.config(text="The clipboard is empty.")

        def cargar():
            texto = txt.get("1.0", "end")
            try:
                d, info, n = lectura_desde_chat(texto)
            except ErrorLectura as ex:
                lbl.config(text=f"✖ {ex.titulo}: {ex.texto}")
                return
            i = nombres.index(var_f.get()) if var_f.get() in nombres else len(nombres) - 1
            foto = estado["fotos"][i] if i < len(estado["fotos"]) else None
            pruebas = agrupar_en_pruebas([(0, d, info)], [foto])
            for pr in pruebas:
                pr["fotos"] = [x for x in pr["fotos"] if x]
            top.grab_release()
            top.destroy()
            cancel = Cancelacion()
            estado["lectura"] = cancel
            estado["modo_lectura"] = "chat"
            aviso(f"Reading pasted from claude.ai ({n} response/s: "
                  + ("with double reading)." if n > 1 else "no double reading; paste two to compare them)."),
                  limpiar_antes=True)
            terminado(cancel, (pruebas, []), None, [foto] if foto else [], False)

        ttk.Button(pie, text="Paste from clipboard", command=pegar).pack(side="left")
        ttk.Button(pie, text="Load reading", command=cargar).pack(side="right")
        ttk.Button(pie, text="Cancel", command=top.destroy).pack(side="right", padx=6)

    def quitar_prueba():
        """Quita la prueba en pantalla (p. ej. el borrador del cuaderno cuando ya está la hoja limpia)."""
        prs, n = estado["pruebas"], estado["actual"]
        d = datos_actuales()
        if not messagebox.askyesno("Remove test", f"Remove the test «{titulo_prueba(d)}»"
                                   f" ({len(prs[n]['fotos'])} photo/s)?\nIts PDF will not be generated."):
            return
        if len(prs) == 1:
            estado["pruebas"] = [prueba_vacia()]
            for k, e in entradas.items():
                e.config(bg=COLOR_NORMAL, highlightbackground="#cbd5e1")
            cargar_prueba(0, guardar_antes=False)
        else:
            prs.pop(n)
            cargar_prueba(min(n, len(prs) - 1), guardar_antes=False)
        aviso(f"Test removed: {titulo_prueba(d)}.")

    def confirmar_unidad():
        """Al poner la unidad de ESTA prueba: avisa si otra prueba ya tiene la misma unidad y fecha
        (sus PDFs se llamarían igual) y permite ir a esa prueba o cancelar el cambio."""
        prs, actual = estado["pruebas"], estado["actual"]
        nueva = normalizar_unidad(vars_["unidad"].get())
        if vars_["unidad"].get() and not nueva:
            messagebox.showerror("Unit", "The unit must be a number (e.g. 10, 01, 35).")
            vars_["unidad"].set(prs[actual]["datos"].get("unidad", ""))
            return
        vars_["unidad"].set(nueva)
        previa = prs[actual]["datos"].get("unidad", "")
        fecha = parse_fecha(vars_["fecha"].get())
        choque = [n for n, pr in enumerate(prs) if n != actual and pr["datos"].get("unidad") == nueva
                  and parse_fecha(pr["datos"].get("fecha")) == fecha]
        if choque:
            otra = prs[choque[0]]
            r = messagebox.askyesnocancel(
                "Duplicate unit",
                f"There is already another test of Unit {nueva} with the same date "
                f"({titulo_prueba(otra['datos'])}, {len(otra['fotos'])} photo/s).\n\n"
                f"Yes: set Unit {nueva} on this test anyway (there will be two PDFs with the same "
                f"name; the second one gets _2).\n"
                f"No: leave this test as it was and go to the test of Unit {nueva}.\n"
                f"Cancel: change nothing.")
            if r is None or r is False:
                vars_["unidad"].set(previa)
                if r is False:
                    cargar_prueba(choque[0])
                return
        prs[actual]["datos"]["unidad"] = nueva
        aviso(f"This test is now Unit {nueva}" + (f" (before {previa})." if previa else "."))
        actualizar_selector()
        refrescar_lista_fotos()

    def navegar_unidad(u):
        """Selector «Unidad» de arriba a la izquierda: muestra la prueba de esa unidad."""
        guardar_prueba_actual()
        prs = estado["pruebas"]
        actual = estado["actual"]
        if prs[actual]["datos"].get("unidad") == u:
            return
        destino = [n for n, pr in enumerate(prs) if pr["datos"].get("unidad") == u]
        if destino:
            # si hay varias fechas de esa unidad, la más reciente; el selector «Prueba» muestra las demás
            n = max(destino, key=lambda k: parse_fecha(prs[k]["datos"].get("fecha")) or date.min)
            cargar_prueba(n)
            aviso(f"Showing Unit {u}: {titulo_prueba(prs[n]['datos'])}.")
            return
        datos = prs[actual]["datos"]
        sin_mediciones = not any(datos.get(k) for k in claves_tabla() + ["rot_r1min"])
        if not datos.get("unidad"):
            vars_["unidad"].set(u)  # la prueba en pantalla aún no tenía unidad: se le asigna
            aviso(f"Unit {u} assigned to this test.")
        elif sin_mediciones:
            vars_["unidad"].set(u)
        elif messagebox.askyesno("Unit without data",
                                 f"There is no data for Unit {u}.\n\n"
                                 f"Create a new, empty test for Unit {u}?\n"
                                 f"(To correct the unit of the current test use the «Conditions and rotor» tab.)"):
            guardar_prueba_actual()
            nueva = prueba_vacia()
            nueva["datos"]["unidad"] = u
            nueva["datos"]["fecha"] = datos.get("fecha", "")
            estado["pruebas"].append(nueva)
            cargar_prueba(len(estado["pruebas"]) - 1, guardar_antes=False)
            aviso(f"New test for Unit {u}. Read its photos or fill it in by hand.")
        else:
            var_nav_unidad.set(vars_["unidad"].get())  # se queda en la unidad actual
        actualizar_selector()

    def cambiar_prueba(_=None):
        i = cmb_prueba.current()
        if i >= 0 and i != estado["actual"]:
            cargar_prueba(i)

    cmb_prueba.bind("<<ComboboxSelected>>", cambiar_prueba)
    estado["pruebas"] = [prueba_vacia()]
    estado["actual"] = 0
    vars_["unidad"].trace_add("write", lambda *_: raiz.after(50, actualizar_selector))
    vars_["fecha"].trace_add("write", lambda *_: raiz.after(300, actualizar_selector))

    def simular_lectura(progreso, cancel):
        """Modo prueba: recorre las mismas etapas que una lectura real con datos de ejemplo
        (dos pruebas, para ver cómo se generan varios protocolos)."""
        import time
        progreso(0.05, "Test mode: preparing…")
        time.sleep(0.4)
        progreso(None, "Test mode: simulating wait for Claude…")
        time.sleep(1.0)
        for n in range(1, len(TIEMPOS) + 1):
            cancel.revisar()
            progreso(0.2 + 0.72 * n / len(TIEMPOS), "Test mode: reading 2 photos in parallel…")
            time.sleep(0.08)
        cancel.revisar()
        fotos = list(estado["fotos"]) or [None, None]  # sin fotos: dos pruebas de ejemplo
        validos = []
        for n in range(len(fotos)):
            x = lectura_de_prueba()
            x["unidad"] = UNIDADES[n % len(UNIDADES)]
            if n:
                factor = 1 - 0.08 * n
                x["problemas"], x["problema_general"] = [], None
                x["estator"]["lecturas"] = [dict(l, **{k: round(v * factor) for k, v in l.items()
                                                     if k.endswith("mohm") and v})
                                            for l in x["estator"]["lecturas"]]
            d, info = extraccion_a_planos(x, completar=False)
            validos.append((n, d, info))
        pruebas = agrupar_en_pruebas(validos, fotos)
        for pr in pruebas:
            pr["fotos"] = [f for f in pr["fotos"] if f]
        return pruebas, []

    def leer():
        guardar_clave()
        modo = var_modo.get()
        if modo == MODOS[2]:
            return abrir_captura()
        if modo == MODOS[3]:
            return abrir_guia_chat()
        if not estado["fotos"] and not (es_modo_prueba() and modo == MODOS[1]):
            messagebox.showwarning("No photos", "Add at least one photo.")
            return
        if modo == MODOS[0] and es_modo_prueba():
            aviso("Automatic reading: there is no API key, so your claude.ai chat is used "
                  "(free, copying and pasting). Without internet use «Assisted entry».", limpiar_antes=True)
            return abrir_guia_chat()
        if modo == MODOS[0]:
            aviso("Automatic reading: local OCR is not reliable with handwriting "
                  "(self-evaluation: 2 % correct on your sheets), so Claude online is used. "
                  "If there is no connection the assisted entry will open.", limpiar_antes=True)
        prueba = es_modo_prueba()
        sel = lista.curselection()
        fotos = [estado["fotos"][i] for i in sel] if sel else list(estado["fotos"])
        if prueba and estado["fotos"] and not messagebox.askyesno(
                "TEST MODE – your photos will not be read",
                "No API key is set up, so your photos will NOT be read: "
                "SAMPLE DATA will be loaded (Unit 10, 11…).\n\nTo read your photos, open the "
                "«API key wizard» (4 steps) and click «Read» again.\n\nLoad the sample data?"):
            return
        n = len(fotos)
        btn_leer.config(state="disabled", text="Reading… (may take ~1 min)")
        btn_cancelar.config(state="normal")
        aviso("TEST MODE: sample data will be loaded (your photos are not read)." if prueba
              else f"Reading {n} photo(s) with Claude online ({MODELO})" + (" in parallel…" if n > 1 else "…")
              + (f" (only the selected ones: {', '.join(Path(f).name for f in fotos)})"
                 if sel and len(sel) < len(estado["fotos"]) else ""),
              limpiar_antes=(modo != MODOS[0]))
        mostrar_progreso(0, "Starting…")

        cancel = Cancelacion()
        estado["lectura"] = cancel
        estado["modo_lectura"] = modo
        doble = bool(var_doble.get())

        def progreso(f, t):
            if not cancel.activa:
                en_ventana(mostrar_progreso, f, t, resumen_pasos())

        estado["pasos_foto"] = {}
        pasos_txt = {}

        def resumen_pasos():
            return "   ".join(pasos_txt[i] for i in sorted(pasos_txt)) if len(fotos) > 1 else ""

        def pasos(i, n_paso, texto, unidad=""):
            if cancel.activa:
                return
            quien = f"U{unidad}" if unidad else f"Photo {i + 1}"
            pasos_txt[i] = f"{quien}: {n_paso}/4" + (" ✓" if n_paso == 4 and "✓" in texto else "")
            estado["pasos_foto"][fotos[i]] = f"{quien} · step {n_paso} of 4: {texto}"
            en_ventana(refrescar_lista_fotos)

        def trabajo():
            try:
                if prueba:
                    resultado = simular_lectura(progreso, cancel)
                else:
                    resultado = leer_lote(fotos, progreso=progreso, cancelacion=cancel, doble=doble,
                                          pasos=pasos)
                en_ventana(terminado, cancel, resultado, None, fotos, prueba)
            except LecturaCancelada:
                pass  # la ventana ya se restableció al pulsar Cancelar
            except Exception as ex:  # el error se pasa como argumento (no en lambda)
                en_ventana(terminado, cancel, None, ex, fotos, prueba)

        threading.Thread(target=trabajo, daemon=True).start()

    def reactivar_botones():
        btn_leer.config(state="normal", text=TEXTO_LEER)
        btn_cancelar.config(state="disabled")

    def cancelar_lectura():
        cancel = estado.get("lectura")
        if cancel is None:
            return
        cancel.cancelar()
        estado["lectura"] = None
        estado["pasos_foto"] = {}
        refrescar_lista_fotos()
        reactivar_botones()
        mostrar_progreso(0, "Reading cancelled")
        aviso("Reading cancelled. You can change the photos and read again; "
              "the values on screen were not changed.")

    btn_cancelar.config(command=cancelar_lectura)
    raiz.bind_all("<Escape>", lambda e: cancelar_lectura())

    def pintar_prueba(pr):
        """Colores y notas de una prueba recién leída (rojo dudoso, amarillo estimado)."""
        colores, notas = {}, {}
        for p in pr["problemas"]:
            k = p["clave"]
            if k in entradas and p.get("estado") == "auto":
                colores[k] = COLOR_OK
                notas[k] = ("✓ Accepted automatically: the value fits the curve and the IP.\n"
                            + (p.get("motivo") or ""))
                continue
            if k in entradas and p.get("estado", "pendiente") == "pendiente":
                colores[k] = COLOR_DUDA
                ub = ubicacion_campo(k)
                lineas = [f"⏱ {ub[0]}   ·   {ub[1]}" if ub else p["etiqueta"]]
                if p.get("caracteres"):
                    lineas.append(f"Doubtful character: «{p['caracteres']}»")
                if p.get("motivo"):
                    lineas.append(p["motivo"])
                opciones = list(dict.fromkeys(v for v in [p.get("valor"), *p.get("alternativas", [])] if v))
                if opciones:
                    lineas.append("Possible: " + "  /  ".join(opciones))
                notas[k] = "\n".join(lineas)
        for k, texto in pr.get("estimados", {}).items():
            if k in entradas and k not in colores:
                colores[k] = COLOR_ESTIMADO
                notas[k] = "≈ Estimated value\n" + texto
        pr["colores"], pr["notas"] = colores, notas

    def terminado(cancel, resultado, error, fotos_leidas=(), fue_prueba=False):
        if cancel is not estado.get("lectura") or cancel.activa:
            return  # resultado de una lectura cancelada o anterior: se ignora
        estado["pasos_foto"] = {}
        refrescar_lista_fotos()
        estado["lectura"] = None
        reactivar_botones()
        if error:
            err = traducir_error(error)
            mostrar_progreso(0, f"Could not read: {err.titulo}")
            aviso(f"✖ {err.titulo}: {err.texto}", limpiar_antes=True)
            try:
                with open(CARPETA / "errores.log", "a", encoding="utf-8") as fh:
                    fh.write(f"\n--- {date.today().isoformat()} ---\n{type(error).__name__}: {error}\n")
            except OSError:
                pass
            if (estado.get("modo_lectura") == MODOS[0]
                    and err.titulo in ("No connection", "Timed out", "Claude service overloaded",
                                       "Claude service failing")):
                aviso("No access to Claude online: the assisted entry without internet opens.")
                messagebox.showinfo(err.titulo, f"{err.texto}\n\nSince reading is automatic, the "
                                                "assisted entry (no internet) will open so you can enter the values "
                                                "with the enlarged photo.")
                return abrir_captura()
            paso = {"Invalid API key": 3, "No permission": 3, "No credit": 2,
                     "Too many requests or no credit": 2, "API key missing": 1}.get(err.titulo)
            if paso:
                estado["prueba_clave"] = (False, paso, err.titulo, err.texto)
                estado_clave()
                r = messagebox.askyesnocancel(
                    err.titulo, f"{err.texto}\n\nYes: open the API key wizard at step {paso} of 4.\n"
                                "No: enter the values without internet (assisted entry).\nCancel: nothing.")
                if r is True:
                    abrir_asistente_clave()
                elif r is False:
                    abrir_captura()
            else:
                messagebox.showerror(err.titulo, err.texto)
            return
        pruebas, avisos_lote = resultado
        fijos = {c for c, _ in CAMPOS_ENCABEZADO}
        pruebas = [p for p in pruebas if any(v for k, v in p["datos"].items() if k not in fijos)]
        if not pruebas:
            mostrar_progreso(0, "Claude found no values")
            texto = " ".join(avisos_lote) or "Check that the photos are of the test and are legible."
            aviso("✖ Claude did not find any value in the photos. " + texto)
            messagebox.showwarning("No values", "Claude did not find any value in the photos.\n\n" + texto)
            return

        # Autoevaluación: se muestra antes de cargar nada en el protocolo
        resumenes = [resumen_evaluacion(p) for p in pruebas]
        for r_ in resumenes:
            aviso("◆ " + r_)
        if not fue_prueba:
            peor = min((p.get("evaluacion", {}).get("puntaje", 100) for p in pruebas), default=100)
            pendientes_rev = sum(1 for p in pruebas for q in p["problemas"] if q.get("estado") == "pendiente")
            auto = sum(1 for p in pruebas for q in p["problemas"] if q.get("estado") == "auto")
            texto = ("\n\n".join("• " + r_ for r_ in resumenes)
                     + (f"\n\n{auto} doubtful value(s) fit the curve and the IP and were accepted "
                        "automatically (green)." if auto else "")
                     + (f"\n\nThere are {pendientes_rev} value(s) to confirm: when you continue the "
                        "review with the enlarged photo will open." if pendientes_rev else
                        "\n\nAll values were confirmed.")
                     + "\n\nLoad these values into the protocol?")
            titulo = ("Reading self-evaluation" + (" – check carefully" if peor < 80 else ""))
            if not messagebox.askokcancel(titulo, texto):
                mostrar_progreso(0, "Reading discarded")
                aviso("The reading was not loaded (cancelled in the self-evaluation).")
                return

        # Encabezado del proyecto e instrumentos (la unidad SIEMPRE sale de la foto o de la revisión)
        guardar_prueba_actual()
        actual = datos_actuales()
        for pr in pruebas:
            for k in fijos:
                if k != "unidad":
                    pr["datos"][k] = actual.get(k, "")
            pintar_prueba(pr)

        # Cada foto queda DERECHA y con el nombre de su hoja (U11_test1 estator, U11_test2 resultados
        # a 10 min, U11_test3 rotor). Se trabaja con copias; las fotos originales no se tocan.
        for pr in pruebas:
            if "TEST MODE" in pr["datos"].get("est_notas", ""):
                continue
            try:
                cambios = enderezar_y_asignar(pr, carpeta_datos() / "fotos")
            except Exception as ex:
                aviso(f"Could not straighten/rename the photos: {ex}")
                continue
            for vieja, nueva in cambios.items():
                if vieja == nueva:
                    continue
                antes = nombres_pegadas.get(vieja, Path(vieja).name)
                nombres_pegadas[nueva] = f"{Path(nueva).name}  (from {antes})"
                if vieja in estado["fotos"]:
                    estado["fotos"][estado["fotos"].index(vieja)] = nueva
                elif nueva not in estado["fotos"]:
                    estado["fotos"].append(nueva)
            if cambios:
                hojas = pr.get("hojas") or {}
                aviso(f"{titulo_prueba(pr['datos'])}: photos straightened and assigned → "
                      + ", ".join(f"{Path(f).stem}" + (f" ({HOJAS[hojas.get(n)]})" if hojas.get(n) in HOJAS else "")
                                  for n, f in enumerate(pr["fotos"])))
        # Se conservan las pruebas de OTRAS fotos; se reemplazan las de las fotos que se leyeron,
        # las vacías y las de datos de ejemplo.
        leidas = set(fotos_leidas) | {f for pr in pruebas for f in pr["fotos"]}

        def conservar(pr):
            d = pr["datos"]
            if "TEST MODE" in d.get("est_notas", "") or "TEST MODE" in d.get("rot_notas", ""):
                return False  # datos de ejemplo: siempre se reemplazan
            if not pr["fotos"] and not any(d.get(k) for k in claves_tabla() + ["rot_r1min"]):
                return False  # prueba vacía
            return not (set(pr["fotos"]) & leidas) and not fue_prueba

        anteriores = [pr for pr in estado["pruebas"] if conservar(pr)]
        estado["pruebas"] = anteriores + pruebas
        cargar_prueba(len(anteriores), guardar_antes=False)  # muestra la primera prueba recién leída
        refrescar_lista_fotos()
        for a in avisos_lote:
            aviso("✖ " + a)
        if len(pruebas) > 1:
            aviso(f"{len(pruebas)} tests were found: "
                  + "; ".join(f"{titulo_prueba(p['datos'])} ({len(p['fotos'])} photo/s)" for p in pruebas))
        for n, pr in enumerate(pruebas, 1):
            pref = f"[{titulo_prueba(pr['datos'])}] " if len(pruebas) > 1 else ""
            if pr["general"]:
                aviso("⚠ " + pref + pr["general"])
            vacios = [t_legible(t) for t in TIEMPOS
                      if not any(pr["datos"].get(f"tab_{t}_{c}") for c in COLUMNAS)]
            if vacios:
                aviso(pref + "Times without readings in the notes (they will stay empty): " + ", ".join(vacios))
        if any((p["clave"] or "").startswith(("tab_", "pi_")) for p in pruebas[0]["problemas"]):
            tabs.select(1)  # muestra la tabla con las celdas en rojo

        # Revisión de dudas, una prueba tras otra
        pendientes = [n for n, pr in enumerate(pruebas)
                      if any(p.get("estado") == "pendiente" for p in pr["problemas"])]
        total = sum(len(pruebas[n]["problemas"]) for n in pendientes)

        base = len(anteriores)  # posición de las pruebas nuevas dentro de estado["pruebas"]

        def fin_del_proceso():
            if estado["actual"] != base:
                cargar_prueba(base)
            refrescar_lista_fotos()
            mostrar_progreso(1.0, "Reading finished")
            aviso("Reading finished. Check the values before generating "
                  + ("the PDFs." if len(pruebas) > 1 else "the PDF."))
            generales = [pr["general"] for pr in pruebas if pr["general"] and not pr["problemas"]]
            if generales:
                messagebox.showwarning("Reading notice", "\n\n".join(generales))
            # terminada la revisión: de vuelta al paso de generar los PDF
            if fue_prueba:
                return
            btn_generar.focus_set()
            n_pdf = len(todas_las_pruebas())
            if n_pdf and messagebox.askyesno(
                    "Generate PDF(s)", f"Review finished.\n\nGenerate the {n_pdf} PDF(s) now in:\n{carpeta_pdf()}?\n\n"
                                       "(No: check or edit the values first, then use «Generate PDF(s)».)"):
                guardar()

        def revisar_siguiente(pos=0):
            if pos >= len(pendientes):
                return fin_del_proceso()
            n = pendientes[pos]
            if estado["actual"] != base + n:
                cargar_prueba(base + n)
            estado["titulo_revision"] = (f"Test {n + 1} of {len(pruebas)}: {titulo_prueba(datos_actuales())}"
                                         if len(pruebas) > 1 else "")

            def despues():
                guardar_prueba_actual()
                revisar_siguiente(pos + 1)
            abrir_revision(al_terminar=despues)

        if pendientes:
            mostrar_progreso(0.97, f"I need your help with {total} value(s)…")
            aviso(f"Claude needs help with {total} value(s) that are hard to read or not found.")
            revisar_siguiente()
        else:
            fin_del_proceso()

    def actualizar_boton_revision():
        pend = sum(1 for p in estado.get("problemas", []) if p["estado"] == "pendiente")
        total = len(estado.get("problemas", []))
        if total:
            btn_revisar.config(state="normal",
                               text=f"Review uncertain readings ({pend} pending)" if pend
                               else f"Review uncertain readings ({total} reviewed)")
        else:
            btn_revisar.config(state="normal" if estado.get("general") else "disabled",
                               text="Review uncertain readings")

    # ------------------------------------------------------------------
    # Revisión paso a paso de valores dudosos o no encontrados.
    # Para cada uno: foto ampliada en la zona, sombreada en rojo al 30 %,
    # y un campo para escribir el valor. Enter en blanco = continuar.
    # ------------------------------------------------------------------
    def abrir_revision(al_terminar=None):
        from PIL import Image, ImageTk, ImageDraw
        # solo las que faltan por confirmar (las que cuadran ya se aceptaron solas)
        problemas = [p for p in estado.get("problemas", []) if p.get("estado", "pendiente") == "pendiente"]
        fotos = estado.get("fotos_leidas", [])
        if estado.get("ventana_revision") and estado["ventana_revision"].winfo_exists():
            estado["ventana_revision"].lift()
            return
        if not problemas:
            if estado.get("general"):
                messagebox.showwarning("Reading notice", estado["general"])
            if al_terminar:
                al_terminar()
            return

        top = tk.Toplevel(raiz)
        estado["ventana_revision"] = top
        top.title("Help with the reading – type the values"
                  + (f"  ({estado['titulo_revision']})" if estado.get("titulo_revision") else ""))
        top.geometry("1000x760")
        top.transient(raiz)
        cache_img = {}
        refs = {}
        CW, CH = 940, 430  # tamaño del visor

        giros = estado.setdefault("giros", {})  # foto -> grados horario para verla derecha

        def imagen(i):
            g = giros.get(i, 0)
            if (i, g) not in cache_img:
                if i not in cache_img:
                    cache_img[i] = abrir_imagen(fotos[i])
                cache_img[(i, g)] = girar_imagen(cache_img[i], g)
            return cache_img[(i, g)]

        def zona_vista(z, i):
            return girar_zona(z, giros.get(i, 0)) if z else z

        def girar_vista():
            i = vista.get("foto")
            if i is None:
                return
            giros[i] = (giros.get(i, 0) + 90) % 360
            encuadrar()

        if estado.get("general"):
            ttk.Label(top, text="⚠ " + estado["general"], foreground="#b45309",
                      wraplength=950, justify="left", font=("", 10, "bold")).pack(
                fill="x", padx=12, pady=(8, 0))

        cab = ttk.Frame(top, padding=(12, 8, 12, 0))
        cab.pack(fill="x")
        lbl_paso = ttk.Label(cab, text="", foreground="gray")
        lbl_paso.pack(anchor="w")
        lbl_ubic = tk.Label(cab, text="", font=("", 18, "bold"), fg="white", bg="#dc2626",
                            padx=10, pady=2)
        lbl_ubic.pack(anchor="w", pady=(2, 2))
        lbl_campo = ttk.Label(cab, text="", font=("", 12, "bold"))
        lbl_campo.pack(anchor="w")
        lbl_motivo = ttk.Label(cab, text="", wraplength=950, justify="left")
        lbl_motivo.pack(anchor="w", pady=(2, 4))

        # Visor con zoom (rueda del mouse) y desplazamiento (arrastrar)
        lienzo = tk.Canvas(top, width=CW, height=CH, bg="#222", highlightthickness=0, cursor="fleur")
        lienzo.pack(padx=12, pady=4)
        barra_zoom = ttk.Frame(top, padding=(12, 0))
        barra_zoom.pack(fill="x")
        ttk.Button(barra_zoom, text="Zoom in (+)", command=lambda: zoom(1.25)).pack(side="left")
        ttk.Button(barra_zoom, text="Zoom out (−)", command=lambda: zoom(0.8)).pack(side="left", padx=4)
        ttk.Button(barra_zoom, text="Back to the zone", command=lambda: encuadrar()).pack(side="left")
        ttk.Button(barra_zoom, text="View whole photo", command=lambda: encuadrar(completa=True)).pack(side="left", padx=4)
        ttk.Button(barra_zoom, text="Rotate ↻", command=lambda: girar_vista()).pack(side="left", padx=(12, 0))
        ttk.Button(barra_zoom, text="Mark zone…", command=lambda: elegir_zona()).pack(side="left", padx=(12, 0))
        # flechas: recorren TODAS las fotos de la prueba; al llegar a la última vuelve a la primera
        ttk.Button(barra_zoom, text="◀ Photo", width=8, command=lambda: cambiar_foto(-1)).pack(side="left", padx=(12, 0))
        ttk.Button(barra_zoom, text="Photo ▶", width=8, command=lambda: cambiar_foto(1)).pack(side="left", padx=4)
        lbl_foto = ttk.Label(barra_zoom, text="", foreground="gray")
        lbl_foto.pack(side="right")
        ttk.Label(top, text="Mouse wheel: zoom   •   Drag: move the image",
                  foreground="gray", padding=(12, 0)).pack(anchor="w")

        # Entrada del valor
        marco_alt = ttk.Frame(top, padding=(12, 8, 12, 0))
        marco_alt.pack(fill="x")
        fila_val = ttk.Frame(top, padding=(12, 6, 12, 0))
        fila_val.pack(fill="x")
        ttk.Label(fila_val, text="Type the value:", font=("", 11)).pack(side="left")
        var_val = tk.StringVar()
        ent = ttk.Entry(fila_val, textvariable=var_val, width=16, font=("", 16))
        ent.pack(side="left", padx=8)
        lbl_unidad = ttk.Label(fila_val, text="", font=("", 11))
        lbl_unidad.pack(side="left")
        lbl_ayuda = ttk.Label(fila_val, text="", foreground="gray")
        lbl_ayuda.pack(side="left", padx=12)

        botones = ttk.Frame(top, padding=(12, 8, 12, 4))
        botones.pack(fill="x")
        ttk.Button(botones, text="◀ Previous", command=lambda: mostrar(actual["i"] - 1)).pack(side="left")
        ttk.Button(botones, text="Continue  (Enter)", command=lambda: continuar()).pack(side="left", padx=6)
        ttk.Button(botones, text="Leave empty", command=lambda: resolver("vacio")).pack(side="left")
        btn_releer = ttk.Button(botones, text="Re-read zone with Claude", command=lambda: releer())
        btn_releer.pack(side="left", padx=(16, 0))
        ttk.Button(botones, text="Finish review", command=lambda: cerrar()).pack(side="right")
        ttk.Button(botones, text="Accept all remaining ✓", command=lambda: aceptar_restantes()).pack(
            side="right", padx=8)
        lbl_estado = ttk.Label(top, text="", foreground="gray", padding=(12, 0, 12, 8))
        lbl_estado.pack(anchor="w")

        actual = {"i": 0}
        vista = {"cx": 0.0, "cy": 0.0, "esc": 1.0, "foto": None}
        marcas = {"pendiente": "○", "ok": "✓", "vacio": "—", "igual": "»"}

        # ---------- visor ----------
        def render():
            lienzo.delete("all")
            p = problemas[actual["i"]]
            if vista["foto"] is None:
                lienzo.create_text(CW / 2, CH / 2, fill="#ddd", width=CW - 80, font=("", 12),
                                   text="Claude did not indicate which photo this value is in.\n"
                                        "Use «Mark zone…» to point it out, or type the value if you already know it.")
                lbl_foto.config(text="")
                return
            img = imagen(vista["foto"])
            esc = vista["esc"]
            w, h = CW / esc, CH / esc
            caja = (vista["cx"] - w / 2, vista["cy"] - h / 2, vista["cx"] + w / 2, vista["cy"] + h / 2)
            rec = img.crop(tuple(int(round(v)) for v in caja)).resize(
                (CW, CH), Image.LANCZOS if esc < 1 else Image.BICUBIC).convert("RGBA")
            if p["zona"] and p["foto"] == vista["foto"]:
                W, H = img.size

                def a_pantalla(z):
                    x0, y0, x1, y1 = z
                    return [(x0 * W - caja[0]) * esc, (y0 * H - caja[1]) * esc,
                            (x1 * W - caja[0]) * esc, (y1 * H - caja[1]) * esc]

                r = a_pantalla(zona_vista(p["zona"], vista["foto"]))
                capa = Image.new("RGBA", rec.size, (0, 0, 0, 0))
                dib = ImageDraw.Draw(capa)
                if p.get("zona_car"):
                    # número completo: solo contorno; carácter dudoso: rojo al 30 %
                    dib.rectangle(r, outline=(220, 0, 0, 200), width=2)
                    rc = a_pantalla(zona_vista(p["zona_car"], vista["foto"]))
                    dib.rectangle(rc, fill=(255, 0, 0, 77))
                    dib.rectangle(rc, outline=(220, 0, 0, 255), width=2)
                else:
                    dib.rectangle(r, fill=(255, 0, 0, 77))  # rojo al 30 %
                    dib.rectangle(r, outline=(220, 0, 0, 255), width=2)
                # etiqueta con tiempo y fase pegada a la zona
                ub = ubicacion_campo(p["clave"])
                texto = (f"{ub[0]} · {ub[1].split(' (')[0]}" if ub and ub[0][0].isdigit()
                         else (f"PI · {ub[1].split(' (')[0]}" if ub else p["etiqueta"]))
                if p.get("caracteres"):
                    texto += f"  «{p['caracteres']}»?"
                try:
                    from PIL import ImageFont
                    fuente = ImageFont.truetype("arial.ttf", 18)
                except Exception:
                    fuente = ImageFont.load_default()
                tb = dib.textbbox((0, 0), texto, font=fuente)
                tw, th = tb[2] - tb[0] + 12, tb[3] - tb[1] + 8
                ex = min(max(r[0], 0), CW - tw)
                ey = r[1] - th - 4 if r[1] - th - 4 > 0 else r[3] + 4
                dib.rectangle([ex, ey, ex + tw, ey + th], fill=(220, 0, 0, 230))
                dib.text((ex + 6, ey + 4 - tb[1]), texto, fill=(255, 255, 255, 255), font=fuente)
                rec = Image.alpha_composite(rec, capa)
            refs["rec"] = ImageTk.PhotoImage(rec)
            lienzo.create_image(0, 0, anchor="nw", image=refs["rec"])
            lbl_foto.config(text=f"Photo {vista['foto'] + 1} of {len(fotos)}: {Path(fotos[vista['foto']]).name}   "
                                 f"zoom {esc * 100:.0f} %")

        def encuadrar(completa=False):
            p = problemas[actual["i"]]
            if p["foto"] is None or p["foto"] >= len(fotos):
                vista["foto"] = None
                return render()
            vista["foto"] = p["foto"]
            W, H = imagen(p["foto"]).size
            if p["zona"] and not completa:
                x0, y0, x1, y1 = zona_vista(p["zona"], p["foto"])
                zw, zh = max((x1 - x0) * W, 20), max((y1 - y0) * H, 20)
                vista["cx"], vista["cy"] = (x0 + x1) / 2 * W, (y0 + y1) / 2 * H
                # la zona ocupa ~40 % del ancho del visor, con contexto alrededor
                vista["esc"] = max(0.05, min(CW * 0.4 / zw, CH * 0.45 / zh, 4.0))
            else:
                vista["cx"], vista["cy"] = W / 2, H / 2
                vista["esc"] = min(CW / W, CH / H)
            render()

        def cambiar_foto(paso):
            validas = [j for j, f in enumerate(fotos) if f]
            if not validas:
                return
            if vista["foto"] in validas:
                j = validas[(validas.index(vista["foto"]) + paso) % len(validas)]
            else:
                j = validas[0] if paso > 0 else validas[-1]
            vista["foto"] = j
            W, H = imagen(j).size
            vista["cx"], vista["cy"] = W / 2, H / 2
            vista["esc"] = min(CW / W, CH / H)
            render()

        top.bind("<Control-Left>", lambda e: cambiar_foto(-1))
        top.bind("<Control-Right>", lambda e: cambiar_foto(1))

        def zoom(factor, x=None, y=None):
            if vista["foto"] is None:
                return
            x = CW / 2 if x is None else x
            y = CH / 2 if y is None else y
            px = vista["cx"] + (x - CW / 2) / vista["esc"]
            py = vista["cy"] + (y - CH / 2) / vista["esc"]
            vista["esc"] = max(0.05, min(vista["esc"] * factor, 8.0))
            vista["cx"] = px - (x - CW / 2) / vista["esc"]
            vista["cy"] = py - (y - CH / 2) / vista["esc"]
            render()

        arrastre = {}

        def press(e):
            arrastre.update(x=e.x, y=e.y)

        def drag(e):
            if vista["foto"] is None or "x" not in arrastre:
                return
            vista["cx"] -= (e.x - arrastre["x"]) / vista["esc"]
            vista["cy"] -= (e.y - arrastre["y"]) / vista["esc"]
            arrastre.update(x=e.x, y=e.y)
            render()

        lienzo.bind("<ButtonPress-1>", press)
        lienzo.bind("<B1-Motion>", drag)
        lienzo.bind("<MouseWheel>", lambda e: zoom(1.25 if e.delta > 0 else 0.8, e.x, e.y))
        lienzo.bind("<Button-4>", lambda e: zoom(1.25, e.x, e.y))
        lienzo.bind("<Button-5>", lambda e: zoom(0.8, e.x, e.y))

        # ---------- navegación ----------
        def mostrar(i):
            actual["i"] = i = max(0, min(i, len(problemas) - 1))
            p = problemas[i]
            pend = sum(1 for q in problemas if q["estado"] == "pendiente")
            lbl_paso.config(text=(f"{estado['titulo_revision']}   •   " if estado.get("titulo_revision") else "")
                                 + f"Value {i + 1} of {len(problemas)}   •   {pend} pending   •   "
                                 f"{marcas.get(p['estado'], '○')}")
            ub = ubicacion_campo(p["clave"])
            if ub:
                lbl_ubic.config(text=f"⏱ {ub[0]}   ·   {ub[1]}" if ub[0][0].isdigit()
                                else f"{ub[0]}   ·   {ub[1]}")
            else:
                lbl_ubic.config(text=p["etiqueta"])
            car = f"   —   doubtful character: «{p['caracteres']}»" if p.get("caracteres") else ""
            lbl_campo.config(text=p["etiqueta"] + car)
            lbl_motivo.config(text=p["motivo"] or "")
            for w in marco_alt.winfo_children():
                w.destroy()
            opciones = list(dict.fromkeys(v for v in [p["valor"], *p["alternativas"]] if v))
            if opciones:
                ttk.Label(marco_alt, text="Claude thinks it could be:").pack(side="left")
                for v in opciones:
                    ttk.Button(marco_alt, text=v,
                               command=lambda v=v: (var_val.set(v), ent.focus_set(),
                                                    ent.icursor("end"))).pack(side="left", padx=3)
            es_campo = p["clave"] in vars_
            lbl_unidad.config(text="MΩ" if es_campo and p["clave"].startswith(("tab_", "rot_r1min")) else "")
            if es_campo:
                en_pantalla = vars_[p["clave"]].get()
                lbl_ayuda.config(text=f"Blank Enter = continue and leave «{en_pantalla or 'empty'}»")
            else:
                lbl_ayuda.config(text="General note: Enter to continue")
            var_val.set("")
            lbl_estado.config(text="")
            encuadrar()
            ent.focus_set()
            actualizar_boton_revision()

        def siguiente():
            n = len(problemas)
            for k in range(1, n + 1):
                j = (actual["i"] + k) % n
                if problemas[j]["estado"] == "pendiente":
                    return mostrar(j)
            cerrar()  # ya no hay pendientes: sigue el proceso

        def resolver(como, valor=""):
            p = problemas[actual["i"]]
            if p["clave"] in vars_:
                if como == "ok":
                    vars_[p["clave"]].set(valor)
                elif como == "vacio":
                    vars_[p["clave"]].set("")
            p["estado"] = como
            if p["clave"] in entradas:
                marcar_celda(p["clave"], "duda" if como == "igual" else "ok")
            aviso(f"{marcas[como]} {p['etiqueta']}: "
                  + {"ok": valor, "vacio": "left empty",
                     "igual": f"«{vars_[p['clave']].get() if p['clave'] in vars_ else '—'}» kept"}[como])
            siguiente()

        def continuar():
            v = var_val.get().strip().replace(",", ".")
            if v and problemas[actual["i"]]["clave"] == "unidad":
                if not es_unidad(normalizar_unidad(v)):
                    lbl_estado.config(text="✖ The unit must be a number (e.g. 10, 01, 35).")
                    return
                v = normalizar_unidad(v)
            if v and problemas[actual["i"]]["clave"] in vars_:
                resolver("ok", v)
            else:
                resolver("igual")  # en blanco: continuar con lo que leyó Claude

        def aceptar_restantes():
            """Acepta tal como están todas las dudas que faltan (las que tienen valor)."""
            n = 0
            for q in problemas:
                if q["estado"] in ("pendiente", "igual") and q["clave"] in vars_ and vars_[q["clave"]].get().strip():
                    q["estado"] = "ok"
                    marcar_celda(q["clave"], "ok")
                    n += 1
            aviso(f"✓ {n} value(s) accepted as read.")
            cerrar()

        def cerrar():
            if not top.winfo_exists():
                return
            pend = sum(1 for q in problemas if q["estado"] == "pendiente")
            top.grab_release()
            top.destroy()
            actualizar_boton_revision()
            aviso("Review finished" + (f" ({pend} not reviewed)." if pend else "."))
            if al_terminar:
                al_terminar()

        top.protocol("WM_DELETE_WINDOW", cerrar)
        ent.bind("<Return>", lambda e: continuar())
        ent.bind("<KP_Enter>", lambda e: continuar())
        top.bind("<Prior>", lambda e: mostrar(actual["i"] - 1))
        top.bind("<Next>", lambda e: siguiente())

        # ---------- relectura y zona manual ----------
        def releer():
            p = problemas[actual["i"]]
            if p["foto"] is None or not p["zona"]:
                messagebox.showinfo("Zone missing",
                                    "First mark where the value is with «Mark zone…».", parent=top)
                return
            btn_releer.state(["disabled"])
            lbl_estado.config(text="Claude is re-reading the enlarged zone…")
            idx = actual["i"]

            def trabajo():
                try:
                    r = releer_zona(fotos[p["foto"]], p["zona"], p["etiqueta"], var_val.get())
                    en_ventana(listo, idx, r, None)
                except Exception as ex:
                    en_ventana(listo, idx, None, ex)

            threading.Thread(target=trabajo, daemon=True).start()

        def listo(idx, r, error):
            if not top.winfo_exists():
                return
            btn_releer.state(["!disabled"])
            if error:
                err = traducir_error(error)
                lbl_estado.config(text=f"✖ {err.titulo}: {err.texto}")
                return
            p = problemas[idx]
            p["valor"] = r["valor"] or p["valor"]
            p["alternativas"] = list(dict.fromkeys(r["alternativas"] + p["alternativas"]))
            if r["motivo"]:
                p["motivo"] = "Re-reading: " + r["motivo"]
            if actual["i"] == idx:
                escrito = var_val.get()
                mostrar(idx)
                var_val.set(escrito or r["valor"])
                ent.icursor("end")
                lbl_estado.config(text=f"Claude's re-reading: {r['valor'] or 'no clear value'}")

        def elegir_zona():
            """Abre la foto completa para marcar con el mouse dónde está el valor."""
            p = problemas[actual["i"]]
            if not fotos:
                return
            sel = tk.Toplevel(top)
            sel.title("Drag a rectangle over the value")
            sel.transient(top)
            sel.grab_set()
            fila = ttk.Frame(sel, padding=6)
            fila.pack(fill="x")
            ttk.Label(fila, text=f"Mark where it is: {p['etiqueta']}").pack(side="left")
            var_foto = tk.IntVar(value=(p["foto"] if p["foto"] is not None else 0) + 1)
            if len(fotos) > 1:
                ttk.Label(fila, text="   Photo:").pack(side="left")
                ttk.Spinbox(fila, from_=1, to=len(fotos), width=4, textvariable=var_foto,
                            command=lambda: pintar()).pack(side="left")
            cv = tk.Canvas(sel, bg="#222", highlightthickness=0, cursor="crosshair")
            cv.pack(fill="both", expand=True)
            info = {}

            def pintar():
                i = max(1, min(var_foto.get(), len(fotos))) - 1
                img = imagen(i).copy()
                img.thumbnail((min(1000, sel.winfo_screenwidth() - 100),
                               min(720, sel.winfo_screenheight() - 160)))
                info.update(i=i, w=img.width, h=img.height)
                refs["sel"] = ImageTk.PhotoImage(img)
                cv.config(width=img.width, height=img.height)
                cv.delete("all")
                cv.create_image(0, 0, anchor="nw", image=refs["sel"])

            def inicio(e):
                info["x"], info["y"] = e.x, e.y
                cv.delete("rect")

            def mover(e):
                cv.delete("rect")
                cv.create_rectangle(info["x"], info["y"], e.x, e.y, outline="red",
                                    fill="red", stipple="gray25", width=2, tags="rect")

            def fin(e):
                x0, x1 = sorted((info["x"], e.x))
                y0, y1 = sorted((info["y"], e.y))
                if x1 - x0 < 5 or y1 - y0 < 5:
                    return
                p["foto"] = info["i"]
                vista_z = (max(0, x0 / info["w"]), max(0, y0 / info["h"]),
                           min(1, x1 / info["w"]), min(1, y1 / info["h"]))
                p["zona"] = girar_zona(vista_z, (360 - giros.get(info["i"], 0)) % 360)
                p["zona_car"] = None
                sel.grab_release()
                sel.destroy()
                top.grab_set()
                encuadrar()
                ent.focus_set()

            cv.bind("<ButtonPress-1>", inicio)
            cv.bind("<B1-Motion>", mover)
            cv.bind("<ButtonRelease-1>", fin)
            pintar()

        top.update_idletasks()
        top.grab_set()
        top.focus_force()
        primero = next((k for k, q in enumerate(problemas) if q["estado"] == "pendiente"), None)
        if primero is None:
            for q in problemas:  # reabierta después de revisar todo: permite repasar
                q["estado"] = "pendiente"
            primero = 0
        mostrar(primero)

    btn_leer.config(command=leer)

    def tiene_mediciones(d):
        return any(d.get(k) for k in claves_tabla() + [f"pi_{c}" for c in COLUMNAS] + ["rot_r1min"])

    def todas_las_pruebas():
        """Datos de las pruebas que tienen mediciones (una prueba en blanco no genera PDF)."""
        guardar_prueba_actual()
        return [datos_para_pdf(pr, var_notas_claude.get())
                for pr in estado["pruebas"] if tiene_mediciones(pr["datos"])]

    def confirmar_lote(lista, accion):
        """Avisa de datos de ejemplo o de pruebas sin unidad/fecha antes de generar."""
        if any("TEST MODE" in d.get("est_notas", "") for d in lista) and not messagebox.askyesno(
                "Sample data", f"There is TEST MODE sample data.\n{accion} anyway?"):
            return False
        faltan = [f"• Test {n}: {titulo_prueba(d)}" for n, d in enumerate(lista, 1)
                  if not d.get("unidad") or not fecha_archivo(d.get("fecha", ""))]
        if faltan and not messagebox.askyesno(
                "Unit or date missing", "These tests have no unit or date, so the file "
                "name will have «XX» or «no-date»:\n\n" + "\n".join(faltan) + f"\n\n{accion} anyway?"):
            return False
        return True

    def guardar():
        lista = todas_las_pruebas()
        if not lista:
            messagebox.showinfo("No data", "There is no test with measurements to generate.")
            return
        if not confirmar_lote(lista, "Generate"):
            return
        carpeta = carpeta_pdf()
        try:
            carpeta.mkdir(parents=True, exist_ok=True)
        except OSError:
            carpeta = None
        if carpeta is None or not carpeta.is_dir():
            elegida = filedialog.askdirectory(
                title=f"«{carpeta_pdf()}» is not available: choose the folder for the PDFs",
                initialdir=str(Path.home()))
            if not elegida:
                return
            carpeta = Path(elegida)
            guardar_ajustes({"carpeta_pdf": elegida})
            lbl_carpeta.config(text=f"PDFs → {carpeta}")
        estado["carpeta_salida"] = str(carpeta)
        existentes = [Path(carpeta) / f"{nombre_protocolo(d)}.pdf" for d in lista]
        existentes = [p.name for p in existentes if p.exists()]
        if existentes and not messagebox.askyesno(
                "Replace files", "These files already exist and will be replaced:\n\n"
                + "\n".join(existentes) + "\n\nContinue?"):
            return
        try:
            rutas = generar_lote(lista, estado["plantilla"], carpeta)
        except Exception as ex:
            messagebox.showerror("Error generating PDF", str(ex))
            return
        for r in rutas:
            aviso(f"PDF saved: {r.name}")
        if messagebox.askyesno("Done", f"{len(rutas)} protocol(s) were generated in:\n{carpeta}\n\n"
                               + "\n".join(r.name for r in rutas) + "\n\nOpen the folder?"):
            abrir_carpeta(carpeta)

    def cambiar_carpeta_pdf():
        elegida = filedialog.askdirectory(title="Folder for the PDFs", initialdir=str(carpeta_pdf()))
        if elegida:
            guardar_ajustes({"carpeta_pdf": elegida})
            lbl_carpeta.config(text=f"PDFs → {elegida}")

    def abrir_carpeta(carpeta):
        try:
            if sys.platform == "win32":
                os.startfile(str(carpeta))
            else:
                import subprocess
                subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(carpeta)])
        except Exception:
            pass

    estado["prueba_clave"] = None  # resultado de la última prueba: (ok, paso, título, texto)

    def estado_clave():
        r = estado.get("prueba_clave")
        if es_modo_prueba(var_clave.get()):
            lbl_clave.config(text="API key: missing → step 1 of 4\n(now in TEST MODE: sample data)",
                             fg="#b45309")
        elif r is None:
            lbl_clave.config(text="API key: saved (not tested)", fg="#475569")
        elif r[0]:
            lbl_clave.config(text="API key: ready ✓ (4 of 4)", fg="#15803d")
        else:
            paso = f" → step {r[1]} of 4" if r[1] else ""
            lbl_clave.config(text=f"API key: {r[2]}{paso}", fg="#b91c1c")

    def guardar_clave(*_):
        k = var_clave.get().strip()
        if not k:
            var_clave.set(CLAVE_PRUEBA)
            k = CLAVE_PRUEBA
        if CLAVE_API.strip():
            lbl_clave.config(text="The key written in the program (CLAVE_API) is used", foreground="gray")
            return
        if k != estado.get("clave_guardada"):
            guardar_api_key(k)
            estado["clave_guardada"] = k
            estado["prueba_clave"] = None  # clave nueva: aún sin probar
        estado_clave()

    def abrir_asistente_clave(paso_inicial=None):
        """Asistente con 4 pasos numerados. Al probar la clave marca en qué paso está el problema."""
        import webbrowser
        if estado.get("ventana_clave") and estado["ventana_clave"].winfo_exists():
            estado["ventana_clave"].lift()
            return
        top = tk.Toplevel(raiz)
        estado["ventana_clave"] = top
        top.title("Claude API key wizard")
        top.transient(raiz)
        cuerpo = ttk.Frame(top, padding=14)
        cuerpo.pack(fill="both", expand=True)
        tk.Label(cuerpo, text="To read your photos with Claude you need an API key.\n"
                              "Follow the steps in order; the program tells you which one you are on.",
                 justify="left", font=("", 11)).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 10))
        insignias, titulos, notas = {}, {}, {}
        var_k = tk.StringVar(value="" if es_modo_prueba(var_clave.get()) else var_clave.get())
        for n, (titulo, texto, boton_txt, url) in enumerate(PASOS_CLAVE, 1):
            fila = n * 2 - 1
            insignias[n] = tk.Label(cuerpo, text=f" {n} ", font=("", 13, "bold"), fg="white", bg="#94a3b8",
                                    width=3)
            insignias[n].grid(row=fila, column=0, rowspan=2, sticky="n", padx=(0, 10), pady=4)
            titulos[n] = tk.Label(cuerpo, text=f"Step {n} of 4 · {titulo}", font=("", 11, "bold"), anchor="w")
            titulos[n].grid(row=fila, column=1, sticky="w", pady=(4, 0))
            marco = ttk.Frame(cuerpo)
            marco.grid(row=fila + 1, column=1, columnspan=2, sticky="we", pady=(0, 8))
            tk.Label(marco, text=texto, wraplength=520, justify="left", fg="#334155").pack(anchor="w")
            if url:
                ttk.Button(marco, text=f"{boton_txt} ↗", command=lambda u=url: webbrowser.open(u)).pack(anchor="w", pady=2)
            else:
                f4 = ttk.Frame(marco)
                f4.pack(anchor="w", pady=2)
                ent = tk.Entry(f4, textvariable=var_k, show="*", width=46, relief="solid", bd=1)
                ent.pack(side="left")

                def pegar():
                    try:
                        var_k.set(top.clipboard_get().strip())
                    except Exception:
                        pass
                ttk.Button(f4, text="Paste", command=pegar).pack(side="left", padx=4)
                var_v = tk.BooleanVar(value=False)
                ttk.Checkbutton(f4, text="Show", variable=var_v,
                                command=lambda: ent.config(show="" if var_v.get() else "*")).pack(side="left")
                btn_probar = ttk.Button(marco, text="Test key", command=lambda: probar())
                btn_probar.pack(anchor="w", pady=(4, 0))
            notas[n] = tk.Label(marco, text="", wraplength=520, justify="left", font=("", 10, "bold"))
            notas[n].pack(anchor="w")
        resultado = tk.Label(cuerpo, text="", font=("", 11, "bold"), wraplength=560, justify="left")
        resultado.grid(row=10, column=0, columnspan=3, sticky="w", pady=(6, 0))
        pie = ttk.Frame(cuerpo)
        pie.grid(row=11, column=0, columnspan=3, sticky="we", pady=(10, 0))
        ttk.Button(pie, text="Use TEST MODE (no key)", command=lambda: usar_prueba()).pack(side="left")
        ttk.Button(pie, text="Close", command=top.destroy).pack(side="right")

        def pintar(ok=None, paso=None, titulo="", texto=""):
            for n in insignias:
                if ok:
                    color, simbolo, nota = "#16a34a", "✓", ""
                elif paso and n < paso:
                    color, simbolo, nota = "#16a34a", "✓", ""
                elif paso and n == paso:
                    color, simbolo, nota = "#dc2626", "!", f"← You are here: {titulo}. {texto}"
                else:
                    color, simbolo, nota = "#94a3b8", str(n), ""
                insignias[n].config(bg=color, text=f" {simbolo} ")
                notas[n].config(text=nota, fg="#b91c1c")
            if ok:
                resultado.config(text="✓ All set: step 4 of 4 complete. You can now read your photos.", fg="#15803d")
            elif titulo:
                resultado.config(text=(f"Step {paso} of 4 – " if paso else "") + f"{titulo}: {texto}", fg="#b91c1c")
            else:
                resultado.config(text="")

        def probar():
            k = var_k.get().strip()
            btn_probar.state(["disabled"])
            resultado.config(text="Testing the key…", fg="#475569")

            def trabajo():
                r = probar_clave(k)
                en_ventana(listo, k, r)
            threading.Thread(target=trabajo, daemon=True).start()

        def listo(k, r):
            if not top.winfo_exists():
                return
            btn_probar.state(["!disabled"])
            ok, paso, titulo, texto = r
            if k and not es_modo_prueba(k) and k.startswith("sk-ant-"):
                var_clave.set(k)  # se guarda aunque falle (p. ej. solo falta saldo)
                guardar_clave()
            estado["prueba_clave"] = r
            estado_clave()
            pintar(ok, paso, titulo, texto)
            aviso(f"API key: {titulo}" + (f" (step {paso} of 4)" if paso else "") + ".")

        def usar_prueba():
            var_clave.set(CLAVE_PRUEBA)
            var_modo.set(MODOS[1])  # así «Leer» carga los datos de ejemplo sin volver a preguntar
            guardar_clave()
            estado["prueba_clave"] = None
            estado_clave()
            top.destroy()

        previo = estado.get("prueba_clave")
        if paso_inicial:
            pintar(False, paso_inicial, *PASO_TEXTO.get(paso_inicial, ("", "")))
        elif previo:
            pintar(*previo)
        elif es_modo_prueba(var_clave.get()):
            pintar(False, 1, "Start here", "No key is set up yet.")
        else:
            pintar()

    PASO_TEXTO = {1: ("No key", "Follow steps 1 to 4."),
                  2: ("No credit", "Add credits and test again."),
                  3: ("Key not valid", "Create a new key and paste it in step 4.")}

    estado["clave_guardada"] = var_clave.get()
    var_clave.trace_add("write", lambda *_: raiz.after(800, guardar_clave))  # guarda al escribir/pegar
    estado_clave()

    def revisar_campo_unidad():
        nombres = campos_unidad(estado["plantilla"])
        if nombres:
            lbl_campo_unidad.config(text="Written to the field: " + ", ".join(f"«{n}»" for n in nombres),
                                    foreground="gray")
        else:
            lbl_campo_unidad.config(text="⚠ The template has no field for the unit; "
                                         "it will not be written in the PDF.", foreground="#b45309")
        return nombres

    # ------------------------------------------------------------------
    # Enviar resultados por correo
    # ------------------------------------------------------------------
    def abrir_envio():
        import tempfile
        lista = todas_las_pruebas()
        if not confirmar_lote(lista, "Send"):
            return
        carpeta = Path(tempfile.mkdtemp(prefix="protocolo_correo_"))
        try:
            pdfs = generar_lote(lista, estado["plantilla"], carpeta)
        except Exception as ex:
            messagebox.showerror("Error generating PDF", str(ex))
            return
        pdf = pdfs[0]
        cfg = cargar_config_correo()

        top = tk.Toplevel(raiz)
        top.title("Send results by email")
        top.transient(raiz)
        top.grab_set()
        f = ttk.Frame(top, padding=12)
        f.pack(fill="both", expand=True)
        f.columnconfigure(1, weight=1)

        var_para = tk.StringVar(value=cfg.get("para") or CORREO_DESTINO)
        var_cc = tk.StringVar(value=cfg.get("cc", ""))
        unidades = sorted({x["unidad"] for x in lista if x.get("unidad")})
        fechas = sorted({fecha_archivo(x.get("fecha", "")) for x in lista if fecha_archivo(x.get("fecha", ""))})
        u = (" – Unit " if len(unidades) == 1 else " – Units ") + ", ".join(unidades) if unidades else ""
        var_asunto = tk.StringVar(value=f"Insulation resistance protocol{u} – "
                                        f"{', '.join(fechas) or date.today().strftime('%d-%m-%Y')}")
        fila = 0
        historial = recordar_correos(dict(cfg), cfg.get("para", ""), cfg.get("cc", ""))["historial"]
        for etiqueta, var in (("To:", var_para), ("CC:", var_cc), ("Subject:", var_asunto)):
            ttk.Label(f, text=etiqueta).grid(row=fila, column=0, sticky="w", pady=2)
            if var is var_asunto:
                ttk.Entry(f, textvariable=var, width=60).grid(row=fila, column=1, sticky="we", pady=2)
            else:
                # lista con los correos usados antes; se pueden poner varios separados por «;»
                cmb = ttk.Combobox(f, textvariable=var, values=historial, width=58)
                cmb.grid(row=fila, column=1, sticky="we", pady=2)
            fila += 1
        ttk.Label(f, text="Several addresses: separate them with «;». The ones you use are remembered.",
                  foreground="gray").grid(row=fila, column=1, sticky="w")
        fila += 1
        ttk.Label(f, text="Message:").grid(row=fila, column=0, sticky="nw", pady=2)
        txt = tk.Text(f, width=72, height=16, font=("Consolas", 9), wrap="none")
        txt.grid(row=fila, column=1, sticky="nsew", pady=2)
        separador = "\n\n" + "-" * 60 + "\n\n"
        txt.insert("1.0", separador.join(resumen_resultados(x) for x in lista)
                   .replace("The protocol is attached as PDF.", "").rstrip()
                   + f"\n\n{len(pdfs)} protocol(s) attached as PDF.")
        f.rowconfigure(fila, weight=1)
        fila += 1

        # Adjuntos
        adj = ttk.LabelFrame(f, text="Attachments", padding=6)
        adj.grid(row=fila, column=0, columnspan=2, sticky="we", pady=(8, 2))
        fila += 1
        vars_pdf = {}
        for p_ in pdfs:
            vars_pdf[p_] = tk.BooleanVar(value=True)
            ttk.Checkbutton(adj, text=p_.name, variable=vars_pdf[p_]).pack(anchor="w")
        var_json = tk.BooleanVar(value=False)
        var_fotos = tk.BooleanVar(value=bool(estado.get("fotos")))
        ttk.Checkbutton(adj, text=f"Photos of the notes ({len(estado.get('fotos', []))})",
                        variable=var_fotos).pack(anchor="w")

        # Forma de envío
        met = ttk.LabelFrame(f, text="How to send it?", padding=6)
        met.grid(row=fila, column=0, columnspan=2, sticky="we", pady=(6, 2))
        fila += 1
        hay_outlook = outlook_disponible()
        metodo = cfg.get("metodo", "smtp")
        if metodo.startswith("outlook") and not hay_outlook:
            metodo = "smtp"
        var_met = tk.StringVar(value=metodo)
        ttk.Radiobutton(met, text="Direct sending (Gmail or another SMTP server)", value="smtp",
                        variable=var_met, command=lambda: ver_smtp()).pack(anchor="w")
        rb_out = ttk.Radiobutton(met, text="Open it in Outlook to review and send it", value="outlook",
                                 variable=var_met, command=lambda: ver_smtp())
        rb_out.pack(anchor="w")
        if not hay_outlook:
            rb_out.state(["disabled"])
        rb_out_env = ttk.Radiobutton(met, text="Send automatically with my Outlook (without opening it)",
                                     value="outlook_enviar", variable=var_met, command=lambda: ver_smtp())
        rb_out_env.pack(anchor="w")
        if not hay_outlook:
            rb_out_env.state(["disabled"])
        ttk.Radiobutton(met, text="Open my email program (attach the PDF by hand)", value="mailto",
                        variable=var_met, command=lambda: ver_smtp()).pack(anchor="w")

        # Datos SMTP (se recuerdan)
        smtp = ttk.LabelFrame(f, text="Sending account", padding=6)
        smtp_fila = fila
        fila += 1
        smtp.columnconfigure(1, weight=1)
        var_rem = tk.StringVar(value=cfg.get("remitente", ""))
        var_pwd = tk.StringVar(value=cfg.get("contrasena", ""))
        var_srv = tk.StringVar(value=cfg.get("servidor", "smtp.gmail.com"))
        var_pto = tk.StringVar(value=str(cfg.get("puerto", "587")))
        var_rec = tk.BooleanVar(value=bool(cfg.get("recordar", True)))
        for r_, (et, var, kw) in enumerate((("Your email:", var_rem, {}),
                                            ("App password:", var_pwd, {"show": "*"}),
                                            ("Server:", var_srv, {}), ("Port:", var_pto, {}))):
            ttk.Label(smtp, text=et).grid(row=r_, column=0, sticky="w", pady=1)
            ttk.Entry(smtp, textvariable=var, width=40, **kw).grid(row=r_, column=1, sticky="we", pady=1)
        ttk.Checkbutton(smtp, text="Remember on this computer", variable=var_rec).grid(
            row=4, column=1, sticky="w")
        ttk.Label(smtp, text="Gmail: use an app password (Google Account → Security → "
                             "2-Step Verification → App passwords), not your normal password.",
                  foreground="gray", wraplength=520, justify="left").grid(row=5, column=0, columnspan=2,
                                                                       sticky="w", pady=(4, 0))

        def ver_smtp():
            if var_met.get() == "smtp":
                smtp.grid(row=smtp_fila, column=0, columnspan=2, sticky="we", pady=(6, 2))
            else:
                smtp.grid_remove()
            btn_env.config(text={"smtp": "Send", "outlook": "Open in Outlook",
                                 "outlook_enviar": "Send with Outlook",
                                 "mailto": "Open email"}[var_met.get()])

        pie = ttk.Frame(f)
        pie.grid(row=fila, column=0, columnspan=2, sticky="we", pady=(10, 0))
        lbl_env = ttk.Label(pie, text="", foreground="gray")
        lbl_env.pack(side="left")
        ttk.Button(pie, text="Cancel", command=top.destroy).pack(side="right")

        def diagnostico():
            lbl_env.config(text="Checking email options…")

            def trabajo():
                t = diagnostico_correo()
                en_ventana(mostrar_diag, t)
            threading.Thread(target=trabajo, daemon=True).start()

        def mostrar_diag(t):
            if not top.winfo_exists():
                return
            lbl_env.config(text="")
            raiz.clipboard_clear()
            raiz.clipboard_append(t)
            messagebox.showinfo("Email diagnostics", t + "\n\n(Copied to the clipboard: you can paste it "
                                "to ask for help. It was also saved in errores.log.)", parent=top)
        ttk.Button(pie, text="Email diagnostics", command=diagnostico).pack(side="left", padx=(0, 8))
        btn_env = ttk.Button(pie, text="Send", command=lambda: enviar())
        btn_env.pack(side="right", padx=6)
        ver_smtp()

        def adjuntos():
            archivos = [p_ for p_ in pdfs if vars_pdf[p_].get()]
            if var_json.get():
                archivos += [p_.with_suffix(".json") for p_ in pdfs if p_.with_suffix(".json").exists()]
            if var_fotos.get() and estado.get("fotos"):
                archivos += preparar_fotos_para_correo(estado["fotos"], tempfile.mkdtemp(prefix="notas_"))
            return archivos

        def enviar():
            para = var_para.get().strip()
            if "@" not in para:
                messagebox.showwarning("Recipient missing", "Type an email address in «To».", parent=top)
                return
            nuevo = dict(cfg, para=para, cc=var_cc.get().strip(), metodo=var_met.get(),
                         remitente=var_rem.get().strip(), contrasena=var_pwd.get().strip(),
                         servidor=var_srv.get().strip() or "smtp.gmail.com",
                         puerto=var_pto.get().strip() or "587", recordar=var_rec.get())
            recordar_correos(nuevo, para, nuevo["cc"])
            guardar_config_correo(nuevo)
            asunto, cuerpo = var_asunto.get().strip(), txt.get("1.0", "end").strip()
            try:
                if nuevo["metodo"] == "outlook_enviar":
                    lbl_env.config(text="Sending with Outlook…")
                    top.update_idletasks()
                    preparar_en_outlook(para, nuevo["cc"], asunto, cuerpo, adjuntos(), enviar=True)
                    registrar_envio(f"Sent with Outlook to {para}")
                    messagebox.showinfo("Sent with Outlook ✓",
                                        f"Outlook sent the email to:\n{para}\n\nIt stays in Outlook's «Sent Items» "
                                        "(if Outlook is closed, it may stay in the «Outbox» "
                                        "until you open it). If Outlook shows a security warning about a "
                                        "program trying to send email, click «Allow».", parent=top)
                    aviso(f"✉ Sent with Outlook to {para}.")
                    top.destroy()
                    return
                if nuevo["metodo"] == "outlook":
                    top.grab_release()
                    como, eml = preparar_en_outlook(para, nuevo["cc"], asunto, cuerpo, adjuntos())
                    if como == "outlook":
                        registrar_envio(f"Outlook opened for {para}")
                        messagebox.showinfo("Email ready in Outlook",
                                            "The email opened in Outlook with the PDFs attached.\n"
                                            "Review it and click «Send» in Outlook.\n\n(If you do not see it, "
                                            "look for it in the taskbar: sometimes it stays behind this "
                                            "window.)", parent=top)
                        aviso("Email opened in Outlook with the PDFs attached: click Send in Outlook.")
                    else:
                        messagebox.showinfo(
                            "Email draft opened",
                            "Outlook did not allow the program to open it directly (this happens with the "
                            "«new Outlook» for Windows), so a draft with recipient, "
                            "subject, text and the PDFs attached was opened in your email program.\n\n"
                            "Review it and click «Send». If it opens as a read-only message, use "
                            "«Forward» and type the recipient.\n\n"
                            f"The draft is in:\n{eml}", parent=top)
                        aviso(f"Email draft opened with the PDFs attached ({eml}).")
                    top.destroy()
                    return
                if nuevo["metodo"] == "mailto":
                    raiz.clipboard_clear()
                    raiz.clipboard_append(cuerpo)
                    recortado = abrir_cliente_correo(para, nuevo["cc"], asunto, cuerpo, pdf.parent)
                    registrar_envio(f"mailto opened for {para} (text shortened: {recortado})")
                    messagebox.showinfo(
                        "Email opened",
                        "A new email opened in your email program, plus the folder with the PDFs.\n\n"
                        "1. Drag the PDFs from the folder into the email (this method cannot attach them by itself).\n"
                        + ("2. The summary was too long to open directly: paste it into the body with Ctrl+V "
                           "(it is already copied).\n3. Click Send in your email program." if recortado else
                           "2. Click Send in your email program.")
                        + "\n\nIf no email opened, use «Direct sending (Gmail…)».", parent=top)
                    aviso(f"Email opened in your email program. Attach the PDFs from: {pdf.parent}")
                    top.destroy()
                    return
            except Exception as ex:
                titulo, texto = (ex.titulo, ex.texto) if isinstance(ex, ErrorLectura) \
                    else ("Could not open the email", str(ex))
                registrar_envio(f"{nuevo['metodo']} failed: {titulo} - {texto}")
                lbl_env.config(text="✖ " + titulo)
                if nuevo["metodo"].startswith("outlook") and not isinstance(ex, ErrorLectura):
                    texto += ("\n\nIf you use the «new Outlook» for Windows, it does not allow other programs "
                              "to open it: use «Direct sending (Gmail…)».")
                messagebox.showerror(titulo, texto, parent=top)
                return
            if not nuevo["remitente"] or not nuevo["contrasena"]:
                messagebox.showwarning("Account missing", "Type your email and the app password.",
                                       parent=top)
                return
            btn_env.state(["disabled"])
            lbl_env.config(text="Sending…")

            def trabajo():
                try:
                    enviar_correo_smtp(nuevo, para, nuevo["cc"], asunto, cuerpo, adjuntos())
                    en_ventana(enviado, None)
                except Exception as ex:
                    en_ventana(enviado, ex)

            threading.Thread(target=trabajo, daemon=True).start()

        def enviado(error):
            if not top.winfo_exists():
                return
            btn_env.state(["!disabled"])
            para = var_para.get().strip()
            if error:
                titulo, texto = (error.titulo, error.texto) if isinstance(error, ErrorLectura) \
                    else ("Could not send the email", str(error))
                lbl_env.config(text="✖ " + titulo)
                registrar_envio(f"SMTP failed ({var_srv.get()}:{var_pto.get()}, {var_rem.get()}): {titulo} - {texto}")
                messagebox.showerror(titulo, texto, parent=top)
                return
            remitente = var_rem.get().strip()
            registrar_envio(f"SMTP sent from {remitente} to {para}")
            a_si_mismo = remitente.lower() in [x.strip().lower() for x in para.replace(";", ",").split(",")]
            aviso(f"✉ Results sent to {para}.")
            messagebox.showinfo("Sent ✓", f"The email server accepted the delivery to:\n{para}"
                                + ("\n\nSince you sent it to yourself, Gmail usually shows it only in the "
                                   "«Sent» folder (not in Inbox)." if a_si_mismo else
                                   "\n\nIf it does not appear in a few minutes, check the Spam folder."),
                                parent=top)
            top.destroy()

    def cambiar_plantilla():
        r = filedialog.askopenfilename(title="PDF template", filetypes=[("PDF", "*.pdf")])
        if r:
            estado["plantilla"] = Path(r)
            lbl_plant.config(text=f"Template: {Path(r).name}")
            base = datos_vacios(Path(r))
            aplicar({k: base[k] for k in ("kennwort", "planta", "tipo", "orden")})
            if base.get("unidad") and not vars_["unidad"].get():
                vars_["unidad"].set(base["unidad"])
            revisar_campo_unidad()

    revisar_campo_unidad()

    # limpieza semanal (viernes): copias de fotos y temporales de la semana pasada
    try:
        borrados = limpieza_semanal_windows()
        if borrados:
            aviso(f"Weekly cleanup (Friday): {borrados} old photo copies/temporary files deleted. "
                  "Your original photos and the generated PDFs were not touched.")
    except Exception as ex:
        registrar_envio(f"limpieza semanal falló: {ex}")

    # ---- actualizaciones (GitHub Releases) ----
    def revisar_actualizacion(manual=False):
        if "/" not in REPO_GITHUB:
            if manual:
                messagebox.showinfo("Updates", "This copy was built on this PC, so it does not check for updates.\n"
                                    "Download ProtocoloAislamiento.exe from the GitHub «Releases» page to get them.")
            return
        resultado = []

        def buscar():
            try:
                resultado.append(("ok", buscar_actualizacion()))
            except Exception as ex:
                resultado.append(("error", ex))
        threading.Thread(target=buscar, daemon=True).start()

        def esperar():
            if not resultado:
                raiz.after(300, esperar)
                return
            tipo, valor = resultado[0]
            if tipo == "error":
                if manual:
                    messagebox.showwarning("Updates", f"Could not reach GitHub:\n{valor}")
                return
            if not valor:
                if manual:
                    messagebox.showinfo("Updates", f"You already have the latest version (v{VERSION}).")
                return
            ofrecer_actualizacion(*valor)
        raiz.after(300, esperar)

    def ofrecer_actualizacion(version, url, notas):
        texto = f"Version {version} is available (you have {VERSION})."
        if notas.strip():
            texto += "\n\nChanges:\n" + notas.strip()[:900]
        if not getattr(sys, "frozen", False):
            messagebox.showinfo("Update available", texto + "\n\nDownload it from the GitHub «Releases» page.")
            return
        if not messagebox.askyesno("Update available", texto + "\n\nDownload and install it now? "
                                   "The app will close and open again in the new version."):
            return
        ven = tk.Toplevel(raiz)
        ven.title("Updating…")
        ven.transient(raiz)
        ttk.Label(ven, text=f"Downloading v{version}…", padding=12).pack()
        barra = ttk.Progressbar(ven, length=300, maximum=1.0)
        barra.pack(padx=12, pady=(0, 12))
        fin = []

        def descargar():
            try:
                instalar_actualizacion_windows(url, progreso=lambda f: fin.append(("p", f)))
                fin.append(("ok", None))
            except Exception as ex:
                fin.append(("error", ex))
        threading.Thread(target=descargar, daemon=True).start()

        def mirar():
            while fin and fin[0][0] == "p":
                barra["value"] = fin.pop(0)[1]
            if not fin:
                raiz.after(200, mirar)
                return
            tipo, valor = fin.pop(0)
            if tipo == "error":
                ven.destroy()
                messagebox.showerror("Update", f"Could not download the update:\n{valor}")
                return
            raiz.destroy()   # el .bat reemplaza el .exe y lo vuelve a abrir
        raiz.after(200, mirar)

    raiz.after(2500, revisar_actualizacion)   # en silencio al abrir
    raiz.mainloop()


# ----------------------------------------------------------------------------
# Línea de comandos
# ----------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("fotos", nargs="*", help="Photos of the notes (if omitted, the window opens)")
    ap.add_argument("-o", "--salida", default=".", help="Folder to save the PDFs")
    ap.add_argument("-p", "--plantilla", default=str(PLANTILLA_DEFECTO), help="PDF template")
    ap.add_argument("--sin-verificar", action="store_true",
                    help="No second verification reading (cheaper, less safe)")
    ap.add_argument("--json", nargs="*", help="Use values from JSON saved by the program instead of photos")
    a = ap.parse_args()
    plantilla = Path(a.plantilla)
    if not plantilla.exists():
        sys.exit(f"Template not found: {plantilla}")

    if not a.fotos and not a.json:
        abrir_ventana(plantilla)
        return

    base = datos_vacios(plantilla)
    fijos = {k for k, _ in CAMPOS_ENCABEZADO}
    lista = []
    if a.json:
        for archivo in a.json:
            d = dict(base)
            d.update(json.loads(Path(archivo).read_text(encoding="utf-8")))
            lista.append(d)
    else:
        pruebas, avisos = leer_lote(a.fotos, progreso=lambda f, t: None, doble=not a.sin_verificar)
        for x in avisos:
            print("ERROR:", x)
        for pr in pruebas:
            d = dict(base)
            d.update({k: v for k, v in pr["datos"].items() if v or k not in fijos})
            print(f"\n== {titulo_prueba(d)}  ({len(pr['fotos'])} photo/s: "
                  f"{', '.join(Path(f).name for f in pr['fotos'])})")
            print("SELF-EVALUATION:", resumen_evaluacion(pr))
            if pr["general"]:
                print("NOTICE:", pr["general"])
            for p in pr["problemas"]:
                print(f"Doubt: {p['etiqueta']}: {p['motivo']} (suggested: {p['valor'] or '—'})")
            for k, texto in pr["estimados"].items():
                print(f"Estimated: {ETIQUETAS.get(k, k)}: {texto}")
            lista.append(d)
    for ruta in generar_lote(lista, plantilla, a.salida):
        print("PDF saved:", ruta)


if __name__ == "__main__":
    main()
