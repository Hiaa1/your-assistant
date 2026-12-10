import SwiftUI

/// 复古像素工作台「今日」主页：大号居中象牙白时钟 + 宽敞的待办/日程双栏核心窗口（各自内置大号写入区）。
struct TodayView: View {
    @ObservedObject var store: AppStore

    // 待办独立写入状态
    @State private var taskTitle: String = ""
    @State private var taskMinutesText: String = "25"
    @State private var isAddingTask: Bool = false

    // 日程独立写入状态
    @State private var calInput: String = ""
    @State private var isParsingCal: Bool = false
    @State private var isApplyingCal: Bool = false
    @State private var parsedPreview: ParsedCalendarAction?
    @State private var calParseError: String?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                heroHeader

                if let reminders = store.bootstrap?.reminders, !reminders.isEmpty {
                    remindersWindow(reminders)
                }

                if let running = store.runningTask {
                    focusCard(running)
                }

                // 主工作区：大幅放宽放高的「今日任务」与「日程」双栏核心窗口
                HStack(alignment: .top, spacing: 18) {
                    tasksWindow
                        .frame(maxWidth: .infinity)
                    calendarWindow
                        .frame(maxWidth: .infinity)
                }

                // 底部精简双栏便签卡（邮件 + 今日复盘）
                HStack(alignment: .top, spacing: 18) {
                    mailNoteCard
                        .frame(maxWidth: .infinity)
                    reviewNoteCard
                        .frame(maxWidth: .infinity)
                }
            }
            .padding(.horizontal, 26)
            .padding(.top, 18)
            .padding(.bottom, 30)
            .frame(maxWidth: Theme.contentMaxWidth + 80)
            .frame(maxWidth: .infinity)
        }
    }

    // MARK: - 顶部看板头（超大象牙白铭牌时钟严格水平居中）

    private var heroHeader: some View {
        let _ = store.liveTick
        return ZStack {
            HStack(alignment: .center, spacing: 14) {
                HStack(spacing: 10) {
                    if let img = PixelAssets.shared.stableEmojiImage(seed: 108) {
                        PixelBitmap(image: img, size: 32)
                    }
                    VStack(alignment: .leading, spacing: 4) {
                        HStack(spacing: 8) {
                            Text("今日")
                                .font(Theme.pixelFont(24))
                                .foregroundStyle(Theme.ink)
                                .pixelBold()
                            if let festival = store.bootstrap?.greeting.festival, !festival.isEmpty {
                                Text("★ \(festival)")
                                    .font(Theme.pixelFont(11))
                                    .pixelBold()
                                    .padding(.horizontal, 6)
                                    .padding(.vertical, 2)
                                    .background(Theme.vermilion)
                                    .foregroundStyle(.white)
                            }
                        }
                        Text(store.bootstrap?.greeting.message ?? "今天也会是顺利的一天。")
                            .font(Theme.pixelFont(11.5))
                            .foregroundStyle(Theme.mutedInk)
                            .lineLimit(1)
                    }
                }
                .frame(maxWidth: 230, alignment: .leading)

                Spacer()

                Text(store.bootstrap?.todayLabel ?? "")
                    .font(Theme.pixelFont(13.5))
                    .foregroundStyle(Theme.cobalt)
                    .pixelBold()
                    .frame(maxWidth: 230, alignment: .trailing)
            }

            MacAlarmClockView(date: store.nowDate, compact: false)
        }
        .frame(maxWidth: .infinity)
        .padding(.vertical, 10)
    }

    // MARK: - 重要邮件提醒窗口

    private func remindersWindow(_ reminders: [ReminderItem]) -> some View {
        MacWindowBox(
            title: "重要邮件提醒（\(reminders.count)）",
            bodyBackground: Color(red: 1.0, green: 0.96, blue: 0.95),
            showCloseBox: false,
            headerTrailing: {
                Button("去收件箱 →") {
                    store.selectedSection = .mail
                }
                .buttonStyle(MacButtonStyle(compact: true))
            }
        ) {
            VStack(alignment: .leading, spacing: 10) {
                ForEach(reminders.prefix(3)) { item in
                    HStack(spacing: 10) {
                        Text(item.categoryLabel)
                            .font(Theme.pixelFont(10.5))
                            .pixelBold()
                            .padding(.horizontal, 6)
                            .padding(.vertical, 2)
                            .background(Theme.vermilion)
                            .foregroundStyle(.white)
                        Text(item.subject)
                            .font(Theme.pixelFont(13.5))
                            .foregroundStyle(Theme.ink)
                            .pixelBold()
                            .lineLimit(1)
                        Text(item.sender)
                            .font(Theme.pixelFont(11.5))
                            .foregroundStyle(Theme.cobalt)
                            .lineLimit(1)
                        Spacer()
                        Button("知道了") {
                            Task { await store.ackReminder(mailId: item.mailId) }
                        }
                        .buttonStyle(MacButtonStyle(compact: true))
                    }
                }
            }
            .padding(14)
        }
    }

    // MARK: - 番茄钟专注焦点窗

    private func focusCard(_ task: TaskItem) -> some View {
        let _ = store.liveTick
        let secs = store.runningDisplaySeconds
        let leftEmoji = store.focusEmojis.first
        let rightEmoji = store.focusEmojis.count > 1 ? store.focusEmojis[1] : leftEmoji

        return HStack(spacing: 16) {
            if let leftEmoji {
                PixelBitmap(image: leftEmoji, size: 34)
            }

            VStack(alignment: .leading, spacing: 5) {
                Text(task.countingUp ? "▶ 正计时专注中" : (secs == 0 ? "★ 时间到，休息一下！" : "▶ 正在专注"))
                    .font(Theme.pixelFont(12))
                    .foregroundStyle(secs == 0 ? Theme.vermilion : Theme.focusTint)
                    .pixelBold()
                Text(task.title)
                    .font(Theme.pixelFont(18))
                    .foregroundStyle(Theme.ink)
                    .pixelBold()
                    .lineLimit(2)
            }

            if let rightEmoji {
                PixelBitmap(image: rightEmoji, size: 34)
            }

            Spacer()

            Text("\(task.countingUp ? "+" : "")\(Theme.formatDuration(secs))")
                .font(PixelAssets.shared.pixelFont(size: 32))
                .foregroundStyle(Theme.clockGreen)
                .padding(.horizontal, 14)
                .padding(.vertical, 6)
                .background(
                    RoundedRectangle(cornerRadius: 4, style: .continuous)
                        .fill(Theme.clockBg)
                )
                .overlay(
                    RoundedRectangle(cornerRadius: 4, style: .continuous)
                        .strokeBorder(Theme.border, lineWidth: 1.5)
                )

            HStack(spacing: 8) {
                Button("■ 暂停") {
                    Task { await store.performTaskAction(index: task.index, action: "stop") }
                }
                .buttonStyle(MacButtonStyle(danger: true))

                Button("✓ 完成") {
                    Task { await store.performTaskAction(index: task.index, action: "toggle") }
                }
                .buttonStyle(MacButtonStyle(prominent: true))
            }
        }
        .padding(.horizontal, 18)
        .padding(.vertical, 14)
        .background(
            RoundedRectangle(cornerRadius: 5, style: .continuous)
                .fill(Theme.focusBg)
                .shadow(color: .black.opacity(0.18), radius: 0, x: 3, y: 3)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 5, style: .continuous)
                .strokeBorder(Theme.focusTint, lineWidth: 1.6)
        )
    }

    // MARK: - 今日任务大窗口（内置宽敞任务写入面板 + 舒展清单）

    private var tasksWindow: some View {
        MacWindowBox(
            title: "今日任务（\(store.doneTaskCount)/\(store.tasks.count)）",
            bodyBackground: Theme.window,
            showCloseBox: false,
            headerTrailing: {
                Text(store.tasks.isEmpty ? "待添加" : "已完成 \(store.doneTaskCount) 项")
                    .font(Theme.pixelFont(11))
                    .foregroundStyle(Theme.green)
                    .pixelBold()
            }
        ) {
            VStack(alignment: .leading, spacing: 14) {
                // 极简待办写入栏：标题 + 自定义时长数字 + 添加
                HStack(spacing: 8) {
                    TextField("新增待办…", text: $taskTitle)
                        .textFieldStyle(.plain)
                        .font(Theme.pixelFont(14.5))
                        .foregroundStyle(Theme.ink)
                        .onSubmit {
                            Task { await submitTask() }
                        }
                        .padding(.horizontal, 12)
                        .padding(.vertical, 10)
                        .background(RoundedRectangle(cornerRadius: 5, style: .continuous).fill(Color.white))
                        .overlay(RoundedRectangle(cornerRadius: 5, style: .continuous).strokeBorder(Theme.border, lineWidth: 1.5))

                    HStack(spacing: 4) {
                        TextField("25", text: $taskMinutesText)
                            .textFieldStyle(.plain)
                            .font(Theme.pixelFont(14))
                            .foregroundStyle(Theme.amberInk)
                            .multilineTextAlignment(.center)
                            .frame(width: 44)
                            .onSubmit {
                                Task { await submitTask() }
                            }
                        Text("分")
                            .font(Theme.pixelFont(12))
                            .foregroundStyle(Theme.mutedInk)
                    }
                    .padding(.horizontal, 8)
                    .padding(.vertical, 10)
                    .background(RoundedRectangle(cornerRadius: 5, style: .continuous).fill(Color.white))
                    .overlay(RoundedRectangle(cornerRadius: 5, style: .continuous).strokeBorder(Theme.border, lineWidth: 1.5))

                    Button(isAddingTask ? "…" : "添加") {
                        Task { await submitTask() }
                    }
                    .buttonStyle(MacButtonStyle(prominent: true))
                    .disabled(isAddingTask || taskTitle.trimmingCharacters(in: .whitespaces).isEmpty)
                }

                // 今日待办清单
                if store.tasks.isEmpty {
                    Text("暂无今日待办")
                        .font(Theme.pixelFont(13))
                        .foregroundStyle(Theme.mutedInk)
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 64)
                } else {
                    VStack(spacing: 8) {
                        ForEach(Array(store.tasks.enumerated()), id: \.element.id) { idx, task in
                            taskRow(number: idx + 1, task: task)
                        }
                    }
                }
            }
            .padding(16)
            .frame(minHeight: 370, alignment: .top)
        }
    }

    private func taskRow(number: Int, task: TaskItem) -> some View {
        let _ = store.liveTick
        let liveSecs = task.running ? store.runningDisplaySeconds : task.remaining

        return HStack(spacing: 12) {
            Text("\(number).")
                .font(Theme.pixelFont(12.5))
                .foregroundStyle(Theme.faintInk)
                .frame(width: 24, alignment: .trailing)

            Button {
                Task { await store.performTaskAction(index: task.index, action: "toggle") }
            } label: {
                ZStack {
                    RoundedRectangle(cornerRadius: 4, style: .continuous)
                        .fill(task.done ? Theme.green : Color.white)
                        .frame(width: 22, height: 22)
                        .overlay(
                            RoundedRectangle(cornerRadius: 4, style: .continuous)
                                .strokeBorder(task.done ? Theme.green : Theme.border, lineWidth: 1.5)
                        )
                    if task.done {
                        Text("✓")
                            .font(Theme.pixelFont(13))
                            .foregroundStyle(.white)
                            .pixelBold()
                    }
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)

            VStack(alignment: .leading, spacing: 3) {
                Text(task.title)
                    .font(Theme.pixelFont(14.5))
                    .strikethrough(task.done)
                    .foregroundStyle(task.done ? Theme.faintInk : (task.running ? Theme.focusTint : Theme.ink))
                    .pixelBold(!task.done)
                    .lineLimit(2)

                if task.running {
                    Text(task.countingUp ? "正计时 +\(Theme.formatDuration(liveSecs))" : "剩余 \(Theme.formatDuration(liveSecs))")
                        .font(Theme.pixelFont(11.5))
                        .foregroundStyle(Theme.focusTint)
                        .pixelBold()
                } else if task.spent > 0 {
                    Text("已专注 \(Theme.formatDuration(task.spent)) / \(task.minutes) 分钟")
                        .font(Theme.pixelFont(11))
                        .foregroundStyle(Theme.green)
                } else {
                    Text("预计 \(task.minutes) 分钟")
                        .font(Theme.pixelFont(11))
                        .foregroundStyle(Theme.amberInk)
                }
            }

            Spacer()

            HStack(spacing: 6) {
                if !task.done {
                    if task.running {
                        Button("■ 暂停") {
                            Task { await store.performTaskAction(index: task.index, action: "stop") }
                        }
                        .buttonStyle(MacButtonStyle(danger: true, compact: true))
                    } else if task.canOvertime {
                        Button("+ 正计时") {
                            Task { await store.performTaskAction(index: task.index, action: "overtime") }
                        }
                        .buttonStyle(MacButtonStyle(prominent: true, compact: true))
                    } else {
                        Button("▶ 开始") {
                            Task { await store.performTaskAction(index: task.index, action: "start") }
                        }
                        .buttonStyle(MacButtonStyle(compact: true))
                    }
                }
                if task.spent > 0 && !task.running {
                    Button("↺") {
                        Task { await store.performTaskAction(index: task.index, action: "reset") }
                    }
                    .buttonStyle(MacButtonStyle(compact: true))
                    .help("重置计时")
                }
                Button("×") {
                    Task { await store.deleteTask(index: task.index) }
                }
                .buttonStyle(MacButtonStyle(compact: true))
                .help("删除任务")
            }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 10)
        .background(
            RoundedRectangle(cornerRadius: 5, style: .continuous)
                .fill(task.running ? Theme.focusBg : Theme.paper)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 5, style: .continuous)
                .strokeBorder(task.running ? Theme.focusTint : Theme.softBorder, lineWidth: task.running ? 1.5 : 1)
        )
    }

    // MARK: - 日程大窗口（大号居中 7 天条 + 内置自然语言写入面板 + 舒展日程列表）

    private var calendarWindow: some View {
        MacWindowBox(
            title: "日程 · \(store.calendar?.selectedLabel ?? "今天")",
            bodyBackground: Theme.window,
            showCloseBox: false,
            headerTrailing: {
                HStack(spacing: 5) {
                    if let cal = store.calendar, !cal.isToday {
                        Button("回今天") {
                            Task { await store.refreshCalendar(dateIso: cal.todayIso) }
                        }
                        .buttonStyle(MacButtonStyle(compact: true))
                    }
                    if let cal = store.calendar {
                        Button("◀") {
                            Task { await store.refreshCalendar(dateIso: cal.prevDay) }
                        }
                        .buttonStyle(MacButtonStyle(compact: true))

                        Button("▶") {
                            Task { await store.refreshCalendar(dateIso: cal.nextDay) }
                        }
                        .buttonStyle(MacButtonStyle(compact: true))
                    }
                }
            }
        ) {
            VStack(alignment: .leading, spacing: 14) {
                // 宽敞的大号 7 天居中日历条（当天稳稳居中）
                if let weekDays = store.calendar?.weekDays, !weekDays.isEmpty {
                    HStack(spacing: 6) {
                        ForEach(weekDays) { cell in
                            let selected = cell.isSelected == true
                            let isToday = cell.isToday == true
                            Button {
                                Task { await store.refreshCalendar(dateIso: cell.iso) }
                            } label: {
                                VStack(spacing: 4) {
                                    Text("周\(cell.wd ?? "")")
                                        .font(Theme.pixelFont(10.5))
                                        .foregroundStyle(selected ? .white.opacity(0.82) : Theme.mutedInk)
                                    Text("\(cell.day)")
                                        .font(Theme.pixelFont(16))
                                        .foregroundStyle(selected ? .white : (isToday ? Theme.vermilion : Theme.ink))
                                        .pixelBold(selected || isToday)
                                    Circle()
                                        .fill(selected ? Theme.clockGreen : Theme.vermilion)
                                        .frame(width: 5, height: 5)
                                        .opacity((cell.count ?? 0) > 0 ? 1 : 0)
                                }
                                .frame(maxWidth: .infinity)
                                .padding(.vertical, 9)
                                .background(
                                    RoundedRectangle(cornerRadius: 5, style: .continuous)
                                        .fill(selected ? Theme.ink : Theme.paper)
                                )
                                .overlay(
                                    RoundedRectangle(cornerRadius: 5, style: .continuous)
                                        .strokeBorder(
                                            selected ? Theme.border : (isToday ? Theme.vermilion : Theme.softBorder),
                                            lineWidth: (selected || isToday) ? 1.5 : 1.1
                                        )
                                )
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                        }
                    }
                }

                // 极简日程写入栏：直接输入时间与内容 + 添加
                VStack(alignment: .leading, spacing: 10) {
                    HStack(spacing: 8) {
                        TextField("增/改/删日程，如 15:00 组会、把组会改到4点…", text: $calInput)
                            .textFieldStyle(.plain)
                            .font(Theme.pixelFont(14.5))
                            .foregroundStyle(Theme.ink)
                            .onChange(of: calInput) { _, _ in
                                if parsedPreview != nil { parsedPreview = nil }
                                if calParseError != nil { calParseError = nil }
                            }
                            .onSubmit {
                                Task { await submitCalendarParse() }
                            }
                            .padding(.horizontal, 12)
                            .padding(.vertical, 10)
                            .background(RoundedRectangle(cornerRadius: 5, style: .continuous).fill(Color.white))
                            .overlay(RoundedRectangle(cornerRadius: 5, style: .continuous).strokeBorder(Theme.border, lineWidth: 1.5))

                        Button(isParsingCal ? "…" : "添加") {
                            Task { await submitCalendarParse() }
                        }
                        .buttonStyle(MacButtonStyle(prominent: true))
                        .disabled(isParsingCal || calInput.trimmingCharacters(in: .whitespaces).isEmpty)
                    }

                    if let err = calParseError, !err.isEmpty {
                        HStack(spacing: 6) {
                            Text("! \(err)")
                                .font(Theme.pixelFont(12))
                                .foregroundStyle(Theme.vermilion)
                                .pixelBold()
                            Spacer()
                            Button("关闭") { calParseError = nil }
                                .buttonStyle(MacButtonStyle(compact: true))
                        }
                    }

                    if let preview = parsedPreview {
                        calendarPreviewCard(preview)
                    }
                }

                // 当日日程列表或权限提示
                if let error = store.calendar?.error, !error.isEmpty {
                    VStack(alignment: .leading, spacing: 10) {
                        Text(error)
                            .font(Theme.pixelFont(12.5))
                            .foregroundStyle(Theme.vermilion)
                            .pixelBold()
                        HStack(spacing: 8) {
                            Button("请求日历权限") {
                                Task { _ = await store.requestCalendarPermission(refreshAfter: true) }
                            }
                            .buttonStyle(MacButtonStyle(prominent: true, compact: true))

                            Button("打开系统设置") {
                                store.openCalendarPrivacySettings()
                            }
                            .buttonStyle(MacButtonStyle(compact: true))

                            Button("刷新") {
                                Task { await store.refreshCalendar(dateIso: store.selectedCalendarDate.isEmpty ? nil : store.selectedCalendarDate) }
                            }
                            .buttonStyle(MacButtonStyle(compact: true))
                        }
                    }
                    .padding(12)
                    .background(Theme.paper)
                    .overlay(RoundedRectangle(cornerRadius: 4).strokeBorder(Theme.softBorder, lineWidth: 1))
                } else {
                    let allDay = store.calendar?.allDayEvents ?? []
                    let timed = store.calendar?.timedEvents ?? []
                    if allDay.isEmpty && timed.isEmpty {
                        Text("当天暂无日程")
                            .font(Theme.pixelFont(13))
                            .foregroundStyle(Theme.mutedInk)
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 48)
                    } else {
                        VStack(alignment: .leading, spacing: 8) {
                            ForEach(allDay) { ev in
                                HStack(spacing: 8) {
                                    Text("全天")
                                        .font(Theme.pixelFont(10.5))
                                        .pixelBold()
                                        .padding(.horizontal, 7)
                                        .padding(.vertical, 3)
                                        .background(Theme.cobalt)
                                        .foregroundStyle(.white)
                                    Text(ev.title)
                                        .font(Theme.pixelFont(14))
                                        .foregroundStyle(Theme.ink)
                                        .pixelBold()
                                    Spacer()
                                }
                                .padding(10)
                                .background(RoundedRectangle(cornerRadius: 5).fill(Theme.paper))
                                .overlay(RoundedRectangle(cornerRadius: 5).strokeBorder(Theme.softBorder, lineWidth: 1))
                            }
                            ForEach(timed) { ev in
                                HStack(alignment: .top, spacing: 10) {
                                    Text(ev.timeLabel ?? "")
                                        .font(Theme.pixelFont(12.5))
                                        .foregroundStyle(Theme.vermilion)
                                        .pixelBold()
                                        .frame(width: 108, alignment: .leading)
                                    VStack(alignment: .leading, spacing: 4) {
                                        Text(ev.title)
                                            .font(Theme.pixelFont(14.5))
                                            .foregroundStyle(Theme.ink)
                                            .pixelBold()
                                        if let loc = ev.location, !loc.isEmpty {
                                            Text("@ \(loc)")
                                                .font(Theme.pixelFont(11.5))
                                                .foregroundStyle(Theme.cobalt)
                                        }
                                    }
                                    Spacer()
                                }
                                .padding(12)
                                .background(RoundedRectangle(cornerRadius: 5).fill(Theme.paper))
                                .overlay(RoundedRectangle(cornerRadius: 5).strokeBorder(Theme.softBorder, lineWidth: 1))
                            }
                        }
                    }
                }
            }
            .padding(16)
            .frame(minHeight: 370, alignment: .top)
        }
    }

    private func calendarPreviewCard(_ preview: ParsedCalendarAction) -> some View {
        let isDelete = preview.action == "delete"
        let isUpdate = preview.action == "update"
        let opLabel = isDelete ? "删除" : (isUpdate ? "修改" : "新增")
        let confirmLabel = isDelete ? "确认删除" : (isUpdate ? "确认修改" : "确认添加")
        let tint: Color = isDelete ? Theme.vermilion : (isUpdate ? Theme.cobalt : Theme.green)

        let oldParts = [preview.targetDateLabel, preview.targetTimeLabel, preview.targetTitle]
            .compactMap { $0?.trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { !$0.isEmpty }
        let oldSummary = oldParts.joined(separator: "  ")

        let newDate = preview.dateLabel ?? preview.date
        let newTime = (preview.timeLabel?.isEmpty == false)
            ? (preview.timeLabel ?? "")
            : ((preview.allDay == true) ? "全天" : "")

        return VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {
                Text(opLabel)
                    .font(Theme.pixelFont(11.5))
                    .pixelBold()
                    .padding(.horizontal, 8)
                    .padding(.vertical, 3)
                    .background(tint)
                    .foregroundStyle(.white)
                if let targetCal = preview.targetCalendar, !targetCal.isEmpty, (isUpdate || isDelete) {
                    Text("日历：\(targetCal)")
                        .font(Theme.pixelFont(11))
                        .foregroundStyle(Theme.mutedInk)
                }
                Spacer()
            }

            if isUpdate {
                // 旧日程 → 新日程 清晰对照
                VStack(alignment: .leading, spacing: 6) {
                    if !oldSummary.isEmpty {
                        HStack(alignment: .top, spacing: 8) {
                            Text("原")
                                .font(Theme.pixelFont(10.5))
                                .padding(.horizontal, 5)
                                .padding(.vertical, 1)
                                .background(Theme.softBorder.opacity(0.45))
                                .foregroundStyle(Theme.mutedInk)
                            Text(oldSummary)
                                .font(Theme.pixelFont(13))
                                .strikethrough(true, color: Theme.vermilion)
                                .foregroundStyle(Theme.mutedInk)
                        }
                    }

                    HStack(alignment: .top, spacing: 8) {
                        Text("新")
                            .font(Theme.pixelFont(10.5))
                            .pixelBold()
                            .padding(.horizontal, 5)
                            .padding(.vertical, 1)
                            .background(Theme.cobalt)
                            .foregroundStyle(.white)
                        VStack(alignment: .leading, spacing: 2) {
                            HStack(spacing: 8) {
                                Text("\(newDate) \(newTime)")
                                    .font(Theme.pixelFont(12.5))
                                    .foregroundStyle(Theme.cobalt)
                                    .pixelBold()
                                Text(preview.title)
                                    .font(Theme.pixelFont(14))
                                    .foregroundStyle(Theme.ink)
                                    .pixelBold()
                            }
                            if let loc = preview.location, !loc.isEmpty {
                                Text("@ \(loc)")
                                    .font(Theme.pixelFont(11.5))
                                    .foregroundStyle(Theme.cobalt)
                            }
                        }
                    }
                }
            } else if isDelete {
                let delDate = preview.targetDateLabel ?? newDate
                let delTime = preview.targetTimeLabel ?? newTime
                let delTitle = (preview.targetTitle?.isEmpty == false) ? (preview.targetTitle ?? "") : preview.title
                HStack(spacing: 8) {
                    Text("\(delDate) \(delTime)")
                        .font(Theme.pixelFont(12.5))
                        .foregroundStyle(Theme.vermilion)
                        .pixelBold()
                    Text(delTitle)
                        .font(Theme.pixelFont(14.5))
                        .strikethrough(true, color: Theme.vermilion)
                        .foregroundStyle(Theme.ink)
                        .pixelBold()
                }
            } else {
                HStack(spacing: 8) {
                    Text("\(newDate) \(newTime)")
                        .font(Theme.pixelFont(12.5))
                        .foregroundStyle(Theme.green)
                        .pixelBold()
                    Text(preview.title)
                        .font(Theme.pixelFont(14.5))
                        .foregroundStyle(Theme.ink)
                        .pixelBold()
                }
                if let loc = preview.location, !loc.isEmpty {
                    Text("@ \(loc)")
                        .font(Theme.pixelFont(11.5))
                        .foregroundStyle(Theme.cobalt)
                }
            }

            HStack(spacing: 8) {
                Spacer()
                Button("取消") {
                    parsedPreview = nil
                }
                .buttonStyle(MacButtonStyle(compact: true))

                Button(isApplyingCal ? "处理中…" : confirmLabel) {
                    Task { await confirmCalendarAction(preview) }
                }
                .buttonStyle(MacButtonStyle(prominent: !isDelete, danger: isDelete, compact: true))
                .disabled(isApplyingCal)
            }
        }
        .padding(12)
        .background(RoundedRectangle(cornerRadius: 5).fill(Theme.paper))
        .overlay(RoundedRectangle(cornerRadius: 5).strokeBorder(tint, lineWidth: 1.6))
    }

    // MARK: - 底部双栏便签卡（邮件 & 今日总结）

    private var mailNoteCard: some View {
        MacNoteCard(title: "邮件", badge: "未读 \(store.bootstrap?.mailCounts.unread ?? 0)") {
            VStack(alignment: .leading, spacing: 10) {
                HStack(alignment: .firstTextBaseline, spacing: 10) {
                    Text("\(store.bootstrap?.mailCounts.today ?? 0)")
                        .font(Theme.pixelFont(34))
                        .foregroundStyle(Theme.cobalt)
                        .pixelBold()
                    Text("今天收到")
                        .font(Theme.pixelFont(12.5))
                        .foregroundStyle(Theme.mutedInk)
                }

                HStack {
                    Button("打开收件箱 →") {
                        store.selectedSection = .mail
                    }
                    .buttonStyle(MacButtonStyle(compact: true))
                    Spacer()
                    Button(store.isSyncingMail ? "同步中…" : "刷新邮箱") {
                        Task { await store.syncMailNow() }
                    }
                    .buttonStyle(MacButtonStyle(compact: true))
                    .disabled(store.isSyncingMail)
                }
            }
        }
    }

    private var reviewNoteCard: some View {
        MacNoteCard(
            title: "今日复盘",
            badge: store.bootstrap?.review.running == true ? (store.bootstrap?.review.step ?? "生成中…") : ""
        ) {
            VStack(alignment: .leading, spacing: 10) {
                let summary = store.bootstrap?.review.summary ?? ""
                Text(summary.isEmpty ? "今天尚未生成复盘（20:00 自动汇总 pi / codex / agy 会话）" : summary)
                    .font(Theme.pixelFont(13))
                    .foregroundStyle(summary.isEmpty ? Theme.faintInk : Theme.ink)
                    .lineLimit(3)
                    .frame(minHeight: 42, alignment: .topLeading)

                HStack {
                    Button("阅读全文 →") {
                        store.selectedSection = .review
                    }
                    .buttonStyle(MacButtonStyle(compact: true))
                    Spacer()
                    Button("前往复盘") {
                        store.selectedSection = .review
                    }
                    .buttonStyle(MacButtonStyle(compact: true))
                }
            }
        }
    }

    // MARK: - Actions

    private func submitTask() async {
        let trimmed = taskTitle.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty, !isAddingTask else { return }
        let minutes = max(1, min(180, Int(taskMinutesText.trimmingCharacters(in: .whitespaces)) ?? 25))
        isAddingTask = true
        defer { isAddingTask = false }
        if await store.addTask(title: trimmed, minutes: minutes, start: false) {
            taskTitle = ""
            taskMinutesText = String(minutes)
        }
    }

    private func submitCalendarParse() async {
        let trimmed = calInput.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty, !isParsingCal else { return }
        isParsingCal = true
        calParseError = nil
        defer { isParsingCal = false }
        do {
            let res = try await store.api.parseCalendar(
                text: trimmed,
                selectedDate: store.calendar?.selectedIso
            )
            if res.ok, let parsed = res.parsed {
                parsedPreview = parsed
            } else {
                calParseError = res.error ?? "解析失败"
            }
        } catch {
            calParseError = error.localizedDescription
        }
    }

    private func confirmCalendarAction(_ action: ParsedCalendarAction) async {
        isApplyingCal = true
        defer { isApplyingCal = false }
        do {
            let res = try await store.api.applyCalendar(action: action)
            if res.ok {
                parsedPreview = nil
                calInput = ""
                let msgTitle = action.action == "delete" ? (action.targetTitle ?? action.title) : action.title
                store.showToast("日历已更新：\(msgTitle)")
                let viewDate = action.action == "delete" ? (action.targetDate ?? action.date) : action.date
                await store.refreshCalendar(dateIso: viewDate)
            } else {
                calParseError = res.error ?? "写入失败"
            }
        } catch {
            calParseError = error.localizedDescription
        }
    }
}
