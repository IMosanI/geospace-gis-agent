package com.geospace.android

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject

class ServerConfigStore(context: Context) {
    private val prefs = context.getSharedPreferences("geospace_server_prefs", Context.MODE_PRIVATE)

    fun loadActive(): ServerEndpoint? {
        val raw = prefs.getString(KEY_ACTIVE, null) ?: return null
        return fromJson(raw)
    }

    fun saveActive(endpoint: ServerEndpoint) {
        val recents = loadRecents()
            .filterNot { it.baseUrl == endpoint.baseUrl }
            .toMutableList()
        recents.add(0, endpoint)
        val trimmed = recents.take(MAX_RECENTS)
        val array = JSONArray()
        for (item in trimmed) {
            array.put(toJsonObject(item))
        }
        prefs.edit()
            .putString(KEY_ACTIVE, toJsonObject(endpoint).toString())
            .putString(KEY_RECENTS, array.toString())
            .apply()
    }

    fun loadRecents(): List<ServerEndpoint> {
        val raw = prefs.getString(KEY_RECENTS, null) ?: return emptyList()
        return try {
            val array = JSONArray(raw)
            buildList {
                for (i in 0 until array.length()) {
                    val obj = array.optJSONObject(i) ?: continue
                    val item = fromJsonObject(obj)
                    if (item != null) add(item)
                }
            }
        } catch (_: Exception) {
            emptyList()
        }
    }

    fun loadTheme(): String =
        normalizeTheme(prefs.getString(KEY_THEME, null))

    fun saveTheme(theme: String) {
        prefs.edit().putString(KEY_THEME, normalizeTheme(theme)).apply()
    }

    private fun toJsonObject(endpoint: ServerEndpoint): JSONObject =
        JSONObject()
            .put("baseUrl", endpoint.baseUrl)
            .put("token", endpoint.token)
            .put("mode", endpoint.mode.wireName)

    private fun fromJson(raw: String): ServerEndpoint? =
        try {
            fromJsonObject(JSONObject(raw))
        } catch (_: Exception) {
            null
        }

    private fun fromJsonObject(obj: JSONObject): ServerEndpoint? {
        val baseUrl = PairingConfig.normalizeBaseUrl(obj.optString("baseUrl", "")) ?: return null
        val token = obj.optString("token", "")
        val mode = ViewMode.fromWireName(obj.optString("mode", ViewMode.MOBILE.wireName))
        return ServerEndpoint(baseUrl = baseUrl, token = token, mode = mode)
    }

    companion object {
        private const val KEY_ACTIVE = "active_endpoint"
        private const val KEY_RECENTS = "recent_endpoints"
        private const val KEY_THEME = "ui_theme"
        private const val MAX_RECENTS = 5

        fun normalizeTheme(raw: String?): String =
            if (raw?.trim()?.lowercase() == "light") "light" else "dark"
    }
}
