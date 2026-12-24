import AppKit

/// Only retain the counters and labels the detached window actually presents.
struct QuotaReport: Equatable {
    struct Limit: Equatable {
        let name: String
        let remaining: Double
        let reset: Date?
    }
    struct Source: Equatable {
        let id, title: String
        let online, loading: Bool
        let sampled, expires: Date?
        let detail: String
        var limits: [Limit]
        var stale = false
    }
    struct Context: Equatable {
        let name: String
        let used, size: Double
        let live: Bool
        let sampled: Date?
        var percent: Double { used / size * 100 }
    }

    let project: String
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
        let providers = packet["providers"] as? [String:[String:Any]] ?? [:]
        let prefs = packet["preferences"] as? [String:Any]
        let enabled = prefs?["sources"] as? [String] ?? ["codex","gravity","cage"]
        for (id, title) in [("codex","Codex"),("gravity","Antigravity"),("cage","Claude Cage"),
                            ("dsh","DeepSeek Harness"),("local","本地模型")] where enabled.contains(id) {
            let p = providers[id] ?? [:]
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
            let remaining = valid ? s.limits.filter { ($0.reset ?? .distantFuture) > now } : []
            result.sources[i].limits = remaining
            result.sources[i].stale = remaining.isEmpty && !s.limits.isEmpty
        }
        return result
    }
    var nextExpiry: Date? {
        sources.filter { !$0.limits.isEmpty }.flatMap { s in
            ([s.expires] + s.limits.map(\.reset)).compactMap { $0 }
        }.min()
    }
    var canRefresh: Bool { !project.isEmpty && !sources.contains(where: \.loading) }
    func lastExpiry(at now: Date) -> Date? {
        sources.flatMap { s in
            s.limits.map { min($0.reset ?? .distantFuture, s.expires ?? .distantFuture) }
        }.filter { $0 <= now }.max()
    }
}

/// No second WebView or engine. A single, one-shot deadline hides expired reports.
@MainActor
final class QuotaPanel: NSObject, NSWindowDelegate {
    var onVisibility: ((Bool) -> Void)?
    var onDetails: (() -> Void)?
    var onRefresh: (() -> Void)?
    private(set) var visible = false
    private(set) var panel: NSPanel?
    private var sheet: QuotaSheet?
    private var latest = QuotaReport()
    private var expiry: Timer?
    private var attemptedExpiry: Date?
    private var lastRequest = -Double.infinity
    private var expanded: NSSize?
    private var pinned = UserDefaults.standard.object(forKey:"quotaPinned") as? Bool ?? true
    private let frameKey = "SwarmStudio.QuotaFrame"

    func update(_ packet: [String:Any]) {
        let report = QuotaReport(packet)
        guard report != latest else { return }
        let switched = latest.project != report.project
        if switched {
            attemptedExpiry = nil
            lastRequest = -Double.infinity
        }
        latest = report
        if visible { render(resetScroll:switched) }
    }

    private func makePanel() -> NSPanel {
        let p = NSPanel(contentRect:NSRect(x:0, y:0, width:332, height:376),
                        styleMask:[.titled,.closable,.resizable,.nonactivatingPanel,.fullSizeContentView],
                        backing:.buffered, defer:false)
        p.title = "The Hivemind · 剩余额度"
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
        p.animationBehavior = .utilityWindow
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
        let bounds = (main.screen ?? NSScreen.main)?.visibleFrame ?? main.frame
        let saved = UserDefaults.standard.string(forKey:frameKey).map(NSRectFromString)
        let height = CGFloat(min(578, max(318, 222 + 35 * latest.valid(at: Date()).sources.flatMap(\.limits).count)))
        let r = saved ?? NSRect(x:min(main.frame.maxX,bounds.maxX)-360, y:min(main.frame.maxY,bounds.maxY)-height-80,
                                width:332, height:height)
        let preferred = NSScreen.screens.first { $0.visibleFrame.contains(NSPoint(x:r.midX,y:r.midY)) }
        place(r, in:preferred?.visibleFrame ?? bounds)
        visible = true
        render(resetScroll:true)
        p.orderFront(nil)
        onVisibility?(true)
        // Only reopening the panel can request a newer sample. Deadline timers
        // merely hide expired values and never schedule network activity.
        if let old = latest.lastExpiry(at:Date()), old != attemptedExpiry {
            attemptedExpiry = old
            if latest.canRefresh { refresh() }
        }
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
    @objc private func refresh() {
        // The engine reports loading on its next coalesced state. Also reject
        // repeat clicks between the initial command and that first update.
        let now = ProcessInfo.processInfo.systemUptime
        guard visible, latest.canRefresh, now - lastRequest >= 0.5 else { return }
        lastRequest = now
        attemptedExpiry = latest.lastExpiry(at:Date())
        onRefresh?()
    }
    @objc private func toggleSize() {
        guard let p = panel, let screen = p.screen ?? NSScreen.main else { return }
        let current = p.frame
        let size: NSSize
        if current.width < QuotaSheet.narrow {
            size = expanded ?? NSSize(width:332,height:376)
        } else {
            expanded = current.size
            // Align the first six lines with the fixed footer in narrow mode.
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
        if visible { render() }
    }
    private func render(resetScroll: Bool = false) {
        expiry?.invalidate()
        expiry = nil
        let report = latest.valid(at: Date())
        sheet?.update(report, resetScroll:resetScroll)
        guard let next = report.nextExpiry else { return }
        let timer = Timer(fireAt:next.addingTimeInterval(0.05), interval:0,
                          target:self, selector:#selector(timeChanged), userInfo:nil, repeats:false)
        RunLoop.main.add(timer, forMode:.common)
        expiry = timer
    }
}

