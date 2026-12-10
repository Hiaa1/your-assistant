import SwiftUI

/// Classic Macintosh（System 7 / Mac OS Platinum）复古像素原生设计系统。
/// - 暖象牙点阵桌布 + Pinstripe 水平细条纹标题栏 + 1.5px 硬黑线描边
/// - Classic Mac 圆角黑框按键（默认按钮带标志性双环外框，按下反白黑底白字）
/// - 投影严格隔离在底层背景图形上，绝不穿透污染任何点阵文字
enum Theme {
    static let contentMaxWidth: CGFloat = 1160

    // Classic Macintosh 暖象牙 / Platinum 色盘
    static let desktop = Color(red: 0.906, green: 0.894, blue: 0.863)         // 暖象牙复古桌布
    static let sidebarBg = Color(red: 0.945, green: 0.937, blue: 0.914)       // Platinum 侧边栏
    static let window = Color(red: 0.980, green: 0.976, blue: 0.961)          // 窗体暖白
    static let windowLight = Color(red: 0.949, green: 0.941, blue: 0.922)     // 浅灰内面板
    static let paper = Color(red: 0.996, green: 0.992, blue: 0.976)           // 纸白
    static let paperLine = Color(red: 0.85, green: 0.835, blue: 0.80)

    static let ink = Color(red: 0.10, green: 0.10, blue: 0.11)                // 纯正墨黑
    static let mutedInk = Color(red: 0.36, green: 0.35, blue: 0.33)
    static let faintInk = Color(red: 0.54, green: 0.52, blue: 0.49)

    static let border = Color(red: 0.13, green: 0.13, blue: 0.14)             // Classic Mac 锐利黑边
    static let softBorder = Color(red: 0.72, green: 0.70, blue: 0.66)
    static let stripeColor = Color(red: 0.18, green: 0.18, blue: 0.19).opacity(0.28)

    // 克制点缀色（与方案 C 复古彩绘像素图标完全同源的高对比语义色）
    static let accent = Color(red: 0.12, green: 0.12, blue: 0.14)             // Classic Mac 炭黑主强调
    static let vermilion = Color(red: 0.78, green: 0.17, blue: 0.15)          // 朱砂红：重点/告警/跳秒/峰值
    static let cobalt = Color(red: 0.11, green: 0.34, blue: 0.62)             // 复古钴蓝：邮件/日期/地点/链接
    static let amberInk = Color(red: 0.65, green: 0.34, blue: 0.05)           // 深琥珀棕：天气温度/时长/直连
    static let focusBg = Color(red: 0.94, green: 0.92, blue: 0.98)            // 柔和淡紫专注底
    static let focusTint = Color(red: 0.36, green: 0.16, blue: 0.68)          // 复古靛紫：番茄钟专注/复盘高亮
    static let selectBg = Color(red: 0.12, green: 0.12, blue: 0.14)           // Classic Mac 反白选中
    static let urgent = Color(red: 0.78, green: 0.15, blue: 0.15)
    static let warning = Color(red: 0.72, green: 0.44, blue: 0.06)
    static let green = Color(red: 0.08, green: 0.46, blue: 0.28)              // 复古翠绿：在线/完成/上传/正常

    static let clockBg = Color(red: 0.11, green: 0.12, blue: 0.11)            // 复古黑底液晶
    static let clockGreen = Color(red: 0.36, green: 0.90, blue: 0.48)         // 柔和荧光绿
    static let mintText = Color(red: 0.88, green: 0.92, blue: 0.90)

    // Classic Apple 六色复古细彩虹条
    static let rainbow: [Color] = [
        Color(red: 0.38, green: 0.73, blue: 0.27),
        Color(red: 0.96, green: 0.74, blue: 0.18),
        Color(red: 0.94, green: 0.49, blue: 0.18),
        Color(red: 0.85, green: 0.22, blue: 0.24),
        Color(red: 0.56, green: 0.26, blue: 0.63),
        Color(red: 0.16, green: 0.55, blue: 0.84),
    ]

    static func sectionTint(_ section: NavSection) -> Color {
        switch section {
        case .today: return amberInk
        case .eink: return vermilion
        case .mail: return cobalt
        case .review: return focusTint
        case .traffic: return green
        case .blog: return focusTint
        case .search: return amberInk
        }
    }

    static func pixelFont(_ size: CGFloat) -> Font {
        // 统一大号点阵基准（底线 15pt，正文约 17-18.5pt，保证长期阅读清晰舒展）
        let scaled = max(15.0, size + 4.5)
        return PixelAssets.shared.pixelFont(size: scaled)
    }

    static func formatDuration(_ seconds: Int) -> String {
        let clamped = max(0, seconds)
        let hours = clamped / 3600
        let minutes = (clamped % 3600) / 60
        let secs = clamped % 60
        if hours > 0 {
            return String(format: "%d:%02d:%02d", hours, minutes, secs)
        }
        return String(format: "%02d:%02d", minutes, secs)
    }

