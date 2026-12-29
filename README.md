# Protocolo de resistencia de aislamiento – proyecto Android

La app de Android usa **el mismo** `llenar_protocolo.py` que la app de Windows (corre dentro del
teléfono con Chaquopy). Por eso la lectura de la respuesta de Claude, la asignación de hojas
(1 protocolo del estator, 2 resultados a 10 min, 3 protocolo del rotor), el enderezado de las fotos,
la revisión de coherencia y el PDF son iguales en las dos. La app de Android se puede usar en
**español o inglés** (botón «ES | en» arriba a la derecha, o el menú ⋮); recuerda la última
selección. La de Windows sigue en inglés. El número de versión es `VERSION` en `llenar_protocolo.py`.

```
llenar_protocolo.py   núcleo + app de Windows (compartido)
plantilla.pdf         plantilla del protocolo (compartida)
build_exe.bat         genera el .exe de Windows (no se usa para Android)
android/              la app de Android (Kotlin + Jetpack Compose)
```

## Pantallas de la app

1. **Inicio** – cuatro tarjetas, de arriba abajo:
   - *1. Fotos de las hojas*: «Tomar foto» / «De la galería». En cualquier orden y posición;
     después de leerlas se enderezan y se nombran U11_test1 / _test2 / _test3.
   - *2. Leer con Claude (gratis)*: «Enviar N foto(s) a Claude» abre la app de Claude con todas las
     fotos (derechas, cada una con su franja «PHOTO n of N») y las instrucciones. Toca **Copiar**
     debajo de la respuesta de Claude y regresa: la app la toma sola (o «Pegar la respuesta de
     Claude»). Antes de cargar los valores muestra la autoevaluación.
   - *3. Pruebas*: una tarjeta por unidad (confiabilidad %, valores por revisar en rojo).
     Debajo, la **vista previa**: ◀ ▶ recorren las fotos de la prueba (en orden de página) o las
     páginas de su PDF; el botón «Ver PDF» / «Ver foto» cambia entre las dos. Si hay varias
     unidades, se elige cuál con los botones U10 / U11 / U12. «Abrir completo» la abre en otra app.
   - *4. PDF y correo*: «Generar PDF» (también quedan en Descargas/Protocolos), «Abrir»,
     «Enviar por correo / compartir» (marca qué PDF se envían; 🗑 los quita de la lista). Los correos usados quedan guardados (botones para elegirlos;
     varios se separan con «;»).
   - **⋮ o mantener presionado** una foto: ver, girar 90°, cambiar nombre (unidad / página), eliminar.
     Una prueba: abrir / editar, cambiar unidad, generar solo ese PDF, eliminar.
     Un PDF: abrir, enviar solo ese, editar su prueba, volver a generar, quitar de la lista.
     La vista previa también tiene ⋮ con las opciones de la foto o del PDF que se está viendo.
   - La unidad puede ser cualquier número (01, 02, 10, 21, 35…): se lee de la hoja.
   - **Cada viernes** (al abrir la app) se borran fotos, pruebas y PDF de la semana anterior para
     empezar de cero; las copias en Descargas/Protocolos se conservan.
2. **Prueba** – arriba la foto (la parte de la hoja de la casilla que tocas; se amplía con dos
   dedos) y las pestañas *Condiciones y rotor* · *Tabla del estator* · *Encabezado*.
   Rojo = dudoso, verde = corregido o aceptado, amarillo = estimado. Botón «Calcular PI (R10/R1)»
   debajo de la fila de PI. Menú: corregir páginas de las fotos, quitar prueba.
3. **Revisar valores dudosos** (al terminar, la app regresa sola a «PDF y correo»). Las dudas
   cuyo valor cuadra con la curva y el IP se aceptan solas (verde); las que quedan se pueden
   aceptar todas de una vez con «✓ Aceptar los restantes como están». – uno por uno: el recorte de la foto, el motivo, las sugerencias de
   Claude como botones, la casilla del valor, «Dejar vacío» / «Confirmar ✓» / «Saltar».

## Generar el APK con Android Studio (Windows)

1. Instala **Android Studio** (gratis) desde https://developer.android.com/studio y ábrelo una vez
   (acepta la configuración por defecto; descarga el SDK de Android).
2. Instala **Python 3.11** para Windows (64-bit): la última versión con instalador es la **3.11.9**,
   en https://www.python.org/downloads/release/python-3119/ → «Windows installer (64-bit)».
   Puede convivir con otras versiones (3.12, 3.13…). Compruébalo en `cmd` con `py -3.11 --version`.
3. En Android Studio: **File → Open** → elige la carpeta **`android`** de este proyecto (no la
   principal). La primera sincronización descarga lo necesario (5–15 min, barra abajo).
4. Abre la pestaña **Terminal** (abajo) y escribe:
   ```
   .\gradlew assembleDebug
   ```
   Espera `BUILD SUCCESSFUL`. El APK queda en `android\app\build\outputs\apk\debug\app-debug.apk`.
   (Si usas el botón ▶ Run, el APK puede quedar en `app\build\intermediates\apk\debug\`.)
5. Copia el APK al teléfono (cable, WhatsApp o Drive), ábrelo y toca **Instalar** (permite «instalar
   apps desconocidas» para la app desde la que lo abres; si Play Protect avisa, «Instalar de todos
   modos»).

Para actualizar, instala el APK nuevo encima del anterior: los datos se conservan.

Si la compilación falla, copia el error en rojo del panel *Build* o de la Terminal y envíalo.

## GitHub y actualizaciones automáticas (OTA)

Con el proyecto en GitHub, cada versión nueva se compila sola (APK + .exe), se publica en
**Releases**, y las apps instaladas avisan «Nueva versión vX.Y → Actualizar». También hay
«Buscar actualizaciones» en el menú ⋮ (Android) y el botón «Check for updates» (Windows).

- El repositorio debe ser **público** (la app descarga sin contraseña). No contiene claves:
  la contraseña del correo y las fotos se quedan en cada equipo.
- La llave de firma (`C:\protocolo_llave\ota.keystore`) **nunca** se sube: va en los secretos
  de GitHub. Guarda un respaldo; sin ella las apps ya no aceptan actualizaciones.
- `herramientas\crear_llave.ps1`: crea la llave (una sola vez).
- `herramientas\subir_cambios.ps1`: sube los cambios y, si quieres, publica la versión siguiente.
- `CAMBIOS.md`: texto que aparece en el aviso de actualización.
- Una copia compilada en la PC no busca actualizaciones; la de GitHub (Releases) sí.
