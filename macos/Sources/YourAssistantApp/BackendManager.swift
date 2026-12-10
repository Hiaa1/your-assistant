import Foundation

enum BackendStatus: Equatable {
    case checking
    case starting
    case running(managed: Bool)
    case failed(String)

    var label: String {
        switch self {
        case .checking: return "正在探测后台…"
        case .starting: return "正在启动本地后台…"
        case let .running(managed):
            return managed ? "后台运行中（App 托管）" : "已连接现有后台"
        case let .failed(reason):
            return "后台异常：\(reason)"
        }
    }

    var isHealthy: Bool {
        if case .running = self { return true }
        return false
    }
}

/// 负责检测本地 `your-assistant serve` 是否已启动，未运行则自动拉起并托管。
@MainActor
final class BackendManager: ObservableObject {
    @Published private(set) var status: BackendStatus = .checking
    @Published private(set) var version: String = ""

    let config: EnvConfig
    private var managedProcess: Process?

    init(config: EnvConfig) {
        self.config = config
    }

    func ensureRunning() async -> Bool {
        status = .checking
        if let health = await probeHealth() {
            version = health.version ?? ""
            let isManaged = managedProcess?.isRunning == true
            status = .running(managed: isManaged)
            return true
        }

        status = .starting
        do {
            try launchManagedServer()
        } catch {
            status = .failed(error.localizedDescription)
            return false
        }

        for _ in 0 ..< 25 {
            try? await Task.sleep(nanoseconds: 400_000_000)
            if let health = await probeHealth() {
                version = health.version ?? ""
                status = .running(managed: true)
                return true
            }
            if let proc = managedProcess, !proc.isRunning {
                status = .failed("进程意外退出（exit \(proc.terminationStatus)），请查看 data/serve.log")
                return false
            }
        }

        status = .failed("等待端口 \(config.port) 超时")
        return false
    }

    func restartManaged() async -> Bool {
        stopManagedIfOwned()
        return await ensureRunning()
    }

    func stopManagedIfOwned() {
        guard let proc = managedProcess, proc.isRunning else {
            managedProcess = nil
            return
        }
        proc.terminate()
        managedProcess = nil
    }

    func probeHealth() async -> HealthResponse? {
        let url = config.baseURL.appendingPathComponent("api/v1/health")
        var req = URLRequest(url: url)
        req.timeoutInterval = 1.5
        do {
            let (data, response) = try await URLSession.shared.data(for: req)
            guard let http = response as? HTTPURLResponse, http.statusCode == 200 else {
                return nil
            }
            let decoded = try JSONDecoder().decode(HealthResponse.self, from: data)
            return decoded.ok ? decoded : nil
        } catch {
            return nil
        }
    }

    private func launchManagedServer() throws {
        let exe = config.serveExecutable
        guard FileManager.default.isExecutableFile(atPath: exe.path) else {
            throw NSError(
                domain: "BackendManager",
                code: 1,
                userInfo: [NSLocalizedDescriptionKey: "未找到 \(exe.path)"]
            )
        }

        let logDir = config.logFile.deletingLastPathComponent()
        try? FileManager.default.createDirectory(at: logDir, withIntermediateDirectories: true)
        if !FileManager.default.fileExists(atPath: config.logFile.path) {
            FileManager.default.createFile(atPath: config.logFile.path, contents: nil)
        }
        let logHandle = try FileHandle(forWritingTo: config.logFile)
        logHandle.seekToEndOfFile()

        let proc = Process()
        proc.executableURL = exe
        proc.arguments = ["serve"]
        proc.currentDirectoryURL = config.projectRoot
        proc.standardInput = FileHandle.nullDevice
        proc.standardOutput = logHandle
        proc.standardError = logHandle

        var env = ProcessInfo.processInfo.environment
        let extraPaths = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:\(FileManager.default.homeDirectoryForCurrentUser.path)/.local/bin"
        env["PATH"] = "\(extraPaths):\(env["PATH"] ?? "")"
        proc.environment = env

        try proc.run()
        managedProcess = proc
    }
}
