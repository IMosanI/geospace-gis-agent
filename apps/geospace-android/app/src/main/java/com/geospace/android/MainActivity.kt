package com.geospace.android

import android.Manifest
import android.annotation.SuppressLint
import android.content.Intent
import android.content.res.ColorStateList
import android.graphics.Bitmap
import android.net.Uri
import android.os.Bundle
import android.view.View
import android.webkit.CookieManager
import android.webkit.GeolocationPermissions
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.RadioButton
import android.widget.ScrollView
import android.widget.TextView
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.widget.CompoundButtonCompat
import com.google.android.material.card.MaterialCardView
import com.google.android.material.snackbar.Snackbar
import org.json.JSONObject
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

class MainActivity : AppCompatActivity() {
    private val ioExecutor = Executors.newSingleThreadExecutor()
    private lateinit var store: ServerConfigStore
    private lateinit var locationHelper: NativeLocationHelper
    private lateinit var bridge: GeoSpaceBridge

    private lateinit var rootContainer: LinearLayout
    private lateinit var setupScroll: ScrollView
    private lateinit var tvSetupTitle: TextView
    private lateinit var btnSetupTheme: Button
    private lateinit var tvSetupSubtitle: TextView
    private lateinit var cardPairingLink: MaterialCardView
    private lateinit var tvPairingLinkLabel: TextView
    private lateinit var inputPairingLink: EditText
    private lateinit var btnParseLink: Button
    private lateinit var cardServerConfig: MaterialCardView
    private lateinit var tvServerUrlLabel: TextView
    private lateinit var inputServerUrl: EditText
    private lateinit var btnPresetUsb: Button
    private lateinit var btnPresetEmulator: Button
    private lateinit var tvTokenLabel: TextView
    private lateinit var inputToken: EditText
    private lateinit var tvViewModeLabel: TextView
    private lateinit var radioMobile: RadioButton
    private lateinit var radioDesktop: RadioButton
    private lateinit var btnProbe: Button
    private lateinit var btnConnect: Button
    private lateinit var tvProbeStatus: TextView
    private lateinit var recentSection: LinearLayout
    private lateinit var tvRecentTitle: TextView
    private lateinit var recentContainer: LinearLayout

    private lateinit var workspaceContainer: LinearLayout
    private lateinit var nativeToolbar: LinearLayout
    private lateinit var tvToolbarHost: TextView
    private lateinit var btnToggleMode: Button
    private lateinit var btnReload: Button
    private lateinit var btnSwitchServer: Button
    private lateinit var webProgress: ProgressBar
    private lateinit var webView: WebView
    private lateinit var errorOverlay: LinearLayout
    private lateinit var tvWebError: TextView
    private lateinit var btnRetryLoad: Button
    private lateinit var btnBackToSetup: Button

    private var activeEndpoint: ServerEndpoint? = null
    private var currentTheme: String = "dark"
    private var pendingNativeThemePush: Boolean = false
    private var lastProbeIsError: Boolean = false
    private var rasterDialog: AlertDialog? = null
    private var rasterCancellation: AtomicBoolean? = null
    private var pendingLocationCallbackId: String? = null
    private var pendingFileCallback: ValueCallback<Array<Uri>>? = null

    private val locationPermissionLauncher =
        registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { result ->
            val granted = result[Manifest.permission.ACCESS_FINE_LOCATION] == true ||
                result[Manifest.permission.ACCESS_COARSE_LOCATION] == true
            val callbackId = pendingLocationCallbackId
            pendingLocationCallbackId = null
            if (callbackId != null) {
                if (granted) {
                    executeNativeLocation(callbackId)
                } else {
                    bridge.dispatchError(callbackId, "未授予手机定位权限，请在系统设置中开启位置权限")
                }
            }
        }

