import AppKit
import UniformTypeIdentifiers
import WebKit

private final class WorkspaceView: WKWebView {
    var onFolder: ((String) -> Void)?
    private func folder(_ sender: NSDraggingInfo) -> String? {
        let urls = sender.draggingPasteboard.readObjects(forClasses: [NSURL.self],
            options: [.urlReadingFileURLsOnly:true]) as? [URL]
        return Self.folder(from:urls)
    }
    // Only a single directory belongs to the workspace opener. Leave file
    // drops (including a sequence of image drops) to WebKit's DataTransfer.
    static func folder(from urls: [URL]?) -> String? {
        guard let url = urls?.first, urls?.count == 1, url.isFileURL,
              (try? url.resourceValues(forKeys: [.isDirectoryKey]).isDirectory) == true else { return nil }
        return url.resolvingSymlinksInPath().path
    }
    override func draggingEntered(_ sender: NSDraggingInfo) -> NSDragOperation {
        folder(sender) != nil ? .copy : super.draggingEntered(sender)
    }
    override func draggingUpdated(_ sender: NSDraggingInfo) -> NSDragOperation {
        folder(sender) != nil ? .copy : super.draggingUpdated(sender)
    }
    override func prepareForDragOperation(_ sender: NSDraggingInfo) -> Bool {
        folder(sender) != nil || super.prepareForDragOperation(sender)
    }
    override func performDragOperation(_ sender: NSDraggingInfo) -> Bool {
        if let path = folder(sender) {
            onFolder?(path)
            return true
        }
        return super.performDragOperation(sender)
    }
}

