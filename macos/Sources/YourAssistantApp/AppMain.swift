import AppKit
import SwiftUI

final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate {
    var onReopenMainWindow: (() -> Void)?

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)
    }

    /// 关键行为：关闭最后一个主窗口时不退出应用，保持顶部状态栏 icon 与后台存活。
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        false
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if !flag {
            onReopenMainWindow?()
        }
        return true
    }
}

@main
struct YourAssistantApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate
    @StateObject private var store: AppStore
    @Environment(\.openWindow) private var openWindow

    init() {
        _store = StateObject(wrappedValue: AppStore())
    }

    var body: some Scene {
        Window("Your Assistant", id: "main") {
            ContentView(store: store, backend: store.backend)
                .background(WindowCloseObserver())
                .task {
                    wireCallbacks()
                    await store.startup()
                }
        }
        .windowStyle(.titleBar)
        .windowToolbarStyle(.unified(showsTitle: false))
        .defaultSize(width: 1180, height: 780)
        .commands {
            CommandGroup(replacing: .newItem) {}
            CommandMenu("助手") {
                Button("快速指令悬浮条") {
                    store.onToggleQuickBar?()
                }
                .keyboardShortcut("k", modifiers: [.command])

                Button("立即同步邮件") {
                    Task { await store.syncMailNow() }
                }
                .keyboardShortcut("r", modifiers: [.command, .shift])

                Divider()

                Button("在浏览器打开像素版 Web") {
                    store.openWebDashboard()
                }
            }
        }

        // 顶部 macOS 状态栏常驻 icon（关闭窗口后依然保留并显示实时倒计时/提醒数）
        MenuBarExtra {
            MenuBarView(store: store, backend: store.backend)
                .task {
                    wireCallbacks()
                    if !store.backend.status.isHealthy {
                        await store.startup()
                    }
                }
        } label: {
            let _ = store.liveTick
            HStack(spacing: 4) {
                Image(nsImage: store.runningTask != nil ? MenuBarPixelIcon.timerImage : MenuBarPixelIcon.idleImage)
                if !store.menuBarTitle.isEmpty {
                    Text(store.menuBarTitle)
                        .monospacedDigit()
                }
            }
        }
        .menuBarExtraStyle(.window)
    }

    private func wireCallbacks() {
        store.onOpenMainWindow = { [openWindow] in
            NSApp.setActivationPolicy(.regular)
            openWindow(id: "main")
            NSApp.activate(ignoringOtherApps: true)
            for window in NSApp.windows where window.identifier?.rawValue == "main" || window.title == "Your Assistant" {
                window.makeKeyAndOrderFront(nil)
            }
        }
        appDelegate.onReopenMainWindow = store.onOpenMainWindow
        QuickBarController.shared.configure(store: store)
        store.onToggleQuickBar = {
            QuickBarController.shared.toggle()
        }
    }
}

/// 监听主窗口关闭：隐藏 Dock 图标（进入纯状态栏常驻模式），再次打开主窗口时自动恢复 Dock 图标。
private struct WindowCloseObserver: NSViewRepresentable {
    func makeNSView(context: Context) -> NSView {
        let view = NSView()
        DispatchQueue.main.async {
            if let window = view.window {
                window.isReleasedWhenClosed = false
                context.coordinator.observe(window: window)
            }
        }
        return view
    }

    func updateNSView(_ nsView: NSView, context: Context) {}

    func makeCoordinator() -> Coordinator {
        Coordinator()
    }

    final class Coordinator: NSObject {
        private var observer: NSObjectProtocol?

        func observe(window: NSWindow) {
            guard observer == nil else { return }
            observer = NotificationCenter.default.addObserver(
                forName: NSWindow.willCloseNotification,
                object: window,
                queue: .main
            ) { _ in
                // 延迟检查：如果所有常规主窗口都已关闭，则退为纯顶部状态栏常驻（.accessory），
                // 后台进程与顶部菜单栏 icon 继续完整保留。
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.15) {
                    let hasVisibleMain = NSApp.windows.contains { win in
                        win.isVisible && win.canBecomeMain && !(win is NSPanel)
                    }
                    if !hasVisibleMain {
                        NSApp.setActivationPolicy(.accessory)
                    }
                }
            }
        }

        deinit {
            if let observer {
                NotificationCenter.default.removeObserver(observer)
            }
        }
    }
}
