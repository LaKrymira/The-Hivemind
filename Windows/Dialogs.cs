using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using QuotaRow = (string Name, string Value, string Detail);

namespace Hivemind;

internal static class CredentialDialog
{
    internal static string? Read(IWin32Window owner, string provider, string destination, bool canRemove)
    {
        bool deepSeek = provider == "dsh";
        int extra = deepSeek ? 24 : 0;
        string notice = deepSeek
            ? "密钥仅在本次启动期间有效。请确认你信任下方程序。\r\n工作台还会使用此密钥直接向 api.deepseek.com 查询账户余额。"
            : "请确认你信任下方地址或程序。密钥只在本次启动期间有效。";
        using var dialog = new Form
        {
            Text = deepSeek ? "DeepSeek API 密钥" : "本地服务密钥",
            AutoScaleMode = AutoScaleMode.Dpi, ClientSize = new Size(500, 230 + extra),
            FormBorderStyle = FormBorderStyle.FixedDialog, ShowInTaskbar = false, ShowIcon = false,
            MaximizeBox = false, MinimizeBox = false, StartPosition = FormStartPosition.CenterParent
        };
        var entry = new TextBox
        {
            Left = 20, Top = 119 + extra, Width = 460, PlaceholderText = "输入密钥", UseSystemPasswordChar = true,
            MaxLength = 1024, TabIndex = 0
        };
        var save = new Button { Text = "本次使用", Bounds = new(364, 176 + extra, 116, 34), DialogResult = DialogResult.OK,
                                Enabled = false, TabIndex = 1 };
        var cancel = new Button { Text = "取消", Bounds = new(252, 176 + extra, 104, 34), DialogResult = DialogResult.Cancel, TabIndex = 2 };
        var clear = new Button { Text = "移除密钥", Bounds = new(20, 176 + extra, 104, 34), DialogResult = DialogResult.Retry,
                                 Visible = canRemove, TabIndex = 3 };
        dialog.Controls.AddRange([
            new Label { Text = notice, Bounds = new(20, 15, 465, 30 + extra) },
            new TextBox { Text = destination, ReadOnly = true, Multiline = true, ScrollBars = ScrollBars.Vertical,
                          Bounds = new(20, 47 + extra, 460, 58), TabStop = false },
            entry, save, cancel, clear
        ]);
        dialog.AcceptButton = save;
        dialog.CancelButton = cancel;
        dialog.Shown += (_, _) => entry.Focus();
        entry.TextChanged += (_, _) => save.Enabled = !string.IsNullOrWhiteSpace(entry.Text);
        try
        {
            return dialog.ShowDialog(owner) switch
            {
                DialogResult.OK when entry.Text.Trim().Length > 0 => entry.Text.Trim(),
                DialogResult.Retry when canRemove => "",
                _ => null
            };
        }
        finally { entry.Clear(); }
    }
}

internal sealed class QuotaWindow : Form
{
    public event Action? ShowDetails;
    public event Action? ShowProject;
    public event Action? RefreshRequested;
    private readonly ProjectButton project = new();
    private readonly ToolTip hints = new() { ShowAlways = true, AutoPopDelay = 14000 };
    private readonly ListView report = new()
    {
        Dock = DockStyle.Fill, View = View.Details, HeaderStyle = ColumnHeaderStyle.Nonclickable,
        FullRowSelect = true, BorderStyle = BorderStyle.None, ShowItemToolTips = true, MultiSelect = false
    };
    private readonly Label total = new() { AutoEllipsis = true, Height = 30, TextAlign = ContentAlignment.MiddleRight };
    private static readonly Dictionary<string, string> Titles = new()
    {
        ["codex"] = "Codex", ["gravity"] = "Antigravity", ["dsh"] = "DeepSeek Harness", ["local"] = "本地模型"
    };
    private readonly Button refresh = new() { Text = "刷新", AutoSize = true };
    private readonly System.Windows.Forms.Timer expiry = new();
    private sealed record Source(List<(QuotaRow Row, long Until)> Values, List<QuotaRow> Expired);
    private readonly List<Source> sources = [];
    private readonly List<QuotaRow> contexts = [];
    private List<QuotaRow>? previous;
    private static double? Number(JsonNode? node) =>
        node is JsonValue v && v.TryGetValue<double>(out var n) && double.IsFinite(n) && n >= 0 ? n : null;

    private static long Timestamp(JsonNode? node) =>
        node is JsonValue v && v.TryGetValue<long>(out var ms) && ms is > 0 and <= 253402300799999 ? ms : 0;

