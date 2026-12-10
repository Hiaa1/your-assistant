import AppKit
import SwiftUI

/// 方案 C：复古彩绘 16×16 像素图标体系（1px 硬黑轮廓 + 按功能低饱和分色 + 选中态自动高对比适配）。
enum PixelIconKind: CaseIterable {
    case today
    case eink
    case mail
    case review
    case traffic
    case blog
    case search
    case brandMac
    case sidebar
    case command
    case refresh
    case mailSync
    case clockMini

    static func forSection(_ section: NavSection) -> PixelIconKind {
        switch section {
        case .today: return .today
        case .eink: return .eink
        case .mail: return .mail
        case .review: return .review
        case .traffic: return .traffic
        case .blog: return .blog
        case .search: return .search
        }
    }

    var accentColor: Color {
        switch self {
        case .today: return Color(red: 0.90, green: 0.62, blue: 0.14)      // 暖金太阳
        case .eink: return Color(red: 0.78, green: 0.18, blue: 0.18)       // 朱砂墨水屏
        case .mail: return Color(red: 0.24, green: 0.50, blue: 0.76)       // 复古蓝信封
        case .review: return Color(red: 0.64, green: 0.40, blue: 0.22)     // 牛皮纸复盘
        case .traffic: return Color(red: 0.16, green: 0.58, blue: 0.39)    // 翠绿流量
        case .blog: return Color(red: 0.54, green: 0.30, blue: 0.70)       // 复古紫钢笔
        case .search: return Color(red: 0.82, green: 0.45, blue: 0.16)     // 琥珀放大镜
        case .brandMac: return Color(red: 0.22, green: 0.66, blue: 0.42)   // 荧光绿笑脸
        case .sidebar: return Color(red: 0.36, green: 0.48, blue: 0.64)
        case .command: return Color(red: 0.54, green: 0.30, blue: 0.70)
        case .refresh: return Color(red: 0.16, green: 0.58, blue: 0.39)
        case .mailSync: return Color(red: 0.24, green: 0.50, blue: 0.76)
        case .clockMini: return Color(red: 0.78, green: 0.18, blue: 0.18)
        }
    }

