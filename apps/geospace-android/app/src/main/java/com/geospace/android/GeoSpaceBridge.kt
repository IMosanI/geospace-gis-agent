package com.geospace.android

import android.content.Context
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.webkit.JavascriptInterface
import org.json.JSONObject
import java.util.concurrent.ExecutorService

class GeoSpaceBridge(
    private val context: Context,
    private val executor: ExecutorService,
    private val trustedBaseUrlProvider: () -> String?,
    private val webViewUrlProvider: () -> String?,
    private val themeProvider: () -> String,
    private val onSetTheme: (theme: String) -> Unit,
    private val onRequestLocation: (callbackId: String) -> Unit,
    private val onDownloadRaster: (String, String, String, String) -> Unit,
    private val onExportSaved: (SavedExport) -> Unit,
    private val onOpenServerSettings: () -> Unit,
    private val evaluateJs: (script: String) -> Unit
) {
    private val mainHandler = Handler(Looper.getMainLooper())

    @JavascriptInterface
    fun getAppInfo(): String {
        return JSONObject()
            .put("platform", "android")
            .put("sdkInt", Build.VERSION.SDK_INT)
            .put("versionName", "0.4.0")
            .toString()
    }

    @JavascriptInterface
    fun requestLocation(callbackId: String) {
        if (!CALLBACK_ID_PATTERN.matches(callbackId)) return
        verifyOriginOnMainThread(
            onTrusted = { onRequestLocation(callbackId) },
            onRejected = { dispatchError(callbackId, "当前页面来源与已配置 GeoSpace 服务端不一致，已拒绝调用原生定位") }
        )
    }

    @JavascriptInterface
    fun downloadRasterFile(projectId: String, layerId: String, variant: String, name: String) {
        verifyOriginOnMainThread(
            onTrusted = { onDownloadRaster(projectId, layerId, variant, name) },
            onRejected = {}
        )
    }

    @JavascriptInterface
    fun saveExportFile(filename: String, mimeType: String, base64Data: String, callbackId: String) {
        if (!CALLBACK_ID_PATTERN.matches(callbackId)) return
        verifyOriginOnMainThread(
            onTrusted = {
                executor.execute {
                    try {
                        val saved = ExportFileSaver.saveBase64Export(context, filename, mimeType, base64Data)
                        mainHandler.post {
                            dispatchJson(
                                callbackId,
                                JSONObject()
                                    .put("ok", true)
                                    .put("displayPath", saved.displayPath)
                                    .put("sizeBytes", saved.sizeBytes)
                            )
                            onExportSaved(saved)
                        }
                    } catch (err: Exception) {
                        mainHandler.post {
                            dispatchError(callbackId, err.message ?: "保存导出文件失败")
                        }
                    }
                }
            },
            onRejected = { dispatchError(callbackId, "当前页面来源受限，已拒绝写入文件") }
        )
    }

    @JavascriptInterface
    fun openServerSettings() {
        verifyOriginOnMainThread(
            onTrusted = { onOpenServerSettings() },
            onRejected = {}
        )
    }

    @JavascriptInterface
    fun getTheme(): String = themeProvider()

    @JavascriptInterface
    fun setTheme(theme: String) {
        val normalized = theme.trim().lowercase()
        if (normalized != "light" && normalized != "dark") return
        verifyOriginOnMainThread(
            onTrusted = { onSetTheme(normalized) },
            onRejected = {}
        )
    }

    fun dispatchJson(callbackId: String, payload: JSONObject) {
        if (!CALLBACK_ID_PATTERN.matches(callbackId)) return
        val quotedPayload = JSONObject.quote(payload.toString())
        val script = "window.__geospaceAndroidCallback && window.__geospaceAndroidCallback('$callbackId', $quotedPayload);"
        mainHandler.post { evaluateJs(script) }
    }

    fun dispatchError(callbackId: String, message: String) {
        dispatchJson(callbackId, JSONObject().put("ok", false).put("error", message))
    }

    private fun verifyOriginOnMainThread(onTrusted: () -> Unit, onRejected: () -> Unit) {
        mainHandler.post {
            val trusted = trustedBaseUrlProvider()
            val current = webViewUrlProvider()
            if (PairingConfig.sameOrigin(current, trusted)) {
                onTrusted()
            } else {
                onRejected()
            }
        }
    }

    companion object {
        private val CALLBACK_ID_PATTERN = Regex("^[A-Za-z0-9_-]{1,64}$")
    }
}
