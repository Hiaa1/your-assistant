import Foundation

// MARK: - Health & Bootstrap

struct HealthResponse: Codable {
    let ok: Bool
    let app: String?
    let version: String?
    let timezone: String?
    let port: Int?
    let mailConfigured: Bool?
    let calendarEnabled: Bool?
    let einkEnabled: Bool?

    enum CodingKeys: String, CodingKey {
        case ok, app, version, timezone, port
        case mailConfigured = "mail_configured"
        case calendarEnabled = "calendar_enabled"
        case einkEnabled = "eink_enabled"
    }
}

struct GreetingPayload: Codable {
    let hello: String
    let date: String
    let festival: String
    let message: String
}

struct WeatherPayload: Codable {
    let location: String?
    let temp: String?
    let feels: String?
    let desc: String?
    let low: String?
    let high: String?
    let icon: String?
    let einkIcon: String?
    let humidity: String?
    let wind: String?
    let precip: String?
    let uv: String?
    let sunrise: String?
    let sunset: String?

    enum CodingKeys: String, CodingKey {
        case location, temp, feels, desc, low, high, icon, humidity, wind, precip, uv, sunrise, sunset
        case einkIcon = "eink_icon"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        func decodeFlexibleString(_ key: CodingKeys) -> String? {
            if let s = try? c.decodeIfPresent(String.self, forKey: key) { return s }
            if let i = try? c.decodeIfPresent(Int.self, forKey: key) { return String(i) }
            if let d = try? c.decodeIfPresent(Double.self, forKey: key) { return String(Int(d.rounded())) }
            return nil
        }
        location = decodeFlexibleString(.location)
        temp = decodeFlexibleString(.temp)
        feels = decodeFlexibleString(.feels)
        desc = decodeFlexibleString(.desc)
        low = decodeFlexibleString(.low)
        high = decodeFlexibleString(.high)
        icon = decodeFlexibleString(.icon)
        einkIcon = decodeFlexibleString(.einkIcon)
        humidity = decodeFlexibleString(.humidity)
        wind = decodeFlexibleString(.wind)
        precip = decodeFlexibleString(.precip)
        uv = decodeFlexibleString(.uv)
        sunrise = decodeFlexibleString(.sunrise)
        sunset = decodeFlexibleString(.sunset)
    }
}

struct MailCounts: Codable {
    let total: Int
    let unread: Int
    let critical: Int
    let today: Int?
}

struct ReminderItem: Codable, Identifiable, Hashable {
    let mailId: Int
    let subject: String
    let sender: String
    let category: String
    let categoryLabel: String
    let notify: String
    let seq: Int
    let scheduledAt: String

    var id: String { "\(mailId)-\(seq)" }

    enum CodingKeys: String, CodingKey {
        case mailId = "mail_id"
        case subject, sender, category, notify, seq
        case categoryLabel = "category_label"
        case scheduledAt = "scheduled_at"
    }
}

struct ReviewStatusPayload: Codable {
    let running: Bool
    let step: String
    let error: String
    let summary: String?
    let exists: Bool?
}

struct CapabilitiesPayload: Codable {
    let mailConfigured: Bool
    let calendarEnabled: Bool
    let einkEnabled: Bool

    enum CodingKeys: String, CodingKey {
        case mailConfigured = "mail_configured"
        case calendarEnabled = "calendar_enabled"
        case einkEnabled = "eink_enabled"
    }
}

struct BootstrapResponse: Codable {
    let ok: Bool
    let todayIso: String
    let todayLabel: String
    let greeting: GreetingPayload
    let weather: WeatherPayload?
    let tasks: [TaskItem]
    let runningTask: TaskItem?
    let mailCounts: MailCounts
    let reminders: [ReminderItem]
    let review: ReviewStatusPayload
    let capabilities: CapabilitiesPayload
    let webUrl: String

    enum CodingKeys: String, CodingKey {
        case ok, greeting, weather, tasks, reminders, review, capabilities
        case todayIso = "today_iso"
        case todayLabel = "today_label"
        case runningTask = "running_task"
        case mailCounts = "mail_counts"
        case webUrl = "web_url"
    }
}

