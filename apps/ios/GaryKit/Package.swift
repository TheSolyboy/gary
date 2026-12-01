// swift-tools-version: 6.0
// GaryKit: everything in the iPhone app that is not a screen. The API client, the SSE parser,
// following a turn, the transcript reducer, Quiff's states, markdown blocks and the Keychain.
// The app target and the share extension both use it; the unit tests in GaryTests cover it.
import PackageDescription

let package = Package(
    name: "GaryKit",
    platforms: [.iOS("26.0"), .macOS(.v15)],
    products: [
        .library(name: "GaryKit", targets: ["GaryKit"]),
    ],
    targets: [
        .target(name: "GaryKit", path: "Sources/GaryKit"),
    ]
)
