import AppKit
import Combine
import EventKit
import Foundation
import UserNotifications

enum NavSection: String, CaseIterable, Identifiable {
    case today = "今日"
    case eink = "墨水屏"
    case mail = "收件箱"
    case review = "每日复盘"
    case traffic = "代理流量"
    case blog = "博客"
    case search = "知识检索"

    var id: String { rawValue }

    var icon: String {
        switch self {
        case .today: return "sun.max"
        case .eink: return "ipad.landscape"
        case .mail: return "tray"
        case .review: return "book.pages"
        case .traffic: return "network"
        case .blog: return "doc.richtext"
        case .search: return "magnifyingglass"
        }
    }
}

@MainActor
final class AppStore: ObservableObject {
    @Published var selectedSection: NavSection = .today
    @Published var bootstrap: BootstrapResponse?
    @Published var tasks: [TaskItem] = []
    @Published var calendar: CalendarResponse?
    @Published var selectedCalendarDate: String = ""
    @Published var mailList: MailListResponse?
    @Published var reviewsList: ReviewsListResponse?
    @Published var traffic: TrafficResponse?
    @Published var blogPosts: [BlogPostSummary] = []

    @Published var lastError: String?
    @Published var toastMessage: String?
    @Published var isRefreshing: Bool = false
    @Published var isPushingEink: Bool = false
    @Published var isRenderingEink: Bool = false
    @Published var isRefreshingTraffic: Bool = false
    @Published var isSyncingMail: Bool = false
    @Published var einkStatus: EinkStatusResponse?
    @Published var einkPreviewImage: NSImage?
    private var lastLoadedEinkMtime: Int = 0

    // 实时本地计时偏移（每秒滴答，避免频繁请求后端）
    @Published var liveTick: Int = 0
    @Published var nowDate: Date = Date()
    @Published var showGreetingDialog: Bool = false
    @Published var greetingEmojis: [NSImage] = []
    @Published var focusEmojis: [NSImage] = []
    private var syncedAt: Date = Date()
    private var notifiedZeroTaskKey: String = ""
    private var notifiedReminderIds: Set<String> = []
    private var lastGreetedDay: String = UserDefaults.standard.string(forKey: "ya_last_greeted_day") ?? ""

    let config: EnvConfig
    let backend: BackendManager
    let api: APIClient

    private var tickTimer: AnyCancellable?
    private var pollTimer: AnyCancellable?
    private var toastClearTask: Task<Void, Never>?

    var onOpenMainWindow: (() -> Void)?
    var onToggleQuickBar: (() -> Void)?

    init() {
        _ = PixelAssets.shared
        let cfg = EnvConfig.load()
        self.config = cfg
        self.backend = BackendManager(config: cfg)
        self.api = APIClient(config: cfg)
        self.focusEmojis = PixelAssets.shared.randomEmojiImages(count: 2)
        self.greetingEmojis = PixelAssets.shared.randomEmojiImages(count: 8)
        requestNotificationPermissionIfBundled()
        startTimers()
    }

    func presentGreetingDialog() {
        greetingEmojis = PixelAssets.shared.randomEmojiImages(count: 8)
        showGreetingDialog = true
    }

    func dismissGreetingDialog() {
        showGreetingDialog = false
        if let today = bootstrap?.todayIso, !today.isEmpty {
            lastGreetedDay = today
            UserDefaults.standard.set(today, forKey: "ya_last_greeted_day")
        }
    }

    var runningTask: TaskItem? {
        tasks.first(where: { $0.running })
    }

    var runningDisplaySeconds: Int {
        guard let task = runningTask else { return 0 }
        let delta = max(0, Int(Date().timeIntervalSince(syncedAt)))
        if task.countingUp {
            return task.overtime + delta
        }
        return max(0, task.remaining - delta)
    }

    var menuBarTitle: String {
        if let task = runningTask {
            let secs = runningDisplaySeconds
            let prefix = task.countingUp ? "+" : ""
            return "\(prefix)\(Theme.formatDuration(secs))"
        }
        let remindersCount = bootstrap?.reminders.count ?? 0
        if remindersCount > 0 {
            return "\(remindersCount)"
        }
        return ""
    }

    var doneTaskCount: Int {
        tasks.filter(\.done).count
    }

    func startup() async {
        Task {
            await ensureCalendarAccessIfNeeded()
        }
        let ok = await backend.ensureRunning()
        if ok {
            await refreshAll(includeWeather: true)
        }
    }

    func ensureCalendarAccessIfNeeded() async {
        let status = EKEventStore.authorizationStatus(for: .event)
        if status == .notDetermined {
            let granted = await requestCalendarPermission(refreshAfter: false)
            if granted, backend.status.isHealthy {
                await refreshCalendar(dateIso: selectedCalendarDate.isEmpty ? nil : selectedCalendarDate)
            }
        }
    }

