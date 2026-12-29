import AppKit

private extension NSColor {
    static let caption = NSColor(name:nil) { a in
        a.bestMatch(from:[.aqua,.darkAqua]) == .darkAqua
            ? NSColor(srgbRed:0.748, green:0.736, blue:0.738, alpha:1)
            : NSColor(srgbRed:0.378, green:0.358, blue:0.343, alpha:1)
    }
    static let healthy = NSColor(name:nil) { a in
        a.bestMatch(from:[.aqua,.darkAqua]) == .darkAqua
            ? NSColor(srgbRed:0.37, green:0.818, blue:0.676, alpha:1)
            : NSColor(srgbRed:0.08, green:0.628, blue:0.49, alpha:1)
    }
    static let lowQuota = NSColor(name:nil) { a in
        a.bestMatch(from:[.aqua,.darkAqua]) == .darkAqua
            ? NSColor(srgbRed:1,green:0.75,blue:0.31,alpha:1)
            : NSColor(srgbRed:0.64,green:0.32,blue:0.02,alpha:1)
    }
    static let criticalQuota = NSColor(name:nil) { a in
        a.bestMatch(from:[.aqua,.darkAqua]) == .darkAqua
            ? NSColor(srgbRed:1,green:0.56,blue:0.52,alpha:1)
            : NSColor(srgbRed:0.74,green:0.22,blue:0.18,alpha:1)
    }
}

private func numberText(_ value: Double) -> String {
    value.formatted(.number.locale(Locale(identifier: "en_US")).precision(.fractionLength(0)))
}
private func percentText(_ value: Double) -> String {
    if value > 0 && value < 0.05 { return "<0.1%" }
    if value > 99.95 && value < 100 { return ">99.9%" }
    return value.formatted(.number.locale(Locale(identifier: "en_US")).precision(.fractionLength(0...1))) + "%"
}
@MainActor
private func label(_ size: CGFloat, _ weight: NSFont.Weight = .regular,
                   _ color: NSColor = .labelColor, digits: Bool = false) -> NSTextField {
    let v = NSTextField(labelWithString: "")
    v.font = digits ? .monospacedDigitSystemFont(ofSize: size, weight: weight) : .systemFont(ofSize: size, weight: weight)
    v.textColor = color
    v.lineBreakMode = .byTruncatingTail
    v.maximumNumberOfLines = 1
    return v
}
@MainActor
private func symbol(_ name: String, _ size: CGFloat, _ description: String? = nil) -> NSImage? {
    NSImage(systemSymbolName: name, accessibilityDescription: description)?
        .withSymbolConfiguration(.init(pointSize: size, weight: .medium))
}
@MainActor
private class PanelTool: NSButton {
    private var hover: NSTrackingArea?
    private var inside = false { didSet { needsDisplay = true } }
    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        if let previous = hover { removeTrackingArea(previous) }
        let area = NSTrackingArea(rect:.zero, options:[.activeAlways,.inVisibleRect,.mouseEnteredAndExited],
                                  owner:self, userInfo:nil)
        hover = area
        addTrackingArea(area)
    }
    override func mouseEntered(with event:NSEvent) { inside = true }
    override func mouseExited(with event:NSEvent) { inside = false }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func draw(_ dirtyRect:NSRect) {
        if inside || isHighlighted {
            NSColor.labelColor.withAlphaComponent(isHighlighted ? 0.16 : 0.08).setFill()
            NSBezierPath(roundedRect:bounds.insetBy(dx:1,dy:0), xRadius:6, yRadius:6).fill()
        }
        super.draw(dirtyRect)
    }
}
@MainActor
private func tool(_ name: String, _ hint: String) -> NSButton {
    let v = PanelTool(frame: .zero)
    v.imagePosition = .imageOnly
    v.image = symbol(name, 12, hint)
    v.toolTip = hint
    v.bezelStyle = .recessed
    v.isBordered = false
    v.contentTintColor = .caption
    return v
}
@MainActor
private class QuotaSeparator: NSView {
    override func draw(_ dirtyRect:NSRect) {
        NSColor.labelColor.withAlphaComponent(0.12).setFill()
        NSRect(x:0,y:0,width:bounds.width,height:0.5).fill()
    }
}

