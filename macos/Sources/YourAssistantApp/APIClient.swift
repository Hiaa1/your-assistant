import Foundation

enum APIError: LocalizedError {
    case httpStatus(Int, String)
    case invalidResponse

    var errorDescription: String? {
        switch self {
        case let .httpStatus(code, message):
            return message.isEmpty ? "HTTP \(code)" : message
        case .invalidResponse:
            return "服务端返回格式异常"
        }
    }
}

final class APIClient {
    let config: EnvConfig
    private let session: URLSession
    private let decoder = JSONDecoder()

    init(config: EnvConfig) {
        self.config = config
        let cfg = URLSessionConfiguration.default
        cfg.timeoutIntervalForRequest = 20
        cfg.timeoutIntervalForResource = 60
        session = URLSession(configuration: cfg)
    }

    private func makeRequest(
        path: String,
        method: String = "GET",
        query: [URLQueryItem] = [],
        jsonBody: [String: Any]? = nil
    ) throws -> URLRequest {
        var components = URLComponents(url: config.baseURL.appendingPathComponent(path), resolvingAgainstBaseURL: false)!
        if !query.isEmpty {
            components.queryItems = query
        }
        guard let url = components.url else {
            throw APIError.invalidResponse
        }
        var request = URLRequest(url: url)
        request.httpMethod = method
        if !config.accessKey.isEmpty {
            request.setValue("Bearer \(config.accessKey)", forHTTPHeaderField: "Authorization")
        }
        if let jsonBody {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try JSONSerialization.data(withJSONObject: jsonBody)
        }
        return request
    }

    private func send<T: Decodable>(_ request: URLRequest) async throws -> T {
        let (data, response) = try await session.data(for: request)
        guard let http = response as? HTTPURLResponse else {
            throw APIError.invalidResponse
        }
        if !(200 ... 299).contains(http.statusCode) {
            let msg = (try? JSONSerialization.jsonObject(with: data) as? [String: Any])?["error"] as? String
                ?? (try? JSONSerialization.jsonObject(with: data) as? [String: Any])?["detail"] as? String
                ?? String(data: data, encoding: .utf8) ?? ""
            throw APIError.httpStatus(http.statusCode, msg)
        }
        return try decoder.decode(T.self, from: data)
    }

    // MARK: - Bootstrap

    func fetchBootstrap(includeWeather: Bool = true) async throws -> BootstrapResponse {
        let req = try makeRequest(
            path: "api/v1/bootstrap",
            query: [URLQueryItem(name: "weather", value: includeWeather ? "1" : "0")]
        )
        return try await send(req)
    }

    // MARK: - Tasks

    func fetchTasks() async throws -> TasksResponse {
        try await send(try makeRequest(path: "api/v1/tasks"))
    }

    func addTask(title: String, minutes: Int = 25, start: Bool = false) async throws -> TasksResponse {
        let req = try makeRequest(
            path: "api/v1/tasks/add",
            method: "POST",
            jsonBody: ["title": title, "minutes": minutes, "start": start]
        )
        return try await send(req)
    }

    func taskAction(index: Int, action: String) async throws -> TasksResponse {
        let req = try makeRequest(path: "api/v1/tasks/\(index)/\(action)", method: "POST")
        return try await send(req)
    }

    func deleteTask(index: Int) async throws -> TasksResponse {
        let req = try makeRequest(path: "api/v1/tasks/\(index)", method: "DELETE")
        return try await send(req)
    }

    // MARK: - Calendar

    func fetchCalendar(dateIso: String? = nil) async throws -> CalendarResponse {
        var query: [URLQueryItem] = []
        if let dateIso, !dateIso.isEmpty {
            query.append(URLQueryItem(name: "date", value: dateIso))
        }
        return try await send(try makeRequest(path: "api/v1/calendar", query: query))
    }

    func parseCalendar(text: String, selectedDate: String?) async throws -> CalendarParseResponse {
        var body: [String: Any] = ["text": text]
        if let selectedDate, !selectedDate.isEmpty {
            body["selected_date"] = selectedDate
        }
        return try await send(try makeRequest(path: "api/v1/calendar/parse", method: "POST", jsonBody: body))
    }

    func applyCalendar(action: ParsedCalendarAction) async throws -> GenericOkResponse {
        let body: [String: Any] = [
            "action": action.action,
            "date": action.date,
            "title": action.title,
            "start_time": action.startTime ?? "",
            "end_time": action.endTime ?? "",
            "all_day": action.allDay ?? false,
            "location": action.location ?? "",
            "event_id": action.eventId ?? "",
            "target_date": action.targetDate ?? "",
            "target_title": action.targetTitle ?? "",
            "target_time_label": action.targetTimeLabel ?? "",
            "target_calendar": action.targetCalendar ?? "",
        ]
        return try await send(try makeRequest(path: "api/v1/calendar/apply", method: "POST", jsonBody: body))
    }

