import AppKit
import SwiftUI
import WebKit

/// 轻量原生 WKWebView：邮件 HTML 正文与复盘长文保持清晰高可读排版，点击链接跳系统浏览器。
struct HTMLContentView: NSViewRepresentable {
    let html: String
    var baseURL: URL? = nil
    var preserveMailStyles: Bool = false

    func makeNSView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        let webView = WKWebView(frame: .zero, configuration: config)
        webView.navigationDelegate = context.coordinator
        webView.setValue(false, forKey: "drawsBackground")
        return webView
    }

    func updateNSView(_ webView: WKWebView, context: Context) {
        let wrapped = wrapHTML(html)
        if context.coordinator.lastLoadedHTML != wrapped {
            context.coordinator.lastLoadedHTML = wrapped
            webView.loadHTMLString(wrapped, baseURL: baseURL)
        }
    }

    func makeCoordinator() -> Coordinator {
        Coordinator()
    }

    private func wrapHTML(_ raw: String) -> String {
        let css: String
        if preserveMailStyles {
            css = """
            <style>
              :root { color-scheme: light; }
              body {
                margin: 0;
                padding: 18px 20px;
                background: #ffffff;
                color: #151515;
                font: 16px/1.72 -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif;
                word-wrap: break-word;
              }
              img { max-width: 100% !important; height: auto !important; }
              pre, code { white-space: pre-wrap; font-family: ui-monospace, Menlo, monospace; }
              a { color: #b91c1c; }
            </style>
            """
        } else {
            css = """
            <style>
              :root { color-scheme: light; }
              body {
                margin: 0;
                padding: 18px 22px 32px;
                background: #fcfaf4;
                color: #18181a;
                font: 16px/1.80 -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif;
              }
              h1 { font-size: 24px; margin: 0 0 14px; color: #141416; }
              h2 { font-size: 19px; margin: 22px 0 8px; color: #c82828; border-bottom: 1px dashed #b5b0a6; padding-bottom: 4px; }
              h3 { font-size: 17px; margin: 14px 0 6px; }
              ul, ol { padding-left: 20px; margin: 8px 0; }
              li { margin: 4px 0; }
              blockquote {
                margin: 10px 0;
                padding: 6px 12px;
                border-left: 3px solid #1a1a1c;
                background: rgba(0,0,0,0.04);
              }
              code {
                font-family: ui-monospace, Menlo, monospace;
                font-size: 12.5px;
                padding: 1px 5px;
                background: rgba(0,0,0,0.07);
              }
              pre {
                padding: 12px;
                background: #1a1a1c;
                color: #d8f5e0;
                overflow-x: auto;
              }
              pre code { background: transparent; padding: 0; color: inherit; }
              a { color: #c82828; }
            </style>
            """
        }
        return "<!doctype html><html><head><meta charset=\"utf-8\">\(css)</head><body>\(raw)</body></html>"
    }

    final class Coordinator: NSObject, WKNavigationDelegate {
        var lastLoadedHTML: String = ""

        func webView(
            _ webView: WKWebView,
            decidePolicyFor navigationAction: WKNavigationAction,
            decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
        ) {
            if navigationAction.navigationType == .linkActivated,
               let url = navigationAction.request.url
            {
                NSWorkspace.shared.open(url)
                decisionHandler(.cancel)
                return
            }
            decisionHandler(.allow)
        }
    }
}

struct MailView: View {
    @ObservedObject var store: AppStore

    @State private var viewMode: String = "unread"
    @State private var selectedCategory: String = ""
    @State private var searchQuery: String = ""
    @State private var selectedMailId: Int?
    @State private var detail: MailDetailResponse?
    @State private var isLoadingDetail: Bool = false

    var body: some View {
        HStack(spacing: 14) {
            listWindow
                .frame(width: 340)
            detailWindow
                .frame(maxWidth: .infinity)
        }
        .padding(16)
        .task {
            await reloadList()
        }
    }

