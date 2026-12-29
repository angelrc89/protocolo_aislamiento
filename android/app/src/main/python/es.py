"""Traducción al español de los textos que el núcleo (llenar_protocolo.py, en inglés para la
versión de Windows) devuelve a la app de Android: etiquetas, avisos, motivos de duda, autoevaluación
y resumen del correo. Se aplica solo a lo que se muestra; los datos y el PDF no cambian."""
import re

# (patrón, reemplazo) — en orden: primero las frases largas, al final las palabras sueltas.
_REGLAS = [
    # --- avisos de lectura
    (r"I only found (\d+) values of the stator table in this test\. Check that the photo shows the whole table, "
     r"straight on and with good light\.",
     r"Solo encontré \1 valores de la tabla del estator en esta prueba. Revisa que la foto muestre la tabla "
     r"completa, de frente y con buena luz."),
    (r"I only found (\d+) values of the stator table\. Check that the photo shows the whole table, straight on, "
     r"with good light and no glare\.",
     r"Solo encontré \1 valores de la tabla del estator. Revisa que la foto muestre la tabla completa, de frente, "
     r"con buena luz y sin reflejos."),
    (r"The file «(.*?)» says U(\w+), but on the sheet U(\w+) was read\. The one in the file name is used; "
     r"correct it if that is wrong\.",
     r"El archivo «\1» dice U\2, pero en la hoja se leyó U\3. Se usa la del nombre del archivo; corrígela si no es así."),
    (r"Two photos of this test have different values: (.*?) and (.*?)\. Which one is correct\?",
     r"Dos fotos de esta prueba tienen valores distintos: \1 y \2. ¿Cuál es el correcto?"),
    (r"Reading not found", "No encontré la lectura"),
    (r"I did not find a valid JSON block in what you pasted\. Copy the whole response from Claude "
     r"\(the block that starts with ```json\)\.",
     "No encontré un bloque JSON válido en lo que pegaste. Copia la respuesta completa de Claude "
     "(el bloque que empieza con ```json)."),
    (r"I do not understand «(.*?)»\. Type a number, e\.g\. 2\.22 \(GΩ\) or 805M \(MΩ\)\.",
     r"No entiendo «\1». Escribe un número, p. ej. 2.22 (GΩ) u 805M (MΩ)."),
    # --- coherencia
    (r"Drops relative to (\S+) \((.*?) → (.*?) MΩ\) in (.*?); resistance normally rises with time\.",
     r"Baja respecto a \1 (\2 → \3 MΩ) en \4; la resistencia normalmente sube con el tiempo."),
    (r"Out of the trend of (.*?): expected ≈ (.*?) MΩ and (.*?) MΩ was read\.",
     r"Se sale de la tendencia de \1: se esperaba ≈ \2 MΩ y se leyó \3 MΩ."),
    (r"The written IP \((.*?)\) does not match R10/R1 = (.*?) = (.*?)\. Check the IP or the 1 and 10 min values of (.*?)\.",
     r"El IP escrito (\1) no cuadra con R10/R1 = \2 = \3. Revisa el IP o los valores de 1 y 10 min de \4."),
    (r"The written IP \((.*?)\) does not match R10/R1 \((.*?)\) in (.*?): check the value at (.*?)\.",
     r"El IP escrito (\1) no cuadra con R10/R1 (\2) en \3: revisa el valor de \4."),
    (r"The total winding \((.*?) MΩ\) is higher than one phase \((.*?) MΩ\) at (\S+); it is normally lower\.",
     r"El devanado total (\1 MΩ) es mayor que una fase (\2 MΩ) a \3; normalmente es menor."),
    (r"Value out of range \((.*?)\)\.", r"Valor fuera de rango (\1)."),
    (r"Unusual test voltage \((.*?)\)\.", r"Voltaje de prueba poco común (\1)."),
    (r"Unlikely date \((.*?)\)\.", r"Fecha poco probable (\1)."),
    (r"Consistency check: ", "Revisión de coherencia: "),
    (r"Two independent readings do not match: (.*?) and (.*?)\. (.*?) was kept because it fits the curve "
     r"and the IP; confirm it in the photo\.",
     r"Dos lecturas independientes no coinciden: \1 y \2. Se dejó \3 porque cuadra con la curva y con el IP; "
     r"confírmalo en la foto."),
    (r"Only the second reading found this value \((.*?)\); confirm it in the photo\.",
     r"Solo la segunda lectura encontró este valor (\1); confírmalo en la foto."),
    (r"Two independent readings do not match: (.*?) and (.*?)\.", r"Dos lecturas independientes no coinciden: \1 y \2."),
    (r"\bempty\b", "vacío"),
    # --- valores estimados y faltantes
    (r"Not written in the notes: the ambient temperature of the stator was used \((.*?) °C\)\.",
     r"No está escrita en las notas: se usó la temperatura ambiente del estator (\1 °C)."),
    (r"Not written in the notes: the ambient temperature of the (stator|rotor) was used \((.*?) °C\) rounded down = (.*?) °C\.",
     lambda m: f"No está escrita en las notas: se usó la temperatura ambiente del "
               f"{'estator' if m.group(1) == 'stator' else 'rotor'} ({m.group(2)} °C) redondeada hacia abajo = {m.group(3)} °C."),
    (r"Not written in the notes: the relative humidity of the stator was used \((.*?) %\)\.",
     r"No está escrita en las notas: se usó la humedad relativa del estator (\1 %)."),
    (r"I did not find the test date in the notes\. Type it as dd/mm/yyyy \(the camera date does not count\)\.",
     "No encontré la fecha de la prueba en las notas. Escríbela como dd/mm/aaaa (la fecha de la cámara no cuenta)."),
    (r"I did not find the unit number in the notes\. Type 10, 11 or 12\.",
     "No encontré el número de unidad en las notas. Escribe 10, 11 o 12."),
    (r"I did not find the polarization index \(IP/PI\) of this column\.",
     "No encontré el índice de polarización (IP/PI) de esta columna."),
    (r"I did not find this value in the notes, although the rest of that time is there\. Look for it in the photo\.",
     "No encontré este valor en las notas, aunque el resto de ese tiempo sí está. Búscalo en la foto."),
    (r"\(it is not known where in the photo it is: the whole photo is shown\)",
     "(no se sabe en qué parte de la foto está: se muestra completa)"),
    (r"⚠ This photo does not look like this page: use «Fix photo pages»\.",
     "⚠ Esta foto no parece ser esta página: usa ⋮ → «Corregir páginas de las fotos»."),
    # --- autoevaluación
    (r": SAMPLE DATA \(no photo was read\)\.", ": DATOS DE EJEMPLO (no se leyó ninguna foto)."),
    (r": reliability (\d+) % — (\d+) of (\d+) values confirmed", r": confiabilidad \1 % — \2 de \3 valores confirmados"),
    (r" by double reading", " por doble lectura"),
    (r" \(no double reading\)", " (sin doble lectura)"),
    (r"(\d+) do not match between readings \(", r"\1 no coinciden entre lecturas ("),
    (r"(\d+) out of trend or inconsistent \(", r"\1 fuera de tendencia o incoherentes ("),
    # --- resumen del correo
    (r"Insulation resistance protocol – Generator", "Protocolo de resistencia de aislamiento – Generador"),
    (r"Unit: ", "Unidad: "),
    (r"Test date: ", "Fecha de prueba: "),
    (r"Project: ", "Proyecto: "),
    (r"STATOR \(", "ESTATOR ("),
    (r"Ambient temp\.: ", "Temp. ambiente: "),
    (r"Humidity: ", "Humedad: "),
    (r"Winding temp\.: ", "Temp. devanado: "),
    (r"R at 1 min / 10 min \(MΩ\) and polarization index:", "R a 1 min / 10 min (MΩ) e índice de polarización:"),
    (r"Insulation resistance: ", "Resistencia de aislamiento: "),
    (r"The protocol is attached as PDF\.", "Se adjunta el protocolo en PDF."),
    # --- etiquetas de campos
    (r"Test date \(dd/mm/yyyy\)", "Fecha de la prueba (dd/mm/aaaa)"),
    (r"Unit number \(10, 11 or 12\)", "Número de unidad (10, 11 o 12)"),
    (r"Unit number", "Número de unidad"),
    (r"Total winding \(ΦABC vs ground\)", "Devanado total (ΦABC vs tierra)"),
    (r"Total winding", "Devanado total"),
    (r"total winding", "devanado total"),
    (r"Polarization index", "Índice de polarización"),
    (r"Stator conditions", "Condiciones del estator"),
    (r"Stator table", "Tabla del estator"),
    (r"Thermo-hygrometer", "Termohigrómetro"),
    (r"Ambient temperature", "Temperatura ambiente"),
    (r"ambient temperature", "temperatura ambiente"),
    (r"Relative humidity", "Humedad relativa"),
    (r"relative humidity", "humedad relativa"),
    (r"Dew point", "Punto de rocío"),
    (r"dew point", "punto de rocío"),
    (r"Test voltage", "Voltaje de prueba"),
    (r"test voltage", "voltaje de prueba"),
    (r"Winding temperature", "Temperatura del devanado"),
    (r"winding temperature", "temperatura del devanado"),
    (r"Resistance at 1 min", "Resistencia a 1 min"),
    (r"resistance at 1 min", "resistencia a 1 min"),
    (r"\bRemarks\b", "Observaciones"),
    (r"– Brand\b", "– Marca"),
    (r"– Type\b", "– Tipo"),
    (r"– Serial\b", "– Serie"),
    (r"\bStator\b", "Estator"),
    (r"\bstator\b", "estator"),
    (r"\bPhase\b", "Fase"),
    (r"\bphase\b", "fase"),
    (r"\bHeader\b", "Encabezado"),
    (r"\bInstruments\b", "Instrumentos"),
    (r"\bUnit (\S+) · ", r"Unidad \1 · "),
    (r"\bUnit\b", "Unidad"),
    (r"\bDate\b", "Fecha"),
    (r"\bno date\b", "sin fecha"),
    (r"\bNote\b", "Nota"),
    (r"\bat (\d\d:\d\d)\b", r"a \1"),
]
_COMPILADAS = [(re.compile(p), r) for p, r in _REGLAS]


def es(texto):
    if not texto or not isinstance(texto, str):
        return texto
    for p, r in _COMPILADAS:
        texto = p.sub(r, texto)
    return texto
