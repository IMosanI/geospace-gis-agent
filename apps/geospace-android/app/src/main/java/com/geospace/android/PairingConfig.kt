package com.geospace.android

import java.net.URI
import java.net.URLDecoder
import java.net.URLEncoder
import java.nio.charset.StandardCharsets

enum class ViewMode(val wireName: String) {
    MOBILE("mobile"),
    DESKTOP("desktop");

    companion object {
        fun fromWireName(value: String?): ViewMode =
            if (value == DESKTOP.wireName) DESKTOP else MOBILE
    }
}

data class ServerEndpoint(
    val baseUrl: String,
    val token: String = "",
    val mode: ViewMode = ViewMode.MOBILE
)

object PairingConfig {
    fun normalizeBaseUrl(raw: String): String? {
        val trimmed = raw.trim()
        if (trimmed.isEmpty()) return null
        val withScheme = if (trimmed.contains("://")) trimmed else "http://$trimmed"
        val uri = try {
            URI(withScheme)
        } catch (_: Exception) {
            return null
        }
        val scheme = uri.scheme?.lowercase() ?: return null
        if (scheme != "http" && scheme != "https") return null
        if (uri.rawUserInfo != null) return null
        val host = uri.host?.trim()?.lowercase() ?: return null
        if (host.isEmpty() || host.contains(" ")) return null
        if (uri.port < -1 || uri.port > 65535) return null
        val formattedHost = if (host.contains(':') && !host.startsWith("[")) "[$host]" else host
        val portSuffix = if (uri.port != -1) ":${uri.port}" else ""
        return "$scheme://$formattedHost$portSuffix"
    }

    fun canonicalOrigin(raw: String?): String? {
        if (raw.isNullOrBlank()) return null
        val uri = try {
            URI(raw.trim())
        } catch (_: Exception) {
            return null
        }
        val scheme = uri.scheme?.lowercase() ?: return null
        if (scheme != "http" && scheme != "https") return null
        if (uri.rawUserInfo != null) return null
        val host = uri.host?.trim()?.lowercase() ?: return null
        if (host.isEmpty()) return null
        val defaultPort = if (scheme == "https") 443 else 80
        val effectivePort = if (uri.port != -1) uri.port else defaultPort
        val formattedHost = if (host.contains(':') && !host.startsWith("[")) "[$host]" else host
        return "$scheme://$formattedHost:$effectivePort"
    }

    fun sameOrigin(left: String?, right: String?): Boolean {
        val a = canonicalOrigin(left) ?: return false
        val b = canonicalOrigin(right) ?: return false
        return a == b
    }

    fun parsePairingInput(raw: String): ServerEndpoint? {
        val trimmed = raw.trim()
        if (trimmed.isEmpty()) return null
        val withScheme = if (trimmed.contains("://")) trimmed else "http://$trimmed"
        val uri = try {
            URI(withScheme)
        } catch (_: Exception) {
            return null
        }
        val baseUrl = normalizeBaseUrl(withScheme) ?: return null
        var token = ""
        var mode = ViewMode.MOBILE
        val rawQuery = uri.rawQuery
        if (!rawQuery.isNullOrEmpty()) {
            for (pair in rawQuery.split('&')) {
                if (pair.isEmpty()) continue
                val eq = pair.indexOf('=')
                val key = URLDecoder.decode(
                    if (eq >= 0) pair.substring(0, eq) else pair,
                    StandardCharsets.UTF_8.name()
                )
                val value = if (eq >= 0) {
                    URLDecoder.decode(pair.substring(eq + 1), StandardCharsets.UTF_8.name())
                } else ""
                when (key) {
                    "token" -> if (value.trim().isNotEmpty()) token = value.trim()
                    "view" -> mode = if (value == "desktop") ViewMode.DESKTOP else ViewMode.MOBILE
                }
            }
        }
        return ServerEndpoint(baseUrl = baseUrl, token = token, mode = mode)
    }

    fun buildLaunchUrl(endpoint: ServerEndpoint): String {
        val base = endpoint.baseUrl.trimEnd('/')
        val cleanToken = endpoint.token.trim()
        val encodedToken = if (cleanToken.isNotEmpty()) {
            URLEncoder.encode(cleanToken, StandardCharsets.UTF_8.name())
        } else ""
        return when (endpoint.mode) {
            ViewMode.MOBILE -> {
                if (encodedToken.isNotEmpty()) "$base/?view=mobile&token=$encodedToken"
                else "$base/?view=mobile"
            }
            ViewMode.DESKTOP -> {
                if (encodedToken.isNotEmpty()) "$base/?token=$encodedToken"
                else "$base/"
            }
        }
    }

    fun sanitizeFileName(name: String): String {
        val cleaned = name.trim()
            .replace(Regex("[\\\\/:*?\"<>|\\x00-\\x1F]"), "_")
            .replace(Regex("\\.{2,}"), ".")
            .trim('.', ' ')
        if (cleaned.isEmpty()) return "geospace_export.bin"
        return if (cleaned.length > 120) cleaned.substring(0, 120) else cleaned
    }

    fun maskToken(token: String): String {
        val trimmed = token.trim()
        if (trimmed.isEmpty()) return ""
        if (trimmed.length < 8) return "••••"
        return "${trimmed.substring(0, 3)}••••${trimmed.substring(trimmed.length - 4)}"
    }
}