/// One native button keeps the whole row clickable without activating the
/// floating window. Only measured rounds have a track. Its fill never animates.
@MainActor
private final class ProjectButton: PanelTool {
    private let name = label(13, .semibold)
    private let stage = label(11.5, .medium)
    private let rounds = label(11, .medium, .caption, digits:true)
    private let summary = label(11, .regular, .caption, digits:true)
    private let arrow = NSImageView()
    private var fraction: Double?
    private var accent = NSColor.caption
    private var fullSummary = "", shortSummary = ""
    private var previousRoot: String?
    private var previousProgress: QuotaReport.ProjectProgress?
    override var isFlipped: Bool { true }

    override init(frame: NSRect) {
        super.init(frame:frame)
        title = ""
        isBordered = false
        name.lineBreakMode = .byTruncatingMiddle
        rounds.alignment = .right
        arrow.image = symbol("chevron.right", 10)
        arrow.contentTintColor = .caption
        for v in [name, stage, rounds, summary, arrow] as [NSView] { addSubview(v) }
    }
    required init?(coder: NSCoder) { fatalError("No nib") }

    override func hitTest(_ point:NSPoint) -> NSView? {
        super.hitTest(point) == nil ? nil : self
    }

    func update(_ report: QuotaReport) {
        let p = report.progress
        guard report.project != previousRoot || p != previousProgress else { return }
        previousRoot = report.project
        previousProgress = p
        isHidden = report.project.isEmpty
        isEnabled = !isHidden
        let fallback = (report.project as NSString).lastPathComponent
        name.stringValue = p.flatMap { $0.name.isEmpty ? nil : $0.name } ?? fallback
        stage.stringValue = p?.stage ?? ""
        stage.isHidden = p == nil
        switch p?.tone {
        case .active: accent = .systemBlue
        case .waiting: accent = .lowQuota
        case .blocked: accent = .criticalQuota
        case .done: accent = .healthy
        default: accent = .caption
        }
        fraction = p?.roundFraction
        rounds.isHidden = fraction == nil
        rounds.stringValue = ""
        fullSummary = ""
        shortSummary = ""
        if let p {
            if fraction != nil { rounds.stringValue = "\(p.done)/\(p.total) 回合" }
            fullSummary = p.detail.components(separatedBy:" · ").filter { $0 != rounds.stringValue }.joined(separator:" · ")
            var compact = [String]()
            if p.total == 0 && p.done > 0 { compact.append("\(p.done) 回合") }
            if p.working > 0 { compact.append("工作 \(p.working)") }
            if p.assistants > 0 { compact.append("助手 \(p.assistants)") }
            if p.waiting > 0 { compact.append("待处理 \(p.waiting)") }
            if p.approvals > 0 { compact.append("审批 \(p.approved)/\(p.approvals)") }
            if p.files > 0 { compact.append("写入 \(p.files) 个文件") }
            shortSummary = compact.joined(separator:" · ")
            if fullSummary.isEmpty { fullSummary = shortSummary }
        }
        let details = [name.stringValue, stage.stringValue, rounds.stringValue, fullSummary].filter { !$0.isEmpty }
        toolTip = isHidden ? nil : details.joined(separator:"\n") + "\n查看项目详情"
        setAccessibilityLabel((["查看项目详情"] + details).joined(separator:"，"))
        needsDisplay = true
        needsLayout = true
    }

    func height(short: Bool) -> CGFloat {
        if isHidden { return 0 }
        if stage.stringValue.isEmpty { return 30 }
        return 47 + (fraction == nil ? 0 : 9) + (short || fullSummary.isEmpty ? 0 : 18)
    }

    override func layout() {
        super.layout()
        let w = bounds.width
        name.frame = NSRect(x:8, y:4, width:max(0,w-34), height:19)
        arrow.frame = NSRect(x:w-20, y:7, width:12, height:13)
        let countWidth = fraction == nil ? 0 : min(w/2, ceil(rounds.attributedStringValue.size().width)+6)
        rounds.frame = NSRect(x:w-8-countWidth, y:25, width:countWidth, height:17)
        stage.frame = NSRect(x:19, y:24, width:max(0,w-30-countWidth), height:18)
        let room = max(0,w-16)
        let size = NSString(string:fullSummary).size(withAttributes:[.font:summary.font ?? NSFont.systemFont(ofSize:11)]).width
        let text = size+5 > room && !shortSummary.isEmpty ? shortSummary : fullSummary
        if summary.stringValue != text { summary.stringValue = text }
        summary.isHidden = bounds.height < height(short:false) || fullSummary.isEmpty
        summary.frame = NSRect(x:8,y:bounds.height-22,width:room,height:17)
        needsDisplay = true
    }