    private static long Deadline(JsonObject? record, string until, string sampled)
    {
        long expiry = Timestamp(record?[until]);
        long at = Timestamp(record?[sampled]);
        return expiry > 0 || at == 0 ? expiry : at + 900_000;
    }

    private static string LabelText(JsonNode? value) =>
        value is JsonValue v && v.TryGetValue<string>(out var text)
            ? text.Replace('\r', ' ').Replace('\n', ' ').Trim() : "";

    // A single native button retains keyboard activation and accessibility even
    // when space is tight. The gauge counts rounds only. A full bar can still be
    // waiting for a decision or blocked, so never derive a stage from the count.
    internal sealed class ProjectButton : Button
    {
        private string stage = "", tone = "", rounds = "", activity = "", evidence = "";
        private bool hover, down;
        internal double? Fraction { get; private set; }
        private int Px(int value) => LogicalToDeviceUnits(value);

        internal ProjectButton()
        {
            Dock = DockStyle.Top;
            Name = "projectProgress";
            Cursor = Cursors.Hand;
            FlatStyle = FlatStyle.Flat;
            FlatAppearance.BorderSize = 0;
            UseMnemonic = false;
            TabIndex = 0;
            Visible = false;
            SetStyle(ControlStyles.UserPaint | ControlStyles.ResizeRedraw |
                     ControlStyles.OptimizedDoubleBuffer | ControlStyles.AllPaintingInWmPaint, true);
        }

        internal void UpdateProject(JsonObject state, ToolTip hints)
        {
            string root = LabelText(state["root"]);
            var p = state["projectProgress"] as JsonObject;
            int Count(string key) => p?[key] is JsonValue n && n.TryGetValue<int>(out int value) && value > 0 ? value : 0;
            string name = LabelText(p?["name"]);
            if (name.Length == 0) name = Path.GetFileName(Path.TrimEndingDirectorySeparator(root));
            if (root.Length == 0)
            {
                Visible = false;
                Text = stage = tone = rounds = activity = evidence = "";
                AccessibleName = AccessibleDescription = "";
                Fraction = null;
                hints.SetToolTip(this, "");
                return;
            }
            int done = Count("done"), total = Count("total");
            int working = Count("working"), waiting = Count("waiting"), assistants = Count("assistants");
            int approved = Count("approved"), approvals = Count("approvals"), files = Count("files");
            string status = LabelText(p?["stage"]), color = LabelText(p?["tone"]);
            if (status.Length == 0) status = "进度未上报";
            double? ratio = total > 0 && done <= total ? (double)done / total : null;
            string label = ratio.HasValue ? $"回合 {done}/{total}" : done > 0 ? $"已完成 {done} 回合" : "";
            var live = new List<string>();
            var facts = new List<string>();
            if (working > 0) live.Add($"{working} 工作中");
            if (waiting > 0) live.Add($"{waiting} 待处理");
            if (assistants > 0) facts.Add($"{assistants} 助手运行中");
            if (approvals > 0 && approved <= approvals) facts.Add($"审批 {approved}/{approvals}");
            if (files > 0) facts.Add($"已写入 {files} 个文件");
            string active = string.Join("  ·  ", live), extra = string.Join("  ·  ", facts);
            string detail = LabelText(p?["detail"]);
            if (label.Length + active.Length + extra.Length == 0) active = detail;
            if (detail.Length == 0)
                detail = string.Join(" · ", new[] { label, active, extra }.Where(s => s.Length > 0));
            string description = detail.Length == 0 ? status : status + "\r\n" + detail;
            if (Text == name && stage == status && tone == color && rounds == label &&
                activity == active && evidence == extra && AccessibleDescription == description) return;
            Text = name;
            (stage, tone, rounds, activity, evidence, Fraction) = (status, color, label, active, extra, ratio);
            AccessibleName = "在主窗口查看项目 " + name;
            AccessibleDescription = description;
            hints.SetToolTip(this, name + "\r\n" + description + "\r\n在主窗口查看任务");
            Height = Px(42 + (rounds.Length + activity.Length > 0 ? 24 : 0) + (evidence.Length > 0 ? 23 : 0));
            Visible = true;
            Invalidate();
        }

        protected override void OnMouseEnter(EventArgs e) { hover = true; Invalidate(); base.OnMouseEnter(e); }
        protected override void OnMouseLeave(EventArgs e) { hover = false; Invalidate(); base.OnMouseLeave(e); }
        protected override void OnMouseDown(MouseEventArgs e) { down = e.Button == MouseButtons.Left; Invalidate(); base.OnMouseDown(e); }
        protected override void OnMouseUp(MouseEventArgs e) { down = false; Invalidate(); base.OnMouseUp(e); }
        protected override void OnMouseCaptureChanged(EventArgs e) { down = false; Invalidate(); base.OnMouseCaptureChanged(e); }

