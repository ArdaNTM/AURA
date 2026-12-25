// swift-tools-version: 5.9
import PackageDescription
import AppleProductTypes

let package = Package(
    name: "AURA",
    platforms: [.iOS("18.0")],
    products: [
        .iOSApplication(name: "AURA", targets: ["AppModule"],
                        bundleIdentifier: "dev.aura.nativepreview.roadmap",
                        displayVersion: "0.3.4", bundleVersion: "7",
                        appIcon: .asset("AppIcon"), accentColor: .presetColor(.blue),
                        supportedDeviceFamilies: [.pad, .phone],
                        supportedInterfaceOrientations: [.portrait, .landscapeLeft, .landscapeRight,
                            .portraitUpsideDown(.when(deviceFamilies: [.pad]))],
                        capabilities: [
                           .camera(purposeString: "Seçtiğin karedeki metni cihazda okumak için kamerayı kullanır."),
                           .microphone(purposeString: "Yalnızca sen başlattığında söylediklerini yazıya dönüştürür."),
                           .speechRecognition(purposeString: "Türkçe konuşmanı bu cihazda düzenlenebilir metne dönüştürür.")
                        ])
    ],
    targets: [.executableTarget(name: "AppModule", path: ".")]
)