    override func draw(_ dirtyRect: NSRect) {
        NSColor.labelColor.withAlphaComponent(0.04).setFill()
        NSBezierPath(roundedRect:bounds, xRadius:8, yRadius:8).fill()
        super.draw(dirtyRect)
        guard !stage.stringValue.isEmpty else { return }
        accent.setFill()
        NSBezierPath(ovalIn:NSRect(x:10,y:30,width:6,height:6)).fill()
        guard let fraction, bounds.width > 20 else { return }
        var track = NSRect(x:10,y:46,width:bounds.width-20,height:4)
        NSColor.labelColor.withAlphaComponent(0.10).setFill()
        NSBezierPath(roundedRect:track,xRadius:2,yRadius:2).fill()
        if fraction > 0 {
            track.size.width = max(1,track.width * fraction)
            accent.setFill()
            NSBezierPath(roundedRect:track,xRadius:2,yRadius:2).fill()
        }
    }
}

/// All windows stay visible in the same scrolling list, including model-specific
/// Antigravity buckets. Narrow widths trim the middle of names, preserving the window.
@MainActor
private final class QuotaLine: NSView {
    let title = label(12)
    let time = label(10, .regular, .caption, digits: true)
    let value = label(12, .semibold, .labelColor, digits: true)
    let icon = NSImageView()
    var percent: Double?
    private var amount = false
    var reset = ""
    var separator = false
    override var isFlipped: Bool { true }

    init(source s: QuotaReport.Source, stamp: String, divider: Bool, noRoot: Bool) {
        super.init(frame: .zero)
        separator = divider
        let mark: String
        switch s.id {
        case "codex": mark = "terminal"; icon.contentTintColor = .labelColor
        case "cage": mark = "hexagon"; icon.contentTintColor = .systemOrange
        case "dsh": mark = "creditcard"; icon.contentTintColor = .systemBlue
        default: mark = "square.2.layers.3d"; icon.contentTintColor = .systemIndigo
        }
        icon.image = symbol(mark, 13)
        title.stringValue = s.title
        title.font = .systemFont(ofSize: 12.5, weight: .semibold)
        if let balance = s.balance {
            switch balance.status {
            case .missing: time.stringValue = "未设置密钥"
            case .idle: time.stringValue = "尚未查询"
            case .loading: time.stringValue = "查询中"
            case .error: time.stringValue = "查询失败"; time.textColor = .lowQuota
            case .ready:
                if s.stale { time.stringValue = "记录已过期" }
                else if s.lowBalance { time.stringValue = "余额不足"; time.textColor = .criticalQuota }
                else if balance.items.isEmpty { time.stringValue = "未上报" }
                else { time.stringValue = stamp.isEmpty ? "已更新" : stamp + " 更新" }
            }
            title.toolTip = s.detail
        }
        else if noRoot { time.stringValue = "未选项目" }
        else if let status = s.accountStatus { time.stringValue = status; time.textColor = .lowQuota }
        else if s.loading { time.stringValue = "检查中" }
        else if !s.online { time.stringValue = s.limits.isEmpty ? "离线" : "离线快照 · " + stamp }
        else if s.stale { time.stringValue = "记录已过期" }
        else if s.limits.isEmpty { time.stringValue = "未上报" }
        else if !stamp.isEmpty { time.stringValue = stamp + " 更新" }
        time.alignment = .right
        time.toolTip = s.detail
        for v in [icon, title, time] as [NSView] { addSubview(v) }
    }

    init(amount row: QuotaReport.Amount, source s: QuotaReport.Source, stamp: String) {
        super.init(frame:.zero)
        amount = true
        let heading = s.previousBalance ? "上次余额" : s.lowBalance ? "账户余额" : "可用余额"
        title.stringValue = heading + " · " + row.currency
        title.textColor = .caption
        value.stringValue = row.total
        value.alignment = .right
        value.textColor = s.previousBalance ? .caption : s.lowBalance ? .criticalQuota : .labelColor
        var lines = [title.stringValue + " " + row.total,
                     "充值余额 " + row.currency + " " + row.toppedUp,
                     "赠金余额 " + row.currency + " " + row.granted]
        if !stamp.isEmpty { lines.append("更新时间 " + stamp) }
        if !s.detail.isEmpty { lines.append(s.detail) }
        let hint = lines.joined(separator:"\n")
        for v in [title, value] { v.toolTip = hint; addSubview(v) }
    }

