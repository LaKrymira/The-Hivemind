// Keep the synthetic account entirely in this detached, in-memory view.
@MainActor
private func checkNativeBalance() throws {
    func require(_ value: Bool, _ label: String) throws {
        if !value { throw NSError(domain:"Balance", code:1, userInfo:[NSLocalizedDescriptionKey:label]) }
    }
    let now = Date()
    let until = now.addingTimeInterval(120)
    let view = QuotaSheet(frame:NSRect(x:0, y:0, width:224, height:308))
    func fields(_ v:NSView) -> [NSTextField] {
        if let label = v as? NSTextField { return [label] }
        return v.subviews.flatMap(fields)
    }
    func show(_ report:QuotaReport) -> [String] {
        view.update(report, resetScroll:true)
        view.layoutSubtreeIfNeeded()
        return fields(view).map(\.stringValue)
    }
    func sample(_ status:String, available:Bool? = true, usd:String = "-0.000000000001") -> QuotaReport {
        let balance:[String:Any] = [
            "status":status, "detail":"离线测试", "available":available.map { $0 as Any } ?? NSNull(),
            "sampledAt":now.timeIntervalSince1970*1000, "expiresAt":until.timeIntervalSince1970*1000,
            "items":[["currency":"CNY","total":"50.30","granted":"5.00","toppedUp":"45.30"],
                     ["currency":"USD","total":usd,"granted":"0","toppedUp":usd]]
        ]
        return QuotaReport(["root":"", "preferences":["sources":["dsh"]], "providers":[
            "dsh":["available":false, "balance":balance, "limits":[["percent":73]]]
        ]])
    }
    let ready = sample("ready")
    let labels = show(ready.valid(at:now))
    try require(["可用余额 · CNY","50.30","可用余额 · USD","-0.000000000001"].allSatisfy(labels.contains)
                && !labels.contains(where: { $0.contains("%") }) && view.refresh.isEnabled,
                "per-currency totals, exact precision and no-project refresh")
    let hint = fields(view).first { $0.stringValue == "50.30" }?.toolTip ?? ""
    try require(hint.contains("充值余额 CNY 45.30") && hint.contains("赠金余额 CNY 5.00") && hint.contains("更新时间")
                && fields(view).contains(where: { $0.toolTip?.contains("赠金余额 USD 0.00") == true }),
                "balance breakdown and update time")
    let longest = "-999999999999.123456789012"
    let low = show(sample("ready", available:false, usd:longest))
    let amount = fields(view).first { $0.stringValue == longest }
    try require(low.contains("余额不足") && low.contains("账户余额 · USD"), "insufficient balance")
    let required = (amount?.attributedStringValue.size().width ?? .infinity) + 4
    let room = amount?.bounds.width ?? 0
    try require(required <= room, "full precision at minimum width (needed \(required) pt, have \(room) pt)")
    let failed = show(sample("error", available:nil))
    try require(failed.contains("查询失败") && failed.contains("上次余额 · CNY") && failed.contains("50.30"),
                "failed refresh must identify the previous reading")
    let loading = show(sample("loading"))
    try require(loading.contains("查询中") && loading.contains("上次余额 · USD") && !view.refresh.isEnabled,
                "loading state must suppress duplicate requests")
    let missing = show(sample("missing", available:nil))
    let idle = show(sample("idle", available:nil))
    try require(missing.contains("未设置密钥") && idle.contains("尚未查询") &&
                !missing.contains("50.30") && !idle.contains("50.30"), "clear old amounts after key changes")
    let expired = ready.valid(at:until.addingTimeInterval(1))
    let old = show(expired)
    try require(ready.nextExpiry != nil && expired.nextExpiry == nil && old.contains("记录已过期") &&
                old.contains("上次余额 · CNY") && old.contains("50.30"), "local expiry of cached balances")
    try require(!QuotaReport(["root":"", "preferences":["sources":["local"]]]).canRefresh,
                "no-project refresh requires DeepSeek")
    print("PASS  Native DeepSeek balance, precision, status and local expiry")
}