@MainActor
private final class AppDelegate: NSObject, NSApplicationDelegate, WKScriptMessageHandler, WKNavigationDelegate, WKUIDelegate, NSWindowDelegate {
    let resources = Bundle.main.resourceURL!
    private lazy var index = resources.appendingPathComponent("Web/index.html")
    private var window: NSWindow!
    private var webView: WorkspaceView!
    private var startupView: NSView?
    private let bridge = Bridge()
    private var watcher: WorkspaceEvents?
    private var startingWatch = false
    private var watchFailed = false
    private var theme = UserDefaults.standard.string(forKey:"appearance") ?? "system"
    private var pinned = false
    private var metricsMode = UserDefaults.standard.string(forKey:"metricsMode") ?? "open"
    private var metricsContent = UserDefaults.standard.string(forKey:"metricsContent") ?? "all"
    private var pageReady = false
    private var lastMotion: (active: Bool, lowPower: Bool)?
    private var sleeping = false
    private var powerObservers: [NSObjectProtocol] = []
    private var started = false
    private var terminating = false
    private var busy = false
    private var preferenceState: [String:Any] = [:]
    private var engineExited = false
    private var fatalText = ""
    private var pendingOpen: String?
    private var root = ""
    private let quota = QuotaPanel()
    private let quotaItem = NSMenuItem(title: "显示进度与额度悬浮窗", action: #selector(toggleQuota), keyEquivalent: "u")
    private let pinItem = NSMenuItem(title: "窗口置顶", action: #selector(togglePin), keyEquivalent: "")
    private let themeMenu = NSMenu(title: "外观")
    private let defaults = UserDefaults.standard

    func applicationDidFinishLaunching(_ notification: Notification) {
        signal(SIGPIPE, SIG_IGN)
        NSWindow.allowsAutomaticWindowTabbing = false
        setUpMenus()
        quota.onVisibility = { [weak self] shown in
            self?.quotaItem.title = shown ? "隐藏进度与额度悬浮窗" : "显示进度与额度悬浮窗"
            self?.appearance()
        }
        quota.onDetails = { [weak self] in self?.showQuotaDetails() }
        quota.onProject = { [weak self] in self?.showQuotaDetails(project:true) }
        quota.onRefresh = { [weak self] in self?.refresh() }
        NSWorkspace.shared.notificationCenter.addObserver(self, selector:#selector(willSleep),
            name:NSWorkspace.willSleepNotification, object:nil)
        NSWorkspace.shared.notificationCenter.addObserver(self, selector:#selector(woke),
            name:NSWorkspace.didWakeNotification, object:nil)
        for name: Notification.Name in [.NSProcessInfoPowerStateDidChange, ProcessInfo.thermalStateDidChangeNotification] {
            let token = NotificationCenter.default.addObserver(forName:name, object:nil, queue:.main) { [weak self] _ in
                MainActor.assumeIsolated { self?.syncMotion() }
            }
            powerObservers.append(token)
        }
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        configuration.preferences.javaScriptCanOpenWindowsAutomatically = false
        configuration.userContentController.add(self, name: "swarm")
        webView = WorkspaceView(frame: .zero, configuration:configuration)
        webView.navigationDelegate = self
        webView.uiDelegate = self
        webView.allowsBackForwardNavigationGestures = false
        webView.allowsLinkPreview = false
        if !webView.registeredDraggedTypes.contains(.fileURL) {
            webView.registerForDraggedTypes(webView.registeredDraggedTypes + [.fileURL])
        }
        webView.onFolder = { [weak self] path in self?.open(path) }
        let style: NSWindow.StyleMask = [.titled, .closable, .resizable, .miniaturizable]
        let visible = NSScreen.main?.visibleFrame ?? NSRect(x:0,y:0,width:1440,height:920)
        let rect = NSWindow.contentRect(forFrameRect: visible, styleMask:style)
        let size = NSSize(width:min(1420, max(780, rect.width-42)),height:min(885, max(575,rect.height-36)))
        window = NSWindow(contentRect:NSRect(origin:.zero,size:size), styleMask:style, backing:.buffered,defer:false)
        window.delegate = self
        window.title = "The Hivemind"
        window.contentMinSize = NSSize(width:780, height:575)
        window.isReleasedWhenClosed = false
        window.isRestorable = false
        window.contentView = webView
        window.center()
        window.setFrameAutosaveName("SwarmStudio.Window")
        setTheme(theme)
        window.makeKeyAndOrderFront(nil)
        NSApp.activate()
        bridge.receive = { [weak self] data in self?.receive(data) }
        bridge.terminated = { [weak self] in
            guard let self else { return }
            engineExited = true
            if terminating { NSApp.reply(toApplicationShouldTerminate: true) }
            else if fatalText.isEmpty { fail("本地服务已退出，请重新打开应用。") }
        }
        loadPage()
        do { try bridge.start(resources) }
        catch { engineExited = true; fail(error.localizedDescription) }
    }

    func application(_ application: NSApplication, open urls: [URL]) {
        if let f = urls.first, f.isFileURL { open(f.path) }
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if window.isMiniaturized { window.deminiaturize(nil) }
        window.makeKeyAndOrderFront(nil)
        return true
    }
    func windowShouldClose(_ sender:NSWindow) -> Bool {
        NSApp.perform(#selector(NSApplication.terminate(_:)), with:nil, afterDelay:0)
        return false
    }
    func applicationDidBecomeActive(_ notification: Notification) {
        NSApp.dockTile.badgeLabel = nil
        syncMotion()
        syncStatus()
    }
    func applicationDidResignActive(_ notification: Notification) { syncMotion() }
    func windowDidBecomeKey(_ notification: Notification) { syncMotion() }
    func windowDidResignKey(_ notification: Notification) { syncMotion() }
    func windowDidChangeOcclusionState(_ notification: Notification) { syncMotion() }
    func windowDidMiniaturize(_ notification: Notification) { syncMotion() }
    func windowDidDeminiaturize(_ notification: Notification) { syncMotion() }
    @objc private func willSleep(_ notification: Notification) {
        sleeping = true
        syncMotion()
    }
    @objc private func woke(_ notification: Notification) {
        sleeping = false
        syncMotion()
        syncStatus(wake:true)
    }
    private func syncUpdateForeground(_ active: Bool, lowPower: Bool? = nil) {
        // The first value travels with ready. Only native window events can change it.
        guard started, !engineExited, !terminating, let lastMotion else { return }
        let low = lowPower ?? lastMotion.lowPower
        guard lastMotion.active != active || lastMotion.lowPower != low else { return }
        bridge.post(["action":"updateForeground", "active":active, "lowPower":low])
    }
    private func syncMotion() {
        guard pageReady, !terminating, let window else { return }
        let visible = window.isVisible && !window.isMiniaturized && window.occlusionState.contains(.visible)
        let active = visible && NSApp.isActive && window.isKeyWindow && !sleeping
        let info = ProcessInfo.processInfo
        let low = info.isLowPowerModeEnabled || [.serious,.critical].contains(info.thermalState)
        guard lastMotion?.active != active || lastMotion?.lowPower != low else { return }
        syncUpdateForeground(active, lowPower:low)
        lastMotion = (active,low)
        webView.callAsyncJavaScript("window.setMotionEnvironment({active, lowPower})",
                                    arguments:["active":active,"lowPower":low],in:nil,in:.page)
    }
    private func syncStatus(wake:Bool = false) {
        guard started, pageReady, !terminating, !engineExited else { return }
        // Release checks also work without a workspace. Never replace an active file stream.
        if !root.isEmpty && watchFailed && !startingWatch { watchFolder(root) }
        bridge.post(["action":"activated", "root":root, "wake":wake])
    }

    func applicationShouldTerminate(_ sender:NSApplication) -> NSApplication.TerminateReply {
        if engineExited || !bridge.process.isRunning { return .terminateNow }
        if terminating { return .terminateLater }
        if busy {
            let alert = NSAlert()
            alert.messageText = "蜂群仍有任务，确定退出？"
            alert.informativeText = "退出会终止本机等待和后续派工。已经交给外部客户端的任务可能继续运行。"
            alert.addButton(withTitle:"保留窗口")
            alert.addButton(withTitle:"停止并退出")
            if alert.runModal() == .alertFirstButtonReturn { return .terminateCancel }
        }
        terminating = true
        watcher?.stop()
        bridge.finish()
        DispatchQueue.main.asyncAfter(deadline: .now()+12) { [weak self] in
            guard let self, terminating, !engineExited else {return}
            if bridge.process.isRunning { bridge.process.terminate() }
            NSApp.reply(toApplicationShouldTerminate:true)
        }
        return .terminateLater
    }

    func applicationWillTerminate(_ notification: Notification) {
        for token in powerObservers { NotificationCenter.default.removeObserver(token) }
        powerObservers.removeAll()
        quota.hide()
        watcher?.stop()
        webView.configuration.userContentController.removeScriptMessageHandler(forName:"swarm")
    }

    private func loadPage() {
        syncUpdateForeground(false)
        pageReady = false
        lastMotion = nil
        startupView?.removeFromSuperview()
        let cover = NSBox(frame:webView.bounds)
        cover.autoresizingMask = [.width, .height]
        cover.boxType = .custom
        cover.borderWidth = 0
        cover.fillColor = .windowBackgroundColor
        let icon = NSImageView(image:NSApp.applicationIconImage)
        icon.imageScaling = .scaleProportionallyDown
        let label = NSTextField(labelWithString:"正在打开 The Hivemind…")
        label.textColor = .secondaryLabelColor
        let holder = NSStackView(views:[icon, label])
        holder.orientation = .vertical
        holder.spacing = 10
        holder.translatesAutoresizingMaskIntoConstraints = false
        cover.addSubview(holder)
        NSLayoutConstraint.activate([holder.centerXAnchor.constraint(equalTo:cover.centerXAnchor),
                                     holder.centerYAnchor.constraint(equalTo:cover.centerYAnchor),
                                     icon.widthAnchor.constraint(equalToConstant:56),
                                     icon.heightAnchor.constraint(equalToConstant:56)])
        webView.addSubview(cover)
        startupView = cover
        guard let html = try? String(contentsOf: index, encoding: .utf8) else {
            let fallback = NSTextField(wrappingLabelWithString: "无法读取 The Hivemind 界面资源，请重新安装。")
            fallback.alignment = .center
            window.contentView = fallback
            return
        }
        // The signed bundle holds one page with CSP hashes for its scripts.
        // WKWebView needs no file access to the project or the UI directory.
        webView.loadHTMLString(html, baseURL: nil)
    }
    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { loadPage() }
    // On macOS a file input is cancelled unless its UI delegate presents a panel.
    // Only WebKit receives the URLs chosen here. The message bridge never opens image paths.
    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping @MainActor ([URL]?) -> Void) {
        guard webView === self.webView, frame.isMainFrame, pageReady, !terminating,
              !parameters.allowsDirectories, window.attachedSheet == nil else {
            completionHandler(nil)
            return
        }
        let panel = NSOpenPanel()
        panel.canChooseDirectories = false
        panel.canChooseFiles = true
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.allowedContentTypes = [.png, .jpeg, .webP]
        panel.beginSheetModal(for: window) { result in
            completionHandler(result == .OK ? panel.urls : nil)
        }
    }
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping @MainActor (WKNavigationActionPolicy) -> Void) {
        let local = action.targetFrame?.isMainFrame == true &&
            action.request.url?.absoluteString == "about:blank" &&
            (action.navigationType == .other || action.navigationType == .reload)
        decisionHandler(local ? .allow : .cancel)
    }
    private func publish(_ data:[String:Any]) {
        guard pageReady, !terminating else {return}
        webView.callAsyncJavaScript("window.receive(packet)",arguments:["packet":data],in:nil,in:.page)
    }
    private func fail(_ message:String) {
        fatalText = message
        quota.update([:])
        publish(["type":"fatal","text":message])
    }
    private func watchFolder(_ path: String) {
        let cursor = watcher?.root == path ? watcher?.checkpoint : nil
        watcher?.stop()
        let observer = WorkspaceEvents(path, since:cursor) { [weak self] message in
            guard let self, !self.terminating, self.root == path else { return }
            if message["action"] as? String == "watching" {
                self.watchFailed = message["ok"] as? Bool != true
            }
            self.bridge.post(message)
        }
        watcher = observer
        watchFailed = false
        startingWatch = true
        observer.start { [weak self, weak observer] ok in
            guard let self, let observer, self.watcher === observer, !self.terminating else { return }
            self.startingWatch = false
            self.watchFailed = !ok
            self.bridge.post(["action":"watching","root":path,"ok":ok])
        }
    }
    private func receive(_ data:[String:Any]) {
        guard !terminating else {return}
        switch data["type"] as? String {
        case "showDownload":
            // Only show a verified package in this application's private cache.
            guard let name = data["name"] as? String,
                  name.range(of:#"\AThe-Hivemind-[0-9]+\.[0-9]+\.[0-9]+-macos-arm64\.zip\z"#,
                             options:.regularExpression) != nil else { return }
            let base = FileManager.default.homeDirectoryForCurrentUser
                .appendingPathComponent(".local/share/swarm-studio").resolvingSymlinksInPath()
                .appendingPathComponent("downloads")
            let file = base.appendingPathComponent(name)
            guard file.resolvingSymlinksInPath().path == file.path,
                  (try? file.resourceValues(forKeys:[.isRegularFileKey]))?.isRegularFile == true else { return }
            NSWorkspace.shared.activateFileViewerSelecting([file])
        case "showBook":
            guard data["root"] as? String == root, let path = data["path"] as? String else { return }
            let home = FileManager.default.homeDirectoryForCurrentUser
            let base = home.appendingPathComponent(".local/share/swarm-studio/handbooks").resolvingSymlinksInPath()
            let file = URL(fileURLWithPath:path).standardizedFileURL.resolvingSymlinksInPath()
            guard file.pathExtension == "md", file.deletingLastPathComponent().deletingLastPathComponent().path == base.path else { return }
            NSWorkspace.shared.activateFileViewerSelecting([file])
        case "watch":
            guard let path = data["path"] as? String else {return}
            root = path
            watchFolder(path)
            defaults.set(path, forKey:"lastRoot")
            window.title = "The Hivemind  ·  " + URL(fileURLWithPath:path).lastPathComponent
        case "engine":
            started = true
            if pageReady { firstOpen() }
        case "inbox":
            if !NSApp.isActive { NSApp.dockTile.badgeLabel = "•" }
        case "fatal": fail(data["text"] as? String ?? "无法连接本机服务。")
        case "state":
            var copy = data
            busy = data["busy"] as? Bool == true || data["configuring"] as? Bool == true
            preferenceState = data["preferences"] as? [String:Any] ?? [:]
            quota.update(data)
            copy["quotaVisible"] = quota.visible
            copy["metricsMode"] = metricsMode
            copy["metricsContent"] = metricsContent
            copy["pinned"] = pinned
            copy["theme"] = theme
            copy["recent"] = recent()
            copy["fsPending"] = startingWatch
            publish(copy)
        default: publish(data)
        }
    }

    private func recent() -> [String] {
        let previous = defaults.stringArray(forKey:"recent") ?? []
        var result = previous
        if !root.isEmpty && previous.first != root {
            result = Array(([root]+previous.filter{$0 != root}).prefix(7))
            defaults.set(result, forKey:"recent")
        }
        return result
    }
    private func firstOpen() {
        guard started else { return }
        let version = Bundle.main.object(forInfoDictionaryKey:"CFBundleShortVersionString") as? String ?? ""
        bridge.post(["action":"ready", "appVersion":version, "updateForeground":lastMotion?.active == true,
                     "lowPower":lastMotion?.lowPower == true])
        guard root.isEmpty else {return}
        let args = ProcessInfo.processInfo.arguments
        if pendingOpen == nil, let idx = args.firstIndex(of:"--workspace"), args.indices.contains(idx+1) {
            pendingOpen = args[idx+1]
        }
        if let path = pendingOpen ?? defaults.string(forKey:"lastRoot") {
            pendingOpen = nil
            open(path)
        }
    }
    private func open(_ path:String) {
        if !pageReady || !started {pendingOpen=path; return}
        // The engine resolves and validates the path before opening a project.
        bridge.post(["action":"open","path":path])
    }
    @objc private func chooseFolder() { presentFolder(clone:false) }
    private func presentFolder(clone:Bool, create:Bool = false) {
        guard !busy, preferenceState["needsSetup"] as? Bool != true else {
            publish(["type":"notice","error":true,"text":"请先完成接入设置和当前任务。"])
            return
        }
        guard window.attachedSheet == nil else {return}
        let panel = NSOpenPanel()
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.canCreateDirectories = true
        panel.allowsMultipleSelection = false
        let source = root
        if (create || clone) && !source.isEmpty {
            panel.directoryURL = URL(fileURLWithPath:source, isDirectory:true).deletingLastPathComponent()
        }
        panel.prompt = clone ? "沿用蜂群" : "打开工作间"
        if clone {
            panel.message = "点“新建文件夹”或选择未配置的项目。沿用角色、模型和分工，成员从只读新会话开始。历史、配对和写入权限不会转移。"
        } else if create {
            panel.message = "点“新建文件夹”，命名后选中它，以新团队开始。若选中已有工作间，将保留原配置和对话。"
        } else {
            panel.message = "选择蜂群共用的项目。连接 Debian 或为 Antigravity 绑定新目录时会单独确认。"
        }
        panel.beginSheetModal(for:window) { [weak self] result in
            guard result == .OK, let path = panel.url?.resolvingSymlinksInPath().path else {return}
            if clone { self?.bridge.post(["action":"open","path":path,"copyFrom":source]) }
            else {self?.open(path)}
        }
    }
    private func reveal(_ relative:String) {
        guard !root.isEmpty else {return}
        let base = URL(fileURLWithPath:root)
        if relative.isEmpty {NSWorkspace.shared.selectFile(nil, inFileViewerRootedAtPath:root); return}
        let url = base.appendingPathComponent(relative).standardizedFileURL.resolvingSymlinksInPath()
        guard url.path.hasPrefix(root+"/") else {return}
        NSWorkspace.shared.activateFileViewerSelecting([url])
    }
    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.webView === webView, message.frameInfo.isMainFrame, message.name == "swarm",
              let body = message.body as? [String: Any], let action = body["action"] as? String else { return }
        switch action {
        case "ready":
            pageReady = true
            syncMotion()
            startupView?.removeFromSuperview()
            startupView = nil
            if !fatalText.isEmpty {fail(fatalText)} else {firstOpen()}
        case "choose": presentFolder(clone: body["clone"] as? Bool == true && !root.isEmpty,
                                     create: body["create"] as? Bool == true)
        case "recent":
            if let path = body["path"] as? String, recent().contains(path) {open(path)}
        case "reveal": reveal(body["path"] as? String ?? "")
        case "activated":
            if NSApp.isActive, body["root"] as? String == root { syncStatus() }
        case "retryWatch":
            guard !root.isEmpty, body["root"] as? String == root, !startingWatch else { return }
            watchFolder(root)
            bridge.post(["action":"ready"])
        case "checkUpdate","downloadUpdate","cancelDownload","revealDownload":
            bridge.post(["action":action])
        case "setAutoUpdate","setAutoDownload":
            if let enabled = body["enabled"] as? Bool {
                bridge.post(["action":action, "enabled":enabled])
            }
        case "openRelease":
            // Neither web content nor GitHub metadata can set the destination.
            guard pageReady, NSApp.isActive, window.isKeyWindow, window.attachedSheet == nil else { return }
            guard let url = URL(string:"https://github.com/LaKrymira/The-Hivemind/releases/latest"),
                  NSWorkspace.shared.open(url) else {
                publish(["type":"notice", "error":true, "text":"无法打开 GitHub 发布页，请检查默认浏览器设置。"])
                return
            }
        case "pin": togglePin()
        case "toggleQuota": toggleQuota()
        case "metricsBar":
            guard let mode = body["mode"] as? String, ["open","compact","hidden"].contains(mode),
                  let content = body["content"] as? String, ["all","usage","quota"].contains(content)
            else { return }
            metricsMode = mode
            metricsContent = content
            defaults.set(mode, forKey:"metricsMode")
            defaults.set(content, forKey:"metricsContent")
            appearance()
        case "theme":
            if let value = body["value"] as? String {setTheme(value)}
        case "copy":
            if let text = body["text"] as? String {
                NSPasteboard.general.clearContents()
                NSPasteboard.general.setString(text,forType:.string)
            }
        case "provideCredential":
            if let provider = body["provider"] as? String { credentialSheet(provider) }
        case "setSources","promote","savePreferences","testPreferences","testConnections","discover","configure","preview","edit","remove","observe","preset","trust","approve","send","pause","stop","returnBatch","clear","resumeMail","layout","handbook","saveBook","revealBook","supervisorSkill","historyPreview","trimHistory":
            bridge.post(body)
        default: break
        }
    }