    /// 16×16 字符网格：`.` 透明，`#` 轮廓，`w` 纸白底，`r` 主题分色，`s` 暗底（小电脑屏幕等）
    var grid: [String] {
        switch self {
        case .today:
            return [
                "......#..#......",
                "..#...#..#...#..",
                "...#........#...",
                ".....######.....",
                "....#wwwwww#....",
                ".##.#wwrrww#.##.",
                "....#wrrrrw#....",
                "....#wrrrrw#....",
                "....#wwrrww#....",
                ".##.#wwwwww#.##.",
                ".....######.....",
                "...#........#...",
                "..#...#..#...#..",
                "......#..#......",
                "................",
                "................",
            ]
        case .eink:
            return [
                "................",
                ".##############.",
                "#wwwwwwwwwwwwww#",
                "#w############w#",
                "#w#wwwwwwwwwr#w#",
                "#w#w####wwwrr#w#",
                "#w#wwwwwwwwww#w#",
                "#w#w######www#w#",
                "#w#w####wwwww#w#",
                "#w#wwwwwwwwwr#w#",
                "#w############w#",
                "#wwwwwwwwwwwwww#",
                ".##############.",
                ".....######.....",
                "................",
                "................",
            ]
        case .mail:
            return [
                "................",
                "................",
                ".##############.",
                "#wwwwwwwwwwwwww#",
                "##wwwwwwwwwwww##",
                "#w##wwwwwwww##w#",
                "#www##wwww##www#",
                "#wwwww#rr#wwwww#",
                "#wwww##rr##wwww#",
                "#www#wwwwww#www#",
                "#ww#wwwwwwww#ww#",
                "#wwwwwwwwwwwwww#",
                ".##############.",
                "................",
                "................",
                "................",
            ]
        case .review:
            return [
                "..###########...",
                "..#wwwwwwwww#...",
                "..#w####wwr##...",
                "..#wwwwwwwrr#...",
                "..#w######rr#...",
                "..#wwwwwwwr##...",
                "..#w#####www#...",
                "..#wwwwwwwww#...",
                "..#w######ww#...",
                "..#wwwwwwwww#...",
                "..#w####wwww#...",
                "..#wwwwwwwww#...",
                "..###########...",
                "...###########..",
                "................",
                "................",
            ]
        case .traffic:
            return [
                "................",
                ".........#......",
                "........###.....",
                ".......#####....",
                ".........r......",
                "...#.....r......",
                "...#.....r......",
                "...r.....r......",
                "...r.....r......",
                "...r............",
                ".#####..........",
                "..###...........",
                "...#............",
                ".##############.",
                "................",
                "................",
            ]
        case .blog:
            return [
                "..........###...",
                ".........#rrr#..",
                "........#rrrr#..",
                ".......#www##...",
                "......#www#.....",
                ".....#www#......",
                "....#www#.......",
                "...#www#........",
                "..#www#.........",
                "..#ww#..........",
                "..#w#...........",
                "..##............",
                ".##############.",
                "................",
                "................",
                "................",
            ]
        case .search:
            return [
                "....######......",
                "..##wwwwww##....",
                ".#wwwwwwwwww#...",
                ".#wwwrrrrwww#...",
                "#wwwrwwwwrwww#..",
                "#wwwrwwwwrwww#..",
                ".#wwwrrrrwww#...",
                ".#wwwwwwwwww#...",
                "..##wwwwww##....",
                "....######.#....",
                "...........##...",
                "............##..",
                ".............##.",
                "..............#.",
                "................",
                "................",
            ]
        case .brandMac:
            return [
                "...##########...",
                "..#wwwwwwwwww#..",
                "..#w########w#..",
                "..#w#ssssss#w#..",
                "..#w#srssrs#w#..",
                "..#w#ssssss#w#..",
                "..#w#srrrrs#w#..",
                "..#w########w#..",
                "..#wwwwwwwwww#..",
                "..#w##www###w#..",
                "..#wwwwwwwwww#..",
                "...##########...",
                "....########....",
                "................",
                "................",
                "................",
            ]
        case .sidebar:
            return [
                "................",
                ".##############.",
                "#rrrr#wwwwwwww#.",
                "#rrrr#wwwwwwww#.",
                "#rrrr#wwwwwwww#.",
                "#rrrr#wwwwwwww#.",
                "#rrrr#wwwwwwww#.",
                "#rrrr#wwwwwwww#.",
                "#rrrr#wwwwwwww#.",
                "#rrrr#wwwwwwww#.",
                "#rrrr#wwwwwwww#.",
                "#rrrr#wwwwwwww#.",
                ".##############.",
                "................",
                "................",
                "................",
            ]
        case .command:
            return [
                "................",
                "..###......###..",
                ".#rrr#....#rrr#.",
                ".#r#r#....#r#r#.",
                "..####....####..",
                "....########....",
                "....#w####w#....",
                "....#w####w#....",
                "....########....",
                "..####....####..",
                ".#r#r#....#r#r#.",
                ".#rrr#....#rrr#.",
                "..###......###..",
                "................",
                "................",
                "................",
            ]
        case .refresh:
            return [
                "................",
                ".....######.....",
                "...##rrrrrr##...",
                "..#rr######rr#..",
                ".#rr#......#rr#.",
                ".#r#.......#rrr#",
                ".#r#........###.",
                "................",
                ".###........#r#.",
                "#rrr#.......#r#.",
                ".#rr#......#rr#.",
                "..#rr######rr#..",
                "...##rrrrrr##...",
                ".....######.....",
                "................",
                "................",
            ]
        case .mailSync:
            return [
                "................",
                ".############...",
                "#wwwwwwwwwwww#..",
                "##wwwwwwwwww##..",
                "#w##wwwwww##w#..",
                "#www######www#..",
                "#wwwwwwwwwwww#..",
                "#wwwwwww#####...",
                ".#######rrrrr#..",
                ".......#r###r#..",
                ".......#r#.#r#..",
                ".......#rrrrr#..",
                "........#####...",
                "................",
                "................",
                "................",
            ]
        case .clockMini:
            return [
                "....########....",
                "..##wwwwwwww##..",
                ".#wwwww#wwwwww#.",
                ".#wwwww#wwwwww#.",
                "#wwwwww#wwwwwww#",
                "#wwwwww#wwwwwww#",
                "#wwwwww#rrrrwww#",
                "#wwwwww#wwwwwww#",
                ".#wwwwwwwwwwww#.",
                ".#wwwwwwwwwwww#.",
                "..##wwwwwwww##..",
                "....########....",
                "................",
                "................",
                "................",
                "................",
            ]
        }
    }
}

/// SwiftUI 原生 16×16 锐利像素图标视图。
struct PixelIconView: View {
    let kind: PixelIconKind
    var size: CGFloat = 20
    var inverted: Bool = false