        protected override void OnPaint(PaintEventArgs e)
        {
            var g = e.Graphics;
            bool contrast = SystemInformation.HighContrast;
            Color ink = contrast ? SystemColors.WindowText : Color.FromArgb(43, 41, 41);
            Color muted = contrast ? ink : Color.FromArgb(98, 92, 84);
            Color accent = contrast ? SystemColors.Highlight : tone switch
            {
                "active" or "done" => Color.FromArgb(8, 120, 88),
                "blocked" => Color.FromArgb(171, 54, 44),
                "waiting" => Color.FromArgb(139, 83, 11),
                _ => muted
            };
            var paper = contrast ? SystemColors.Window : Color.FromArgb(250, 248, 244);
            Color Tint(int weight) => Color.FromArgb(
                (paper.R * (100 - weight) + accent.R * weight) / 100,
                (paper.G * (100 - weight) + accent.G * weight) / 100,
                (paper.B * (100 - weight) + accent.B * weight) / 100);
            g.Clear(hover && !contrast ? Tint(down ? 12 : 5) : paper);
            g.SmoothingMode = System.Drawing.Drawing2D.SmoothingMode.AntiAlias;
            using var heading = new Font(Font, FontStyle.Bold);
            const TextFormatFlags flags = TextFormatFlags.NoPadding | TextFormatFlags.SingleLine |
                TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix;
            int pad = Px(12), gap = Px(8), right = Width - pad, row = Px(24);
            int Measure(string s) => TextRenderer.MeasureText(g, s, Font, new Size(4096, row),
                TextFormatFlags.NoPadding | TextFormatFlags.SingleLine | TextFormatFlags.NoPrefix).Width;
            void Draw(string s, int x, int y, int w, Color color, Font? font = null)
            {
                if (w > 0 && s.Length > 0)
                    TextRenderer.DrawText(g, s, font ?? Font, new Rectangle(x, y, w, row), color, flags);
            }
            void Capsule(int x, int y, int width, int height, Color color)
            {
                if (width <= 0) return;
                int end = Math.Min(width, height);
                using var brush = new SolidBrush(color);
                g.FillEllipse(brush, x, y, end, height);
                g.FillRectangle(brush, x + end / 2, y, width - end, height);
                g.FillEllipse(brush, x + width - end, y, end, height);
            }
            int badge = Math.Min(Width * 2 / 5, Measure(stage) + 2 * gap);
            int start = right - Px(16) - badge;
            Draw(Text, pad, Px(9), start - gap - pad, ink, heading);
            Capsule(start, Px(10), badge, Px(22), contrast ? accent : Tint(10));
            Draw(stage, start + gap, Px(9), badge - 2 * gap, contrast ? SystemColors.HighlightText : accent);
            using var arrow = new Pen(muted, Px(2));
            g.DrawLines(arrow, new Point[] { new(right - Px(5), Px(17)), new(right - Px(1), Px(21)),
                                             new(right - Px(5), Px(25)) });
            int y = Px(35);
            if (rounds.Length + activity.Length > 0)
            {
                int available = right - pad;
                int label = rounds.Length == 0 ? 0 : Math.Min(Measure(rounds) + gap, available / 2);
                int tail = Math.Min(Measure(activity), Math.Max(0, available - label - (Fraction.HasValue ? Px(46) : 0)));
                Draw(rounds, pad, y, label, ink);
                Draw(activity, Fraction.HasValue ? right - tail : pad + label, y, tail, muted);
                if (Fraction is double progress)
                {
                    int length = available - label - tail - (tail == 0 ? 0 : gap);
                    int top = y + Px(10);
                    Capsule(pad + label, top, length, Px(5), contrast ? SystemColors.GrayText : Color.FromArgb(228, 224, 216));
                    Capsule(pad + label, top, (int)Math.Round(length * progress), Px(5), accent);
                }
                y += row;
            }
            Draw(evidence, pad, y, right - pad, muted);
            if (Focused && ShowFocusCues) ControlPaint.DrawFocusRectangle(g, Rectangle.Inflate(ClientRectangle, -3, -3));
        }
    }

    private static string? Money(JsonNode? node)
    {
        if (node is not JsonValue v || !v.TryGetValue<string>(out var text) || text.Length > 26 ||
            !Regex.IsMatch(text, @"\A-?(?:0|[1-9][0-9]{0,11})(?:\.[0-9]{2,12})?\z")) return null;
        return text.Contains('.') ? text : text + ".00";
    }