    @objc private func updatesMenu() {
        if started && pageReady && window.attachedSheet == nil {
            window.makeKeyAndOrderFront(nil)
            publish(["type":"showUpdates"])
        }
    }

    @objc private func preferencesMenu() {
        if pageReady && window.attachedSheet == nil {
            window.makeKeyAndOrderFront(nil)
            publish(["type":"openPreferences"])
        }
    }

    private func credentialSheet(_ provider: String) {
        guard (provider == "local" || provider == "dsh"), window.attachedSheet == nil,
              let config = preferenceState[provider] as? [String:Any],
              config["enabled"] as? Bool == true,
              let endpoint = (provider == "local" ? config["baseURL"] : preferenceState["dshPath"]) as? String,
              !endpoint.isEmpty, !busy else {
            publish(["type":"notice","error":true,"text":"请先结束任务，启用来源并保存设置。"])
            return
        }
        let hasKey = (preferenceState["credentials"] as? [String:Bool])?[provider] == true
        let alert = NSAlert()
        alert.messageText = provider == "dsh" ? "DeepSeek API 密钥" : "本地服务密钥"
        let explanation = provider == "dsh"
            ? "密钥仅在本次启动期间有效。请确认你信任下方程序。工作台还会使用此密钥直接向 api.deepseek.com 查询账户余额。"
            : "仅用于下方来源，退出应用后清除。请确认你信任此地址或程序。"
        alert.informativeText = explanation + "\n\n" + endpoint
        let field = NSSecureTextField(frame: NSRect(x:0, y:0, width:330, height:26))
        field.placeholderString = "输入密钥"
        alert.accessoryView = field
        alert.addButton(withTitle:"本次使用")
        alert.addButton(withTitle:"取消")
        if hasKey { alert.addButton(withTitle:"移除密钥") }
        alert.window.initialFirstResponder = field
        alert.beginSheetModal(for: window) { [weak self] response in
            defer { field.stringValue = "" }
            guard let self else {return}
            let clear = response == .alertThirdButtonReturn && hasKey
            let value = clear ? "" : field.stringValue.trimmingCharacters(in:.whitespacesAndNewlines)
            guard clear || (response == .alertFirstButtonReturn && !value.isEmpty) else {return}
            // Deliberately bypass the web view. updateCredential is not a WK command.
            self.bridge.post(["action":"updateCredential","provider":provider,
                              "destination":endpoint,"value":value])
        }
    }