// MARK: - Tasks

struct TaskItem: Codable, Identifiable, Hashable {
    let index: Int
    let title: String
    let done: Bool
    let minutes: Int
    let spent: Int
    let total: Int
    let running: Bool
    let countingUp: Bool
    let canOvertime: Bool
    let remaining: Int
    let overtime: Int
    let elapsed: Int
    let startedAt: String

    var id: String { "\(index)-\(title)" }

    enum CodingKeys: String, CodingKey {
        case index, title, done, minutes, spent, total, running, remaining, overtime, elapsed
        case countingUp = "counting_up"
        case canOvertime = "can_overtime"
        case startedAt = "started_at"
    }
}

struct TasksResponse: Codable {
    let ok: Bool
    let day: String
    let dayLabel: String
    let tasks: [TaskItem]
    let running: TaskItem?
    let count: Int
    let doneCount: Int

    enum CodingKeys: String, CodingKey {
        case ok, day, tasks, running, count
        case dayLabel = "day_label"
        case doneCount = "done_count"
    }
}

// MARK: - Calendar

struct WeekDayItem: Codable, Identifiable, Hashable {
    let iso: String
    let day: Int
    let wd: String?
    let isToday: Bool?
    let isSelected: Bool?
    let count: Int?

    var id: String { iso }

    enum CodingKeys: String, CodingKey {
        case iso, day, wd, count
        case isToday = "is_today"
        case isSelected = "is_selected"
    }
}

struct CalendarEventItem: Codable, Identifiable, Hashable {
    let id: String
    let title: String
    let calendar: String?
    let location: String?
    let timeLabel: String?
    let startHm: String?
    let endHm: String?
    let allDay: Bool?

    enum CodingKeys: String, CodingKey {
        case id, title, calendar, location
        case timeLabel = "time_label"
        case startHm = "start_hm"
        case endHm = "end_hm"
        case allDay = "all_day"
    }
}

struct CalendarResponse: Codable {
    let ok: Bool
    let enabled: Bool
    let error: String
    let calendarName: String
    let todayIso: String
    let selectedIso: String
    let selectedLabel: String
    let isToday: Bool
    let prevDay: String
    let nextDay: String
    let weekDays: [WeekDayItem]
    let allDayEvents: [CalendarEventItem]
    let timedEvents: [CalendarEventItem]
    let totalCount: Int

    enum CodingKeys: String, CodingKey {
        case ok, enabled, error
        case calendarName = "calendar_name"
        case todayIso = "today_iso"
        case selectedIso = "selected_iso"
        case selectedLabel = "selected_label"
        case isToday = "is_today"
        case prevDay = "prev_day"
        case nextDay = "next_day"
        case weekDays = "week_days"
        case allDayEvents = "all_day_events"
        case timedEvents = "timed_events"
        case totalCount = "total_count"
    }
}

struct ParsedCalendarAction: Codable {
    let action: String
    let date: String
    let dateLabel: String?
    let title: String
    let startTime: String?
    let endTime: String?
    let timeLabel: String?
    let allDay: Bool?
    let location: String?
    let eventId: String?
    let targetDate: String?
    let targetDateLabel: String?
    let targetTitle: String?
    let targetTimeLabel: String?
    let targetCalendar: String?

    enum CodingKeys: String, CodingKey {
        case action, date, title, location
        case dateLabel = "date_label"
        case startTime = "start_time"
        case endTime = "end_time"
        case timeLabel = "time_label"
        case allDay = "all_day"
        case eventId = "event_id"
        case targetDate = "target_date"
        case targetDateLabel = "target_date_label"
        case targetTitle = "target_title"
        case targetTimeLabel = "target_time_label"
        case targetCalendar = "target_calendar"
    }
}

struct CalendarParseResponse: Codable {
    let ok: Bool
    let parsed: ParsedCalendarAction?
    let error: String?
}

struct CalendarQuickAddResponse: Codable {
    let ok: Bool
    let error: String?
    let parsed: ParsedCalendarAction?
}

// MARK: - Mail

