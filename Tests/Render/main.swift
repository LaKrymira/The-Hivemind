import AppKit
import WebKit

// Keep render.html beside the executable. A test is an async JS function body.
// Throw or return false to fail, or return a short summary.
private func fail(_ message: String) -> Never {
    FileHandle.standardError.write(Data("render: \(message.prefix(800))\n".utf8))
    exit(1)
}

@MainActor
private final class Renderer: NSObject, WKScriptMessageHandler, WKNavigationDelegate {
    private let page = URL(fileURLWithPath: CommandLine.arguments[0])
        .deletingLastPathComponent().appendingPathComponent("render.html")
    private let snapshot: Any
    private let output: URL?
    private let test: String?
    private let panel: NSPanel
    private var stage = "initializing WebKit"
    private var started = false

    override init() {
        let args = CommandLine.arguments
        guard (5...6).contains(args.count),
              let width = Int(args[3]), width > 0,
              let height = Int(args[4]), height > 0 else {
            fail("usage: render input.json output.png|- width height [test.js]")
        }
        do {
            let data = try Data(contentsOf: URL(fileURLWithPath: args[1]))
            snapshot = try JSONSerialization.jsonObject(with: data)
            test = args.count == 6 ? try String(contentsOfFile: args[5], encoding: .utf8) : nil
        } catch { fail("reading inputs: \(error.localizedDescription)") }
        output = args[2] == "-" ? nil : URL(fileURLWithPath: args[2])
        let rect = NSRect(x: 0, y: 0, width: width, height: height)
        panel = NSPanel(contentRect: rect, styleMask: [.borderless, .nonactivatingPanel],
                        backing: .buffered, defer: false)
        // A fully offscreen window suspends requestAnimationFrame in WebKit.
        panel.alphaValue = 0
        panel.ignoresMouseEvents = true
        super.init()
    }

    func start() async {
        DispatchQueue.main.asyncAfter(deadline: .now() + 40) { fail("timed out while \(self.stage)") }
        guard FileManager.default.isReadableFile(atPath: page.path) else { fail("missing packed page at \(page.path)") }
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        let controller = config.userContentController
        // Navigation policy alone would still allow remote subresources.
        let rules = #"[{"trigger":{"url-filter":"^[a-z]+://"},"action":{"type":"block"}},{"trigger":{"url-filter":"^file://"},"action":{"type":"ignore-previous-rules"}}]"#
        do {
            let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
            try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: false)
            defer { try? FileManager.default.removeItem(at: dir) }
            guard let list = try await WKContentRuleListStore(url: dir).compileContentRuleList(
                forIdentifier: "SwarmStudio.Render.Offline", encodedContentRuleList: rules) else {
                fail("could not compile offline policy")
            }
            controller.add(list)
        } catch { fail("setting offline policy: \(error.localizedDescription)") }
        controller.add(self, name: "swarm")
        controller.add(self, name: "renderError")
        controller.addUserScript(WKUserScript(source: """
            (() => {
                const report = msg => window.webkit.messageHandlers.renderError.postMessage(String(msg));
                window.addEventListener('error', e => report(e.message + ' (line ' + e.lineno + ')'));
                window.addEventListener('unhandledrejection', e => report(e.reason));
            })();
            """, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        let web = WKWebView(frame: NSRect(origin: .zero, size: panel.frame.size), configuration: config)
        web.navigationDelegate = self
        panel.contentView = web
        panel.orderBack(nil)
        stage = "waiting for ready"
        guard let html = try? String(contentsOf: page, encoding:.utf8) else { fail("missing bundled app") }
        web.loadHTMLString(html, baseURL:nil)
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        decisionHandler(action.request.url?.absoluteString == "about:blank" ? .allow : .cancel)
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        fail("loading page: \(error.localizedDescription)")
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        fail("loading page: \(error.localizedDescription)")
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { fail("WebKit process exited") }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.frameInfo.isMainFrame, let web = message.webView else { return }
        if message.name == "renderError" { fail("JavaScript: \(message.body)") }
        guard !started, (message.body as? [String: Any])?["action"] as? String == "ready" else { return }
        started = true
        Task { await render(web) }
    }

    private func render(_ web: WKWebView) async {
        do {
            stage = "applying snapshot"
            _ = try await web.callAsyncJavaScript("""
                await window.receive(snapshot);
                await document.fonts.ready;
                await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
                """, arguments: ["snapshot": snapshot], contentWorld: .page)
            if let test {
                stage = "running JavaScript test"
                let result = try await web.callAsyncJavaScript(test, contentWorld: .page)
                if let result {
                    let data = try JSONSerialization.data(withJSONObject: result, options: [.fragmentsAllowed, .sortedKeys])
                    if data == Data("false".utf8) { fail("JavaScript test returned false") }
                    print(data.count > 512 ? "JS result omitted (too long)" : String(decoding: data, as: UTF8.self))
                }
            }
            guard let output else { exit(0) }
            stage = "capturing PNG"
            let image = try await web.takeSnapshot(configuration: nil)
            // snapshotWidth rounds odd widths down on Retina. Render at exactly
            // one PNG pixel per CSS pixel, independent of the screen scale.
            guard let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil,
                    pixelsWide: Int(web.bounds.width), pixelsHigh: Int(web.bounds.height),
                    bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                    colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0),
                  let context = NSGraphicsContext(bitmapImageRep: bitmap) else { fail("creating bitmap") }
            NSGraphicsContext.saveGraphicsState()
            NSGraphicsContext.current = context
            context.imageInterpolation = .high
            image.draw(in: web.bounds)
            NSGraphicsContext.restoreGraphicsState()
            guard let png = bitmap.representation(using: .png, properties: [:]) else { fail("encoding PNG") }
            try png.write(to: output, options: .atomic)
            print("PNG \(bitmap.pixelsWide)×\(bitmap.pixelsHigh)")
            exit(0)
        } catch {
            let info = (error as NSError).userInfo
            let message = info["WKJavaScriptExceptionMessage"] as? String ?? error.localizedDescription
            fail("\(stage): \(message)")
        }
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.prohibited)
Task { await Renderer().start() }
app.run()
