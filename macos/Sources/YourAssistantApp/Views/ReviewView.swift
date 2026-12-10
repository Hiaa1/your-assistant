import SwiftUI

struct ReviewView: View {
    @ObservedObject var store: AppStore

    @State private var selectedDay: String?
    @State private var detail: ReviewDetailResponse?
    @State private var isLoading: Bool = false
    @State private var isTriggering: Bool = false

    var body: some View {
        HStack(spacing: 14) {
            listWindow
                .frame(width: 260)
            detailWindow
                .frame(maxWidth: .infinity)
        }
        .padding(16)
        .task {
            await store.refreshReviews()
            if selectedDay == nil {
                selectedDay = store.reviewsList?.reviews.first?.day ?? store.bootstrap?.todayIso
            }
            if let day = selectedDay {
                await loadReview(day: day)
            }
        }
    }

    private var listWindow: some View {
        MacWindowBox(title: "历史复盘", showCloseBox: false) {
            VStack(spacing: 0) {
                VStack(spacing: 8) {
                    Button {
                        Task { await triggerTodayReview() }
                    } label: {
                        HStack(spacing: 6) {
                            if store.reviewsList?.status.running == true || isTriggering {
                                Text("… \(store.reviewsList?.status.step.isEmpty == false ? (store.reviewsList?.status.step ?? "生成中") : "正在生成")")
                            } else {
                                Text("★ 立即生成今日复盘")
                            }
                        }
                        .frame(maxWidth: .infinity)
                    }
                    .buttonStyle(MacButtonStyle(prominent: true))
                    .disabled(store.reviewsList?.status.running == true || isTriggering)

                    if let err = store.reviewsList?.status.error, !err.isEmpty {
                        Text("! \(err)")
                            .font(Theme.pixelFont(11))
                            .foregroundStyle(Theme.vermilion)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                }
                .padding(10)

                Rectangle().fill(Theme.softBorder).frame(height: 1)

                let reviews = store.reviewsList?.reviews ?? []
                if reviews.isEmpty {
                    VStack(spacing: 8) {
                        Text("还没有复盘记录")
                            .font(Theme.pixelFont(12.5))
                            .foregroundStyle(Theme.mutedInk)
                    }
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else {
                    ScrollView {
                        LazyVStack(spacing: 5) {
                            ForEach(reviews) { item in
                                let active = selectedDay == item.day
                                Button {
                                    selectedDay = item.day
                                    Task { await loadReview(day: item.day) }
                                } label: {
                                    VStack(alignment: .leading, spacing: 3) {
                                        Text(item.day)
                                            .font(Theme.pixelFont(13))
                                            .foregroundStyle(active ? .white : Theme.ink)
                                        if !item.summary.isEmpty {
                                            Text(item.summary)
                                                .font(Theme.pixelFont(11))
                                                .foregroundStyle(active ? .white.opacity(0.8) : Theme.mutedInk)
                                                .lineLimit(2)
                                                .multilineTextAlignment(.leading)
                                        }
                                    }
                                    .padding(8)
                                    .frame(maxWidth: .infinity, alignment: .leading)
                                    .background(
                                        RoundedRectangle(cornerRadius: 4, style: .continuous)
                                            .fill(active ? Theme.selectBg : Theme.paper)
                                    )
                                    .overlay(
                                        RoundedRectangle(cornerRadius: 4, style: .continuous)
                                            .strokeBorder(active ? Theme.border : Theme.softBorder, lineWidth: 1)
                                    )
                                    .contentShape(Rectangle())
                                }
                                .buttonStyle(.plain)
                            }
                        }
                        .padding(8)
                    }
                }
            }
            .frame(maxHeight: .infinity)
        }
    }

    private var detailWindow: some View {
        MacWindowBox(
            title: detail.map { "每日复盘 · \($0.day)" } ?? "每日复盘",
            showCloseBox: false,
            headerTrailing: {
                if let detail, detail.exists {
                    Button("Web打开") {
                        store.openWebDashboard(path: "review?date=\(detail.day)")
                    }
                    .buttonStyle(MacButtonStyle(compact: true))
                }
            }
        ) {
            if isLoading {
                VStack(spacing: 8) {
                    ProgressView().controlSize(.small)
                    Text("正在读取复盘…")
                        .font(Theme.pixelFont(12.5))
                        .foregroundStyle(Theme.mutedInk)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else if let detail, detail.exists {
                HTMLContentView(html: detail.html, baseURL: store.config.baseURL, preserveMailStyles: false)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .overlay(Rectangle().strokeBorder(Theme.softBorder, lineWidth: 1))
                    .padding(10)
            } else {
                VStack(spacing: 10) {
                    if let img = PixelAssets.shared.stableEmojiImage(seed: 88) {
                        PixelBitmap(image: img, size: 34)
                    }
                    Text("当天暂无复盘内容")
                        .font(Theme.pixelFont(14))
                        .foregroundStyle(Theme.ink)
                    Text("每天 20:00 自动汇总 pi / codex / agy 会话，也可点左侧按钮立即生成。")
                        .font(Theme.pixelFont(12))
                        .foregroundStyle(Theme.mutedInk)
                        .multilineTextAlignment(.center)
                        .frame(maxWidth: 360)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
    }

    private func loadReview(day: String) async {
        isLoading = true
        defer { isLoading = false }
        do {
            detail = try await store.api.fetchReviewDetail(day: day)
        } catch {
            store.lastError = error.localizedDescription
        }
    }

    private func triggerTodayReview() async {
        isTriggering = true
        defer { isTriggering = false }
        do {
            _ = try await store.api.runReview()
            store.showToast("已开始生成今日复盘，完成后自动刷新")
            await store.refreshReviews()
            for _ in 0 ..< 45 {
                try? await Task.sleep(nanoseconds: 2_000_000_000)
                await store.refreshReviews()
                if store.reviewsList?.status.running == false {
                    if let today = store.bootstrap?.todayIso {
                        selectedDay = today
                        await loadReview(day: today)
                    }
                    await store.refreshAll(includeWeather: false)
                    break
                }
            }
        } catch {
            store.showToast("触发复盘失败：\(error.localizedDescription)")
        }
    }
}
