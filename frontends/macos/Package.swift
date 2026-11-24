// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "Orbit",
    platforms: [.macOS(.v14), .iOS(.v17)],
    products: [.executable(name: "Orbit", targets: ["Orbit"])],
    dependencies: [
        .package(url: "https://github.com/firebase/firebase-ios-sdk.git", exact: "13.2.0")
    ],
    targets: [.executableTarget(name: "Orbit", dependencies: [
        .product(name: "FirebaseAILogic", package: "firebase-ios-sdk"),
        .product(name: "FirebaseAppCheck", package: "firebase-ios-sdk")
    ], path: "Orbit")]
)