struct CategoryOption: Codable, Identifiable, Hashable {
    let value: String
    let label: String
    let unreadCount: Int?

    var id: String { value }

    enum CodingKeys: String, CodingKey {
        case value, label
        case unreadCount = "unread_count"
    }
}

struct MailSummaryItem: Codable, Identifiable, Hashable {
    let id: Int
    let messageId: String
    let subject: String
    let sender: String
    let recipients: [String]
    let sentAt: String
    let importance: String
    let category: String
    let categoryLabel: String
    let notify: String
    let unread: Bool
    let tags: [String]
    let threadKey: String
    let classificationReason: String
    let snippet: String

    enum CodingKeys: String, CodingKey {
        case id, subject, sender, recipients, importance, category, notify, unread, tags, snippet
        case messageId = "message_id"
        case sentAt = "sent_at"
        case categoryLabel = "category_label"
        case threadKey = "thread_key"
        case classificationReason = "classification_reason"
    }
}

struct MailDetailMessage: Codable, Identifiable {
    let id: Int
    let messageId: String
    let subject: String
    let sender: String
    let recipients: [String]
    let sentAt: String
    let importance: String
    let category: String
    let categoryLabel: String
    let notify: String
    let unread: Bool
    let tags: [String]
    let threadKey: String
    let classificationReason: String
    let snippet: String
    let bodyText: String
    let bodyHtml: String

    enum CodingKeys: String, CodingKey {
        case id, subject, sender, recipients, importance, category, notify, unread, tags, snippet
        case messageId = "message_id"
        case sentAt = "sent_at"
        case categoryLabel = "category_label"
        case threadKey = "thread_key"
        case classificationReason = "classification_reason"
        case bodyText = "body_text"
        case bodyHtml = "body_html"
    }
}

struct MailListResponse: Codable {
    let ok: Bool
    let counts: MailCounts
    let categories: [CategoryOption]
    let messages: [MailSummaryItem]
}

struct MailDetailResponse: Codable {
    let ok: Bool
    let message: MailDetailMessage
    let thread: [MailSummaryItem]
    let availableCategories: [CategoryOption]

    enum CodingKeys: String, CodingKey {
        case ok, message, thread
        case availableCategories = "available_categories"
    }
}

struct MailSyncResponse: Codable {
    let ok: Bool
    let scanned: Int?
    let new: Int?
    let summary: String?
    let error: String?
}

// MARK: - Reviews

struct ReviewListItem: Codable, Identifiable, Hashable {
    let day: String
    let summary: String
    let size: Int

    var id: String { day }
}

struct ReviewsListResponse: Codable {
    let ok: Bool
    let status: ReviewStatusPayload
    let reviews: [ReviewListItem]
}

struct ReviewDetailResponse: Codable {
    let ok: Bool
    let day: String
    let exists: Bool
    let markdown: String
    let html: String
    let summary: String
}

// MARK: - Search & Doc

struct SearchHit: Codable, Identifiable, Hashable {
    let path: String
    let displayPath: String
    let startLine: Int
    let endLine: Int
    let score: Double
    let snippet: String
    let citation: String

    var id: String { "\(path):\(startLine)-\(endLine)" }

    enum CodingKeys: String, CodingKey {
        case path, score, snippet, citation
        case displayPath = "display_path"
        case startLine = "start_line"
        case endLine = "end_line"
    }
}

struct SearchResponse: Codable {
    let ok: Bool
    let query: String
    let hits: [SearchHit]
    let mails: [MailSummaryItem]
}

struct DocExcerptLine: Codable, Identifiable {
    let line: Int
    let text: String

    var id: Int { line }
}

struct DocResponse: Codable {
    let ok: Bool
    let path: String
    let displayPath: String
    let start: Int
    let end: Int
    let totalLines: Int
    let excerpt: [DocExcerptLine]

    enum CodingKeys: String, CodingKey {
        case ok, path, start, end, excerpt
        case displayPath = "display_path"
        case totalLines = "total_lines"
    }
}

// MARK: - Eink