    static func shortDateTime(_ iso: String) -> String {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        let date = formatter.date(from: iso) ?? ISO8601DateFormatter().date(from: iso)
        guard let date else { return String(iso.prefix(16)) }
        let out = DateFormatter()
        out.locale = Locale(identifier: "zh_CN")
        out.dateFormat = Calendar.current.isDateInToday(date) ? "HH:mm" : "MM-dd HH:mm"
        return out.string(from: date)
    }
}

// MARK: - Classic Macintosh 桌布（1px 温暖点阵）

struct MacDesktopBackground: View {
    var body: some View {
        ZStack {
            Theme.desktop
            Canvas { ctx, size in
                let step: CGFloat = 4
                var y: CGFloat = 0
                var row = 0
                while y < size.height {
                    var x: CGFloat = (row % 2 == 0) ? 0 : 2
                    while x < size.width {
                        ctx.fill(
                            Path(CGRect(x: x, y: y, width: 1, height: 1)),
                            with: .color(Color.black.opacity(0.055))
                        )
                        x += step
                    }
                    y += step
                    row += 1
                }
            }
        }
        .ignoresSafeArea()
    }
}

/// 经典 Classic Apple 六色极细装饰条。
struct MacRainbowBar: View {
    var height: CGFloat = 3

    var body: some View {
        HStack(spacing: 0) {
            ForEach(Array(Theme.rainbow.enumerated()), id: \.offset) { _, color in
                color
            }
        }
        .frame(height: height)
    }
}

/// Classic Macintosh 标志性 Pinstripe 水平细条纹标题栏。
struct MacTitleBar<Trailing: View>: View {
    let title: String
    var showCloseBox: Bool = true
    var onClose: (() -> Void)? = nil
    @ViewBuilder var trailing: () -> Trailing

    init(
        title: String,
        showCloseBox: Bool = true,
        onClose: (() -> Void)? = nil,
        @ViewBuilder trailing: @escaping () -> Trailing = { EmptyView() }
    ) {
        self.title = title
        self.showCloseBox = showCloseBox
        self.onClose = onClose
        self.trailing = trailing
    }

    var body: some View {
        ZStack {
            // Classic Mac 六道细横条纹底纹
            VStack(spacing: 2) {
                ForEach(0 ..< 5, id: \.self) { _ in
                    Rectangle()
                        .fill(Theme.stripeColor)
                        .frame(height: 1)
                }
            }
            .padding(.horizontal, 8)

            HStack(spacing: 8) {
                if showCloseBox {
                    Button {
                        onClose?()
                    } label: {
                        Rectangle()
                            .fill(Theme.window)
                            .frame(width: 11, height: 11)
                            .overlay(Rectangle().strokeBorder(Theme.border, lineWidth: 1.2))
                            .padding(2)
                            .background(Theme.windowLight)
                    }
                    .buttonStyle(.plain)
                    .allowsHitTesting(onClose != nil)
                }

                Text(title)
                    .font(Theme.pixelFont(12.5))
                    .foregroundStyle(Theme.ink)
                    .pixelBold()
                    .padding(.horizontal, 8)
                    .padding(.vertical, 1)
                    .background(Theme.windowLight)
                    .lineLimit(1)

                Spacer()

                trailing()
                    .background(Theme.windowLight)
            }
            .padding(.horizontal, 8)
        }
        .frame(height: 38)
        .background(Theme.windowLight)
        .overlay(
            Rectangle()
                .fill(Theme.border)
                .frame(height: 1.5),
            alignment: .bottom
        )
    }
}

/// Classic Macintosh 复古窗口容器（Pinstripe 标题栏 + 1.5px 硬黑边 + 干净的底板硬投影）。
struct MacWindowBox<HeaderTrailing: View, Content: View>: View {
    let title: String
    var bodyBackground: Color = Theme.window
    var showCloseBox: Bool = true
    var onClose: (() -> Void)? = nil
    @ViewBuilder var headerTrailing: () -> HeaderTrailing
    @ViewBuilder var content: () -> Content

    init(
        title: String,
        bodyBackground: Color = Theme.window,
        showCloseBox: Bool = true,
        onClose: (() -> Void)? = nil,
        @ViewBuilder headerTrailing: @escaping () -> HeaderTrailing = { EmptyView() },
        @ViewBuilder content: @escaping () -> Content
    ) {
        self.title = title
        self.bodyBackground = bodyBackground
        self.showCloseBox = showCloseBox
        self.onClose = onClose
        self.headerTrailing = headerTrailing
        self.content = content
    }