    @objc private func refresh() {
        if started && !root.isEmpty {bridge.post(["action":"discover","root":root])}
        else if started && (preferenceState["sources"] as? [String])?.contains("dsh") == true {
            bridge.post(["action":"discover", "root":"", "provider":"dsh"])
        }
        bridge.post(["action":"ready"])
    }
    private func appearance() {
        publish(["type":"appearance","theme":theme,"pinned":pinned,"quotaVisible":quota.visible,
                 "metricsMode":metricsMode,"metricsContent":metricsContent])
    }
    @objc private func toggleQuota() {
        if quota.visible { quota.hide() }
        else { quota.show(near:window) }
    }
    private func showQuotaDetails(project:Bool = false) {
        if window.isMiniaturized { window.deminiaturize(nil) }
        NSApp.activate()
        window.makeKeyAndOrderFront(nil)
        publish(["type":project ? "showProject" : "showQuota"])
    }
    private func setPinned(_ value:Bool) {
        pinned = value
        window.level = pinned ? .floating : .normal
        pinItem.state = pinned ? .on : .off
        appearance()
    }
    private func setTheme(_ value:String) {
        switch value {
        case "dark": NSApp.appearance = NSAppearance(named:.darkAqua)
        case "light": NSApp.appearance = NSAppearance(named:.aqua)
        case "system": NSApp.appearance = nil
        default: return
        }
        theme = value
        defaults.set(theme,forKey:"appearance")
        for item in themeMenu.items {
            item.state = (item.representedObject as? String) == theme ? .on : .off
        }
        appearance()
    }
    @objc private func togglePin() { setPinned(!pinned) }
    @objc private func chooseTheme(_ sender: NSMenuItem) {
        if let value = sender.representedObject as? String { setTheme(value) }
    }
    @objc private func zoomIn() { webView.pageZoom = min(2, webView.pageZoom + 0.1) }
    @objc private func zoomOut() { webView.pageZoom = max(0.6, webView.pageZoom - 0.1) }
    @objc private func resetZoom() { webView.pageZoom = 1 }

