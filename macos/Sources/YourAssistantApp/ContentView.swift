import AppKit
import SwiftUI

/// Classic Macintosh（System 7 / Platinum）复古像素 App 主壳。
struct ContentView: View {
    @ObservedObject var store: AppStore
    @ObservedObject var backend: BackendManager
    @State private var sidebarCollapsed: Bool = false
    @State private var hoveredSection: NavSection?
    @State private var showWeatherDialog: Bool = false

    var body: some View {
        ZStack {
            MacDesktopBackground()

            HStack(spacing: 0) {
                if !sidebarCollapsed {
                    macSidebar
                        .frame(width: 248)
                        .transition(.move(edge: .leading))
                }

                ZStack(alignment: .bottom) {
                    VStack(spacing: 0) {
                        macTopMenuBar
                        detailContent
                            .frame(maxWidth: .infinity, maxHeight: .infinity)
                    }

                    if let toast = store.toastMessage {
                        toastBanner(toast)
                            .padding(.bottom, 18)
                            .transition(.move(edge: .bottom).combined(with: .opacity))
                    }
                }
                .animation(.easeInOut(duration: 0.16), value: store.toastMessage)
            }

            if store.showGreetingDialog {
                greetingModalOverlay
                    .transition(.opacity)
                    .zIndex(50)
            }

            if showWeatherDialog, let weather = store.bootstrap?.weather {
                weatherModalOverlay(weather)
                    .transition(.opacity)
                    .zIndex(55)
            }
        }
        .animation(.easeInOut(duration: 0.18), value: sidebarCollapsed)
        .animation(.easeInOut(duration: 0.18), value: store.showGreetingDialog)
        .animation(.easeInOut(duration: 0.18), value: showWeatherDialog)
        .frame(minWidth: 1040, minHeight: 680)
        .preferredColorScheme(.light)
    }

    // MARK: - 极简顶栏（天气严格水平居中，右上角仅留刷新按钮）