    init(limit row: QuotaReport.Limit, stamp: String) {
        super.init(frame:.zero)
        percent = row.remaining
        reset = stamp
        time.stringValue = stamp.isEmpty ? "" : stamp + " 重置"
        title.stringValue = row.name
        title.lineBreakMode = .byTruncatingMiddle
        title.textColor = .caption
        time.alignment = .right
        value.alignment = .right
        value.textColor = row.remaining <= 10 ? .criticalQuota : row.remaining <= 25 ? .lowQuota : .labelColor
        value.stringValue = percentText(row.remaining)
        let hint = row.name + " · 剩余 " + value.stringValue + (stamp.isEmpty ? " · 未报告重置时间" : " · " + stamp + " 重置")
        for v in [title, time, value] { v.toolTip = hint; addSubview(v) }
    }
    required init?(coder: NSCoder) { fatalError("No nib") }

    override func layout() {
        super.layout()
        let w = bounds.width
        let mini = w < QuotaSheet.narrow
        let pad: CGFloat = mini ? 12 : 16
        if amount {
            let room = max(0, w - 2*pad)
            let required = ceil(value.attributedStringValue.size().width) + 6
            let wrap = required + ceil(title.attributedStringValue.size().width) + 12 > room
            // Let a long amount use the side padding on its own line.
            let width = wrap ? min(w, max(room, required)) : required
            title.frame = NSRect(x:pad, y:0, width:wrap ? room : max(0, room-required-6), height:17)
            value.frame = NSRect(x:wrap ? floor((w-width)/2) : w-pad-required, y:wrap ? 15 : 0,
                                 width:width, height:18)
        } else if percent == nil {
            icon.frame = NSRect(x:pad, y:10, width:16, height:16)
            let right = min(106, ceil(time.attributedStringValue.size().width)+9)
            title.frame = NSRect(x:pad+20, y:9, width:max(0,w-pad*2-24-right), height:18)
            time.frame = NSRect(x:w-pad-right, y:11, width:right, height:16)
        } else {
            let numX = w - pad - 52
            let timeWidth: CGFloat = reset.isEmpty ? 0 : 101
            let timeX = (mini ? w - pad : numX) - timeWidth
            title.frame = NSRect(x:pad, y:0, width:max(0,(mini ? numX : timeX)-pad-4), height:17)
            time.frame = NSRect(x:timeX, y:mini ? 15 : 2, width:timeWidth, height:16)
            value.frame = NSRect(x:numX, y:0, width:52, height:17)
        }
        needsDisplay = true
    }

    override func draw(_ dirtyRect: NSRect) {
        let pad: CGFloat = bounds.width < QuotaSheet.narrow ? 12 : 16
        let length = bounds.width - 2*pad - (percent != nil && bounds.width < QuotaSheet.narrow && !reset.isEmpty ? 106 : 0)
        if separator {
            NSColor.separatorColor.withAlphaComponent(0.33).setFill()
            NSRect(x: pad, y:0, width:length, height:0.5).fill()
        }
        guard let left = percent, length > 0 else { return }
        let track = NSRect(x:pad, y:20, width:length, height:4)
        NSColor.labelColor.withAlphaComponent(0.09).setFill()
        NSBezierPath(roundedRect:track, xRadius:2, yRadius:2).fill()
        if left > 0 {
            (left <= 10 ? NSColor.systemRed : left <= 25 ? NSColor.systemOrange : NSColor.healthy).setFill()
            let fill = NSRect(x:pad, y:20, width:max(1,length * left / 100), height:4)
            NSBezierPath(roundedRect:fill, xRadius:2, yRadius:2).fill()
        }
    }
}

@MainActor
private final class QuotaList: NSView {
    override var isFlipped: Bool { true }
    private var sources = [QuotaReport.Source]()
    private var zone = ""
    private var inProject = false

