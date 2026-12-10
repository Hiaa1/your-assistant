import Foundation

/// 从打包 Info.plist、环境变量或工作目录定位项目根目录并读取 `.env` 配置。
struct EnvConfig {
    let projectRoot: URL
    let port: Int
    let accessKey: String

    var baseURL: URL {
        URL(string: "http://127.0.0.1:\(port)")!
    }

    var webLoginURL: URL {
        if accessKey.isEmpty {
            return baseURL.appendingPathComponent("login")
        }
        var components = URLComponents(url: baseURL.appendingPathComponent("login"), resolvingAgainstBaseURL: false)!
        components.queryItems = [URLQueryItem(name: "key", value: accessKey)]
        return components.url ?? baseURL
    }

    var serveExecutable: URL {
        projectRoot.appendingPathComponent(".venv/bin/your-assistant")
    }

    var logFile: URL {
        projectRoot.appendingPathComponent("data/serve.log")
    }

    static func load() -> EnvConfig {
        let root = detectProjectRoot()
        let envMap = parseDotEnv(root.appendingPathComponent(".env"))
        let env = ProcessInfo.processInfo.environment

        let portStr = env["ASSISTANT_PORT"] ?? envMap["ASSISTANT_PORT"] ?? "8000"
        let port = Int(portStr) ?? 8000

        let explicitKey = env["ASSISTANT_ACCESS_KEY"] ?? envMap["ASSISTANT_ACCESS_KEY"] ?? ""
        let password = env["ASSISTANT_PASSWORD"] ?? envMap["ASSISTANT_PASSWORD"] ?? ""
        let accessKey = explicitKey.isEmpty ? password : explicitKey

        return EnvConfig(projectRoot: root, port: port, accessKey: accessKey)
    }

    private static func detectProjectRoot() -> URL {
        let fm = FileManager.default
        var candidates: [URL] = []

        if let explicit = ProcessInfo.processInfo.environment["YOUR_ASSISTANT_ROOT"], !explicit.isEmpty {
            candidates.append(URL(fileURLWithPath: (explicit as NSString).expandingTildeInPath))
        }
        if let plistRoot = Bundle.main.object(forInfoDictionaryKey: "YourAssistantProjectRoot") as? String,
           !plistRoot.isEmpty
        {
            candidates.append(URL(fileURLWithPath: (plistRoot as NSString).expandingTildeInPath))
        }

        // 从当前可执行文件 / 工作目录向上找 pyproject.toml + .venv
        let cwd = URL(fileURLWithPath: fm.currentDirectoryPath)
        candidates.append(cwd)
        candidates.append(cwd.deletingLastPathComponent())

        var bundleWalk = Bundle.main.bundleURL
        for _ in 0 ..< 5 {
            candidates.append(bundleWalk)
            bundleWalk = bundleWalk.deletingLastPathComponent()
        }

        // 兜底常用路径（按通用约定探测，支持通过 YOUR_ASSISTANT_ROOT 覆盖）
        let home = fm.homeDirectoryForCurrentUser
        candidates.append(home.appendingPathComponent("your-assistant"))
        candidates.append(home.appendingPathComponent("Code/your-assistant"))
        candidates.append(home.appendingPathComponent("Projects/your-assistant"))

        for dir in candidates {
            let pyproject = dir.appendingPathComponent("pyproject.toml")
            let venvBin = dir.appendingPathComponent(".venv/bin/your-assistant")
            if fm.fileExists(atPath: pyproject.path), fm.fileExists(atPath: venvBin.path) {
                return dir
            }
        }
        return candidates.first ?? cwd
    }

    private static func parseDotEnv(_ fileURL: URL) -> [String: String] {
        guard let content = try? String(contentsOf: fileURL, encoding: .utf8) else {
            return [:]
        }
        var result: [String: String] = [:]
        for rawLine in content.components(separatedBy: .newlines) {
            let line = rawLine.trimmingCharacters(in: .whitespaces)
            if line.isEmpty || line.hasPrefix("#") {
                continue
            }
            guard let eqIdx = line.firstIndex(of: "=") else { continue }
            let key = line[..<eqIdx].trimmingCharacters(in: .whitespaces)
            var value = String(line[line.index(after: eqIdx)...]).trimmingCharacters(in: .whitespaces)
            if (value.hasPrefix("\"") && value.hasSuffix("\""))
                || (value.hasPrefix("'") && value.hasSuffix("'"))
            {
                if value.count >= 2 {
                    value = String(value.dropFirst().dropLast())
                }
            }
            if !key.isEmpty {
                result[key] = value
            }
        }
        return result
    }
}
