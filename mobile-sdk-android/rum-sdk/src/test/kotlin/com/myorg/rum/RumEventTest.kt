package com.myorg.rum

import com.myorg.rum.models.RumEvent
import org.junit.Assert.assertEquals
import org.junit.Test

/**
 * RumEvent.appName 직렬화/역직렬화 단위 테스트.
 */
class RumEventTest {
    @Test
    fun `app_name이 JSON에 직렬화된다`() {
        val event = RumEvent(
            sessionId = "s1",
            userId = "anonymous",
            deviceId = "d1",
            appName = "my-app",
            timestamp = 1_752_300_000_000L,
            appVersion = "1.0.0",
            eventType = "navigation",
            eventName = "screen_view"
        )
        val json = event.toJson()
        assertEquals("my-app", json.getString("app_name"))
    }

    @Test
    fun `fromJson이 app_name을 역직렬화하고 누락 시 unknown`() {
        val json = RumEvent(
            sessionId = "s1", userId = "u", deviceId = "d1", appName = "site-b",
            timestamp = 1L, appVersion = "1.0.0", eventType = "action", eventName = "tap"
        ).toJson()
        assertEquals("site-b", RumEvent.fromJson(json).appName)

        json.remove("app_name")
        assertEquals("unknown", RumEvent.fromJson(json).appName)
    }
}
