import SwiftUI

/// 独立的 7.5 寸三色墨水屏侧边栏单元：实体电子纸画框预览 + 本地重渲染 + BLE 推屏控制台。
struct EinkView: View {
    @ObservedObject var store: AppStore
    @State private var showFullSheet: Bool = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                headerBar

                // 实体硬件感 7.5" 墨水屏预览窗口
                MacWindowBox(
                    title: "墨水屏当前预览",
                    headerTrailing: {
                        HStack(spacing: 6) {
                            Button(store.isRenderingEink ? "渲染中…" : "刷新预览") {
                                Task { await store.renderEinkPreviewNow() }
                            }
                            .buttonStyle(MacButtonStyle(compact: true))
                            .disabled(store.isRenderingEink)

                            if store.bootstrap?.capabilities.einkEnabled == true {
                                Button(store.isPushingEink ? "推送中…" : "推送到屏") {
                                    Task { await store.pushEinkNow(force: false) }
                                }
                                .buttonStyle(MacButtonStyle(prominent: true, compact: true))
                                .disabled(store.isPushingEink)

                                Button("强制推") {
                                    Task { await store.pushEinkNow(force: true) }
                                }
                                .buttonStyle(MacButtonStyle(compact: true))
                                .disabled(store.isPushingEink)
                            }
                        }
                    }
                ) {
                    VStack(spacing: 14) {
                        if let image = store.einkPreviewImage {
                            Button {
                                showFullSheet = true
                            } label: {
                                VStack(spacing: 0) {
                                    // 复古电子纸实体画框（暖白边框 + 细黑内槽）
                                    ZStack {
                                        RoundedRectangle(cornerRadius: 8, style: .continuous)
                                            .fill(Color(red: 0.92, green: 0.90, blue: 0.86))
                                        Image(nsImage: image)
                                            .interpolation(.none)
                                            .resizable()
                                            .aspectRatio(800.0 / 480.0, contentMode: .fit)
                                            .background(Color.white)
                                            .overlay(
                                                Rectangle().strokeBorder(Theme.border, lineWidth: 1.5)
                                            )
                                            .padding(14)
                                    }
                                    .overlay(
                                        RoundedRectangle(cornerRadius: 8, style: .continuous)
                                            .strokeBorder(Theme.border, lineWidth: 1.5)
                                    )

                                    HStack {
                                        Text("800 × 480 三色墨水屏")
                                            .font(Theme.pixelFont(10.5))
                                            .foregroundStyle(Theme.mutedInk)
                                        Spacer()
                                        Text("点击画面 1:1 放大预览")
                                            .font(Theme.pixelFont(10.5))
                                            .foregroundStyle(Theme.mutedInk)
                                    }
                                    .padding(.top, 8)
                                }
                            }
                            .buttonStyle(.plain)
                            .frame(maxWidth: 760)
                            .frame(maxWidth: .infinity)
                        } else {
                            VStack(spacing: 12) {
                                if let img = PixelAssets.shared.stableEmojiImage(seed: 31) {
                                    PixelBitmap(image: img, size: 36)
                                }
                                Text("尚无本地墨水屏预览图")
                                    .font(Theme.pixelFont(14))
                                    .foregroundStyle(Theme.ink)
                                Button("立即渲染本地预览（不连蓝牙）") {
                                    Task { await store.renderEinkPreviewNow() }
                                }
                                .buttonStyle(MacButtonStyle(prominent: true))
                                .disabled(store.isRenderingEink)
                            }
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 48)
                        }
                    }
                    .padding(18)
                }

                // 底部状态明细卡片
                HStack(alignment: .top, spacing: 14) {
                    statusTile(
                        title: "上次推屏时间",
                        value: (store.einkStatus?.lastPushedAt?.isEmpty == false)
                            ? Theme.shortDateTime(store.einkStatus?.lastPushedAt ?? "")
                            : "尚未推送",
                        note: "09:00–23:00 整点自动检查变化并推送"
                    )
                    statusTile(
                        title: "画面内容哈希",
                        value: (store.einkStatus?.lastHash?.isEmpty == false)
                            ? (store.einkStatus?.lastHash ?? "")
                            : "—",
                        note: "无变化自动跳过推屏，节省电量与刷屏寿命"
                    )
                    statusTile(
                        title: "蓝牙与状态",
                        value: (store.einkStatus?.lastError?.isEmpty == false) ? "异常" : "就绪",
                        note: (store.einkStatus?.lastError?.isEmpty == false)
                            ? (store.einkStatus?.lastError ?? "")
                            : "「刷新预览」仅渲染 PNG，不连接蓝牙硬件"
                    )
                }
            }
            .padding(24)
            .frame(maxWidth: Theme.contentMaxWidth + 80)
            .frame(maxWidth: .infinity)
        }
        .task {
            await store.refreshEinkPreview(forceReload: false)
        }
        .sheet(isPresented: $showFullSheet) {
            MacWindowBox(
                title: "墨水屏原图预览（800×480）",
                onClose: { showFullSheet = false },
                headerTrailing: {
                    Button("关闭") { showFullSheet = false }
                        .buttonStyle(MacButtonStyle(compact: true))
                }
            ) {
                VStack {
                    if let image = store.einkPreviewImage {
                        Image(nsImage: image)
                            .interpolation(.none)
                            .resizable()
                            .aspectRatio(800.0 / 480.0, contentMode: .fit)
                            .frame(width: 800, height: 480)
                            .background(Color.white)
                            .overlay(Rectangle().strokeBorder(Theme.border, lineWidth: 1.5))
                    }
                }
                .padding(14)
            }
            .padding(12)
            .background(Theme.desktop)
            .preferredColorScheme(.light)
        }
    }

    private var headerBar: some View {
        HStack(alignment: .bottom) {
            VStack(alignment: .leading, spacing: 4) {
                Text("墨水屏")
                    .font(Theme.pixelFont(22))
                    .foregroundStyle(Theme.vermilion)
                    .pixelBold()
                Text("当前画面预览与蓝牙推屏控制")
                    .font(Theme.pixelFont(12))
                    .foregroundStyle(Theme.mutedInk)
            }
            Spacer()
        }
    }

    private func statusTile(title: String, value: String, note: String) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title)
                .font(Theme.pixelFont(11))
                .foregroundStyle(Theme.mutedInk)
            Text(value)
                .font(Theme.pixelFont(15))
                .foregroundStyle(value == "异常" ? Theme.vermilion : Theme.ink)
                .lineLimit(1)
            Text(note)
                .font(Theme.pixelFont(10.5))
                .foregroundStyle(Theme.faintInk)
                .lineLimit(2)
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            RoundedRectangle(cornerRadius: 4, style: .continuous)
                .fill(Theme.paper)
                .shadow(color: Color.black.opacity(0.14), radius: 0, x: 2, y: 2)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 4, style: .continuous)
                .strokeBorder(Theme.border, lineWidth: 1.2)
        )
    }
}
