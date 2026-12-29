import AppKit

/// Only retain the counters and labels the detached window actually presents.
struct QuotaReport: Equatable {
    struct ProjectProgress: Equatable {
        enum Tone: String { case idle, active, waiting, blocked, done, stopped }
        let name, stage, detail: String
        let tone: Tone
        let done, total, working, waiting, assistants, approved, approvals, files: Int

        init?(_ data: [String:Any]?) {
            guard let data else { return nil }
            func text(_ key: String) -> String {
                (data[key] as? String ?? "").split(whereSeparator: \.isNewline).joined(separator:" ")
                    .trimmingCharacters(in:.whitespacesAndNewlines)
            }
            func count(_ key: String) -> Int? {
                guard let n = data[key] as? NSNumber, CFGetTypeID(n) != CFBooleanGetTypeID(),
                      let value = Int(exactly:n), value >= 0 else { return nil }
                return value
            }
            name = text("name")
            stage = text("stage")
            guard !stage.isEmpty else { return nil }
            tone = Tone(rawValue:text("tone")) ?? .idle
            detail = text("detail")
            let completed = count("done")
            done = completed ?? 0
            total = completed == nil ? 0 : count("total") ?? 0
            working = count("working") ?? 0
            waiting = count("waiting") ?? 0
            assistants = count("assistants") ?? 0
            approved = count("approved") ?? 0
            approvals = count("approvals") ?? 0
            files = count("files") ?? 0
        }

        // Completing all scheduled rounds says nothing about review or publication.
        var roundFraction: Double? {
            total > 0 && done <= total ? Double(done) / Double(total) : nil
        }
    }
    struct Limit: Equatable {
        let name: String
        let remaining: Double
        let reset: Date?
    }
    struct Amount: Equatable {
        let currency, total, granted, toppedUp: String

        init?(_ item: [String:Any]) {
            // The service supplies decimal strings. Never round through a Double
            // or combine balances across currencies.
            func money(_ key: String) -> String? {
                guard let text = item[key] as? String, text.utf8.count <= 26,
                      text.range(of: #"\A-?(?:0|[1-9][0-9]{0,11})(?:\.[0-9]{2,12})?\z"#,
                                 options: .regularExpression) != nil else { return nil }
                return text.contains(".") ? text : text + ".00"
            }
            guard let currency = item["currency"] as? String, ["CNY","USD"].contains(currency),
                  let total = money("total"), let granted = money("granted"),
                  let toppedUp = money("toppedUp") else { return nil }
            self.currency = currency
            self.total = total
            self.granted = granted
            self.toppedUp = toppedUp
        }
    }
    struct Balance: Equatable {
        enum Status: String { case missing, idle, loading, ready, error }
        let status: Status
        let available: Bool?
        let items: [Amount]

        init(_ data: [String:Any]) {
            status = Status(rawValue: data["status"] as? String ?? "") ?? .idle
            if let flag = data["available"] as? NSNumber, CFGetTypeID(flag) == CFBooleanGetTypeID() {
                available = flag.boolValue
            } else { available = nil }
            items = status == .missing || status == .idle ? [] :
                (data["items"] as? [[String:Any]] ?? []).compactMap(Amount.init)
        }
    }
    struct Source: Equatable {
        let id, title: String
        let online, loading: Bool
        let sampled, expires: Date?
        let detail: String
        var limits: [Limit]
        var stale = false
        var balance: Balance?
        var accountStatus: String?

        var previousBalance: Bool { stale || balance?.status != .ready }
        var lowBalance: Bool { !previousBalance && balance?.available == false }
        var balanceExpiry: Date? {
            guard !previousBalance, balance?.items.isEmpty == false else { return nil }
            return expires
        }
    }
    struct Context: Equatable {
        let name: String
        let used, size: Double
        let live: Bool
        let sampled: Date?
        var percent: Double { used / size * 100 }
    }

    let project: String
    let progress: ProjectProgress?
    var sources = [Source]()
    var contexts = [Context]()
    var tokens = 0.0
    var reporting = 0
    let members: Int

