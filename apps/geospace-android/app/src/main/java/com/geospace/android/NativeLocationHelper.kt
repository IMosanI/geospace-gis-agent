package com.geospace.android

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.content.pm.PackageManager
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.os.Build
import android.os.Bundle
import android.os.CancellationSignal
import android.os.Handler
import android.os.Looper
import androidx.core.content.ContextCompat
import java.util.concurrent.atomic.AtomicBoolean

data class NativeLocationResult(
    val lon: Double,
    val lat: Double,
    val accuracyMeters: Float?,
    val altitudeMeters: Double?,
    val provider: String
)

class NativeLocationHelper(private val context: Context) {
    private val mainHandler = Handler(Looper.getMainLooper())

    fun hasLocationPermission(): Boolean {
        val fine = ContextCompat.checkSelfPermission(context, Manifest.permission.ACCESS_FINE_LOCATION)
        val coarse = ContextCompat.checkSelfPermission(context, Manifest.permission.ACCESS_COARSE_LOCATION)
        return fine == PackageManager.PERMISSION_GRANTED || coarse == PackageManager.PERMISSION_GRANTED
    }

    @SuppressLint("MissingPermission")
    fun fetchCurrentLocation(
        onSuccess: (NativeLocationResult) -> Unit,
        onError: (String) -> Unit
    ) {
        if (!hasLocationPermission()) {
            onError("未授予位置权限")
            return
        }
        val lm = context.getSystemService(Context.LOCATION_SERVICE) as? LocationManager
        if (lm == null) {
            onError("当前设备无可用定位服务")
            return
        }

        val providers = candidateProviders(lm)
        if (providers.isEmpty()) {
            onError("设备 GPS 和网络定位均未开启，请在系统设置中开启定位")
            return
        }

        val finished = AtomicBoolean(false)
        fun complete(loc: Location?, errMsg: String? = null) {
            if (!finished.compareAndSet(false, true)) return
            if (loc != null) {
                onSuccess(
                    NativeLocationResult(
                        lon = loc.longitude,
                        lat = loc.latitude,
                        accuracyMeters = if (loc.hasAccuracy()) loc.accuracy else null,
                        altitudeMeters = if (loc.hasAltitude()) loc.altitude else null,
                        provider = loc.provider ?: providers.first()
                    )
                )
            } else {
                onError(errMsg ?: "定位超时，请确认设备处于信号良好区域或重试")
            }
        }

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            fetchApi30(lm, providers, 0, finished, ::complete)
        } else {
            fetchLegacy(lm, providers.first(), finished, ::complete)
        }
    }

    private fun fetchApi30(
        lm: LocationManager,
        providers: List<String>,
        index: Int,
        finished: AtomicBoolean,
        complete: (Location?, String?) -> Unit
    ) {
        if (finished.get()) return
        if (index >= providers.size) {
            complete(freshestLastKnown(lm), null)
            return
        }
        val provider = providers[index]
        val cancelSignal = CancellationSignal()
        val timeout = Runnable {
            cancelSignal.cancel()
            fetchApi30(lm, providers, index + 1, finished, complete)
        }
        mainHandler.postDelayed(timeout, PROVIDER_TIMEOUT_MS)
        try {
            @SuppressLint("MissingPermission")
            lm.getCurrentLocation(
                provider,
                cancelSignal,
                context.mainExecutor
            ) { loc ->
                mainHandler.removeCallbacks(timeout)
                if (loc != null) {
                    complete(loc, null)
                } else {
                    fetchApi30(lm, providers, index + 1, finished, complete)
                }
            }
        } catch (_: Exception) {
            mainHandler.removeCallbacks(timeout)
            fetchApi30(lm, providers, index + 1, finished, complete)
        }
    }

    @Suppress("DEPRECATION")
    @SuppressLint("MissingPermission")
    private fun fetchLegacy(
        lm: LocationManager,
        provider: String,
        finished: AtomicBoolean,
        complete: (Location?, String?) -> Unit
    ) {
        lateinit var listener: LocationListener
        val timeout = Runnable {
            try { lm.removeUpdates(listener) } catch (_: Exception) {}
            complete(freshestLastKnown(lm), null)
        }
        listener = object : LocationListener {
            override fun onLocationChanged(location: Location) {
                mainHandler.removeCallbacks(timeout)
                try { lm.removeUpdates(this) } catch (_: Exception) {}
                complete(location, null)
            }
            @Deprecated("Deprecated in Java")
            override fun onStatusChanged(provider: String?, status: Int, extras: Bundle?) {}
            override fun onProviderEnabled(provider: String) {}
            override fun onProviderDisabled(provider: String) {}
        }
        mainHandler.postDelayed(timeout, PROVIDER_TIMEOUT_MS)
        try {
            lm.requestSingleUpdate(provider, listener, Looper.getMainLooper())
        } catch (_: Exception) {
            mainHandler.removeCallbacks(timeout)
            if (!finished.get()) complete(freshestLastKnown(lm), null)
        }
    }

    private fun candidateProviders(lm: LocationManager): List<String> {
        val list = mutableListOf<String>()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S && isEnabled(lm, LocationManager.FUSED_PROVIDER)) {
            list.add(LocationManager.FUSED_PROVIDER)
        }
        if (isEnabled(lm, LocationManager.GPS_PROVIDER)) list.add(LocationManager.GPS_PROVIDER)
        if (isEnabled(lm, LocationManager.NETWORK_PROVIDER)) list.add(LocationManager.NETWORK_PROVIDER)
        return list
    }

    private fun isEnabled(lm: LocationManager, provider: String): Boolean =
        try { lm.isProviderEnabled(provider) } catch (_: Exception) { false }

    @SuppressLint("MissingPermission")
    private fun freshestLastKnown(lm: LocationManager): Location? {
        val names = listOf(
            LocationManager.GPS_PROVIDER,
            LocationManager.NETWORK_PROVIDER,
            LocationManager.PASSIVE_PROVIDER
        )
        var best: Location? = null
        for (name in names) {
            val loc = try { lm.getLastKnownLocation(name) } catch (_: Exception) { null } ?: continue
            if (best == null || loc.time > best.time) best = loc
        }
        return best
    }

    companion object {
        private const val PROVIDER_TIMEOUT_MS = 7000L
    }
}