    func quickAddCalendar(text: String) async throws -> CalendarQuickAddResponse {
        return try await send(
            try makeRequest(path: "api/v1/calendar/quick-add", method: "POST", jsonBody: ["text": text])
        )
    }

    // MARK: - Mail

    func fetchMails(view: String = "unread", category: String = "", query: String = "") async throws -> MailListResponse {
        var items = [URLQueryItem(name: "view", value: view)]
        if !category.isEmpty { items.append(URLQueryItem(name: "category", value: category)) }
        if !query.isEmpty { items.append(URLQueryItem(name: "q", value: query)) }
        return try await send(try makeRequest(path: "api/v1/mails", query: items))
    }

    func fetchMailDetail(id: Int) async throws -> MailDetailResponse {
        try await send(try makeRequest(path: "api/v1/mails/\(id)"))
    }

    func relabelMail(id: Int, category: String) async throws -> GenericOkResponse {
        try await send(
            try makeRequest(path: "api/v1/mails/\(id)/label", method: "POST", jsonBody: ["category": category])
        )
    }

    func ackReminder(mailId: Int) async throws -> GenericOkResponse {
        try await send(try makeRequest(path: "api/v1/reminders/\(mailId)/ack", method: "POST"))
    }

    func syncMail() async throws -> MailSyncResponse {
        try await send(try makeRequest(path: "api/v1/mail/sync", method: "POST"))
    }

    // MARK: - Reviews

    func fetchReviews() async throws -> ReviewsListResponse {
        try await send(try makeRequest(path: "api/v1/reviews"))
    }

    func fetchReviewDetail(day: String) async throws -> ReviewDetailResponse {
        try await send(try makeRequest(path: "api/v1/reviews/\(day)"))
    }

    func runReview() async throws -> ReviewStatusPayload {
        try await send(try makeRequest(path: "api/v1/reviews/run", method: "POST"))
    }

    // MARK: - Search & Doc

    func search(query: String) async throws -> SearchResponse {
        try await send(try makeRequest(path: "api/v1/search", query: [URLQueryItem(name: "q", value: query)]))
    }

    func fetchDoc(path: String, start: Int, end: Int) async throws -> DocResponse {
        try await send(
            try makeRequest(
                path: "api/v1/doc",
                query: [
                    URLQueryItem(name: "path", value: path),
                    URLQueryItem(name: "start", value: String(start)),
                    URLQueryItem(name: "end", value: String(end)),
                ]
            )
        )
    }

    // MARK: - Eink

    func fetchEinkStatus() async throws -> EinkStatusResponse {
        try await send(try makeRequest(path: "api/v1/eink/status"))
    }

    func fetchEinkPreviewData() async throws -> Data {
        let req = try makeRequest(path: "api/v1/eink/preview.png")
        let (data, response) = try await session.data(for: req)
        guard let http = response as? HTTPURLResponse, (200 ... 299).contains(http.statusCode) else {
            throw APIError.invalidResponse
        }
        return data
    }

    func renderEinkPreview() async throws -> EinkStatusResponse {
        try await send(try makeRequest(path: "api/v1/eink/render", method: "POST"))
    }

    func pushEink(force: Bool = false) async throws -> EinkPushResponse {
        try await send(
            try makeRequest(path: "api/v1/eink/push", method: "POST", jsonBody: ["force": force])
        )
    }

    // MARK: - Traffic

    func fetchTraffic(dateIso: String? = nil) async throws -> TrafficResponse {
        var query: [URLQueryItem] = []
        if let dateIso, !dateIso.isEmpty {
            query.append(URLQueryItem(name: "date", value: dateIso))
        }
        return try await send(try makeRequest(path: "api/v1/traffic", query: query))
    }

    func refreshTraffic() async throws -> TrafficResponse {
        try await send(try makeRequest(path: "api/v1/traffic/refresh", method: "POST"))
    }

    // MARK: - Blog

    func fetchBlogPosts() async throws -> BlogListResponse {
        try await send(try makeRequest(path: "api/v1/blog"))
    }

    func fetchBlogPost(slug: String) async throws -> BlogDetailResponse {
        try await send(try makeRequest(path: "api/v1/blog/\(slug)"))
    }
}