    private static List<QuotaRow> BalanceRows(JsonObject? balance, bool stale)
    {
        string? status = balance?["status"]?.ToString();
        string detail = balance?["detail"]?.ToString() ?? "";
        long sampled = Timestamp(balance?["sampledAt"]);
        var stamp = sampled == 0 ? "" : DateTimeOffset.FromUnixTimeMilliseconds(sampled).ToLocalTime().ToString("yyyy-MM-dd HH:mm:ss");
        bool previous = status != "ready" || stale;
        bool low = !previous && balance?["available"] is JsonValue flag && flag.TryGetValue<bool>(out var available) && !available;
        var rows = new List<QuotaRow>();
        if (status is ("ready" or "loading" or "error") && balance?["items"] is JsonArray items)
        {
            foreach (var item in items.OfType<JsonObject>())
            {
                string? currency = item["currency"]?.ToString();
                if (currency is not ("CNY" or "USD") || Money(item["total"]) is not string amount ||
                    Money(item["toppedUp"]) is not string paid || Money(item["granted"]) is not string gift) continue;
                var name = (previous ? "上次余额" : low ? "账户余额" : "可用余额") + " · " + currency;
                var hint = $"{name} {amount}\r\n充值余额 {currency} {paid}\r\n赠金余额 {currency} {gift}";
                if (stamp.Length > 0) hint += "\r\n更新时间 " + stamp;
                if (detail.Length > 0) hint += "\r\n" + detail;
                rows.Add((name, amount, hint));
            }
        }
        var label = status switch
        {
            "missing" => "未设置密钥",
            "loading" => "查询中",
            "error" => "查询失败",
            "ready" when stale => "记录已过期",
            "ready" when low => "余额不足",
            "ready" when rows.Count == 0 => "未上报",
            "ready" => stamp.Length == 0 ? "已更新" : stamp[^8..] + " 更新",
            _ => "尚未查询"
        };
        rows.Insert(0, (Titles["dsh"], label, detail));
        return rows;
    }

