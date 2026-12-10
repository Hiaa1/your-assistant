import AppKit
import Carbon
import SwiftUI

enum QuickBarActionMode: String, CaseIterable, Identifiable {
    case task = "记待办"
    case calendar = "加日程"
    case search = "搜笔记"

    var id: String { rawValue }

    var placeholder: String {
        switch self {
        case .task: return "输入一条今日待办，按回车写入…"
        case .calendar: return "自然语言日程，如「明天下午3点组会」…"
        case .search: return "输入关键词搜索本地 Markdown 笔记…"
        }
    }
}

private final class FloatingQuickPanel: NSPanel {
    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { false }

    override func cancelOperation(_ sender: Any?) {
        orderOut(nil)
    }
}

/// Classic Macintosh 复古全局快捷键悬浮指令框（Option + Space）。
@MainActor
final class QuickBarController: NSObject, NSWindowDelegate {
    static let shared = QuickBarController()

    private weak var store: AppStore?
    private var panel: FloatingQuickPanel?
    private var hotKeyRef: EventHotKeyRef?
    private var eventHandlerRef: EventHandlerRef?
    private var isConfigured = false

    private override init() {
        super.init()
    }

    func configure(store: AppStore) {
        self.store = store
        guard !isConfigured else { return }
        isConfigured = true
        registerGlobalHotKey()
    }

    func toggle() {
        if let panel, panel.isVisible {
            hide()
        } else {
            show()
        }
    }

    func show() {
        guard let store else { return }
        if panel == nil {
            let content = QuickBarContentView(store: store, onClose: { [weak self] in
                self?.hide()
            })
            let hosting = NSHostingView(rootView: content)
            let p = FloatingQuickPanel(
                contentRect: NSRect(x: 0, y: 0, width: 640, height: 224),
                styleMask: [.borderless, .nonactivatingPanel],
                backing: .buffered,
                defer: false
            )
            p.contentView = hosting
            p.isOpaque = false
            p.backgroundColor = .clear
            p.hasShadow = true
            p.level = .floating
            p.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
            p.isMovableByWindowBackground = true
            p.delegate = self
            panel = p
        }

        guard let panel else { return }
        if let screen = NSScreen.main ?? NSScreen.screens.first {
            let frame = screen.visibleFrame
            let width: CGFloat = 640
            let height: CGFloat = panel.frame.height
            let x = frame.midX - width / 2
            let y = frame.maxY - height - 120
            panel.setFrame(NSRect(x: x, y: y, width: width, height: height), display: true)
        }
        NSApp.activate(ignoringOtherApps: true)
        panel.makeKeyAndOrderFront(nil)
    }

    func hide() {
        panel?.orderOut(nil)
    }

    func windowDidResignKey(_ notification: Notification) {
        hide()
    }

    private func registerGlobalHotKey() {
        var eventSpec = EventTypeSpec(
            eventClass: OSType(kEventClassKeyboard),
            eventKind: UInt32(kEventHotKeyPressed)
        )

        let status = InstallEventHandler(
            GetApplicationEventTarget(),
            { _, _, _ -> OSStatus in
                Task { @MainActor in
                    QuickBarController.shared.toggle()
                }
                return noErr
            },
            1,
            &eventSpec,
            nil,
            &eventHandlerRef
        )
        guard status == noErr else { return }

        let hotKeyID = EventHotKeyID(signature: OSType(0x5941_5142), id: 1) // 'YAQB'
        RegisterEventHotKey(
            UInt32(kVK_Space),
            UInt32(optionKey),
            hotKeyID,
            GetApplicationEventTarget(),
            0,
            &hotKeyRef
        )
    }
}

private struct QuickBarContentView: View {
    @ObservedObject var store: AppStore
    let onClose: () -> Void

    @State private var mode: QuickBarActionMode = .task
    @State private var text: String = ""
    @State private var startNow: Bool = false
    @State private var busy: Bool = false
    @State private var feedback: String = ""
    @State private var isError: Bool = false
    @State private var quickHits: [SearchHit] = []
    @FocusState private var fieldFocused: Bool