    init(_ packet: [String:Any] = [:]) {
        func value(_ raw: Any?) -> Double? {
            guard let n = raw as? NSNumber, CFGetTypeID(n) != CFBooleanGetTypeID(),
                  n.doubleValue.isFinite, n.doubleValue >= 0 else { return nil }
            return n.doubleValue
        }
        func date(_ raw: Any?, seconds: Bool = false) -> Date? {
            guard let n = value(raw), n > 0 else { return nil }
            return Date(timeIntervalSince1970: seconds ? n : n/1000)
        }
        project = packet["root"] as? String ?? ""
        progress = project.isEmpty ? nil : ProjectProgress(packet["projectProgress"] as? [String:Any])
        let providers = packet["providers"] as? [String:[String:Any]] ?? [:]
        let prefs = packet["preferences"] as? [String:Any]
        let enabled = prefs?["sources"] as? [String] ?? (["codex","gravity","cage"] + (providers["dsh"] == nil ? [] : ["dsh"]))
        for (id, title) in [("codex","Codex"),("gravity","Antigravity"),("cage","Claude Cage"),
                            ("dsh","DeepSeek Harness"),("local","本地模型")] where enabled.contains(id) {
            let p = providers[id] ?? [:]
            if id == "cage", let issue = p["authIssue"] as? String, !issue.isEmpty {
                let state = p["codeStatus"] as? String ?? p["codeLogin"] as? String
                let signedOut = state.map { $0 == "signed_out" } ?? issue.contains("未登录")
                let label = signedOut ? "Code 未登录" : state == "conflict" ? "Code 待核对" : "账号待确认"
                sources.append(Source(id:id, title:title, online:false, loading:false, sampled:nil, expires:nil,
                    detail:issue, limits:[], accountStatus:label))
                continue
            }
            if id == "dsh" {
                let data = p["balance"] as? [String:Any] ?? [:]
                let balance = Balance(data)
                sources.append(Source(id:id, title:title, online:p["available"] as? Bool == true,
                    loading:balance.status == .loading, sampled:date(data["sampledAt"]), expires:date(data["expiresAt"]),
                    detail:data["detail"] as? String ?? "", limits:[], balance:balance))
                continue
            }
            let rows = (p["limits"] as? [[String:Any]] ?? []).compactMap { item -> Limit? in
                guard let used = value(item["percent"]), used <= 100 else { return nil }
                let name = item["name"] as? String ?? ""
                return Limit(name:name.isEmpty ? "账号" : name, remaining:100-used, reset:date(item["reset"],seconds:true))
            }
            let source = p["fromCall"] as? Bool == true ? "会话上报" : "连接检查"
            let detail = p["quotaDetail"] as? String ?? p["quotaSource"] as? String ?? source
            sources.append(Source(id:id, title:title, online:p["available"] as? Bool == true,
                loading:p["loading"] as? Bool == true || p["quotaLoading"] as? Bool == true || p["refreshing"] as? Bool == true,
                sampled:date(p["quotaAt"]) ?? date(p["limitAt"]), expires:date(p["limitUntil"]),
                detail:detail, limits:rows))
        }
        let bees = packet["bees"] as? [[String:Any]] ?? []
        members = bees.count
        for bee in bees {
            guard let u = bee["usage"] as? [String:Any] else { continue }
            if let n = value(u["total"]) {
                tokens += n
                reporting += 1
            }
            if let n = value(u["context"]), let size = value(u["window"]), size > 0 {
                contexts.append(Context(name:bee["name"] as? String ?? "成员", used:n, size:size,
                    live:bee["contextLive"] as? Bool == true, sampled:date(u["contextAt"]) ?? date(u["at"])))
            }
        }
        contexts.sort { $0.live != $1.live ? $0.live : $0.percent > $1.percent }
    }

