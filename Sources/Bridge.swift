import AppKit

/// No server port. Each window owns a single Python child and two private pipes.
final class Bridge: @unchecked Sendable {
    let process = Process()
    private let source = Pipe()
    private let sink = Pipe()
    private let writes = DispatchQueue(label: "swarm.pipe.write")
    private let reads = DispatchQueue(label: "swarm.pipe.read")
    var receive: (([String: Any]) -> Void)?
    var terminated: (() -> Void)?

    func start(_ resources: URL) throws {
        let fm = FileManager.default
        let bin = fm.homeDirectoryForCurrentUser.appendingPathComponent(".local/bin").path
        let root = resources.appendingPathComponent("Engine")
        let configured = (try? String(contentsOf: resources.appendingPathComponent("python.txt"),
                                     encoding:.utf8))?.trimmingCharacters(in:.whitespacesAndNewlines)
        let choices = [configured ?? "", "/opt/homebrew/bin/python3", "/usr/local/bin/python3",
                       bin + "/python3"] + (11...14).reversed().map {
            "/Library/Frameworks/Python.framework/Versions/3.\($0)/bin/python3"
        }
        guard let executable = choices.first(where: { $0.hasPrefix("/") && fm.isExecutableFile(atPath: $0) })
            else { throw NSError(domain: "Swarm", code: 1, userInfo: [NSLocalizedDescriptionKey: "请安装 Python 3.11 或更新版本。"]) }
        process.executableURL = URL(fileURLWithPath: executable)
        process.arguments = ["-I","-B","-u",root.appendingPathComponent("main.py").path]
        var env = ProcessInfo.processInfo.environment
        env["PATH"] = bin + ":/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
        env["LANG"] = "en_US.UTF-8"
        process.environment = env
        process.currentDirectoryURL = URL(fileURLWithPath: "/")
        process.standardInput = sink
        process.standardOutput = source
        process.standardError = FileHandle.nullDevice
        try process.run()
        reads.async { [self] in
            var buffer = Data()
            let reader = source.fileHandleForReading
            while true {
                let fragment = reader.availableData
                if fragment.isEmpty {break}
                buffer.append(fragment)
                while let index = buffer.firstIndex(of: 10) {
                    let line = buffer.prefix(upTo: index)
                    if let packet = try? JSONSerialization.jsonObject(with: line) as? [String:Any] {
                        DispatchQueue.main.async { [weak self] in self?.receive?(packet) }
                    }
                    buffer.removeSubrange(...index)
                }
                if buffer.count > 16_000_000 { break }
            }
            DispatchQueue.main.async { [weak self] in self?.terminated?() }
        }
    }

    func post(_ message: [String:Any]) {
        writes.async { [weak self] in
            guard let self, process.isRunning else { return }
            // Base64 contains slashes. Escaping them can put a valid image over
            // the engine's UTF-8 byte limit, which includes the final newline.
            guard JSONSerialization.isValidJSONObject(message),
                  var line = try? JSONSerialization.data(withJSONObject:message, options:.withoutEscapingSlashes),
                  line.count < 2_000_000 else {
                let request = message["action"] as? String ?? ""
                let token = message["token"] as? String ?? ""
                DispatchQueue.main.async { [weak self] in
                    self?.receive?(["type":"notice", "error":true, "request":request, "token":token,
                                    "text":"消息过大或格式无效，请减少图片或文字后重试。"])
                }
                return
            }
            line.append(10)
            do { try sink.fileHandleForWriting.write(contentsOf: line) }
            catch { /* EOF on the reader reports a disconnected service. */ }
        }
    }
    func finish() {
        post(["action":"shutdown"])
        writes.async { [self] in try? sink.fileHandleForWriting.close() }
    }
}