    var body: some View {
        MacWindowBox(
            title: "快速指令（⌥Space）",
            onClose: { onClose() }
        ) {
            VStack(alignment: .leading, spacing: 10) {
                HStack(spacing: 8) {
                    if let img = PixelAssets.shared.stableEmojiImage(seed: 77) {
                        PixelBitmap(image: img, size: 22)
                    }
                    HStack(spacing: 6) {
                        Text("⌘")
                            .font(Theme.pixelFont(14))
                            .foregroundStyle(Theme.mutedInk)
                        TextField(mode.placeholder, text: $text)
                            .textFieldStyle(.plain)
                            .font(Theme.pixelFont(14.5))
                            .foregroundStyle(Theme.ink)
                            .focused($fieldFocused)
                            .onSubmit {
                                Task { await submit() }
                            }
                    }
                    .macInputField()

                    Button(busy ? "…" : "执行 ↵") {
                        Task { await submit() }
                    }
                    .buttonStyle(MacButtonStyle(prominent: true))
                    .disabled(busy || text.trimmingCharacters(in: .whitespaces).isEmpty)
                }

                HStack(spacing: 6) {
                    ForEach(QuickBarActionMode.allCases) { item in
                        Button(item.rawValue) {
                            mode = item
                            feedback = ""
                            quickHits = []
                            fieldFocused = true
                        }
                        .buttonStyle(MacButtonStyle(prominent: mode == item, compact: true))
                    }

                    if mode == .task {
                        Button(startNow ? "[✓]立即计时" : "[ ]立即计时") {
                            startNow.toggle()
                        }
                        .buttonStyle(MacButtonStyle(compact: true))
                    }

                    Spacer()

                    Button("打开主窗口") {
                        onClose()
                        store.onOpenMainWindow?()
                    }
                    .buttonStyle(MacButtonStyle(compact: true))
                }

                if !feedback.isEmpty {
                    Text(isError ? "! \(feedback)" : "✓ \(feedback)")
                        .font(Theme.pixelFont(12))
                        .foregroundStyle(isError ? Theme.vermilion : Theme.green)
                        .lineLimit(2)
                }

                if !quickHits.isEmpty {
                    VStack(alignment: .leading, spacing: 5) {
                        ForEach(quickHits.prefix(3)) { hit in
                            VStack(alignment: .leading, spacing: 2) {
                                Text("\(hit.displayPath):\(hit.startLine)")
                                    .font(Theme.pixelFont(11))
                                    .foregroundStyle(Theme.vermilion)
                                Text(hit.snippet)
                                    .font(Theme.pixelFont(11.5))
                                    .foregroundStyle(Theme.ink)
                                    .lineLimit(1)
                            }
                        }
                    }
                    .padding(8)
                    .background(Theme.paper)
                    .overlay(RoundedRectangle(cornerRadius: 4).strokeBorder(Theme.softBorder, lineWidth: 1))
                }

                Text("⌥Space 呼出 · ↵ 执行 · Esc 关闭")
                    .font(Theme.pixelFont(10.5))
                    .foregroundStyle(Theme.faintInk)
            }
            .padding(12)
        }
        .frame(width: 640)
        .padding(4)
        .preferredColorScheme(.light)
        .onAppear {
            fieldFocused = true
        }
    }

    private func submit() async {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty, !busy else { return }
        busy = true
        feedback = ""
        isError = false
        defer { busy = false }

        switch mode {
        case .task:
            if await store.addTask(title: trimmed, minutes: 25, start: startNow) {
                text = ""
                feedback = startNow ? "已添加并开始 25m 倒计时：\(trimmed)" : "已加入今日待办：\(trimmed)"
            } else {
                isError = true
                feedback = store.lastError ?? "添加待办失败"
            }
        case .calendar:
            do {
                let res = try await store.api.quickAddCalendar(text: trimmed)
                if res.ok {
                    text = ""
                    let title = res.parsed?.title ?? trimmed
                    let when = "\(res.parsed?.dateLabel ?? "") \(res.parsed?.timeLabel ?? "")".trimmingCharacters(in: .whitespaces)
                    feedback = "已写入 macOS 日历：\(when) \(title)"
                    await store.refreshCalendar(dateIso: res.parsed?.date)
                } else {
                    isError = true
                    feedback = res.error ?? "写入日历失败"
                }
            } catch {
                isError = true
                feedback = error.localizedDescription
            }
        case .search:
            do {
                let res = try await store.api.search(query: trimmed)
                quickHits = res.hits
                if res.hits.isEmpty {
                    feedback = "未找到相关本地笔记"
                }
            } catch {
                isError = true
                feedback = error.localizedDescription
            }
        }
    }
}