    /// Provider deadlines are milliseconds, while model resets are in Unix seconds.
    func valid(at now: Date) -> QuotaReport {
        var result = self
        for i in sources.indices {
            let s = sources[i]
            let valid = (s.expires ?? .distantFuture) > now
            if let balance = s.balance {
                result.sources[i].stale = !valid && !balance.items.isEmpty
                continue
            }
            let remaining = valid ? s.limits.filter { ($0.reset ?? .distantFuture) > now } : []
            result.sources[i].limits = remaining
            result.sources[i].stale = remaining.isEmpty && !s.limits.isEmpty
        }
        return result
    }
    var nextExpiry: Date? {
        sources.flatMap { s -> [Date] in
            if let expiry = s.balanceExpiry { return [expiry] }
            return s.limits.isEmpty ? [] : ([s.expires] + s.limits.map(\.reset)).compactMap { $0 }
        }.min()
    }
    var canRefresh: Bool {
        if project.isEmpty { return sources.contains { $0.balance != nil && !$0.loading } }
        return !sources.contains(where: \.loading)
    }
}

/// No second WebView or engine. A single, one-shot deadline hides expired reports.
@MainActor
final class QuotaPanel: NSObject, NSWindowDelegate {
    var onVisibility: ((Bool) -> Void)?
    var onDetails: (() -> Void)?
    var onProject: (() -> Void)?
    var onRefresh: (() -> Void)?
    private(set) var visible = false
    private(set) var panel: NSPanel?
    private var sheet: QuotaSheet?
    private var latest = QuotaReport()
    private var expiry: Timer?
    private var lastRequest = -Double.infinity
    private var expanded: NSSize?
    private var pinned = UserDefaults.standard.object(forKey:"quotaPinned") as? Bool ?? true
    private let frameKey = "SwarmStudio.QuotaFrame"

    func update(_ packet: [String:Any]) {
        let report = QuotaReport(packet)
        guard report != latest else { return }
        let switched = latest.project != report.project
        if switched { lastRequest = -Double.infinity }
        latest = report
        if visible { render(resetScroll:switched) }
    }