    private var macTopMenuBar: some View {
        VStack(spacing: 0) {
            ZStack {
                HStack(spacing: 12) {
                    Button {
                        sidebarCollapsed.toggle()
                    } label: {
                        PixelIconView(kind: .sidebar, size: 17)
                    }
                    .buttonStyle(MacButtonStyle(compact: true))
                    .help(sidebarCollapsed ? "展开侧边栏" : "收起侧边栏")

                    Text(store.selectedSection.rawValue)
                        .font(Theme.pixelFont(14))
                        .foregroundStyle(Theme.sectionTint(store.selectedSection))
                        .pixelBold()

                    Spacer()

                    Button {
                        Task { await store.refreshAll(includeWeather: true) }
                    } label: {
                        PixelIconView(kind: .refresh, size: 17)
                    }
                    .buttonStyle(MacButtonStyle(compact: true))
                    .disabled(store.isRefreshing)
                    .help("刷新数据与天气")
                }

                // 绝对水平居中的像素天气条（与下方看板大时钟共中轴线）
                if let weather = store.bootstrap?.weather, let temp = weather.temp, !temp.isEmpty {
                    Button {
                        showWeatherDialog = true
                    } label: {
                        HStack(spacing: 7) {
                            if let img = PixelAssets.shared.weatherImage(
                                desc: weather.desc,
                                fallbackIcon: weather.einkIcon ?? weather.icon
                            ) {
                                PixelBitmap(image: img, size: 24)
                            }
                            Text("\(temp)°")
                                .font(Theme.pixelFont(14))
                                .foregroundStyle(Theme.amberInk)
                                .pixelBold()
                            if let desc = weather.desc, !desc.isEmpty {
                                Text(desc)
                                    .font(Theme.pixelFont(12.5))
                                    .foregroundStyle(Theme.cobalt)
                                    .pixelBold()
                            }
                            if let low = weather.low, let high = weather.high, !low.isEmpty, !high.isEmpty {
                                Text("\(low)°–\(high)°")
                                    .font(Theme.pixelFont(11))
                                    .foregroundStyle(Theme.mutedInk)
                            }
                        }
                        .padding(.horizontal, 8)
                        .padding(.vertical, 3)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .help("点击查看今日天气详情")
                }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 7)
            .background(Theme.windowLight)

            Rectangle()
                .fill(Theme.border)
                .frame(height: 1.5)
        }
    }

    // MARK: - Classic Macintosh Platinum 侧边栏

    private var macSidebar: some View {
        VStack(alignment: .leading, spacing: 0) {
            MacRainbowBar(height: 3)

            // 品牌头
            HStack(spacing: 10) {
                ZStack {
                    RoundedRectangle(cornerRadius: 5, style: .continuous)
                        .fill(Theme.paper)
                        .frame(width: 36, height: 36)
                        .overlay(
                            RoundedRectangle(cornerRadius: 5, style: .continuous)
                                .strokeBorder(Theme.border, lineWidth: 1.5)
                        )
                    PixelIconView(kind: .brandMac, size: 24)
                }
                Text("个人助手")
                    .font(Theme.pixelFont(16))
                    .foregroundStyle(Theme.ink)
                    .pixelBold()
                Spacer()
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 12)
            .overlay(Rectangle().fill(Theme.softBorder).frame(height: 1), alignment: .bottom)

            // 5 个主单元导航（今日 / 墨水屏 / 收件箱 / 每日复盘 / 知识检索）
            VStack(spacing: 5) {
                ForEach(NavSection.allCases) { section in
                    sidebarItem(section)
                }
            }
            .padding(10)

            Rectangle()
                .fill(Theme.softBorder.opacity(0.7))
                .frame(height: 1)
                .padding(.horizontal, 12)

            // 快捷工具区
            VStack(alignment: .leading, spacing: 6) {
                Text("快捷操作")
                    .font(Theme.pixelFont(10.5))
                    .foregroundStyle(Theme.faintInk)
                    .padding(.horizontal, 2)

                Button {
                    store.onToggleQuickBar?()
                } label: {
                    HStack(spacing: 7) {
                        PixelIconView(kind: .command, size: 16)
                        Text("快速指令")
                        Spacer()
                        Text("⌥SPC")
                            .font(Theme.pixelFont(10))
                            .foregroundStyle(Theme.faintInk)
                    }
                }
                .buttonStyle(MacButtonStyle(compact: true))

                Button {
                    Task { await store.syncMailNow() }
                } label: {
                    HStack(spacing: 7) {
                        PixelIconView(kind: .mailSync, size: 16)
                        Text(store.isSyncingMail ? "同步中…" : "拉取未读邮件")
                        Spacer()
                    }
                }
                .buttonStyle(MacButtonStyle(compact: true))
                .disabled(store.isSyncingMail)
            }
            .padding(10)

            Spacer()

            // 历史与网页版入口（博客与流量已原生内置到侧边栏）
            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: 6) {
                    webMiniButton("任务历史", path: "tasks")
                    webMiniButton("网页版", path: "")
                }
            }
            .padding(.horizontal, 10)
            .padding(.bottom, 10)

            // 底部后台状态
            HStack(spacing: 7) {
                Circle()
                    .fill(backend.status.isHealthy ? Theme.green : Theme.warning)
                    .frame(width: 7, height: 7)
                Text(backend.status.isHealthy ? "后台运行中" : "后台未连接")
                    .font(Theme.pixelFont(11))
                    .foregroundStyle(backend.status.isHealthy ? Theme.green : Theme.warning)
                    .pixelBold()
                Spacer()
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 7)
            .background(
                RoundedRectangle(cornerRadius: 4, style: .continuous)
                    .fill(Theme.paper)
            )
            .overlay(
                RoundedRectangle(cornerRadius: 4, style: .continuous)
                    .strokeBorder(Theme.border, lineWidth: 1.2)
            )
            .padding(10)
        }
        .background(Theme.sidebarBg)
        .overlay(
            Rectangle()
                .fill(Theme.border)
                .frame(width: 1.5),
            alignment: .trailing
        )
    }

    private func sidebarItem(_ section: NavSection) -> some View {
        let active = store.selectedSection == section
        let hovered = hoveredSection == section
        return Button {
            store.selectedSection = section
        } label: {
            HStack(spacing: 10) {
                PixelIconView(
                    kind: PixelIconKind.forSection(section),
                    size: 20,
                    inverted: active
                )
                Text(section.rawValue)
                    .font(Theme.pixelFont(13.5))
                    .pixelBold(active)
                Spacer(minLength: 4)
                sidebarBadge(for: section, active: active)
            }
            .foregroundStyle(active ? .white : Theme.ink)
            .padding(.horizontal, 10)
            .padding(.vertical, 9)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(
                RoundedRectangle(cornerRadius: 5, style: .continuous)
                    .fill(
                        active
                            ? Theme.selectBg
                            : (hovered ? Color.black.opacity(0.07) : Color.white.opacity(0.001))
                    )
            )
            .overlay(
                RoundedRectangle(cornerRadius: 5, style: .continuous)
                    .strokeBorder(
                        active ? Theme.border : (hovered ? Theme.softBorder : Color.clear),
                        lineWidth: 1.2
                    )
            )
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { isInside in
            hoveredSection = isInside ? section : (hoveredSection == section ? nil : hoveredSection)
        }
    }

    @ViewBuilder
    private func sidebarBadge(for section: NavSection, active: Bool) -> some View {
        switch section {
        case .today:
            if store.runningTask != nil {
                Text("RUN")
                    .font(Theme.pixelFont(9.5))
                    .padding(.horizontal, 4)
                    .padding(.vertical, 1)
                    .background(Theme.vermilion)
                    .foregroundStyle(.white)
            } else if !store.tasks.isEmpty {
                Text("\(store.doneTaskCount)/\(store.tasks.count)")
                    .font(Theme.pixelFont(10.5))
                    .foregroundStyle(active ? .white.opacity(0.85) : Theme.mutedInk)
            }
        case .eink:
            // 仅在推屏真正报错时显示提示点，正常状态保持干净不干扰判断
            if let err = store.einkStatus?.lastError, !err.isEmpty {
                Circle()
                    .fill(Theme.vermilion)
                    .frame(width: 6, height: 6)
            }
        case .mail:
            let unread = store.bootstrap?.mailCounts.unread ?? 0
            if unread > 0 {
                let hasUrgent = store.bootstrap?.reminders.isEmpty == false
                Text("\(unread)")
                    .font(Theme.pixelFont(10.5))
                    .padding(.horizontal, 5)
                    .padding(.vertical, 1)
                    .background(
                        RoundedRectangle(cornerRadius: 3)
                            .fill(hasUrgent ? Theme.vermilion : (active ? Color.white.opacity(0.22) : Theme.ink))
                    )
                    .foregroundStyle(.white)
            }
        case .review:
            if store.bootstrap?.review.running == true {
                Text("…").font(Theme.pixelFont(11))
            }
        case .traffic, .blog, .search:
            EmptyView()
        }
    }

    private func webMiniButton(_ title: String, path: String) -> some View {
        Button(title) {
            store.openWebDashboard(path: path)
        }
        .buttonStyle(MacButtonStyle(compact: true))
        .frame(maxWidth: .infinity)
    }

    // MARK: - 主内容区

    @ViewBuilder
    private var detailContent: some View {
        if !backend.status.isHealthy {
            backendOfflineView
        } else {
            switch store.selectedSection {
            case .today:
                TodayView(store: store)
            case .eink:
                EinkView(store: store)
            case .mail:
                MailView(store: store)
            case .review:
                ReviewView(store: store)
            case .traffic:
                TrafficView(store: store)
            case .blog:
                BlogView(store: store)
            case .search:
                SearchView(store: store)
            }
        }
    }

    private var backendOfflineView: some View {
        VStack {
            MacWindowBox(title: "本地后台", showCloseBox: false) {
                VStack(spacing: 14) {
                    if case .failed(let reason) = backend.status {
                        Text("本地后台启动异常")
                            .font(Theme.pixelFont(16))
                            .foregroundStyle(Theme.vermilion)
                        Text(reason)
                            .font(Theme.pixelFont(12.5))
                            .foregroundStyle(Theme.mutedInk)
                            .multilineTextAlignment(.center)
                        Button("重新拉起后台") {
                            Task { await store.startup() }
                        }
                        .buttonStyle(MacButtonStyle(prominent: true))
                    } else {
                        ProgressView().controlSize(.small)
                        Text(backend.status.label)
                            .font(Theme.pixelFont(13))
                            .foregroundStyle(Theme.ink)
                    }
                }
                .padding(28)
                .frame(maxWidth: .infinity)
            }
            .frame(maxWidth: 420)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    // MARK: - Classic Macintosh 每日像素问候对话框（四周随机像素 Emoji）

    private var greetingModalOverlay: some View {
        let positions: [(CGFloat, CGFloat)] = [
            (0.14, 0.16), (0.48, 0.12), (0.84, 0.16),
            (0.09, 0.48), (0.90, 0.48),
            (0.16, 0.84), (0.50, 0.88), (0.84, 0.83),
        ]

        return ZStack {
            Color.black.opacity(0.32)
                .ignoresSafeArea()
                .onTapGesture { store.dismissGreetingDialog() }

            MacWindowBox(
                title: store.bootstrap?.greeting.hello ?? "你好",
                onClose: { store.dismissGreetingDialog() }
            ) {
                GeometryReader { geo in
                    ZStack {
                        ForEach(Array(store.greetingEmojis.prefix(positions.count).enumerated()), id: \.offset) { idx, img in
                            let pos = positions[idx]
                            PixelBitmap(image: img, size: 30)
                                .opacity(0.88)
                                .position(x: geo.size.width * pos.0, y: geo.size.height * pos.1)
                        }

                        VStack(spacing: 10) {
                            Text(store.bootstrap?.greeting.hello ?? "你好")
                                .font(Theme.pixelFont(28))
                                .foregroundStyle(Theme.ink)
                            Text(store.bootstrap?.todayLabel ?? "")
                                .font(Theme.pixelFont(12.5))
                                .foregroundStyle(Theme.mutedInk)
                            if let festival = store.bootstrap?.greeting.festival, !festival.isEmpty {
                                Text("★ \(festival) ★")
                                    .font(Theme.pixelFont(12.5))
                                    .foregroundStyle(Theme.vermilion)
                            }
                            Text(store.bootstrap?.greeting.message ?? "今天也会是顺利的一天。")
                                .font(Theme.pixelFont(14.5))
                                .foregroundStyle(Theme.ink)
                                .multilineTextAlignment(.center)
                                .padding(.top, 4)

                            Button("✓ 好的") {
                                store.dismissGreetingDialog()
                            }
                            .buttonStyle(MacButtonStyle(prominent: true))
                            .padding(.top, 8)
                        }
                        .padding(.horizontal, 44)
                        .padding(.vertical, 24)
                        .background(
                            RoundedRectangle(cornerRadius: 6, style: .continuous)
                                .fill(Theme.window.opacity(0.88))
                        )
                    }
                }
                .frame(height: 274)
            }
            .frame(width: 460)
        }
    }

    private func weatherModalOverlay(_ weather: WeatherPayload) -> some View {
        ZStack {
            Color.black.opacity(0.32)
                .ignoresSafeArea()
                .onTapGesture { showWeatherDialog = false }

            MacWindowBox(
                title: weather.location ?? "今日天气",
                onClose: { showWeatherDialog = false }
            ) {
                VStack(alignment: .leading, spacing: 14) {
                    HStack(spacing: 14) {
                        if let img = PixelAssets.shared.weatherImage(
                            desc: weather.desc,
                            fallbackIcon: weather.einkIcon ?? weather.icon
                        ) {
                            PixelBitmap(image: img, size: 46)
                        }
                        VStack(alignment: .leading, spacing: 4) {
                            HStack(alignment: .firstTextBaseline, spacing: 8) {
                                Text("\(weather.temp ?? "--")°")
                                    .font(PixelAssets.shared.pixelFont(size: 40))
                                    .foregroundStyle(Theme.amberInk)
                                    .pixelBold()
                                Text(weather.desc ?? "")
                                    .font(Theme.pixelFont(16))
                                    .foregroundStyle(Theme.cobalt)
                                    .pixelBold()
                            }
                            HStack(spacing: 10) {
                                if let low = weather.low, let high = weather.high {
                                    Text("今日 \(low)° / \(high)°")
                                        .font(Theme.pixelFont(12))
                                        .foregroundStyle(Theme.mutedInk)
                                }
                                if let feels = weather.feels {
                                    Text("体感 \(feels)°")
                                        .font(Theme.pixelFont(12))
                                        .foregroundStyle(Theme.mutedInk)
                                }
                            }
                        }
                        Spacer()
                    }

                    Rectangle().fill(Theme.softBorder).frame(height: 1)

                    VStack(spacing: 8) {
                        weatherDetailRow("湿度", value: weather.humidity.map { "\($0)%" } ?? "--", tint: Theme.cobalt)
                        weatherDetailRow("风速", value: weather.wind ?? "--", tint: Theme.green)
                        weatherDetailRow("降水", value: weather.precip.map { "\($0) mm" } ?? "--", tint: Theme.cobalt)
                        weatherDetailRow("紫外线", value: weather.uv ?? "--", tint: Theme.amberInk)
                        if let sr = weather.sunrise, let ss = weather.sunset, !sr.isEmpty, !ss.isEmpty {
                            weatherDetailRow("日出 / 日落", value: "\(sr) · \(ss)", tint: Theme.vermilion)
                        }
                    }

                    HStack {
                        Spacer()
                        Button("好的") { showWeatherDialog = false }
                            .buttonStyle(MacButtonStyle(prominent: true, compact: true))
                    }
                }
                .padding(18)
            }
            .frame(width: 390)
        }
    }

    private func weatherDetailRow(_ label: String, value: String, tint: Color) -> some View {
        HStack {
            Text(label)
                .font(Theme.pixelFont(12))
                .foregroundStyle(Theme.mutedInk)
            Spacer()
            Text(value)
                .font(Theme.pixelFont(12.5))
                .foregroundStyle(tint)
                .pixelBold()
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 6)
        .background(RoundedRectangle(cornerRadius: 4).fill(Theme.paper))
        .overlay(RoundedRectangle(cornerRadius: 4).strokeBorder(Theme.softBorder, lineWidth: 1))
    }

    private func toastBanner(_ text: String) -> some View {
        HStack(spacing: 8) {
            Circle()
                .fill(Theme.clockGreen)
                .frame(width: 7, height: 7)
            Text(text)
                .font(Theme.pixelFont(12.5))
                .foregroundStyle(.white)
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
        .background(
            RoundedRectangle(cornerRadius: 6, style: .continuous)
                .fill(Theme.ink)
                .shadow(color: .black.opacity(0.26), radius: 0, x: 3, y: 3)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 6, style: .continuous)
                .strokeBorder(Theme.border, lineWidth: 1.5)
        )
    }
}
