import AppKit
import SwiftUI

/// 顶部状态栏点击后的 Classic Macintosh 迷你桌面控制窗。
struct MenuBarView: View {
    @ObservedObject var store: AppStore
    @ObservedObject var backend: BackendManager

    var body: some View {
        VStack(spacing: 0) {
            MacRainbowBar(height: 3)
            MacTitleBar(
                title: "个人助手",
                showCloseBox: false,
                trailing: {
                    Button("打开主窗") {
                        store.onOpenMainWindow?()
                    }
                    .buttonStyle(MacButtonStyle(prominent: true, compact: true))
                }
            )

            VStack(alignment: .leading, spacing: 10) {
                // 迷你状态 + 复古 LCD 时钟
                HStack(spacing: 8) {
                    VStack(alignment: .leading, spacing: 3) {
                        HStack(spacing: 5) {
                            Circle()
                                .fill(backend.status.isHealthy ? Theme.green : Theme.warning)
                                .frame(width: 7, height: 7)
                            Text(backend.status.label)
                                .font(Theme.pixelFont(10.5))
                                .foregroundStyle(Theme.ink)
                                .lineLimit(1)
                        }
                        if let weather = store.bootstrap?.weather, let temp = weather.temp, !temp.isEmpty {
                            HStack(spacing: 4) {
                                if let img = PixelAssets.shared.weatherImage(desc: weather.desc, fallbackIcon: weather.einkIcon ?? weather.icon) {
                                    PixelBitmap(image: img, size: 18)
                                }
                                Text("\(temp)° \(weather.desc ?? "")")
                                    .font(Theme.pixelFont(11.5))
                                    .foregroundStyle(Theme.amberInk)
                                    .pixelBold()
                            }
                        }
                    }
                    Spacer()
                    MacAlarmClockView(date: store.nowDate, compact: true)
                }
                .padding(8)
                .background(RoundedRectangle(cornerRadius: 4).fill(Theme.paper))
                .overlay(RoundedRectangle(cornerRadius: 4).strokeBorder(Theme.softBorder, lineWidth: 1))

                if let running = store.runningTask {
                    focusBox(running)
                } else {
                    summaryGrid
                }

                if let reminders = store.bootstrap?.reminders, !reminders.isEmpty {
                    remindersBox(reminders)
                }

                VStack(spacing: 6) {
                    menuActionButton(kind: .command, title: "快速指令条 (⌥Space)") {
                        store.onToggleQuickBar?()
                    }
                    menuActionButton(kind: .eink, title: "查看 7.5\" 墨水屏") {
                        store.selectedSection = .eink
                        store.onOpenMainWindow?()
                    }
                    menuActionButton(kind: .mailSync, title: store.isSyncingMail ? "正在同步邮箱…" : "立即同步未读邮件") {
                        Task { await store.syncMailNow() }
                    }
                    if store.bootstrap?.capabilities.einkEnabled == true {
                        menuActionButton(kind: .refresh, title: store.isPushingEink ? "正在推墨水屏…" : "推送到 7.5 寸墨水屏") {
                            Task { await store.pushEinkNow(force: false) }
                        }
                    }
                    menuActionButton(kind: .brandMac, title: "打开像素版网页") {
                        store.openWebDashboard()
                    }
                }

                Rectangle().fill(Theme.softBorder).frame(height: 1)

                HStack {
                    Button("重启后台") {
                        Task {
                            _ = await backend.restartManaged()
                            await store.refreshAll(includeWeather: false)
                        }
                    }
                    .buttonStyle(MacButtonStyle(compact: true))

                    Spacer()

                    Button("退出（含后台）") {
                        backend.stopManagedIfOwned()
                        NSApp.terminate(nil)
                    }
                    .buttonStyle(MacButtonStyle(danger: true, compact: true))
                }
            }
            .padding(11)
            .background(Theme.window)
        }
        .frame(width: 332)
        .preferredColorScheme(.light)
    }