    func update(_ report: QuotaReport) {
        let local = TimeZone.current.identifier
        let hasProject = !report.project.isEmpty
        guard report.sources != sources || zone != local || inProject != hasProject else { return }
        sources = report.sources
        inProject = hasProject
        zone = local
        subviews.forEach { $0.removeFromSuperview() }
        let date = DateFormatter()
        date.locale = Locale(identifier:"zh_CN")
        date.timeZone = .current
        date.dateFormat = "MM/dd HH:mm"
        for (n, s) in sources.enumerated() {
            let stamp = s.sampled.map { String(date.string(from: $0).suffix(5)) } ?? ""
            addSubview(QuotaLine(source: s, stamp: stamp, divider: n > 0, noRoot: !inProject))
            if let balance = s.balance {
                let updated = s.sampled?.formatted(date:.numeric, time:.standard) ?? ""
                for row in balance.items { addSubview(QuotaLine(amount:row, source:s, stamp:updated)) }
            }
            for limit in s.limits {
                let reset = limit.reset.map { date.string(from:$0) } ?? ""
                addSubview(QuotaLine(limit:limit, stamp:reset))
            }
        }
    }

    func fit(width: CGFloat) {
        var y: CGFloat = 0
        for case let line as QuotaLine in subviews {
            let height: CGFloat = line.percent == nil ? 36 : 35
            line.frame = NSRect(x:0, y:y, width:width, height:height)
            y += height
        }
        let size = NSSize(width:width, height:y)
        if frame.size != size { setFrameSize(size) }
    }
}

@MainActor
private final class QuotaBackdrop: NSView {
    override var mouseDownCanMoveWindow: Bool { true }
    override func draw(_ dirtyRect:NSRect) {
        let dark = effectiveAppearance.bestMatch(from:[.aqua,.darkAqua]) == .darkAqua
        let color = dark ? NSColor(srgbRed:0.125,green:0.12,blue:0.13,alpha:0.86)
                         : NSColor(srgbRed:1,green:0.99,blue:0.98,alpha:0.94)
        color.setFill()
        bounds.fill()
    }
}

@MainActor
final class QuotaSheet: NSVisualEffectView {
    private let backdrop = QuotaBackdrop()
    static let narrow: CGFloat = 290
    override var isFlipped: Bool { true }
    override var mouseDownCanMoveWindow: Bool { true }
    private let scroll = NSScrollView()
    private let list = QuotaList()
    private let header = label(13, .semibold)
    private let badge = NSImageView()
    private let progress = ProjectButton(frame:.zero)
    var project: NSButton { progress }
    private let total = label(13, .semibold, .labelColor, digits:true)
    private let usage = label(11, .regular, .caption)
    private let context = label(11, .medium, .caption)
    private let top = QuotaSeparator(), bottom = QuotaSeparator()
    let close = tool("xmark", "关闭悬浮窗")
    let refresh = tool("arrow.clockwise", "刷新额度与连接")
    let details = tool("arrow.up.forward.square", "在主窗口查看账号额度")
    let compact = tool("arrow.down.right.and.arrow.up.left", "切换紧凑模式")
    let pin = tool("pin.fill", "取消置顶")

    static func preferredHeight(for report: QuotaReport) -> CGFloat {
        let rows = report.sources.reduce(0) {
            $0 + 36 + 35 * $1.limits.count + 36 * ($1.balance?.items.count ?? 0)
        }
        let overview = report.project.isEmpty ? 0 : report.progress == nil ? 36 : 80
        return CGFloat(min(640, max(318, 102 + overview + rows)))
    }

    var pinned = true {
        didSet {
            let title = pinned ? "取消置顶" : "悬浮窗置顶"
            pin.image = symbol(pinned ? "pin.fill" : "pin", 12, title)
            pin.toolTip = title
            pin.contentTintColor = pinned ? .systemOrange : .caption
        }
    }

    override init(frame: NSRect) {
        super.init(frame:frame)
        material = .popover
        blendingMode = .behindWindow
        state = .active
        badge.image = symbol("chart.pie.fill", 15)
        badge.contentTintColor = .systemOrange
        header.stringValue = "剩余额度"
        usage.stringValue = "全组 Token"
        total.alignment = .right
        scroll.drawsBackground = false
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = true
        scroll.scrollerStyle = .overlay
        scroll.documentView = list
        for v in [backdrop, badge, header, progress, refresh, details, compact, pin, close, scroll, top, bottom,
                  total, usage, context] as [NSView] { addSubview(v) }
    }
    required init?(coder: NSCoder) { fatalError("No nib") }

