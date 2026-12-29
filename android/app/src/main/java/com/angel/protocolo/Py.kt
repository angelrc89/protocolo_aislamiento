package com.angel.protocolo

import android.content.Context
import com.chaquo.python.PyException
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import org.json.JSONArray
import org.json.JSONObject

/** Acceso al núcleo en Python (android_core.py + llenar_protocolo.py, el mismo de Windows). */
object Py {
    private var modulo: PyObject? = null

    fun iniciar(ctx: Context): String {
        if (!Python.isStarted()) Python.start(AndroidPlatform(ctx.applicationContext))
        val m = Python.getInstance().getModule("android_core")
        modulo = m
        return m.callAttr("iniciar", ctx.filesDir.resolve("trabajo").absolutePath).toString()
    }

    private fun m(): PyObject = modulo ?: error("Python not started")

    fun texto(nombre: String, vararg args: Any?): String = m().callAttr(nombre, *args)?.toString() ?: ""
    fun obj(nombre: String, vararg args: Any?): JSONObject = JSONObject(texto(nombre, *args))
    fun lista(nombre: String, vararg args: Any?): JSONArray = JSONArray(texto(nombre, *args))
    fun llamar(nombre: String, vararg args: Any?) { m().callAttr(nombre, *args) }
    fun bool(nombre: String, vararg args: Any?): Boolean = m().callAttr(nombre, *args)?.toBoolean() ?: false

    /** Mensaje legible de un error de Python (ErrorLectura trae «Título: explicación»). */
    fun mensaje(e: Throwable): String {
        val t = (e as? PyException)?.message ?: e.message ?: e.toString()
        return t.substringAfter("ErrorLectura: ").substringAfterLast("\n").ifBlank { t }
    }
}

fun JSONArray.objetos(): List<JSONObject> = (0 until length()).map { getJSONObject(it) }
fun JSONArray.textos(): List<String> = (0 until length()).map { getString(it) }