    var body: some View {
        VStack(spacing: 0) {
            MacTitleBar(title: title, showCloseBox: showCloseBox, onClose: onClose, trailing: headerTrailing)
            content()
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(bodyBackground)
        }
        .clipShape(RoundedRectangle(cornerRadius: 4, style: .continuous))
        .background(
            RoundedRectangle(cornerRadius: 4, style: .continuous)
                .fill(Theme.window)
                .shadow(color: Color.black.opacity(0.22), radius: 0, x: 3, y: 3)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 4, style: .continuous)
                .strokeBorder(Theme.border, lineWidth: 1.5)
        )
    }
}

/// Classic Macintosh 便签纸卡片（细腻横线 + 折角标记 + 干净底板投影）。
struct MacNoteCard<Content: View>: View {
    let title: String
    var badge: String = ""
    @ViewBuilder var content: () -> Content

    var body: some View {
        VStack(spacing: 0) {
            HStack {
                Text(title)
                    .font(Theme.pixelFont(12.5))
                    .foregroundStyle(Theme.ink)
                    .pixelBold()
                Spacer()
                if !badge.isEmpty {
                    Text(badge)
                        .font(Theme.pixelFont(11))
                        .foregroundStyle(Theme.vermilion)
                        .pixelBold()
                }
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 6)
            .background(Theme.windowLight)
            .overlay(Rectangle().fill(Theme.border).frame(height: 1), alignment: .bottom)

            ZStack(alignment: .topLeading) {
                Canvas { ctx, size in
                    var y: CGFloat = 24
                    while y < size.height {
                        var path = Path()
                        path.move(to: CGPoint(x: 0, y: y))
                        path.addLine(to: CGPoint(x: size.width, y: y))
                        ctx.stroke(path, with: .color(Theme.paperLine.opacity(0.45)), lineWidth: 1)
                        y += 24
                    }
                }
                content()
                    .padding(14)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            .background(Theme.paper)
        }
        .clipShape(RoundedRectangle(cornerRadius: 4, style: .continuous))
        .background(
            RoundedRectangle(cornerRadius: 4, style: .continuous)
                .fill(Theme.paper)
                .shadow(color: Color.black.opacity(0.18), radius: 0, x: 3, y: 3)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 4, style: .continuous)
                .strokeBorder(Theme.border, lineWidth: 1.5)
        )
    }
}

/// Classic Macintosh 按钮：圆角硬黑描边；`prominent` 带经典双环外圈/反白强调；按下反白并下沉 1px。
struct MacButtonStyle: ButtonStyle {
    var prominent: Bool = false
    var danger: Bool = false
    var compact: Bool = false

    func makeBody(configuration: Configuration) -> some View {
        let pressed = configuration.isPressed
        let bg: Color = {
            if danger { return pressed ? Theme.ink : Theme.vermilion }
            if prominent { return pressed ? Theme.window : Theme.ink }
            return pressed ? Theme.ink : Theme.paper
        }()
        let fg: Color = {
            if danger { return .white }
            if prominent { return pressed ? Theme.ink : .white }
            return pressed ? .white : Theme.ink
        }()

        configuration.label
            .font(Theme.pixelFont(compact ? 11.5 : 13))
            .foregroundStyle(fg)
            .padding(.horizontal, compact ? 10 : 14)
            .padding(.vertical, compact ? 5 : 7)
            .contentShape(Rectangle())
            .background(
                RoundedRectangle(cornerRadius: 5, style: .continuous)
                    .fill(bg)
                    .shadow(
                        color: pressed ? .clear : Color.black.opacity(0.18),
                        radius: 0,
                        x: 1.5,
                        y: 1.5
                    )
            )
            .overlay(
                RoundedRectangle(cornerRadius: 5, style: .continuous)
                    .strokeBorder(danger ? Theme.vermilion : Theme.border, lineWidth: 1.4)
            )
            .contentShape(Rectangle())
            .offset(x: pressed ? 1 : 0, y: pressed ? 1 : 0)
    }
}

/// Classic Macintosh 文本输入槽（纯白底 + 1.5px 锐利黑框）。
struct MacInputFieldModifier: ViewModifier {
    func body(content: Content) -> some View {
        content
            .padding(.horizontal, 10)
            .padding(.vertical, 6)
            .background(
                RoundedRectangle(cornerRadius: 4, style: .continuous)
                    .fill(Color.white)
            )
            .overlay(
                RoundedRectangle(cornerRadius: 4, style: .continuous)
                    .strokeBorder(Theme.border, lineWidth: 1.5)
            )
    }
}

extension View {
    func macInputField() -> some View {
        modifier(MacInputFieldModifier())
    }

    /// 点阵字体无内置 Bold 字重，用 0.55px 水平微叠加实现锐利无模糊的复古加粗效果。
    func pixelBold(_ active: Bool = true) -> some View {
        overlay(
            Group {
                if active {
                    self.offset(x: 0.55, y: 0)
                }
            }
            .allowsHitTesting(false)
        )
    }
}