    private func makePanel() -> NSPanel {
        let p = NSPanel(contentRect:NSRect(x:0, y:0, width:332, height:376),
                        styleMask:[.titled,.closable,.resizable,.nonactivatingPanel,.fullSizeContentView],
                        backing:.buffered, defer:false)
        p.title = "The Hivemind · 项目进度与额度"
        p.titleVisibility = .hidden
        p.titlebarAppearsTransparent = true
        p.titlebarSeparatorStyle = .none
        for button: NSWindow.ButtonType in [.closeButton,.miniaturizeButton,.zoomButton] {
            p.standardWindowButton(button)?.isHidden = true
        }
        p.isMovableByWindowBackground = true
        p.isReleasedWhenClosed = false
        p.isRestorable = false
        p.becomesKeyOnlyIfNeeded = true
        p.hidesOnDeactivate = false
        p.isOpaque = false
        p.backgroundColor = .clear
        p.hasShadow = true
        p.contentMinSize = NSSize(width:224,height:206)
        p.contentMaxSize = NSSize(width:520,height:940)
        let content = QuotaSheet(frame:p.contentView!.bounds)
        p.contentView = content
        p.delegate = self
        panel = p
        sheet = content
        content.close.target = self
        content.close.action = #selector(hide)
        content.details.target = self
        content.details.action = #selector(details)
        content.project.target = self
        content.project.action = #selector(openProject)
        content.refresh.target = self
        content.refresh.action = #selector(refresh)
        content.compact.target = self
        content.compact.action = #selector(toggleSize)
        content.pin.target = self
        content.pin.action = #selector(togglePin)
        applyPin()
        NotificationCenter.default.addObserver(self, selector:#selector(timeChanged), name:.NSSystemClockDidChange, object:nil)
        NotificationCenter.default.addObserver(self, selector:#selector(timeChanged), name:.NSSystemTimeZoneDidChange, object:nil)
        NSWorkspace.shared.notificationCenter.addObserver(self, selector:#selector(timeChanged),
            name:NSWorkspace.didWakeNotification, object:nil)
        return p
    }

    func show(near main: NSWindow) {
        guard !visible else { return }
        let p = panel ?? makePanel()
        p.animationBehavior = NSWorkspace.shared.accessibilityDisplayShouldReduceMotion ? .none : .utilityWindow
        let bounds = (main.screen ?? NSScreen.main)?.visibleFrame ?? main.frame
        let saved = UserDefaults.standard.string(forKey:frameKey).map(NSRectFromString)
        let height = QuotaSheet.preferredHeight(for:latest.valid(at:Date()))
        let r = saved ?? NSRect(x:min(main.frame.maxX,bounds.maxX)-360, y:min(main.frame.maxY,bounds.maxY)-height-80,
                                width:332, height:height)
        let preferred = NSScreen.screens.first { $0.visibleFrame.contains(NSPoint(x:r.midX,y:r.midY)) }
        place(r, in:preferred?.visibleFrame ?? bounds)
        visible = true
        render(resetScroll:true)
        p.orderFront(nil)
        onVisibility?(true)
    }
    @objc func hide() {
        guard visible, let p = panel else { return }
        UserDefaults.standard.set(NSStringFromRect(p.frame), forKey:frameKey)
        visible = false
        expiry?.invalidate()
        expiry = nil
        p.orderOut(nil)
        onVisibility?(false)
    }
    func windowShouldClose(_ sender: NSWindow) -> Bool {
        hide()
        return false
    }
    private func place(_ r: NSRect, in bounds: NSRect) {
        guard let p = panel else { return }
        let width = min(bounds.width, p.maxSize.width, max(p.minSize.width, r.width))
        let height = min(bounds.height, p.maxSize.height, max(p.minSize.height, r.height))
        let x = max(bounds.minX, min(r.maxX-width, bounds.maxX-width))
        let y = max(bounds.minY, min(r.maxY-height, bounds.maxY-height))
        p.setFrame(NSRect(x:x,y:y,width:width,height:height), display:true)
    }
    @objc private func details() { onDetails?() }
    @objc private func openProject() {
        guard visible, !latest.project.isEmpty else { return }
        onProject?()
    }
    @objc private func refresh() {
        // The engine reports loading on its next coalesced state. Also reject
        // repeat clicks between the initial command and that first update.
        let now = ProcessInfo.processInfo.systemUptime
        guard visible, latest.canRefresh, now - lastRequest >= 0.5 else { return }
        lastRequest = now
        onRefresh?()
    }
    @objc private func toggleSize() {
        guard let p = panel, let screen = p.screen ?? NSScreen.main else { return }
        let current = p.frame
        let size: NSSize
        if current.width < QuotaSheet.narrow {
            size = expanded ?? NSSize(width:332,height:QuotaSheet.preferredHeight(for:latest.valid(at:Date())))
        } else {
            expanded = current.size
            size = NSSize(width:232,height:308)
        }
        place(NSRect(x:current.maxX-size.width, y:current.maxY-size.height,
                     width:size.width, height:size.height), in:screen.visibleFrame)
    }
    @objc private func togglePin() {
        pinned.toggle()
        UserDefaults.standard.set(pinned, forKey:"quotaPinned")
        applyPin()
    }
    private func applyPin() {
        guard let p = panel else { return }
        p.isFloatingPanel = pinned
        p.level = pinned ? .floating : .normal
        p.collectionBehavior = pinned ? [.canJoinAllSpaces,.fullScreenAuxiliary,.ignoresCycle]
                                      : [.moveToActiveSpace,.fullScreenAuxiliary,.ignoresCycle]
        sheet?.pinned = pinned
    }

    @objc private func timeChanged() {
        guard visible else { return }
        expiry?.invalidate()
        render()
    }
    private func render(resetScroll: Bool = false) {
        let report = latest.valid(at: Date())
        sheet?.update(report, resetScroll:resetScroll)
        // Frequent local progress changes don't change the account's deadline.
        let deadline = report.nextExpiry?.addingTimeInterval(0.05)
        if expiry?.isValid == true && expiry?.fireDate == deadline { return }
        expiry?.invalidate()
        expiry = nil
        guard let deadline else { return }
        let timer = Timer(fireAt:deadline, interval:0,
                          target:self, selector:#selector(timeChanged), userInfo:nil, repeats:false)
        RunLoop.main.add(timer, forMode:.common)
        expiry = timer
    }
}