struct EinkStatusResponse: Codable {
    let ok: Bool
    let enabled: Bool?
    let hasPreview: Bool?
    let lastPushedAt: String?
    let lastHash: String?
    let lastError: String?
    let mtime: Int?
    let reason: String?

    enum CodingKeys: String, CodingKey {
        case ok, enabled, mtime, reason
        case hasPreview = "has_preview"
        case lastPushedAt = "last_pushed_at"
        case lastHash = "last_hash"
        case lastError = "last_error"
    }
}

struct EinkPushResponse: Codable {
    let ok: Bool
    let pushed: Bool?
    let skipped: Bool?
    let reason: String?
    let error: String?
}

struct GenericOkResponse: Codable {
    let ok: Bool
    let error: String?
}

// MARK: - Traffic

struct TrafficMachineItem: Codable, Identifiable {
    let name: String
    let label: String
    let totalBytes: Int
    let totalLabel: String
    let uploadBytes: Int
    let downloadBytes: Int
    let pct: Double
    let available: Bool
    let stale: Bool
    let syncedAt: String
    let error: String

    var id: String { name }

    enum CodingKeys: String, CodingKey {
        case name, label, pct, available, stale, error
        case totalBytes = "total_bytes"
        case totalLabel = "total_label"
        case uploadBytes = "upload_bytes"
        case downloadBytes = "download_bytes"
        case syncedAt = "synced_at"
    }
}

struct TrafficRankItem: Codable, Identifiable {
    let name: String
    let upload: Int
    let download: Int
    let total: Int
    let totalLabel: String
    let pct: Double

    var id: String { name }

    enum CodingKeys: String, CodingKey {
        case name, upload, download, total, pct
        case totalLabel = "total_label"
    }
}

struct TrafficTrendPoint: Codable, Identifiable {
    let day: String
    let upload: Int
    let download: Int
    let total: Int
    let totalLabel: String

    var id: String { day }

    enum CodingKeys: String, CodingKey {
        case day, upload, download, total
        case totalLabel = "total_label"
    }
}

struct TrafficResponse: Codable {
    let ok: Bool
    let day: String
    let prevDay: String
    let nextDay: String
    let isToday: Bool
    let totalBytes: Int
    let uploadBytes: Int
    let downloadBytes: Int
    let directBytes: Int
    let totalLabel: String
    let uploadLabel: String
    let downloadLabel: String
    let directLabel: String
    let warnings: [String]
    let machines: [TrafficMachineItem]
    let topProcesses: [TrafficRankItem]
    let topHosts: [TrafficRankItem]
    let topNodes: [TrafficRankItem]
    let trend7d: [TrafficTrendPoint]

    enum CodingKeys: String, CodingKey {
        case ok, day, warnings, machines
        case prevDay = "prev_day"
        case nextDay = "next_day"
        case isToday = "is_today"
        case totalBytes = "total_bytes"
        case uploadBytes = "upload_bytes"
        case downloadBytes = "download_bytes"
        case directBytes = "direct_bytes"
        case totalLabel = "total_label"
        case uploadLabel = "upload_label"
        case downloadLabel = "download_label"
        case directLabel = "direct_label"
        case topProcesses = "top_processes"
        case topHosts = "top_hosts"
        case topNodes = "top_nodes"
        case trend7d = "trend_7d"
    }
}

// MARK: - Blog

struct BlogPostSummary: Codable, Identifiable, Hashable {
    let slug: String
    let title: String
    let excerpt: String
    let updatedAt: String

    var id: String { slug }

    enum CodingKeys: String, CodingKey {
        case slug, title, excerpt
        case updatedAt = "updated_at"
    }
}

struct BlogListResponse: Codable {
    let ok: Bool
    let posts: [BlogPostSummary]
}

struct BlogPostDetail: Codable {
    let slug: String
    let title: String
    let excerpt: String
    let markdown: String
    let html: String
    let updatedAt: String

    enum CodingKeys: String, CodingKey {
        case slug, title, excerpt, markdown, html
        case updatedAt = "updated_at"
    }
}

struct BlogDetailResponse: Codable {
    let ok: Bool
    let post: BlogPostDetail
}
