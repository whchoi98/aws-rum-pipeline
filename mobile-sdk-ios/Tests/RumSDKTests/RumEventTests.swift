import XCTest
@testable import RumSDK

// MARK: - RumEventTests

/// RumEvent의 JSON 직렬화 규칙(snake_case 매핑)을 검증하는 단위 테스트 모음
final class RumEventTests: XCTestCase {
    func testAppNameSerializedAsSnakeCase() throws {
        let event = RumEvent(
            sessionId: "s1", userId: "anonymous", deviceId: "d1",
            timestamp: 1_752_300_000_000, appName: "my-app", appVersion: "1.0.0",
            eventType: .navigation, eventName: .screenView,
            context: RumContext(
                device: RumDeviceInfo(os: "iOS 17", browser: "Safari", model: "iPhone 15"),
                connection: RumConnectionInfo(type: "wifi")
            )
        )
        let data = try JSONEncoder().encode(event)
        let json = try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
        XCTAssertEqual(json["app_name"] as? String, "my-app")
    }
}