// Use our own test window hierarchy, without accessibility or screen recording.
private extension AppDelegate {
    func checkDetachedQuota(_ source: String, js: (String, String) async throws -> Void) async throws {
        func require(_ value: Bool, _ label: String) throws {
            if !value { throw NSError(domain:"Quota", code:1, userInfo:[NSLocalizedDescriptionKey:label]) }
        }
        try checkNativeBalance()
        try await js("Quota event receiver", source)
        bridge.post(["action":"ready"])
        try await js("Three mock sources, opened via WebKit", "await quotaTest.ready(); await quotaTest.toggle(true);")
        bridge.post(["action":"ready"])
        try await js("Detached state reflected in engine updates", "await quotaTest.state();")
        guard let p = quota.panel, let sheet = p.contentView as? QuotaSheet else {
            throw NSError(domain:"Quota", code:2, userInfo:[NSLocalizedDescriptionKey:"missing panel"])
        }
        func text(_ view:NSView) -> [String] {
            if let label = view as? NSTextField { return [label.stringValue] }
            return view.subviews.flatMap(text)
        }
        func preview(_ name:String) throws {
            guard let path = ProcessInfo.processInfo.environment["SWARM_QUOTA_PREVIEW"] else { return }
            sheet.layoutSubtreeIfNeeded()
            guard let rep = sheet.bitmapImageRepForCachingDisplay(in:sheet.bounds) else {
                throw NSError(domain:"Quota",code:3)
            }
            sheet.cacheDisplay(in:sheet.bounds, to:rep)
            let png = rep.representation(using:.png, properties:[:])!
            try png.write(to:URL(fileURLWithPath:path).appendingPathComponent(name + ".png"))
        }
        try require(p.alphaValue == 0 && !NSApp.isActive && quota.visible && p.isVisible, "panel isolation")
        try require(p.title.hasPrefix("The Hivemind") && window.title.hasPrefix("The Hivemind"), "app branding")
        try require(p.level == .floating && p.isMovableByWindowBackground && p.styleMask.contains(.resizable),
                    "pinning, dragging or resize mask")
        try require(text(sheet).filter { $0 == "77%" }.count == 3, "reported 23% used must leave 77%")
        var requests = 0
        let actualRefresh = quota.onRefresh
        quota.onRefresh = { requests += 1; actualRefresh?() }
        defer { quota.onRefresh = actualRefresh }
        try await js("Remember the current mock report", "quotaTest.markRefresh();")
        sheet.refresh.performClick(nil)
        try await js("Native refresh updates the WebKit report", "await quotaTest.refreshed();")
        try require(requests == 1 && sheet.refresh.isEnabled, "native refresh")
        let now = Date().timeIntervalSince1970
        let ag = ["Gemini · 7 天","Gemini · 5 小时","Claude / GPT · 7 天","Claude / GPT · 5 小时"]
        let meters: [[String:Any]] = zip(ag,[75,43,20,4]).map { ["name":$0.0,"percent":$0.1,"reset":now+12000] }
        let fake: [String:Any] = [
            "root":root,
            "providers":[
                "codex":["available":true, "limitAt":now*1000, "limitUntil":(now+180)*1000, "limits":[
                    ["name":"5 小时","percent":89,"reset":now+400],
                    ["name":"7 天","percent":36,"reset":now+5000],
                    ["name":"旧窗口","percent":100,"reset":now-2]]],
                "cage":["available":true, "limits":[]],
                "gravity":["available":true, "quotaAt":now*1000, "quotaSource":"离线测试", "limits":meters]
            ],
            "bees":[["name":"审查员","usage":["context":915,"window":1000,"total":4567]],
                    ["name":"蜂王","usage":["total":10100]]]
        ]
        let report = QuotaReport(fake)
        let future = report.valid(at:Date(timeIntervalSince1970:now+190))
        try require(future.sources.map(\.id) == ["codex","gravity","cage"] &&
                    future.sources[0].stale && future.sources[0].limits.isEmpty &&
                    future.sources[1].limits.count == 4, "source order and expiry must be independent")
        let originalTheme = theme
        setTheme("light")
        quota.update(fake)
        p.setContentSize(NSSize(width:332,height:442))
        sheet.layoutSubtreeIfNeeded()
        func checkHeader() throws {
            guard let container = sheet.superview else {
                throw NSError(domain:"Quota", code:4, userInfo:[NSLocalizedDescriptionKey:"missing window frame"])
            }
            let title = sheet.subviews.compactMap { $0 as? NSTextField }.first { $0.stringValue == "剩余额度" }
            try require((title?.frame.maxX ?? .infinity) <= sheet.refresh.frame.minX &&
                        (title?.attributedStringValue.size().width ?? .infinity) <= (title?.bounds.width ?? 0),
                        "title must fit before its controls")
            for button in [sheet.pin, sheet.compact, sheet.details, sheet.close, sheet.refresh] {
                let point = button.convert(NSPoint(x:button.bounds.midX,y:button.bounds.midY), to:container.superview)
                try require(container.hitTest(point) === button, "title-bar button must accept mouse clicks")
            }
        }
        try checkHeader()
        let all = text(sheet)
        try require(ag.allSatisfy(all.contains) && all.contains("14,667") && all.contains("未上报") &&
                    all.contains(where: { $0.contains("91.5%") }) && !all.contains("旧窗口"),
                    "multi-model quotas, token total, high context and expiry")
        try require(sheet.effectiveAppearance.bestMatch(from:[.aqua,.darkAqua]) == .aqua, "light appearance")
        try preview("quota-light")
        sheet.pin.performClick(nil)
        try require(p.level == .normal && !p.isFloatingPanel, "unpin")
        sheet.pin.performClick(nil)
        try require(p.level == .floating, "pin")
        setTheme("dark")
        try require(sheet.effectiveAppearance.bestMatch(from:[.aqua,.darkAqua]) == .darkAqua, "dark appearance")
        try preview("quota-dark")
        sheet.compact.performClick(nil)
        sheet.layoutSubtreeIfNeeded()
        let scroll = sheet.subviews.compactMap { $0 as? NSScrollView }.first
        try require(p.frame.width < 290 && scroll?.hasVerticalScroller == true &&
                    (scroll?.documentView?.bounds.height ?? 0) > (scroll?.contentSize.height ?? 0), "compact scrolling")
        try checkHeader()
        try preview("quota-small")
        p.setContentSize(NSSize(width:224,height:308))
        sheet.layoutSubtreeIfNeeded()
        try checkHeader()
        sheet.compact.performClick(nil)
        try require(p.frame.width >= 290, "restore size")
        setTheme(originalTheme)
        try await js("Collapse main sidebar before returning from the panel", "quotaTest.hideSidebar();")
        sheet.details.performClick(nil)
        try await js("Compact, pin, appearance, multi-window quota, token and context alerts, details",
                     "await quotaTest.details();")
        let deadline = Date().timeIntervalSince1970 + 0.15
        quota.update(["root":root, "providers":[
            "codex":["available":false],
            "gravity":["quotaLoading":true],
            "cage":["available":true, "limitUntil":deadline*1000, "limits":[["name":"5 小时","percent":100]]]
        ]])
        try require(text(sheet).contains("0%") && text(sheet).contains("离线") && text(sheet).contains("检查中"),
                    "distinguish missing, loading, offline and exhausted")
        try require(!sheet.refresh.isEnabled, "disable duplicate request during account query")
        try await Task.sleep(nanoseconds:400_000_000)
        try require(text(sheet).contains("记录已过期") && !text(sheet).contains("0%") && requests == 1,
                    "one-shot expiry must not query an account")
        quota.update(["root":root, "providers":["cage":["available":true, "limitUntil":deadline*1000,
            "limits":[["name":"5 小时","percent":100]]]]])
        sheet.close.performClick(nil)
        try await js("Expiration and close via native button", "await quotaTest.closed();")
        try require(!quota.visible && !p.isVisible && bridge.process.isRunning, "close panel alone")
        try await js("Reopening an expired report refreshes once",
                     "quotaTest.markRefresh(); await quotaTest.toggle(true); await quotaTest.refreshed();")
        try await js("Fresh report reopens without a repeat refresh",
                     "await quotaTest.toggle(false); await quotaTest.toggle(true); await quotaTest.toggle(false);")
        try require(requests == 2 && p === quota.panel && !quota.visible && !NSApp.isActive,
                    "reuse the detached panel and the updated report")
    }
}