    @discardableResult
    func requestCalendarPermission(refreshAfter: Bool = true) async -> Bool {
        let eventStore = EKEventStore()
        let granted: Bool = await withCheckedContinuation { continuation in
            if #available(macOS 14.0, *) {
                eventStore.requestFullAccessToEvents { ok, _ in
                    continuation.resume(returning: ok)
                }
            } else {
                eventStore.requestAccess(to: .event) { ok, _ in
                    continuation.resume(returning: ok)
                }
            }
        }
        if granted {
            if refreshAfter {
                showToast("已获得日历访问权限，正在刷新日程")
                await refreshCalendar(dateIso: selectedCalendarDate.isEmpty ? nil : selectedCalendarDate)
            }
        } else if refreshAfter {
            showToast("请在「系统设置 → 隐私与安全性 → 日历」中允许 Your Assistant")
        }
        return granted
    }

    func openCalendarPrivacySettings() {
        if let url = URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_Calendars") {
            NSWorkspace.shared.open(url)
        }
    }

    func refreshAll(includeWeather: Bool = false) async {
        if !backend.status.isHealthy {
            let ok = await backend.ensureRunning()
            if !ok { return }
        }
        isRefreshing = true
        defer { isRefreshing = false }

        do {
            let boot = try await api.fetchBootstrap(includeWeather: includeWeather || bootstrap?.weather == nil)
            applyBootstrap(boot)
            lastError = nil
        } catch {
            lastError = error.localizedDescription
        }

        async let calTask: Void = refreshCalendar(dateIso: selectedCalendarDate.isEmpty ? nil : selectedCalendarDate)
        async let einkTask: Void = refreshEinkPreview(forceReload: false)
        _ = await (calTask, einkTask)
    }

    func applyBootstrap(_ boot: BootstrapResponse) {
        let oldWeather = bootstrap?.weather
        if boot.weather == nil, let oldWeather {
            bootstrap = BootstrapResponse(
                ok: boot.ok,
                todayIso: boot.todayIso,
                todayLabel: boot.todayLabel,
                greeting: boot.greeting,
                weather: oldWeather,
                tasks: boot.tasks,
                runningTask: boot.runningTask,
                mailCounts: boot.mailCounts,
                reminders: boot.reminders,
                review: boot.review,
                capabilities: boot.capabilities,
                webUrl: boot.webUrl
            )
        } else {
            bootstrap = boot
        }
        tasks = boot.tasks
        syncedAt = Date()
        if focusEmojis.isEmpty {
            focusEmojis = PixelAssets.shared.randomEmojiImages(count: 2)
        }
        let hour = Calendar.current.component(.hour, from: Date())
        if hour >= 6, !boot.todayIso.isEmpty, lastGreetedDay != boot.todayIso, !showGreetingDialog {
            presentGreetingDialog()
        }
        checkReminderNotifications(boot.reminders)
    }

    func applyTasks(_ response: TasksResponse) {
        tasks = response.tasks
        syncedAt = Date()
    }

    func refreshCalendar(dateIso: String? = nil) async {
        do {
            let cal = try await api.fetchCalendar(dateIso: dateIso)
            calendar = cal
            selectedCalendarDate = cal.selectedIso
        } catch {
            // 日历加载失败不阻断其他卡片
        }
    }

    func refreshMails(view: String = "unread", category: String = "", query: String = "") async {
        do {
            mailList = try await api.fetchMails(view: view, category: category, query: query)
        } catch {
            lastError = error.localizedDescription
        }
    }

    func refreshReviews() async {
        do {
            reviewsList = try await api.fetchReviews()
        } catch {
            lastError = error.localizedDescription
        }
    }

    func refreshTraffic(dateIso: String? = nil) async {
        do {
            traffic = try await api.fetchTraffic(dateIso: dateIso)
        } catch {
            lastError = error.localizedDescription
        }
    }

    func syncTrafficNow() async {
        guard !isRefreshingTraffic else { return }
        isRefreshingTraffic = true
        defer { isRefreshingTraffic = false }
        do {
            traffic = try await api.refreshTraffic()
            showToast("代理流量已同步更新")
        } catch {
            showToast("流量同步失败：\(error.localizedDescription)")
        }
    }

    func refreshBlogPosts() async {
        do {
            let res = try await api.fetchBlogPosts()
            blogPosts = res.posts
        } catch {
            lastError = error.localizedDescription
        }
    }

    // MARK: - Task Actions

    func addTask(title: String, minutes: Int = 25, start: Bool = false) async -> Bool {
        let trimmed = title.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return false }
        do {
            let res = try await api.addTask(title: trimmed, minutes: minutes, start: start)
            applyTasks(res)
            showToast(start ? "已添加并开始计时：\(trimmed)" : "已添加待办：\(trimmed)")
            return true
        } catch {
            lastError = error.localizedDescription
            return false
        }
    }

    func performTaskAction(index: Int, action: String) async {
        do {
            let res = try await api.taskAction(index: index, action: action)
            applyTasks(res)
            if action == "start" || action == "overtime" {
                focusEmojis = PixelAssets.shared.randomEmojiImages(count: 2)
            }
            if action == "stop" || action == "reset" {
                notifiedZeroTaskKey = ""
            }
        } catch {
            lastError = error.localizedDescription
        }
    }

    func deleteTask(index: Int) async {
        do {
            let res = try await api.deleteTask(index: index)
            applyTasks(res)
        } catch {
            lastError = error.localizedDescription
        }
    }

    // MARK: - Shortcuts & Utilities

    func syncMailNow() async {
        guard !isSyncingMail else { return }
        isSyncingMail = true
        defer { isSyncingMail = false }
        do {
            let res = try await api.syncMail()
            showToast(res.summary ?? "邮件同步完成")
            await refreshAll(includeWeather: false)
            await refreshMails()
        } catch {
            showToast("邮件同步失败：\(error.localizedDescription)")
        }
    }

    func refreshEinkPreview(forceReload: Bool = false) async {
        do {
            let status = try await api.fetchEinkStatus()
            einkStatus = status
            let mtime = status.mtime ?? 0
            if status.hasPreview == true, forceReload || einkPreviewImage == nil || mtime != lastLoadedEinkMtime {
                let data = try await api.fetchEinkPreviewData()
                if let img = NSImage(data: data) {
                    einkPreviewImage = img
                    lastLoadedEinkMtime = mtime
                }
            }
        } catch {
            // 预览图刷新失败不阻断主页其他卡片
        }
    }

    func renderEinkPreviewNow() async {
        guard !isRenderingEink else { return }
        isRenderingEink = true
        defer { isRenderingEink = false }
        do {
            let status = try await api.renderEinkPreview()
            einkStatus = status
            await refreshEinkPreview(forceReload: true)
            showToast("墨水屏预览已更新（未连蓝牙）")
        } catch {
            showToast("重渲染预览失败：\(error.localizedDescription)")
        }
    }

    func pushEinkNow(force: Bool = false) async {
        guard !isPushingEink else { return }
        isPushingEink = true
        defer { isPushingEink = false }
        do {
            let res = try await api.pushEink(force: force)
            await refreshEinkPreview(forceReload: true)
            if res.skipped == true {
                showToast("墨水屏内容无变化，已跳过")
            } else if res.pushed == true {
                showToast("已推送到 7.5 寸墨水屏")
            } else {
                showToast(res.reason ?? "墨水屏操作完成")
            }
        } catch {
            showToast("墨水屏推送失败：\(error.localizedDescription)")
        }
    }

    func ackReminder(mailId: Int) async {
        do {
            _ = try await api.ackReminder(mailId: mailId)
            await refreshAll(includeWeather: false)
        } catch {
            lastError = error.localizedDescription
        }
    }

    func openWebDashboard(path: String = "") {
        let url: URL
        if path.isEmpty {
            url = config.webLoginURL
        } else {
            url = config.baseURL.appendingPathComponent(path)
        }
        NSWorkspace.shared.open(url)
    }

    func showToast(_ message: String) {
        toastMessage = message
        toastClearTask?.cancel()
        toastClearTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: 3_200_000_000)
            guard !Task.isCancelled else { return }
            self?.toastMessage = nil
        }
    }

    // MARK: - Timers & Native Notifications

    private func startTimers() {
        tickTimer = Timer.publish(every: 1, on: .main, in: .common)
            .autoconnect()
            .sink { [weak self] _ in
                guard let self else { return }
                self.liveTick &+= 1
                self.nowDate = Date()
                if let task = self.runningTask, !task.countingUp, self.runningDisplaySeconds == 0 {
                    let key = "\(task.index)-\(task.startedAt)"
                    if self.notifiedZeroTaskKey != key {
                        self.notifiedZeroTaskKey = key
                        self.sendNotification(
                            title: "专注时间到，休息一下",
                            body: "「\(task.title)」已完成 \(task.minutes) 分钟倒计时。"
                        )
                    }
                }
            }

        pollTimer = Timer.publish(every: 30, on: .main, in: .common)
            .autoconnect()
            .sink { [weak self] _ in
                guard let self else { return }
                Task {
                    await self.refreshAll(includeWeather: false)
                }
            }
    }

    private var canUseUserNotifications: Bool {
        Bundle.main.bundleURL.pathExtension == "app" && Bundle.main.bundleIdentifier != nil
    }

    private func requestNotificationPermissionIfBundled() {
        guard canUseUserNotifications else { return }
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound, .badge]) { _, _ in }
    }

    private func checkReminderNotifications(_ reminders: [ReminderItem]) {
        for item in reminders where item.notify == "immediate" {
            if !notifiedReminderIds.contains(item.id) {
                notifiedReminderIds.insert(item.id)
                sendNotification(
                    title: "重要邮件提醒（\(item.categoryLabel)）",
                    body: "\(item.subject) — \(item.sender)"
                )
            }
        }
    }

    func sendNotification(title: String, body: String) {
        guard canUseUserNotifications else { return }
        let content = UNMutableNotificationContent()
        content.title = title
        content.body = body
        content.sound = .default
        let req = UNNotificationRequest(identifier: UUID().uuidString, content: content, trigger: nil)
        UNUserNotificationCenter.current().add(req)
    }
}
