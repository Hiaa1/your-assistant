import AppKit
import CoreText
import Foundation
import SwiftUI

/// 加载项目自带的点阵字体（ChillBitmap_16px.ttf）、257 枚像素 Emoji 和 23 枚像素天气图。
final class PixelAssets {
    static let shared = PixelAssets()

    private(set) var fontLoaded: Bool = false
    private(set) var emojiFiles: [URL] = []
    private var weatherDir: URL?
    private var imageCache: [String: NSImage] = [:]

    private init() {
        setup()
    }

    private func assetBaseDirectory() -> URL {
        let fm = FileManager.default
        if let bundleAssets = Bundle.main.resourceURL?.appendingPathComponent("pixel_assets"),
           fm.fileExists(atPath: bundleAssets.path)
        {
            return bundleAssets
        }
        let config = EnvConfig.load()
        return config.projectRoot.appendingPathComponent("src/your_assistant/static")
    }

    private func setup() {
        let base = assetBaseDirectory()
        let fm = FileManager.default

        let fontURL = base.appendingPathComponent("fonts/ChillBitmap_16px.ttf")
        if fm.fileExists(atPath: fontURL.path) {
            var error: Unmanaged<CFError>?
            let ok = CTFontManagerRegisterFontsForURL(fontURL as CFURL, .process, &error)
            fontLoaded = ok
        }

        let emojiDir = base.appendingPathComponent("emoji")
        if let items = try? fm.contentsOfDirectory(at: emojiDir, includingPropertiesForKeys: nil) {
            emojiFiles = items
                .filter { $0.pathExtension.lowercased() == "png" }
                .sorted { $0.lastPathComponent < $1.lastPathComponent }
        }

        let weatherPath = base.appendingPathComponent("weather")
        if fm.fileExists(atPath: weatherPath.path) {
            weatherDir = weatherPath
        }
    }

    func pixelFont(size: CGFloat) -> Font {
        if fontLoaded {
            return .custom("ChillBitmap_16px", size: size)
        }
        return .system(size: size, weight: .medium, design: .monospaced)
    }

    func randomEmojiImages(count: Int) -> [NSImage] {
        guard !emojiFiles.isEmpty else { return [] }
        let picked = emojiFiles.shuffled().prefix(count)
        return picked.compactMap { cachedImage(url: $0) }
    }

    func stableEmojiImage(seed: Int) -> NSImage? {
        guard !emojiFiles.isEmpty else { return nil }
        let idx = abs(seed) % emojiFiles.count
        return cachedImage(url: emojiFiles[idx])
    }

    func weatherImage(desc: String?, fallbackIcon: String? = nil) -> NSImage? {
        guard let dir = weatherDir else { return nil }
        let name = resolveWeatherIconName(desc: desc ?? "", fallback: fallbackIcon ?? "unknown")
        let url = dir.appendingPathComponent("\(name).png")
        if let img = cachedImage(url: url) {
            return img
        }
        return cachedImage(url: dir.appendingPathComponent("unknown.png"))
    }

    private func resolveWeatherIconName(desc: String, fallback: String) -> String {
        let map: [String: String] = [
            "晴": "sun",
            "多云": "sun-cloud",
            "阴": "cloud",
            "雾": "fog",
            "毛毛雨": "drizzle",
            "小雨": "light-rain",
            "中雨": "rain",
            "大雨": "heavy-rain",
            "暴雨": "downpour",
            "阵雨": "shower",
            "冻雨": "freezing",
            "冰雹": "hail",
            "小雪": "light-snow",
            "中雪": "snow",
            "大雪": "heavy-snow",
            "阵雪": "snow-shower",
            "暴风雪": "blizzard",
            "雨夹雪": "sleet",
            "雷阵雨": "storm",
            "雷雪": "thundersnow",
        ]
        if let exact = map[desc] {
            return exact
        }
        for (k, v) in map where desc.contains(k) {
            return v
        }
        let hour = Calendar.current.component(.hour, from: Date())
        let isNight = hour < 6 || hour >= 19
        if fallback == "sun" || fallback == "clear" {
            return isNight ? "night" : "sun"
        }
        if fallback == "sun-cloud" || fallback == "cloud" {
            return isNight ? "night-cloud" : "sun-cloud"
        }
        return fallback.isEmpty ? "unknown" : fallback
    }

    private func cachedImage(url: URL) -> NSImage? {
        if let hit = imageCache[url.path] {
            return hit
        }
        guard let img = NSImage(contentsOf: url) else { return nil }
        imageCache[url.path] = img
        return img
    }
}

/// 锐利近邻放大的像素位图组件，绝不发糊。
struct PixelBitmap: View {
    let image: NSImage
    var size: CGFloat = 24

    var body: some View {
        Image(nsImage: image)
            .interpolation(.none)
            .resizable()
            .aspectRatio(contentMode: .fit)
            .frame(width: size, height: size)
    }
}
