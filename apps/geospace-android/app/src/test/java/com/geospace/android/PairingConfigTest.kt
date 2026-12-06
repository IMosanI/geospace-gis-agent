package com.geospace.android

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PairingConfigTest {
    @Test
    fun parseFullLanPairingUrl() {
        val parsed = PairingConfig.parsePairingInput(
            "  http://192.168.1.24:18780/?view=mobile&token=pair-secret-9988  "
        )
        assertEquals("http://192.168.1.24:18780", parsed?.baseUrl)
        assertEquals("pair-secret-9988", parsed?.token)
        assertEquals(ViewMode.MOBILE, parsed?.mode)
    }

    @Test
    fun parseBareHostAndDesktopMode() {
        val bare = PairingConfig.parsePairingInput("127.0.0.1:18780")
        assertEquals("http://127.0.0.1:18780", bare?.baseUrl)
        assertEquals("", bare?.token)
        assertEquals(ViewMode.MOBILE, bare?.mode)

        val desktop = PairingConfig.parsePairingInput("https://gis.local:8443/?view=desktop&token=abc12345")
        assertEquals("https://gis.local:8443", desktop?.baseUrl)
        assertEquals(ViewMode.DESKTOP, desktop?.mode)
        assertEquals("abc12345", desktop?.token)
    }

    @Test
    fun rejectMalformedAndCredentialUrls() {
        assertNull(PairingConfig.normalizeBaseUrl(""))
        assertNull(PairingConfig.normalizeBaseUrl("ftp://192.168.1.1:21"))
        assertNull(PairingConfig.normalizeBaseUrl("http://user:pass@192.168.1.1:18780"))
        assertNull(PairingConfig.parsePairingInput("javascript:alert(1)"))
    }

    @Test
    fun buildLaunchUrlsRespectModeAndToken() {
        assertEquals(
            "http://192.168.1.24:18780/?view=mobile&token=tok123%2B45",
            PairingConfig.buildLaunchUrl(ServerEndpoint("http://192.168.1.24:18780", "tok123+45", ViewMode.MOBILE))
        )
        assertEquals(
            "http://127.0.0.1:18780/?view=mobile",
            PairingConfig.buildLaunchUrl(ServerEndpoint("http://127.0.0.1:18780", "", ViewMode.MOBILE))
        )
        assertEquals(
            "http://192.168.1.24:18780/?token=tok123",
            PairingConfig.buildLaunchUrl(ServerEndpoint("http://192.168.1.24:18780", "tok123", ViewMode.DESKTOP))
        )
        assertEquals(
            "http://127.0.0.1:18780/",
            PairingConfig.buildLaunchUrl(ServerEndpoint("http://127.0.0.1:18780", "", ViewMode.DESKTOP))
        )
    }

    @Test
    fun originComparisonNormalizesDefaultPorts() {
        assertTrue(PairingConfig.sameOrigin("http://192.168.1.5:18780/?view=mobile", "http://192.168.1.5:18780"))
        assertTrue(PairingConfig.sameOrigin("https://gis.example.com/a", "https://gis.example.com:443"))
        assertFalse(PairingConfig.sameOrigin("http://192.168.1.5:18780", "http://192.168.1.6:18780"))
        assertFalse(PairingConfig.sameOrigin("https://gis.example.com", "http://gis.example.com"))
    }

    @Test
    fun sanitizeFilenameAndMaskToken() {
        assertEquals("_secret_测试图层_300m.gpkg", PairingConfig.sanitizeFileName("../secret/测试图层:300m.gpkg"))
        assertEquals("geospace_export.bin", PairingConfig.sanitizeFileName("..."))
        assertEquals("abc••••9012", PairingConfig.maskToken("abcdefg9012"))
        assertEquals("••••", PairingConfig.maskToken("short"))
        assertEquals("", PairingConfig.maskToken("   "))
    }

    @Test
    fun normalizeThemePreference() {
        assertEquals("light", ServerConfigStore.normalizeTheme("light"))
        assertEquals("light", ServerConfigStore.normalizeTheme(" LIGHT "))
        assertEquals("dark", ServerConfigStore.normalizeTheme("dark"))
        assertEquals("dark", ServerConfigStore.normalizeTheme(null))
        assertEquals("dark", ServerConfigStore.normalizeTheme("sepia"))
    }
}
