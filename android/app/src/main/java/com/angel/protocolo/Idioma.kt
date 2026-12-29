package com.angel.protocolo

import android.content.Context
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import java.util.Locale

/** Idioma de la app (español / inglés). Se recuerda la última selección. */
object Idioma {
    var espanol by mutableStateOf(true)

    fun cargar(ctx: Context) {
        val prefs = ctx.getSharedPreferences("ajustes", Context.MODE_PRIVATE)
        val guardado = prefs.getString("idioma", null)
        espanol = (guardado ?: if (Locale.getDefault().language == "es") "es" else "en") == "es"
    }

    fun cambiar(ctx: Context, aEspanol: Boolean) {
        espanol = aEspanol
        ctx.getSharedPreferences("ajustes", Context.MODE_PRIVATE).edit()
            .putString("idioma", codigo()).apply()
    }

    fun codigo(): String = if (espanol) "es" else "en"
}

/** Texto en el idioma activo: t("Hola", "Hello"). */
fun t(es: String, en: String): String = if (Idioma.espanol) es else en