    private var listWindow: some View {
        MacWindowBox(
            title: "收件箱 · \(viewMode == "unread" ? "未读" : "全部")",
            showCloseBox: false,
            headerTrailing: {
                Button(store.isSyncingMail ? "…" : "同步") {
                    Task { await store.syncMailNow() }
                }
                .buttonStyle(MacButtonStyle(compact: true))
                .disabled(store.isSyncingMail)
            }
        ) {
            VStack(spacing: 0) {
                VStack(spacing: 8) {
                    HStack(spacing: 5) {
                        Button("未读 (\(store.mailList?.counts.unread ?? 0))") {
                            viewMode = "unread"
                            Task { await reloadList() }
                        }
                        .buttonStyle(MacButtonStyle(prominent: viewMode == "unread", compact: true))
                        .frame(maxWidth: .infinity)

                        Button("全部 (\(store.mailList?.counts.total ?? 0))") {
                            viewMode = "all"
                            Task { await reloadList() }
                        }
                        .buttonStyle(MacButtonStyle(prominent: viewMode == "all", compact: true))
                        .frame(maxWidth: .infinity)
                    }

                    HStack(spacing: 6) {
                        TextField("筛选主题/发件人…", text: $searchQuery)
                            .textFieldStyle(.plain)
                            .font(Theme.pixelFont(12))
                            .foregroundStyle(Theme.ink)
                            .onSubmit { Task { await reloadList() } }
                        if !searchQuery.isEmpty {
                            Button("×") {
                                searchQuery = ""
                                Task { await reloadList() }
                            }
                            .buttonStyle(.plain)
                            .font(Theme.pixelFont(12))
                        }
                    }
                    .macInputField()

                    if let cats = store.mailList?.categories {
                        ScrollView(.horizontal, showsIndicators: false) {
                            HStack(spacing: 4) {
                                categoryChip(title: "全部", value: "", count: store.mailList?.counts.unread)
                                ForEach(cats) { cat in
                                    categoryChip(title: cat.label, value: cat.value, count: cat.unreadCount)
                                }
                            }
                        }
                    }
                }
                .padding(10)

                Rectangle().fill(Theme.softBorder).frame(height: 1)

                let messages = store.mailList?.messages ?? []
                if messages.isEmpty {
                    VStack(spacing: 8) {
                        if let img = PixelAssets.shared.stableEmojiImage(seed: 22) {
                            PixelBitmap(image: img, size: 28)
                        }
                        Text(viewMode == "unread" ? "没有未读邮件" : "暂无匹配邮件")
                            .font(Theme.pixelFont(12.5))
                            .foregroundStyle(Theme.mutedInk)
                    }
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else {
                    ScrollView {
                        LazyVStack(spacing: 5) {
                            ForEach(messages) { msg in
                                mailRow(msg)
                            }
                        }
                        .padding(8)
                    }
                }
            }
            .frame(maxHeight: .infinity)
        }
    }

    private func categoryChip(title: String, value: String, count: Int?) -> some View {
        let active = selectedCategory == value
        return Button {
            selectedCategory = value
            Task { await reloadList() }
        } label: {
            Text((count ?? 0) > 0 ? "\(title)(\(count!))" : title)
        }
        .buttonStyle(MacButtonStyle(prominent: active, compact: true))
    }

    private func mailRow(_ msg: MailSummaryItem) -> some View {
        let selected = selectedMailId == msg.id
        return Button {
            selectedMailId = msg.id
            Task { await loadDetail(id: msg.id) }
        } label: {
            VStack(alignment: .leading, spacing: 4) {
                HStack(spacing: 5) {
                    if msg.unread {
                        Circle()
                            .fill(msg.notify == "immediate" ? Theme.vermilion : (selected ? Theme.clockGreen : Theme.ink))
                            .frame(width: 6, height: 6)
                    }
                    Text(msg.sender)
                        .font(Theme.pixelFont(11))
                        .foregroundStyle(selected ? .white.opacity(0.8) : Theme.mutedInk)
                        .lineLimit(1)
                    Spacer()
                    Text(Theme.shortDateTime(msg.sentAt))
                        .font(Theme.pixelFont(10.5))
                        .foregroundStyle(selected ? .white.opacity(0.75) : Theme.faintInk)
                }
                Text(msg.subject.isEmpty ? "(无主题)" : msg.subject)
                    .font(Theme.pixelFont(13))
                    .foregroundStyle(selected ? .white : (msg.unread ? Theme.ink : Theme.mutedInk))
                    .pixelBold(msg.unread)
                    .lineLimit(2)
                    .multilineTextAlignment(.leading)

                HStack(spacing: 6) {
                    Text("[\(msg.categoryLabel)]")
                        .font(Theme.pixelFont(10))
                        .foregroundStyle(selected ? Theme.clockGreen : (msg.notify == "immediate" ? Theme.vermilion : Theme.cobalt))
                        .pixelBold(msg.notify == "immediate")
                    if !msg.snippet.isEmpty {
                        Text(msg.snippet)
                            .font(Theme.pixelFont(10.5))
                            .foregroundStyle(selected ? .white.opacity(0.78) : Theme.faintInk)
                            .lineLimit(1)
                    }
                }
            }
            .padding(8)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(
                RoundedRectangle(cornerRadius: 4, style: .continuous)
                    .fill(selected ? Theme.selectBg : Theme.paper)
            )
            .overlay(
                RoundedRectangle(cornerRadius: 4, style: .continuous)
                    .strokeBorder(selected ? Theme.border : Theme.softBorder, lineWidth: 1)
            )
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }

    private var detailWindow: some View {
        MacWindowBox(
            title: detail?.message.subject ?? "邮件详情（只读）",
            showCloseBox: false,
            headerTrailing: {
                if let msg = detail?.message {
                    Button("Web打开") {
                        store.openWebDashboard(path: "mail/\(msg.id)")
                    }
                    .buttonStyle(MacButtonStyle(compact: true))
                }
            }
        ) {
            if isLoadingDetail {
                VStack(spacing: 8) {
                    ProgressView().controlSize(.small)
                    Text("正在读取邮件正文…")
                        .font(Theme.pixelFont(12.5))
                        .foregroundStyle(Theme.mutedInk)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else if let detail {
                let msg = detail.message
                VStack(alignment: .leading, spacing: 0) {
                    VStack(alignment: .leading, spacing: 8) {
                        Text(msg.subject.isEmpty ? "(无主题)" : msg.subject)
                            .font(Theme.pixelFont(17))
                            .foregroundStyle(Theme.ink)
                            .pixelBold()
                            .textSelection(.enabled)

                        HStack(spacing: 10) {
                            Text(msg.sender)
                                .font(Theme.pixelFont(12))
                                .foregroundStyle(Theme.cobalt)
                                .pixelBold()
                                .textSelection(.enabled)
                            Text("· \(Theme.shortDateTime(msg.sentAt))")
                                .font(Theme.pixelFont(11.5))
                                .foregroundStyle(Theme.faintInk)
                            Spacer()

                            Menu {
                                ForEach(detail.availableCategories) { cat in
                                    Button(cat.label) {
                                        Task { await relabel(id: msg.id, category: cat.value) }
                                    }
                                }
                            } label: {
                                Text("改判：\(msg.categoryLabel) ▾")
                                    .font(Theme.pixelFont(11.5))
                                    .foregroundStyle(Theme.ink)
                                    .padding(.horizontal, 8)
                                    .padding(.vertical, 4)
                                    .background(RoundedRectangle(cornerRadius: 4).fill(Theme.paper))
                                    .overlay(RoundedRectangle(cornerRadius: 4).strokeBorder(Theme.border, lineWidth: 1.2))
                            }
                            .menuStyle(.borderlessButton)
                            .fixedSize()
                        }
                    }
                    .padding(14)
                    .background(Theme.windowLight)

                    Rectangle().fill(Theme.softBorder).frame(height: 1)

                    if !msg.bodyHtml.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                        HTMLContentView(
                            html: msg.bodyHtml,
                            baseURL: store.config.baseURL,
                            preserveMailStyles: true
                        )
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                        .overlay(Rectangle().strokeBorder(Theme.softBorder, lineWidth: 1))
                        .padding(10)
                    } else {
                        ScrollView {
                            Text(msg.bodyText.isEmpty ? "(正文为空)" : msg.bodyText)
                                .font(.system(size: 13.5))
                                .foregroundStyle(Theme.ink)
                                .textSelection(.enabled)
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .padding(16)
                        }
                        .background(Color.white)
                        .overlay(Rectangle().strokeBorder(Theme.softBorder, lineWidth: 1))
                        .padding(10)
                    }
                }
            } else {
                VStack(spacing: 10) {
                    if let img = PixelAssets.shared.stableEmojiImage(seed: 55) {
                        PixelBitmap(image: img, size: 36)
                    }
                    Text("选择一封邮件查看完整 HTML 正文")
                        .font(Theme.pixelFont(13.5))
                        .foregroundStyle(Theme.ink)
                    Text("只读 IMAP 模式：不会发送或删除服务器邮件")
                        .font(Theme.pixelFont(11.5))
                        .foregroundStyle(Theme.mutedInk)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
    }

    private func reloadList() async {
        await store.refreshMails(view: viewMode, category: selectedCategory, query: searchQuery)
    }

    private func loadDetail(id: Int) async {
        isLoadingDetail = true
        defer { isLoadingDetail = false }
        do {
            let res = try await store.api.fetchMailDetail(id: id)
            detail = res
            await store.refreshAll(includeWeather: false)
            await reloadList()
        } catch {
            store.lastError = error.localizedDescription
        }
    }

    private func relabel(id: Int, category: String) async {
        do {
            _ = try await store.api.relabelMail(id: id, category: category)
            store.showToast("已改判分类并学入规则")
            await loadDetail(id: id)
        } catch {
            store.showToast("改判失败：\(error.localizedDescription)")
        }
    }
}
