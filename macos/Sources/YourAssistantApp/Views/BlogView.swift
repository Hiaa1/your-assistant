import SwiftUI

/// 原生个人博客浏览视图（读取 vault/blog/*.md，左栏列表 + 右栏清晰阅读器）。
struct BlogView: View {
    @ObservedObject var store: AppStore

    @State private var selectedSlug: String?
    @State private var detail: BlogPostDetail?
    @State private var isLoadingDetail: Bool = false

    var body: some View {
        HStack(spacing: 14) {
            listWindow
                .frame(width: 300)
            detailWindow
                .frame(maxWidth: .infinity)
        }
        .padding(16)
        .task {
            await store.refreshBlogPosts()
            if selectedSlug == nil, let first = store.blogPosts.first?.slug {
                selectedSlug = first
                await loadPost(slug: first)
            }
        }
    }

    private var listWindow: some View {
        MacWindowBox(
            title: "博客文章（\(store.blogPosts.count)）",
            showCloseBox: false,
            headerTrailing: {
                Button("刷新") {
                    Task { await store.refreshBlogPosts() }
                }
                .buttonStyle(MacButtonStyle(compact: true))
            }
        ) {
            if store.blogPosts.isEmpty {
                VStack(spacing: 10) {
                    if let img = PixelAssets.shared.stableEmojiImage(seed: 64) {
                        PixelBitmap(image: img, size: 32)
                    }
                    Text("还没有已发布文章")
                        .font(Theme.pixelFont(13))
                        .foregroundStyle(Theme.mutedInk)
                    Text("在 vault/blog/ 放入 .md 文件即可显示")
                        .font(Theme.pixelFont(11))
                        .foregroundStyle(Theme.faintInk)
                        .multilineTextAlignment(.center)
                }
                .padding(20)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                ScrollView {
                    LazyVStack(spacing: 6) {
                        ForEach(store.blogPosts) { post in
                            let active = selectedSlug == post.slug
                            Button {
                                selectedSlug = post.slug
                                Task { await loadPost(slug: post.slug) }
                            } label: {
                                VStack(alignment: .leading, spacing: 5) {
                                    Text(post.title)
                                        .font(Theme.pixelFont(13.5))
                                        .foregroundStyle(active ? .white : Theme.ink)
                                        .pixelBold()
                                        .lineLimit(2)
                                        .multilineTextAlignment(.leading)

                                    if !post.excerpt.isEmpty {
                                        Text(post.excerpt)
                                            .font(Theme.pixelFont(11))
                                            .foregroundStyle(active ? .white.opacity(0.82) : Theme.mutedInk)
                                            .lineLimit(2)
                                            .multilineTextAlignment(.leading)
                                    }

                                    Text(Theme.shortDateTime(post.updatedAt))
                                        .font(Theme.pixelFont(10))
                                        .foregroundStyle(active ? .white.opacity(0.7) : Theme.faintInk)
                                }
                                .padding(10)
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
                    .padding(10)
                }
                .frame(maxHeight: .infinity)
            }
        }
    }

    private var detailWindow: some View {
        MacWindowBox(
            title: detail?.title ?? "文章阅读",
            showCloseBox: false,
            headerTrailing: {
                if let detail {
                    Button("网页版打开") {
                        store.openWebDashboard(path: "blog/\(detail.slug)")
                    }
                    .buttonStyle(MacButtonStyle(compact: true))
                }
            }
        ) {
            if isLoadingDetail {
                VStack(spacing: 8) {
                    ProgressView().controlSize(.small)
                    Text("正在读取文章…")
                        .font(Theme.pixelFont(12.5))
                        .foregroundStyle(Theme.mutedInk)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else if let detail {
                HTMLContentView(html: detail.html, baseURL: store.config.baseURL, preserveMailStyles: false)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .overlay(Rectangle().strokeBorder(Theme.softBorder, lineWidth: 1))
                    .padding(10)
            } else {
                VStack(spacing: 10) {
                    if let img = PixelAssets.shared.stableEmojiImage(seed: 91) {
                        PixelBitmap(image: img, size: 36)
                    }
                    Text("选择左侧一篇文章开始阅读")
                        .font(Theme.pixelFont(13.5))
                        .foregroundStyle(Theme.ink)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
    }

    private func loadPost(slug: String) async {
        isLoadingDetail = true
        defer { isLoadingDetail = false }
        do {
            let res = try await store.api.fetchBlogPost(slug: slug)
            detail = res.post
        } catch {
            store.showToast("读取文章失败：\(error.localizedDescription)")
        }
    }
}