    private func focusBox(_ task: TaskItem) -> some View {
        let _ = store.liveTick
        let secs = store.runningDisplaySeconds
        return VStack(alignment: .leading, spacing: 7) {
            HStack {
                if let img = store.focusEmojis.first {
                    PixelBitmap(image: img, size: 18)
                }
                Text(task.countingUp ? "正计时专注中" : "番茄钟专注中")
                    .font(Theme.pixelFont(11))
                    .foregroundStyle(Theme.focusTint)
                Spacer()
                Text("\(task.countingUp ? "+" : "")\(Theme.formatDuration(secs))")
                    .font(Theme.pixelFont(15))
                    .foregroundStyle(Theme.clockGreen)
                    .padding(.horizontal, 6)
                    .padding(.vertical, 2)
                    .background(RoundedRectangle(cornerRadius: 3).fill(Theme.clockBg))
            }
            Text(task.title)
                .font(Theme.pixelFont(12.5))
                .foregroundStyle(Theme.ink)
                .lineLimit(2)
            HStack(spacing: 6) {
                Button("■ 暂停") {
                    Task { await store.performTaskAction(index: task.index, action: "stop") }
                }
                .buttonStyle(MacButtonStyle(danger: true, compact: true))
                .frame(maxWidth: .infinity)

                Button("✓ 完成") {
                    Task { await store.performTaskAction(index: task.index, action: "toggle") }
                }
                .buttonStyle(MacButtonStyle(prominent: true, compact: true))
                .frame(maxWidth: .infinity)
            }
        }
        .padding(8)
        .background(RoundedRectangle(cornerRadius: 4).fill(Theme.focusBg))
        .overlay(RoundedRectangle(cornerRadius: 4).strokeBorder(Theme.focusTint, lineWidth: 1.4))
    }

    private var summaryGrid: some View {
        HStack(spacing: 6) {
            statCell(title: "待办", value: "\(store.doneTaskCount)/\(store.tasks.count)")
            statCell(title: "未读邮件", value: "\(store.bootstrap?.mailCounts.unread ?? 0)")
            statCell(title: "今日日程", value: "\(store.calendar?.totalCount ?? 0)")
        }
    }

    private func statCell(title: String, value: String) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(title)
                .font(Theme.pixelFont(10.5))
                .foregroundStyle(Theme.mutedInk)
            Text(value)
                .font(Theme.pixelFont(15))
                .foregroundStyle(Theme.ink)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(7)
        .background(RoundedRectangle(cornerRadius: 4).fill(Theme.paper))
        .overlay(RoundedRectangle(cornerRadius: 4).strokeBorder(Theme.softBorder, lineWidth: 1))
    }

    private func remindersBox(_ reminders: [ReminderItem]) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            Text("! 待确认提醒 (\(reminders.count))")
                .font(Theme.pixelFont(11))
                .foregroundStyle(Theme.vermilion)
            ForEach(reminders.prefix(2)) { item in
                HStack(spacing: 6) {
                    Text(item.subject)
                        .font(Theme.pixelFont(11.5))
                        .foregroundStyle(Theme.ink)
                        .lineLimit(1)
                    Spacer()
                    Button("OK") {
                        Task { await store.ackReminder(mailId: item.mailId) }
                    }
                    .buttonStyle(MacButtonStyle(compact: true))
                }
            }
        }
        .padding(7)
        .background(RoundedRectangle(cornerRadius: 4).fill(Color(red: 1.0, green: 0.95, blue: 0.94)))
        .overlay(RoundedRectangle(cornerRadius: 4).strokeBorder(Theme.vermilion, lineWidth: 1))
    }

    private func menuActionButton(kind: PixelIconKind, title: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: 8) {
                PixelIconView(kind: kind, size: 16)
                Text(title)
                Spacer()
            }
        }
        .buttonStyle(MacButtonStyle(compact: true))
    }
}