    private val fileChooserLauncher =
        registerForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { uris ->
            val cb = pendingFileCallback
            pendingFileCallback = null
            if (cb != null) {
                cb.onReceiveValue(if (uris.isNullOrEmpty()) null else uris.toTypedArray())
            }
        }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)

        store = ServerConfigStore(this)
        currentTheme = store.loadTheme()
        locationHelper = NativeLocationHelper(this)

        bindViews()
        applyWindowInsets()
        initBridgeAndWebView()
        bindActions()
        registerBackNavigation()
        applyNativeTheme(currentTheme == "light")

        val saved = store.loadActive()
        if (saved != null) {
            fillForm(saved)
            connectToEndpoint(saved)
        } else {
            showSetupPanel()
        }
    }

    private fun bindViews() {
        rootContainer = findViewById(R.id.rootContainer)
        setupScroll = findViewById(R.id.setupScroll)
        tvSetupTitle = findViewById(R.id.tvSetupTitle)
        btnSetupTheme = findViewById(R.id.btnSetupTheme)
        tvSetupSubtitle = findViewById(R.id.tvSetupSubtitle)
        cardPairingLink = findViewById(R.id.cardPairingLink)
        tvPairingLinkLabel = findViewById(R.id.tvPairingLinkLabel)
        inputPairingLink = findViewById(R.id.inputPairingLink)
        btnParseLink = findViewById(R.id.btnParseLink)
        cardServerConfig = findViewById(R.id.cardServerConfig)
        tvServerUrlLabel = findViewById(R.id.tvServerUrlLabel)
        inputServerUrl = findViewById(R.id.inputServerUrl)
        btnPresetUsb = findViewById(R.id.btnPresetUsb)
        btnPresetEmulator = findViewById(R.id.btnPresetEmulator)
        tvTokenLabel = findViewById(R.id.tvTokenLabel)
        inputToken = findViewById(R.id.inputToken)
        tvViewModeLabel = findViewById(R.id.tvViewModeLabel)
        radioMobile = findViewById(R.id.radioMobile)
        radioDesktop = findViewById(R.id.radioDesktop)
        btnProbe = findViewById(R.id.btnProbe)
        btnConnect = findViewById(R.id.btnConnect)
        tvProbeStatus = findViewById(R.id.tvProbeStatus)
        recentSection = findViewById(R.id.recentSection)
        tvRecentTitle = findViewById(R.id.tvRecentTitle)
        recentContainer = findViewById(R.id.recentContainer)

        workspaceContainer = findViewById(R.id.workspaceContainer)
        nativeToolbar = findViewById(R.id.nativeToolbar)
        tvToolbarHost = findViewById(R.id.tvToolbarHost)
        btnToggleMode = findViewById(R.id.btnToggleMode)
        btnReload = findViewById(R.id.btnReload)
        btnSwitchServer = findViewById(R.id.btnSwitchServer)
        webProgress = findViewById(R.id.webProgress)
        webView = findViewById(R.id.webView)
        errorOverlay = findViewById(R.id.errorOverlay)
        tvWebError = findViewById(R.id.tvWebError)
        btnRetryLoad = findViewById(R.id.btnRetryLoad)
        btnBackToSetup = findViewById(R.id.btnBackToSetup)
    }

    private fun applyWindowInsets() {
        ViewCompat.setOnApplyWindowInsetsListener(rootContainer) { view, windowInsets ->
            val insets = windowInsets.getInsets(
                WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.ime()
            )
            view.setPadding(insets.left, insets.top, insets.right, insets.bottom)
            windowInsets
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun initBridgeAndWebView() {
        bridge = GeoSpaceBridge(
            context = this,
            executor = ioExecutor,
            trustedBaseUrlProvider = { activeEndpoint?.baseUrl },
            webViewUrlProvider = { webView.url },
            themeProvider = { currentTheme },
            onSetTheme = { next ->
                val normalized = ServerConfigStore.normalizeTheme(next)
                if (normalized != currentTheme) {
                    currentTheme = normalized
                    store.saveTheme(normalized)
                    applyNativeTheme(normalized == "light")
                }
            },
            onRequestLocation = { callbackId -> handleLocationBridgeCall(callbackId) },
            onDownloadRaster = ::offerRasterDownload,
            onExportSaved = { saved -> notifyExportSaved(saved) },
            onOpenServerSettings = { showSetupPanel() },
            evaluateJs = { script -> webView.evaluateJavascript(script, null) }
        )

        val cookieManager = CookieManager.getInstance()
        cookieManager.setAcceptCookie(true)
        cookieManager.setAcceptThirdPartyCookies(webView, true)

        webView.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            databaseEnabled = true
            allowFileAccess = false
            allowContentAccess = true
            mixedContentMode = WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE
            useWideViewPort = true
            loadWithOverviewMode = true
        }
        webView.setBackgroundColor(ContextCompat.getColor(this, R.color.gs_bg))
        webView.addJavascriptInterface(bridge, "GeoSpaceAndroid")

        webView.webChromeClient = object : WebChromeClient() {
            override fun onProgressChanged(view: WebView?, newProgress: Int) {
                webProgress.visibility = if (newProgress in 1..99) View.VISIBLE else View.GONE
                webProgress.progress = newProgress
            }

            override fun onGeolocationPermissionsShowPrompt(
                origin: String?,
                callback: GeolocationPermissions.Callback?
            ) {
                val trusted = PairingConfig.sameOrigin(origin, activeEndpoint?.baseUrl)
                callback?.invoke(origin, trusted && locationHelper.hasLocationPermission(), false)
            }

            override fun onShowFileChooser(
                webView: WebView?,
                filePathCallback: ValueCallback<Array<Uri>>?,
                fileChooserParams: FileChooserParams?
            ): Boolean {
                pendingFileCallback?.onReceiveValue(null)
                pendingFileCallback = filePathCallback
                val mimeTypes = fileChooserParams?.acceptTypes
                    ?.map { it.trim() }
                    ?.filter { it.isNotEmpty() }
                    ?.toTypedArray()
                    ?: arrayOf("*/*")
                return try {
                    fileChooserLauncher.launch(if (mimeTypes.isEmpty()) arrayOf("*/*") else mimeTypes)
                    true
                } catch (_: Exception) {
                    pendingFileCallback = null
                    false
                }
            }
        }

        webView.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
                val url = request?.url?.toString() ?: return false
                if (PairingConfig.sameOrigin(url, activeEndpoint?.baseUrl)) return false
                val scheme = request.url.scheme?.lowercase()
                if (scheme == "http" || scheme == "https") {
                    try {
                        startActivity(Intent(Intent.ACTION_VIEW, request.url))
                    } catch (_: Exception) {}
                }
                return true
            }

            override fun onPageStarted(view: WebView?, url: String?, favicon: Bitmap?) {
                errorOverlay.visibility = View.GONE
            }

            override fun onPageFinished(view: WebView?, url: String?) {
                CookieManager.getInstance().flush()
                if (pendingNativeThemePush && PairingConfig.sameOrigin(url, activeEndpoint?.baseUrl)) {
                    pendingNativeThemePush = false
                    pushThemeToWebView()
                }
            }

            override fun onReceivedError(
                view: WebView?,
                request: WebResourceRequest?,
                error: WebResourceError?
            ) {
                if (request?.isForMainFrame == true) {
                    val desc = error?.description?.toString() ?: "网络连接失败"
                    showWebError("无法加载工作台：$desc\n请检查电脑端 GeoSpace 服务是否启动，或确认手机与电脑处于同一局域网 / USB 反向代理已建立。")
                }
            }

            override fun onReceivedHttpError(
                view: WebView?,
                request: WebResourceRequest?,
                errorResponse: WebResourceResponse?
            ) {
                if (request?.isForMainFrame == true && errorResponse?.statusCode == 401) {
                    showWebError("局域网配对令牌无效或已过期 (HTTP 401)，请点击「返回服务配置」核对最新 Access Token。")
                }
            }
        }
    }

    private fun bindActions() {
        btnSetupTheme.setOnClickListener {
            currentTheme = if (currentTheme == "light") "dark" else "light"
            store.saveTheme(currentTheme)
            pendingNativeThemePush = true
            applyNativeTheme(currentTheme == "light")
            if (workspaceContainer.visibility == View.VISIBLE && PairingConfig.sameOrigin(webView.url, activeEndpoint?.baseUrl)) {
                pendingNativeThemePush = false
                pushThemeToWebView()
            }
        }

        btnParseLink.setOnClickListener {
            val parsed = PairingConfig.parsePairingInput(inputPairingLink.text.toString())
            if (parsed == null) {
                showProbeStatus("未能识别有效的 GeoSpace 配对链接，请确认链接包含完整地址（如 http://192.168.1.10:18780/?view=mobile&token=...）", isError = true)
                return@setOnClickListener
            }
            fillForm(parsed)
            showProbeStatus("已解析服务地址与令牌，可点击「测试连通性」或直接「连接并进入工作台」", isError = false)
        }

        btnPresetUsb.setOnClickListener {
            inputServerUrl.setText("http://127.0.0.1:18780")
            inputToken.setText("")
            showProbeStatus("已填入 USB 反向代理地址（需在电脑运行 adb reverse tcp:18780 tcp:18780）", isError = false)
        }

        btnPresetEmulator.setOnClickListener {
            inputServerUrl.setText("http://10.0.2.2:18780")
            showProbeStatus("已填入 Android 模拟器宿主机地址 10.0.2.2:18780", isError = false)
        }

        btnProbe.setOnClickListener {
            val endpoint = readFormEndpoint() ?: return@setOnClickListener
            setFormBusy(true)
            showProbeStatus("正在检测服务连通性…", isError = false)
            ioExecutor.execute {
                val result = GatewayClient.probe(endpoint)
                runOnUiThread {
                    setFormBusy(false)
                    showProbeStatus(result.message, isError = !result.ok)
                }
            }
        }

        btnConnect.setOnClickListener {
            val endpoint = readFormEndpoint() ?: return@setOnClickListener
            setFormBusy(true)
            showProbeStatus("正在校验服务端并打开工作台…", isError = false)
            ioExecutor.execute {
                val result = GatewayClient.probe(endpoint)
                runOnUiThread {
                    setFormBusy(false)
                    if (!result.ok) {
                        showProbeStatus(result.message, isError = true)
                    } else {
                        connectToEndpoint(endpoint)
                    }
                }
            }
        }

        btnToggleMode.setOnClickListener {
            val current = activeEndpoint ?: return@setOnClickListener
            val nextMode = if (current.mode == ViewMode.MOBILE) ViewMode.DESKTOP else ViewMode.MOBILE
            val updated = current.copy(mode = nextMode)
            fillForm(updated)
            connectToEndpoint(updated)
        }

        btnReload.setOnClickListener {
            errorOverlay.visibility = View.GONE
            webView.reload()
        }

        btnSwitchServer.setOnClickListener { showSetupPanel() }
        btnRetryLoad.setOnClickListener {
            errorOverlay.visibility = View.GONE
            activeEndpoint?.let { webView.loadUrl(PairingConfig.buildLaunchUrl(it)) } ?: webView.reload()
        }
        btnBackToSetup.setOnClickListener { showSetupPanel() }
    }

    private fun registerBackNavigation() {
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (workspaceContainer.visibility == View.VISIBLE) {
                    if (webView.canGoBack()) {
                        webView.goBack()
                    } else {
                        showSetupPanel()
                    }
                } else {
                    isEnabled = false
                    onBackPressedDispatcher.onBackPressed()
                }
            }
        })
    }

    private fun readFormEndpoint(): ServerEndpoint? {
        val rawUrl = inputServerUrl.text.toString()
        val normalized = PairingConfig.normalizeBaseUrl(rawUrl)
        if (normalized == null) {
            showProbeStatus("服务地址格式无效，请输入如 http://192.168.1.10:18780 的 HTTP(S) 地址", isError = true)
            return null
        }
        val token = inputToken.text.toString().trim()
        val mode = if (radioDesktop.isChecked) ViewMode.DESKTOP else ViewMode.MOBILE
        return ServerEndpoint(baseUrl = normalized, token = token, mode = mode)
    }

    private fun fillForm(endpoint: ServerEndpoint) {
        inputServerUrl.setText(endpoint.baseUrl)
        inputToken.setText(endpoint.token)
        if (endpoint.mode == ViewMode.DESKTOP) radioDesktop.isChecked = true else radioMobile.isChecked = true
    }

    private fun connectToEndpoint(endpoint: ServerEndpoint) {
        activeEndpoint = endpoint
        store.saveActive(endpoint)
        renderRecents()

        setupScroll.visibility = View.GONE
        workspaceContainer.visibility = View.VISIBLE
        errorOverlay.visibility = View.GONE

        tvToolbarHost.text = "${endpoint.baseUrl.removePrefix("http://").removePrefix("https://")} · ${
            if (endpoint.mode == ViewMode.MOBILE) "移动版" else "桌面版"
        }"
        btnToggleMode.text = getString(
            if (endpoint.mode == ViewMode.MOBILE) R.string.toolbar_mode_desktop
            else R.string.toolbar_mode_mobile
        )
        webView.loadUrl(PairingConfig.buildLaunchUrl(endpoint))
    }

    private fun showSetupPanel() {
        workspaceContainer.visibility = View.GONE
        setupScroll.visibility = View.VISIBLE
        activeEndpoint?.let { fillForm(it) }
        renderRecents()
    }

    private fun renderRecents() {
        val isLight = currentTheme == "light"
        val recents = store.loadRecents()
        recentContainer.removeAllViews()
        recentSection.visibility = if (recents.isEmpty()) View.GONE else View.VISIBLE
        for (item in recents) {
            val tokenBadge = PairingConfig.maskToken(item.token).let { if (it.isEmpty()) "无令牌" else "令牌 $it" }
            val btn = Button(this).apply {
                text = "${item.baseUrl}  ·  ${if (item.mode == ViewMode.MOBILE) "移动视图" else "桌面视图"}  ·  $tokenBadge"
                textAlignment = View.TEXT_ALIGNMENT_VIEW_START
                isAllCaps = false
                setTextColor(ContextCompat.getColor(this@MainActivity, if (isLight) R.color.gs_light_text else R.color.gs_text))
                setBackgroundColor(ContextCompat.getColor(this@MainActivity, if (isLight) R.color.gs_light_surface_card else R.color.gs_surface))
                setOnClickListener {
                    fillForm(item)
                    connectToEndpoint(item)
                }
            }
            val lp = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { bottomMargin = 12 }
            recentContainer.addView(btn, lp)
        }
    }

    private fun showProbeStatus(msg: String, isError: Boolean) {
        lastProbeIsError = isError
        val isLight = currentTheme == "light"
        tvProbeStatus.visibility = View.VISIBLE
        tvProbeStatus.text = msg
        tvProbeStatus.setBackgroundColor(
            ContextCompat.getColor(
                this,
                if (isError) (if (isLight) R.color.gs_light_error_bg else R.color.gs_error_bg)
                else (if (isLight) R.color.gs_light_surface_elevated else R.color.gs_surface_elevated)
            )
        )
        tvProbeStatus.setTextColor(
            ContextCompat.getColor(
                this,
                if (isError) (if (isLight) R.color.gs_light_error else R.color.gs_error)
                else (if (isLight) R.color.gs_light_text else R.color.gs_text)
            )
        )
    }

    private fun pushThemeToWebView() {
        val quoted = JSONObject.quote(currentTheme)
        webView.evaluateJavascript("window.__geospaceSetTheme && window.__geospaceSetTheme($quoted);", null)
    }

    private fun applyNativeTheme(isLight: Boolean) {
        fun color(darkRes: Int, lightRes: Int): Int =
            ContextCompat.getColor(this, if (isLight) lightRes else darkRes)

        val bg = color(R.color.gs_bg, R.color.gs_light_bg)
        val surface = color(R.color.gs_surface, R.color.gs_light_surface)
        val surfaceCard = color(R.color.gs_surface_card, R.color.gs_light_surface_card)
        val surfaceElevated = color(R.color.gs_surface_elevated, R.color.gs_light_surface_elevated)
        val border = color(R.color.gs_border, R.color.gs_light_border)
        val accent = color(R.color.gs_accent, R.color.gs_light_accent)
        val primaryBtn = color(R.color.gs_primary_btn, R.color.gs_light_primary_btn)
        val onPrimary = color(R.color.gs_on_primary, R.color.gs_light_on_primary)
        val primaryContainer = color(R.color.gs_primary_container, R.color.gs_light_primary_container)
        val onPrimaryContainer = color(R.color.gs_on_primary_container, R.color.gs_light_on_primary_container)
        val secondaryContainer = color(R.color.gs_secondary_container, R.color.gs_light_secondary_container)
        val onSecondaryContainer = color(R.color.gs_on_secondary_container, R.color.gs_light_on_secondary_container)
        val text = color(R.color.gs_text, R.color.gs_light_text)
        val textSecondary = color(R.color.gs_text_secondary, R.color.gs_light_text_secondary)
        val errorColor = color(R.color.gs_error, R.color.gs_light_error)
        val errorBg = color(R.color.gs_error_bg, R.color.gs_light_error_bg)

        @Suppress("DEPRECATION")
        run {
            window.statusBarColor = surface
            window.navigationBarColor = bg
        }
        WindowCompat.getInsetsController(window, window.decorView).apply {
            isAppearanceLightStatusBars = isLight
            isAppearanceLightNavigationBars = isLight
        }

        rootContainer.setBackgroundColor(bg)
        nativeToolbar.setBackgroundColor(surface)
        tvToolbarHost.setTextColor(text)

        btnToggleMode.setTextColor(onPrimaryContainer)
        ViewCompat.setBackgroundTintList(btnToggleMode, ColorStateList.valueOf(primaryContainer))

        val secondaryTint = ColorStateList.valueOf(secondaryContainer)
        for (button in listOf(btnReload, btnSwitchServer, btnBackToSetup, btnParseLink, btnProbe, btnSetupTheme)) {
            button.setTextColor(onSecondaryContainer)
            ViewCompat.setBackgroundTintList(button, secondaryTint)
        }
        btnSetupTheme.text = getString(if (isLight) R.string.theme_switch_to_dark else R.string.theme_switch_to_light)

        val primaryTint = ColorStateList.valueOf(primaryBtn)
        for (button in listOf(btnConnect, btnRetryLoad)) {
            button.setTextColor(onPrimary)
            ViewCompat.setBackgroundTintList(button, primaryTint)
        }

        btnPresetUsb.setTextColor(accent)
        btnPresetEmulator.setTextColor(accent)
        webProgress.progressTintList = ColorStateList.valueOf(accent)
        webView.setBackgroundColor(bg)
        errorOverlay.setBackgroundColor(bg)
        tvWebError.setTextColor(errorColor)

        for (label in listOf(tvSetupTitle, tvPairingLinkLabel, tvServerUrlLabel, tvTokenLabel, tvViewModeLabel)) {
            label.setTextColor(text)
        }
        tvSetupSubtitle.setTextColor(textSecondary)
        tvRecentTitle.setTextColor(textSecondary)

        val cardStrokePx = if (isLight) resources.displayMetrics.density.toInt().coerceAtLeast(1) else 0
        for (card in listOf(cardPairingLink, cardServerConfig)) {
            card.setCardBackgroundColor(surfaceCard)
            card.strokeWidth = cardStrokePx
            card.strokeColor = border
        }

        val borderTint = ColorStateList.valueOf(border)
        for (input in listOf(inputPairingLink, inputServerUrl, inputToken)) {
            input.setTextColor(text)
            input.setHintTextColor(textSecondary)
            ViewCompat.setBackgroundTintList(input, borderTint)
        }

        val accentTint = ColorStateList.valueOf(accent)
        for (radio in listOf(radioMobile, radioDesktop)) {
            radio.setTextColor(text)
            CompoundButtonCompat.setButtonTintList(radio, accentTint)
        }

        if (tvProbeStatus.visibility == View.VISIBLE) {
            tvProbeStatus.setBackgroundColor(if (lastProbeIsError) errorBg else surfaceElevated)
            tvProbeStatus.setTextColor(if (lastProbeIsError) errorColor else text)
        }

        renderRecents()
    }

    private fun showWebError(msg: String) {
        errorOverlay.visibility = View.VISIBLE
        tvWebError.text = msg
    }

    private fun setFormBusy(busy: Boolean) {
        btnProbe.isEnabled = !busy
        btnConnect.isEnabled = !busy
    }

    private fun handleLocationBridgeCall(callbackId: String) {
        if (locationHelper.hasLocationPermission()) {
            executeNativeLocation(callbackId)
            return
        }
        if (pendingLocationCallbackId != null) {
            bridge.dispatchError(callbackId, "正在等待定位权限授权，请稍候")
            return
        }
        pendingLocationCallbackId = callbackId
        locationPermissionLauncher.launch(
            arrayOf(
                Manifest.permission.ACCESS_FINE_LOCATION,
                Manifest.permission.ACCESS_COARSE_LOCATION
            )
        )
    }

    private fun executeNativeLocation(callbackId: String) {
        locationHelper.fetchCurrentLocation(
            onSuccess = { res ->
                val json = JSONObject()
                    .put("ok", true)
                    .put("lon", res.lon)
                    .put("lat", res.lat)
                    .put("provider", res.provider)
                    .put("timestamp", res.timestamp)
                if (res.accuracyMeters != null) json.put("accuracy", res.accuracyMeters.toDouble())
                if (res.altitudeMeters != null) json.put("altitude", res.altitudeMeters)
                bridge.dispatchJson(callbackId, json)
            },
            onError = { err -> bridge.dispatchError(callbackId, err) }
        )
    }

    private fun offerRasterDownload(projectId: String, layerId: String, variant: String, rawName: String) {
        if (isFinishing || isDestroyed || rasterDialog != null || rasterCancellation != null) return
        val endpoint = activeEndpoint ?: return
        val transfer = try { RasterTransfer(endpoint.baseUrl, projectId, layerId, variant) }
            catch (_: IllegalArgumentException) { return }
        // This bridge takes resource IDs, never an arbitrary URL, filename extension or auth token.
        // The native confirmation keeps a page (including its frames) from silently writing files.
        val requestedName = PairingConfig.sanitizeFileName(rawName.ifBlank { "geospace-raster.tif" }.take(120))
        val filename = if (Regex("(?i).*\\.tiff?$").matches(requestedName)) requestedName else "${requestedName.take(110)}.tif"
        val title = if (variant == "original") "下载栅格原件" else "下载当前图层 TIFF"
        val confirmation = AlertDialog.Builder(this)
            .setTitle(title).setMessage("从已配对服务 ${endpoint.baseUrl} 保存 $filename？不会转换坐标系或格式。")
            .setNegativeButton("取消", null)
            .setPositiveButton("下载") { _, _ ->
                if (activeEndpoint != endpoint || !PairingConfig.sameOrigin(webView.url, endpoint.baseUrl)) return@setPositiveButton
                val cookie = CookieManager.getInstance().getCookie(transfer.cookieUrl())
                val cancelled = AtomicBoolean(false)
                rasterCancellation = cancelled
                val progress = AlertDialog.Builder(this)
                    .setTitle("正在下载").setMessage(filename)
                    .setNegativeButton("取消下载") { _, _ -> cancelled.set(true) }
                    .setOnCancelListener { cancelled.set(true) }.show()
                progress.setCanceledOnTouchOutside(false)
                rasterDialog = progress
                ioExecutor.execute {
                    val result = runCatching {
                        ExportFileSaver.write(applicationContext, filename, "image/tiff") { out ->
                            transfer.writeTo(out, cookie, cancelled)
                        }
                    }
                    runOnUiThread {
                        if (isDestroyed || isFinishing) return@runOnUiThread
                        progress.dismiss()
                        rasterDialog = null
                        rasterCancellation = null
                        result.fold(onSuccess = ::notifyExportSaved, onFailure = { err ->
                            Snackbar.make(rootContainer, if (cancelled.get()) "下载已取消" else err.message ?: "下载失败", Snackbar.LENGTH_LONG).show()
                        })
                    }
                }
            }.create()
        confirmation.setOnDismissListener { if (rasterDialog === confirmation) rasterDialog = null }
        rasterDialog = confirmation
        confirmation.show()
    }

    private fun notifyExportSaved(saved: SavedExport) {
        Snackbar.make(rootContainer, "已保存至 ${saved.displayPath}", Snackbar.LENGTH_LONG)
            .setAction(R.string.action_share) {
                val share = Intent(Intent.ACTION_SEND).apply {
                    type = saved.mimeType
                    putExtra(Intent.EXTRA_STREAM, saved.uri)
                    addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                }
                try {
                    startActivity(Intent.createChooser(share, "分享空间成果"))
                } catch (_: Exception) {}
            }
            .show()
    }

    override fun onDestroy() {
        rasterCancellation?.set(true)
        rasterDialog?.dismiss()
        ioExecutor.shutdownNow()
        webView.destroy()
        super.onDestroy()
    }
}
