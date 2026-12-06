package com.geospace.android

import org.json.JSONObject
import java.io.BufferedReader
import java.net.HttpURLConnection
import java.net.URL
import java.nio.charset.StandardCharsets

data class GatewayProbeResult(
    val ok: Boolean,
    val statusCode: Int,
    val latencyMs: Long,
    val message: String,
    val tokenRequired: Boolean = false
)

object GatewayClient {
    private const val TIMEOUT_MS = 6000

    fun probe(endpoint: ServerEndpoint): GatewayProbeResult {
        val base = endpoint.baseUrl.trimEnd('/')
        val cleanToken = endpoint.token.trim()
        val startedNs = System.nanoTime()
        return if (cleanToken.isNotEmpty()) {
            probePair(base, cleanToken, startedNs)
        } else {
            probeAccessInfo(base, startedNs)
        }
    }

    private fun probePair(base: String, token: String, startedNs: Long): GatewayProbeResult {
        var conn: HttpURLConnection? = null
        return try {
            conn = (URL("$base/api/app/pair").openConnection() as HttpURLConnection).apply {
                requestMethod = "POST"
                connectTimeout = TIMEOUT_MS
                readTimeout = TIMEOUT_MS
                doOutput = true
                setRequestProperty("Content-Type", "application/json; charset=utf-8")
                setRequestProperty("Accept", "application/json")
            }
            val payload = JSONObject().put("token", token).toString().toByteArray(StandardCharsets.UTF_8)
            conn.outputStream.use { it.write(payload) }
            val status = conn.responseCode
            val body = readBody(conn, status)
            val latencyMs = (System.nanoTime() - startedNs) / 1_000_000
            when (status) {
                200 -> GatewayProbeResult(true, status, latencyMs, "配对验证通过（延迟 ${latencyMs} ms）", true)
                401 -> GatewayProbeResult(false, status, latencyMs, extractError(body, "配对令牌无效，请核对服务端启动令牌"), true)
                403 -> GatewayProbeResult(false, status, latencyMs, "网关拒绝访问（HTTP 403）：请检查服务地址和端口", true)
                else -> GatewayProbeResult(false, status, latencyMs, extractError(body, "服务端返回状态 HTTP $status"), true)
            }
        } catch (err: Exception) {
            val latencyMs = (System.nanoTime() - startedNs) / 1_000_000
            GatewayProbeResult(false, 0, latencyMs, "无法连接到服务端：${err.message ?: err.javaClass.simpleName}")
        } finally {
            conn?.disconnect()
        }
    }

    private fun probeAccessInfo(base: String, startedNs: Long): GatewayProbeResult {
        var conn: HttpURLConnection? = null
        return try {
            conn = (URL("$base/api/app/access-info").openConnection() as HttpURLConnection).apply {
                requestMethod = "GET"
                connectTimeout = TIMEOUT_MS
                readTimeout = TIMEOUT_MS
                setRequestProperty("Accept", "application/json")
            }
            val status = conn.responseCode
            val body = readBody(conn, status)
            val latencyMs = (System.nanoTime() - startedNs) / 1_000_000
            when (status) {
                200 -> {
                    val mode = try { JSONObject(body).optString("mode", "") } catch (_: Exception) { "" }
                    val label = if (mode == "loopback") "本机回环服务" else "GeoSpace 服务"
                    GatewayProbeResult(true, status, latencyMs, "已连通 $label（免令牌 · ${latencyMs} ms）", false)
                }
                401 -> GatewayProbeResult(false, status, latencyMs, "服务端已开启局域网令牌保护，请填写 Access Token", true)
                403 -> GatewayProbeResult(false, status, latencyMs, "服务端仅允许本机/指定 Host 访问（HTTP 403），若连接电脑本地服务请改用 USB 反向代理或局域网启动参数", false)
                else -> GatewayProbeResult(false, status, latencyMs, extractError(body, "服务端返回状态 HTTP $status"), false)
            }
        } catch (err: Exception) {
            val latencyMs = (System.nanoTime() - startedNs) / 1_000_000
            GatewayProbeResult(false, 0, latencyMs, "无法连接到服务端：${err.message ?: err.javaClass.simpleName}")
        } finally {
            conn?.disconnect()
        }
    }

    private fun readBody(conn: HttpURLConnection, status: Int): String {
        val stream = if (status in 200..299) conn.inputStream else conn.errorStream
        return stream?.bufferedReader(StandardCharsets.UTF_8)?.use(BufferedReader::readText) ?: ""
    }

    private fun extractError(body: String, fallback: String): String {
        return try {
            val msg = JSONObject(body).optString("error", "").trim()
            msg.ifEmpty { fallback }
        } catch (_: Exception) {
            fallback
        }
    }
}
