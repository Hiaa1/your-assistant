// swift-tools-version: 5.10
import PackageDescription

let package = Package(
    name: "YourAssistantApp",
    platforms: [
        .macOS(.v14),
    ],
    products: [
        .executable(name: "YourAssistantApp", targets: ["YourAssistantApp"]),
    ],
    targets: [
        .executableTarget(
            name: "YourAssistantApp",
            path: "Sources/YourAssistantApp",
            linkerSettings: [
                .linkedFramework("AppKit"),
                .linkedFramework("SwiftUI"),
                .linkedFramework("WebKit"),
                .linkedFramework("Carbon"),
                .linkedFramework("CoreText"),
                .linkedFramework("EventKit"),
                .linkedFramework("UserNotifications"),
            ]
        ),
    ]
)