    var body: some View {
        let grid = kind.grid
        let accent = kind.accentColor
        let outline: Color = inverted ? .white : Theme.ink
        let fill: Color = inverted ? Color.white.opacity(0.16) : Theme.paper
        let screen: Color = inverted ? Color.white.opacity(0.12) : Theme.clockBg

        Canvas { ctx, canvasSize in
            let cell = min(canvasSize.width, canvasSize.height) / 16.0
            for (r, row) in grid.enumerated() {
                for (c, ch) in row.enumerated() {
                    let color: Color?
                    switch ch {
                    case "#": color = outline
                    case "w": color = fill
                    case "r": color = inverted ? brighten(accent) : accent
                    case "s": color = screen
                    default: color = nil
                    }
                    if let color {
                        let rect = CGRect(
                            x: floor(CGFloat(c) * cell),
                            y: floor(CGFloat(r) * cell),
                            width: ceil(cell),
                            height: ceil(cell)
                        )
                        ctx.fill(Path(rect), with: .color(color))
                    }
                }
            }
        }
        .frame(width: size, height: size)
        .allowsHitTesting(false)
    }

    /// 选中态深色背景时略提亮模块强调色，让分色依然鲜明清晰。
    private func brighten(_ color: Color) -> Color {
        switch kind {
        case .today: return Color(red: 1.0, green: 0.78, blue: 0.30)
        case .eink: return Color(red: 1.0, green: 0.44, blue: 0.40)
        case .mail: return Color(red: 0.48, green: 0.76, blue: 1.0)
        case .review: return Color(red: 0.92, green: 0.68, blue: 0.46)
        case .traffic: return Color(red: 0.40, green: 0.90, blue: 0.62)
        case .blog: return Color(red: 0.80, green: 0.58, blue: 0.98)
        case .search: return Color(red: 1.0, green: 0.68, blue: 0.34)
        default: return color
        }
    }
}

/// 生成 macOS 顶部系统状态栏专用的锐利像素模板图标（自动适配浅/深色状态栏）。
enum MenuBarPixelIcon {
    private static let macGrid: [String] = [
        "...##########...",
        "..#..........#..",
        "..#.########.#..",
        "..#.#......#.#..",
        "..#.#.#..#.#.#..",
        "..#.#......#.#..",
        "..#.#.####.#.#..",
        "..#.########.#..",
        "..#..........#..",
        "..#.##...###.#..",
        "..#..........#..",
        "...##########...",
        "....########....",
        "................",
        "................",
        "................",
    ]

    private static let timerGrid: [String] = [
        ".....######.....",
        ".......##.......",
        "....########....",
        "..##........##..",
        ".#.....##.....#.",
        ".#.....##.....#.",
        "#......##......#",
        "#......#####...#",
        "#..............#",
        ".#............#.",
        ".#............#.",
        "..##........##..",
        "....########....",
        "...##......##...",
        "................",
        "................",
    ]

    static let idleImage: NSImage = renderTemplate(grid: macGrid)
    static let timerImage: NSImage = renderTemplate(grid: timerGrid)

    private static func renderTemplate(grid: [String]) -> NSImage {
        let px = 32
        guard let rep = NSBitmapImageRep(
            bitmapDataPlanes: nil,
            pixelsWide: px,
            pixelsHigh: px,
            bitsPerSample: 8,
            samplesPerPixel: 4,
            hasAlpha: true,
            isPlanar: false,
            colorSpaceName: .deviceRGB,
            bytesPerRow: 0,
            bitsPerPixel: 0
        ) else {
            return NSImage(size: NSSize(width: 18, height: 18))
        }

        NSGraphicsContext.saveGraphicsState()
        let gctx = NSGraphicsContext(bitmapImageRep: rep)!
        NSGraphicsContext.current = gctx
        let ctx = gctx.cgContext
        ctx.setShouldAntialias(false)
        ctx.setFillColor(NSColor.black.cgColor)

        let scale = 2
        for (r, row) in grid.enumerated() {
            for (c, ch) in row.enumerated() where ch == "#" {
                let x = c * scale
                let y = (15 - r) * scale
                ctx.fill(CGRect(x: x, y: y, width: scale, height: scale))
            }
        }
        NSGraphicsContext.restoreGraphicsState()

        let img = NSImage(size: NSSize(width: 18, height: 18))
        img.addRepresentation(rep)
        img.isTemplate = true
        return img
    }
}