    public QuotaWindow()
    {
        SuspendLayout();
        Text = "The Hivemind  ·  项目进度与额度";
        FormBorderStyle = FormBorderStyle.SizableToolWindow;
        StartPosition = FormStartPosition.Manual;
        TopMost = true;
        ShowInTaskbar = false;
        AutoScaleDimensions = new SizeF(96, 96);
        AutoScaleMode = AutoScaleMode.Dpi;
        ClientSize = new Size(386, 342);
        MinimumSize = new Size(310, 254);
        var buttons = new FlowLayoutPanel
        {
            Dock = DockStyle.Bottom, Height = 44, Padding = new Padding(5, 2, 8, 3), WrapContents = false
        };
        expiry.Tick += (_, _) => CheckExpiry();
        VisibleChanged += (_, _) => { if (Visible) CheckExpiry(); };
        var details = new Button { Text = "用量详情", AutoSize = true };
        refresh.Click += (_, _) => RefreshRequested?.Invoke();
        details.Click += (_, _) => ShowDetails?.Invoke();
        project.Click += (_, _) => ShowProject?.Invoke();
        report.DoubleClick += (_, _) => ShowDetails?.Invoke();
        buttons.Controls.AddRange([refresh, details, total]);
        buttons.Layout += (_, _) =>
        {
            int available = buttons.ClientSize.Width - buttons.Padding.Horizontal - refresh.Width -
                details.Width - refresh.Margin.Horizontal - details.Margin.Horizontal - total.Margin.Horizontal;
            total.Width = Math.Max(0, available);
        };
        report.Columns.Add("来源 / 成员", 148);
        report.Columns.Add("剩余额度 / 余额 / 上下文", 227);
        report.TabIndex = 1;
        buttons.TabIndex = 2;
        report.ClientSizeChanged += (_, _) =>
        {
            int width = Math.Max(0, report.ClientSize.Width - LogicalToDeviceUnits(5));
            int first = Math.Min(LogicalToDeviceUnits(166), width * 41 / 100);
            if (report.Columns[0].Width != first) report.Columns[0].Width = first;
            if (report.Columns[1].Width != width - first) report.Columns[1].Width = width - first;
        };
        Controls.Add(report);
        Controls.Add(project);
        Controls.Add(buttons);
        FormClosing += (_, e) => { if (e.CloseReason == CloseReason.UserClosing) { e.Cancel = true; Hide(); } };
        ResumeLayout();
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing) { expiry.Dispose(); hints.Dispose(); }
        base.Dispose(disposing);
    }

    // A single one-shot deadline covers provider freshness, individual resets and
    // DeepSeek balances. Never refresh an account from the timer or on wake.
    internal void CheckExpiry()
    {
        expiry.Stop();
        long now = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds(), next = long.MaxValue;
        var rows = new List<QuotaRow>();
        foreach (var source in sources)
        {
            int start = rows.Count;
            foreach (var (row, until) in source.Values)
            {
                if (until > 0 && until <= now) continue;
                if (until > 0) next = Math.Min(next, until);
                rows.Add(row);
            }
            if (rows.Count == start) rows.AddRange(source.Expired);
        }
        rows.AddRange(contexts);
        if (rows.Count == 0) rows.Add(("暂无数据", "请选择接入来源", ""));
        Present(rows);
        if (next == long.MaxValue) return;
        expiry.Interval = (int)Math.Min(int.MaxValue, next - now + 20);
        expiry.Start();
    }

    public void UpdateReport(JsonObject state)
    {
        // Retain only the numbers and short labels needed by the floating panel.
        project.UpdateProject(state, hints);
        sources.Clear();
        contexts.Clear();
        bool canRefresh = LabelText(state["root"]).Length > 0;
        var selected = (state["preferences"] as JsonObject)?["sources"] as JsonArray;
        var providers = state["providers"] as JsonObject;
        foreach (var key in selected ?? new JsonArray())
        {
            var name = key?.ToString() ?? "";
            if (!Titles.TryGetValue(name, out var label)) continue;
            var provider = providers?[name] as JsonObject;
            if (name == "dsh")
            {
                var balance = provider?["balance"] as JsonObject;
                var status = balance?["status"]?.ToString();
                canRefresh = status != "loading";
                long until = status == "ready" ? Deadline(balance, "expiresAt", "sampledAt") : 0;
                sources.Add(new(BalanceRows(balance, false).Select(row => (row, until)).ToList(),
                                until > 0 ? BalanceRows(balance, true) : []));
                continue;
            }
            var values = new List<(QuotaRow Row, long Until)>();
            long expires = Deadline(provider, "limitUntil", "limitAt");
            if (provider?["limits"] is JsonArray limits)
            {
                foreach (var limit in limits.OfType<JsonObject>())
                {
                    if (Number(limit["percent"]) is not double used || used > 100) continue;
                    // The engine supplies reset in seconds, including fractional seconds.
                    var seconds = Number(limit["reset"]);
                    long reset = seconds is > 0 and < 253402300799 ? (long)Math.Ceiling(seconds.Value * 1000) : 0;
                    long until = reset == 0 ? expires : expires == 0 ? reset : Math.Min(reset, expires);
                    string when = reset == 0 ? "" :
                        DateTimeOffset.FromUnixTimeMilliseconds(reset).ToLocalTime().ToString("MM-dd HH:mm") + " 重置";
                    string title = LabelText(limit["name"]);
                    values.Add(((label, $"{title}  {100 - used:0.#}%".TrimStart(), when), until));
                }
            }
            sources.Add(new(values, [(label, values.Count > 0 ? "已过期" : "未上报额度", "")]));
        }
        double tokens = 0;
        int reporters = 0;
        foreach (var bee in (state["bees"] as JsonArray ?? new JsonArray()).OfType<JsonObject>())
        {
            if (bee["sourceDisabled"]?.GetValue<bool>() == true) continue;
            var usage = bee["usage"] as JsonObject;
            if (Number(usage?["total"]) is double count) { tokens += count; reporters++; }
            string value = "未上报";
            if (Number(usage?["context"]) is double used)
            {
                value = Number(usage?["window"]) is double size && size > 0
                    ? $"{used:N0} / {size:N0}  ({used / size:P0})" : $"{used:N0}";
                value = (bee["contextLive"]?.GetValue<bool>() == true ? "当前 " : "上次 ") + value;
            }
            contexts.Add((LabelText(bee["name"]), value, "上下文 Token"));
        }
        total.Text = reporters > 0 ? $"{tokens:N0} Token" : "Token 未上报";
        refresh.Enabled = canRefresh;
        CheckExpiry();
    }

    private void Present(List<QuotaRow> rows)
    {
        if (previous?.SequenceEqual(rows) == true) return;
        previous = rows;
        report.BeginUpdate();
        try
        {
            report.Items.Clear();
            foreach (var r in rows)
            {
                string summary = r.Name + "  " + r.Value;
                string hint = r.Detail.Length == 0 ? summary :
                    r.Detail.StartsWith(r.Name + " ", StringComparison.Ordinal) ? r.Detail : summary + "\r\n" + r.Detail;
                report.Items.Add(new ListViewItem(new[] { r.Name, r.Value }) { ToolTipText = hint });
            }
        }
        finally { report.EndUpdate(); }
    }
}
