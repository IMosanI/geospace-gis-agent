package com.geospace.android

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class NativeLocationAgeTest {
    @Test
    fun onlyRecentDeviceMeasurementsWithAnActualTimestampAreAccepted() {
        val now = 100_000_000_000L
        assertTrue(isRecentFix(1000, now, now))
        assertTrue(isRecentFix(1000, now - 60_000_000_000L, now))
        assertFalse(isRecentFix(1000, now - 60_000_000_001L, now))
        assertFalse(isRecentFix(0, now, now))
        assertFalse(isRecentFix(1000, 0, now))
        assertFalse(isRecentFix(1000, now + 1, now))
    }
}
