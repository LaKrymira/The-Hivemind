// Appended to a temporary copy of main.swift. Never compiled into the shipping app.
private extension AppDelegate {
    func runNativeCheck() async {
        let stage = URL(fileURLWithPath: ProcessInfo.processInfo.environment["SWARM_NATIVE_DIR"]!)
        let first = stage.appendingPathComponent("示例 工作间")
        let second = stage.appendingPathComponent("另外一组")
        var phase = "startup"
        let peer = Process()
        func fail(_ reason: String) -> Never {
            FileHandle.standardError.write(Data("NATIVE FAIL  \(phase) — \(reason)\n".utf8))
            if peer.isRunning { peer.terminate() }
            watcher?.stop()
            bridge.finish()
            exit(1)
        }
        func js(_ label: String, _ code: String) async throws {
            phase = label
            let result = try await webView.callAsyncJavaScript("""
                try {
                    \(code)
                    return "OK";
                } catch (e) {
                    return String(e) + " " + String(e.stack || "");
                }
            """, arguments: ["first": first.path, "second": second.path], contentWorld: .page)
            guard result as? String == "OK" else { fail(String(describing: result)) }
            print("PASS  " + label)
            fflush(stdout)
        }
        guard Bundle.main.bundleIdentifier?.hasPrefix("local.swarmstudio.nativecheck.") == true,
              stage.lastPathComponent.hasPrefix("native-test-"),
              Bundle.main.bundleURL.deletingLastPathComponent().path == stage.path,
              !NSApp.isActive, window.alphaValue == 0 else { fail("test isolation") }
        do {
            func asset(_ name: String) throws -> String {
                try String(contentsOf: resources.appendingPathComponent(name), encoding: .utf8)
            }
            if ProcessInfo.processInfo.environment["SWARM_QUOTA_ONLY"] != "1" {
                guard webView.uiDelegate === self,
                      webView.uiDelegate?.responds(to: #selector(WKUIDelegate.webView(_:runOpenPanelWith:initiatedByFrame:completionHandler:))) == true,
                      webView.registeredDraggedTypes.contains(.fileURL) else { fail("file input or folder drag delegate") }
                let a = stage.appendingPathComponent("first.png"), b = stage.appendingPathComponent("next.webp")
                try Data().write(to:a)
                try Data().write(to:b)
                guard WorkspaceView.folder(from:[a]) == nil, WorkspaceView.folder(from:[a,b]) == nil,
                      WorkspaceView.folder(from:[first,b]) == nil,
                      WorkspaceView.folder(from:[first]) == first.resolvingSymlinksInPath().path,
                      WorkspaceView.folder(from:[b]) == nil else { fail("single-folder versus image drop routing") }
                guard try await checkImagePipe(in:stage, python:asset("python.txt")) else { fail("image command framing") }
                try await js("AppKit + WKWebView + stdio + FSEvents + private relay",
                             try asset("scenario.js") + "\nawait nativeCheck.boot();")
                guard startupView == nil, root == first.path, window.title.hasSuffix(first.lastPathComponent) else {
                    fail("first workspace title")
                }
                let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String
                guard let version, version.range(of: #"^[0-9]+\.[0-9]+\.[0-9]+$"#, options:.regularExpression) != nil
                    else { fail("bundled version") }
                try await js("Background window does not check for updates",
                             "if (S.appUpdate.status !== 'idle' || S.appUpdate.checkedAt) throw new Error('background check');")
                // This isolated app cannot take focus. Simulate the native transition
                // through the same engine command as a real foreground window.
                bridge.post(["action":"updateForeground", "active":true])
                try await js("GitHub release check, toggle and manual refresh", "await nativeCheck.updates('\(version)');")
                bridge.post(["action":"updateForeground", "active":false])
                try await js("Top usage bar visibility, filter and restore", "await nativeCheck.instruments();")
                guard defaults.string(forKey:"metricsMode") == "open",
                      defaults.string(forKey:"metricsContent") == "all" else { fail("metrics preferences") }
                try await js("Mixed roles, pinned Opus version and nested agent", "await nativeCheck.edit();")
                try await js("Pipeline, public stream, native subagent and token usage", "await nativeCheck.flow();")

                peer.executableURL = URL(fileURLWithPath: try asset("python.txt").trimmingCharacters(in: .whitespacesAndNewlines))
                peer.arguments = ["-I", "-B", resources.appendingPathComponent("peer.py").path]
                try peer.run()
                try await js("MCP over Unix socket, pairing, inbox, forwarding approval and reply", "await nativeCheck.relay();")
                peer.waitUntilExit()
                guard peer.terminationStatus == 0 else { fail("local peer exited abnormally") }

                try "excluded".write(to: first.appendingPathComponent(".env"), atomically: false, encoding: .utf8)
                try "<script>bad()</script>\n正文".write(to: first.appendingPathComponent("预览 甲.txt"),
                                                        atomically: false, encoding: .utf8)
                try await js("Kernel file event, excluded path and safe preview", "await nativeCheck.file();")
                application(NSApp, open: [second])
                try await js("AppKit open, switched directory and empty state", "await nativeCheck.switched();")
                guard root == second.path, window.title.hasSuffix(second.lastPathComponent) else {
                    fail("second workspace title")
                }
                try await js("Read, edit and persist role Markdown and model guide", "await nativeCheck.handbook();")
                try await js("Verify connections without sending the pending draft", "await nativeCheck.connectionTest();")
                try await js("Single room, selective dispatch, temporary helpers and nested results", "await nativeCheck.automatic();")
                try await js("Follow-up with one retained context and no extra agent dispatch", "await nativeCheck.follow();")
                try await js("Worker proposes an isolated file, the host publishes it only after review and final approval", "await nativeCheck.editGoal();")
                guard try String(contentsOf:second.appendingPathComponent("worker-proof.txt"), encoding:.utf8) == "native worker" else {
                    fail("host did not apply approved content")
                }
                try "ignore".write(to: first.appendingPathComponent("old.txt"), atomically: false, encoding: .utf8)
                try "new".write(to: second.appendingPathComponent("current.txt"), atomically: false, encoding: .utf8)
                try await js("Watcher isolation, recent directory and persistence", "await nativeCheck.restore();")
                try await js("Codex writer conflict and explicit same-ID binding without submitting", "await nativeCheck.binding();")
                try await js("Four local image previews, bridge delivery and attachment-free history", "await nativeCheck.images();")
            }
            try await checkDetachedQuota(try asset("quota.js"), js:js)
            guard !busy && root == first.path && !NSApp.isActive else { fail("unexpected app state") }
            print("NATIVE PASS")
            fflush(stdout)
            // Like ⌘W, enter AppKit from the run loop, outside the Swift main queue.
            // Otherwise its nested termination loop cannot deliver the bridge's EOF.
            window.perform(#selector(NSWindow.performClose(_:)), with: nil, afterDelay: 0)
        } catch {
            let e = error as NSError
            fail(e.userInfo["WKJavaScriptExceptionMessage"] as? String ?? error.localizedDescription)
        }
    }
}

// Exercise the shipping bridge with a private reader. The image contents are
// synthetic base64 chosen to stress JSON escaping, not a model request.
@MainActor
private func checkImagePipe(in stage: URL, python: String) async throws -> Bool {
    let folder = stage.appendingPathComponent("pipe-test")
    let engine = folder.appendingPathComponent("Engine")
    try FileManager.default.createDirectory(at:engine, withIntermediateDirectories:true)
    try python.write(to:folder.appendingPathComponent("python.txt"), atomically:false, encoding:.utf8)
    try """
    import json, sys
    for line in sys.stdin.buffer:
        packet = json.loads(line)
        action = packet["action"]
        if action == "send":
            assert packet["images"][0]["data"] == "/+" * 800000
            assert len(line) <= 2000000
        print(json.dumps({"type": action}))
        if action == "shutdown":
            break
    """.write(to:engine.appendingPathComponent("main.py"), atomically:false, encoding:.utf8)
    let pipe = Bridge()
    var received: [String] = []
    var rejected = false
    pipe.receive = { packet in
        if packet["type"] as? String == "notice" {
            rejected = packet["request"] as? String == "send" && packet["token"] as? String == "too-big"
                       && packet["error"] as? Bool == true
        } else if let type = packet["type"] as? String {
            received.append(type)
        }
    }
    try pipe.start(folder)
    defer { withExtendedLifetime(pipe) {} }
    await withCheckedContinuation { done in
        pipe.terminated = { done.resume() }
        let images = [["mime":"image/png", "data":String(repeating:"/+", count:800_000)]]
        pipe.post(["action":"send", "images":images])
        pipe.post(["action":"send", "images":images, "token":"too-big", "text":String(repeating:"汉", count:150_000)])
        pipe.post(["action":"ready"])
        pipe.finish()
    }
    let ok = received == ["send","ready","shutdown"] && rejected
    if ok { print("PASS  Large image, oversized UTF-8 notice, ordered commands and shutdown") }
    return ok
}