    override func hitTest(_ point:NSPoint) -> NSView? {
        let hit = super.hitTest(point)
        if hit === badge || hit === header { return self }
        return hit
    }

    func update(_ r: QuotaReport, resetScroll: Bool) {
        list.update(r)
        refresh.isEnabled = r.canRefresh
        if r.project.isEmpty {
            refresh.toolTip = r.canRefresh ? "刷新 DeepSeek 账户余额" :
                r.sources.contains(where:{ $0.balance != nil }) ? "正在查询余额" : "请先打开工作间"
        } else {
            refresh.toolTip = r.canRefresh ? "刷新额度与连接" : "正在检查额度与连接"
        }
        header.stringValue = r.progress == nil ? "剩余额度" : "进度与额度"
        progress.update(r)
        total.stringValue = r.reporting == 0 ? "未上报" : numberText(r.tokens)
        total.toolTip = "全组累计 Token · \(r.reporting)/\(r.members) 位成员有记录，含已接入会话的历史"
        usage.toolTip = total.toolTip
        if let highest = r.contexts.first {
            let p = highest.percent
            context.stringValue = (highest.live ? "本轮上下文 " : "上次上下文 ") + percentText(p) + " · " + highest.name
            context.textColor = p >= 90 ? .criticalQuota : p >= 75 ? .lowQuota : .caption
            context.toolTip = r.contexts.map {
                let stamp = $0.sampled?.formatted(date:.numeric, time:.shortened) ?? ""
                return "\($0.name) · \($0.live ? "本轮" : "上次") \(numberText($0.used)) / \(numberText($0.size)) Token · \(percentText($0.percent)) \(stamp)"
            }.joined(separator:"\n")
        } else {
            context.stringValue = "上下文比例暂未上报"
            context.textColor = .caption
            context.toolTip = nil
        }
        needsLayout = true
        if resetScroll { list.scroll(.zero) }
    }

    override func layout() {
        super.layout()
        backdrop.frame = bounds
        let w = bounds.width, h = bounds.height
        let mini = w < Self.narrow
        let pad: CGFloat = mini ? 12 : 16
        let short = h < 256
        let toolbar: CGFloat = mini || short ? 35 : 40
        let overview = progress.height(short:short)
        let head = toolbar + overview + (overview == 0 ? 0 : 6)
        let foot: CGFloat = short ? 43 : mini ? 53 : 61
        let buttons: CGFloat = mini ? 24 : 28
        let tools = [close,pin,compact,details,refresh]
        let titleX = mini ? pad : pad+22
        let titleWidth = max(0, w-pad-buttons*CGFloat(tools.count)-titleX)
        let offset = round((toolbar-24)/2)
        badge.isHidden = mini
        badge.frame = NSRect(x:pad, y:offset+3, width:17, height:17)
        header.frame = NSRect(x:titleX, y:offset+2, width:titleWidth, height:19)
        progress.frame = NSRect(x:pad-8, y:toolbar, width:w-2*pad+16, height:overview)
        for (i, b) in tools.enumerated() {
            b.frame = NSRect(x:w - pad + 5 - CGFloat(i+1)*buttons, y:offset, width:buttons-1, height:24)
        }
        let hint = mini ? "展开悬浮窗" : "切换紧凑模式"
        if compact.toolTip != hint || compact.image == nil {
            compact.toolTip = hint
            compact.image = symbol(mini ? "arrow.up.left.and.arrow.down.right" : "arrow.down.right.and.arrow.up.left", 12, hint)
        }
        top.frame = NSRect(x:0, y:head-1, width:w, height:1)
        scroll.frame = NSRect(x:0, y:head, width:w, height:max(0,h-head-foot))
        list.fit(width:scroll.contentSize.width)
        let y = h - foot
        bottom.frame = NSRect(x:0, y:y, width:w, height:1)
        usage.frame = NSRect(x:pad, y:y+(short ? 4 : 9), width:75, height:17)
        total.frame = NSRect(x:pad+75, y:y+(short ? 2 : 7), width:w-pad*2-75, height:19)
        context.frame = NSRect(x:pad, y:y+(short ? 22 : mini ? 28 : 31), width:w-pad*2, height:18)
    }
}