    private func setUpMenus() {
        let bar = NSMenu()
        func menu(_ title: String) -> NSMenu {
            let child = NSMenu(title: title)
            bar.addItem(withTitle: title, action: nil, keyEquivalent: "").submenu = child
            return child
        }
        let app = menu("The Hivemind")
        app.addItem(withTitle: "关于 The Hivemind", action: #selector(NSApp.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        app.addItem(withTitle: "软件更新…", action: #selector(updatesMenu), keyEquivalent: "").target = self
        app.addItem(.separator())
        app.addItem(withTitle: "个性化设置…", action:#selector(preferencesMenu), keyEquivalent:",").target = self
        app.addItem(.separator())
        app.addItem(withTitle: "隐藏 The Hivemind", action: #selector(NSApp.hide(_:)), keyEquivalent: "h")
        app.addItem(withTitle: "隐藏其他", action: #selector(NSApp.hideOtherApplications(_:)), keyEquivalent: "h")
            .keyEquivalentModifierMask = [.command, .option]
        app.addItem(withTitle: "全部显示", action: #selector(NSApp.unhideAllApplications(_:)), keyEquivalent: "")
        app.addItem(.separator())
        app.addItem(withTitle: "退出 The Hivemind", action: #selector(NSApp.terminate(_:)), keyEquivalent: "q")

        let file = menu("工作间")
        file.addItem(withTitle:"打开文件夹…", action:#selector(chooseFolder), keyEquivalent:"o").target = self
        let edit = menu("编辑")
        edit.addItem(withTitle: "剪切", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        edit.addItem(withTitle: "复制", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.addItem(withTitle: "粘贴", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        edit.addItem(withTitle: "全选", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")

        let view = menu("显示")
        view.addItem(withTitle: "刷新", action: #selector(refresh), keyEquivalent: "r").target = self
        view.addItem(withTitle: "外观", action: nil, keyEquivalent: "").submenu = themeMenu
        for (label, value) in [("跟随系统", "system"), ("浅色", "light"), ("深色", "dark")] {
            let item = themeMenu.addItem(withTitle: label, action: #selector(chooseTheme(_:)), keyEquivalent: "")
            item.target = self
            item.representedObject = value
            item.state = value == theme ? .on : .off
        }
        view.addItem(.separator())
        view.addItem(withTitle: "实际大小", action: #selector(resetZoom), keyEquivalent: "0").target = self
        view.addItem(withTitle: "放大", action: #selector(zoomIn), keyEquivalent: "=").target = self
        view.addItem(withTitle: "缩小", action: #selector(zoomOut), keyEquivalent: "-").target = self
        view.addItem(withTitle: "进入全屏幕", action: #selector(NSWindow.toggleFullScreen(_:)), keyEquivalent: "f")
            .keyEquivalentModifierMask = [.command, .control]

        let windows = menu("窗口")
        windows.addItem(withTitle: "关闭", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        windows.addItem(withTitle: "最小化", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        windows.addItem(withTitle: "缩放", action: #selector(NSWindow.performZoom(_:)), keyEquivalent: "")
        pinItem.target = self
        windows.addItem(pinItem)
        quotaItem.target = self
        quotaItem.keyEquivalentModifierMask = [.command, .shift]
        windows.addItem(quotaItem)
        windows.addItem(.separator())
        windows.addItem(withTitle: "全部移到前面", action: #selector(NSApp.arrangeInFront(_:)), keyEquivalent: "")
        NSApp.mainMenu = bar
        NSApp.windowsMenu = windows
    }
}

MainActor.assumeIsolated {
    let app = NSApplication.shared
    let delegate = AppDelegate()
    app.setActivationPolicy(.regular)
    app.delegate = delegate
    withExtendedLifetime(delegate) { app.run() }
}
