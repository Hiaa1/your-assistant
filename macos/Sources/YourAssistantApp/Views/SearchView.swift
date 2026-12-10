import SwiftUI

struct SearchView: View {
    @ObservedObject var store: AppStore

    @State private var query: String = ""
    @State private var response: SearchResponse?
    @State private var isSearching: Bool = false
    @State private var selectedDoc: DocResponse?
    @State private var isLoadingDoc: Bool = false

    var body: some View {
        VStack(spacing: 14) {
            MacWindowBox(title: "知识检索", showCloseBox: false) {
                HStack(spacing: 8) {
                    HStack(spacing: 6) {
                        Text("?")
                            .font(Theme.pixelFont(13.5))
                            .foregroundStyle(Theme.mutedInk)
                        TextField("输入关键词检索本地 Markdown 笔记或邮件…", text: $query)
                            .textFieldStyle(.plain)
                            .font(Theme.pixelFont(13.5))
                            .foregroundStyle(Theme.ink)
                            .onSubmit { Task { await runSearch() } }
                        if !query.isEmpty {
                            Button("×") {
                                query = ""
                                response = nil
                                selectedDoc = nil
                            }
                            .buttonStyle(.plain)
                            .font(Theme.pixelFont(13))
                        }
                    }
                    .macInputField()

                    Button(isSearching ? "搜索中…" : "搜索 ↵") {
                        Task { await runSearch() }
                    }
                    .buttonStyle(MacButtonStyle(prominent: true))
                    .disabled(query.trimmingCharacters(in: .whitespaces).isEmpty || isSearching)
                }
                .padding(10)
            }

            HStack(spacing: 14) {
                resultsWindow
                    .frame(maxWidth: .infinity)
                if selectedDoc != nil || isLoadingDoc {
                    docPreviewWindow
                        .frame(width: 440)
                }
            }
            .frame(maxHeight: .infinity)
        }
        .padding(16)
    }

    private var resultsWindow: some View {
        MacWindowBox(title: "检索结果", showCloseBox: false) {
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    if let res = response {
                        if res.hits.isEmpty && res.mails.isEmpty {
                            Text("未找到与「\(res.query)」相关的笔记或邮件")
                                .font(Theme.pixelFont(13))
                                .foregroundStyle(Theme.mutedInk)
                                .frame(maxWidth: .infinity)
                                .padding(.vertical, 44)
                        } else {
                            if !res.hits.isEmpty {
                                Text("笔记命中 (\(res.hits.count))")
                                    .font(Theme.pixelFont(12))
                                    .foregroundStyle(Theme.vermilion)
                                ForEach(res.hits) { hit in
                                    Button {
                                        Task { await openDoc(hit: hit) }
                                    } label: {
                                        VStack(alignment: .leading, spacing: 5) {
                                            HStack {
                                                Text(hit.displayPath)
                                                    .font(Theme.pixelFont(12.5))
                                                    .foregroundStyle(Theme.cobalt)
                                                    .pixelBold()
                                                    .lineLimit(1)
                                                Spacer()
                                                Text("L\(hit.startLine)-\(hit.endLine)")
                                                    .font(Theme.pixelFont(11))
                                                    .foregroundStyle(Theme.vermilion)
                                                    .pixelBold()
                                            }
                                            Text(hit.snippet)
                                                .font(.system(size: 12.5))
                                                .foregroundStyle(Theme.mutedInk)
                                                .multilineTextAlignment(.leading)
                                                .lineLimit(3)
                                        }
                                        .padding(10)
                                        .frame(maxWidth: .infinity, alignment: .leading)
                                        .background(RoundedRectangle(cornerRadius: 4).fill(Theme.paper))
                                        .overlay(RoundedRectangle(cornerRadius: 4).strokeBorder(Theme.softBorder, lineWidth: 1))
                                        .contentShape(Rectangle())
                                    }
                                    .buttonStyle(.plain)
                                }
                            }

                            if !res.mails.isEmpty {
                                Text("邮件命中 (\(res.mails.count))")
                                    .font(Theme.pixelFont(12))
                                    .foregroundStyle(Theme.vermilion)
                                    .padding(.top, 6)
                                ForEach(res.mails) { mail in
                                    VStack(alignment: .leading, spacing: 4) {
                                        HStack {
                                            Text(mail.subject)
                                                .font(Theme.pixelFont(13))
                                                .foregroundStyle(Theme.ink)
                                            Spacer()
                                            Text(Theme.shortDateTime(mail.sentAt))
                                                .font(Theme.pixelFont(10.5))
                                                .foregroundStyle(Theme.faintInk)
                                        }
                                        Text("\(mail.sender) · [\(mail.categoryLabel)]")
                                            .font(Theme.pixelFont(11))
                                            .foregroundStyle(Theme.mutedInk)
                                    }
                                    .padding(10)
                                    .frame(maxWidth: .infinity, alignment: .leading)
                                    .background(RoundedRectangle(cornerRadius: 4).fill(Theme.paper))
                                    .overlay(RoundedRectangle(cornerRadius: 4).strokeBorder(Theme.softBorder, lineWidth: 1))
                                }
                            }
                        }
                    } else {
                        VStack(spacing: 10) {
                            if let img = PixelAssets.shared.stableEmojiImage(seed: 133) {
                                PixelBitmap(image: img, size: 34)
                            }
                            Text("jieba 分词 + SQLite FTS5 全文检索")
                                .font(Theme.pixelFont(13.5))
                                .foregroundStyle(Theme.ink)
                            Text("命中笔记支持直接点击查看带行号的原文片段。")
                                .font(Theme.pixelFont(12))
                                .foregroundStyle(Theme.mutedInk)
                        }
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 52)
                    }
                }
                .padding(12)
            }
            .frame(maxHeight: .infinity)
        }
    }

    private var docPreviewWindow: some View {
        MacWindowBox(
            title: selectedDoc?.displayPath ?? "原文预览",
            onClose: { selectedDoc = nil }
        ) {
            if isLoadingDoc {
                ProgressView("加载原文…")
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else if let doc = selectedDoc {
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 2) {
                        ForEach(doc.excerpt) { row in
                            let highlighted = row.line >= doc.start && row.line <= doc.end
                            HStack(alignment: .top, spacing: 8) {
                                Text("\(row.line)")
                                    .font(.system(size: 11, design: .monospaced))
                                    .foregroundStyle(Theme.faintInk)
                                    .frame(width: 36, alignment: .trailing)
                                Text(row.text)
                                    .font(.system(size: 12.5, design: .monospaced))
                                    .foregroundStyle(Theme.ink)
                                    .textSelection(.enabled)
                                    .frame(maxWidth: .infinity, alignment: .leading)
                            }
                            .padding(.horizontal, 8)
                            .padding(.vertical, 2)
                            .background(highlighted ? Theme.focusBg : Color.clear)
                        }
                    }
                    .padding(.vertical, 8)
                }
                .background(Color.white)
                .overlay(Rectangle().strokeBorder(Theme.softBorder, lineWidth: 1))
                .padding(10)
            }
        }
    }

    private func runSearch() async {
        let trimmed = query.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        isSearching = true
        defer { isSearching = false }
        do {
            response = try await store.api.search(query: trimmed)
        } catch {
            store.lastError = error.localizedDescription
        }
    }

    private func openDoc(hit: SearchHit) async {
        isLoadingDoc = true
        defer { isLoadingDoc = false }
        do {
            selectedDoc = try await store.api.fetchDoc(path: hit.path, start: hit.startLine, end: hit.endLine)
        } catch {
            store.showToast("读取文档失败：\(error.localizedDescription)")
        }
    }
}
