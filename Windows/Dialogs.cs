using System.Text.Json.Nodes;

namespace Hivemind;

internal static class CredentialDialog
{
    internal static string? Read(IWin32Window owner, string provider, string destination, bool canRemove)
    {
        using var dialog = new Form
        {
            Text = provider == "dsh" ? "DeepSeek API 密钥" : "本地服务密钥",
            AutoScaleMode = AutoScaleMode.Dpi, ClientSize = new Size(500, 230),
            FormBorderStyle = FormBorderStyle.FixedDialog, ShowInTaskbar = false, ShowIcon = false,
            MaximizeBox = false, MinimizeBox = false, StartPosition = FormStartPosition.CenterParent
        };
        var entry = new TextBox
        {
            Left = 20, Top = 119, Width = 460, PlaceholderText = "输入密钥", UseSystemPasswordChar = true,
            MaxLength = 1024, TabIndex = 0
        };
        var save = new Button { Text = "本次使用", Bounds = new(364, 176, 116, 34), DialogResult = DialogResult.OK,
                                Enabled = false, TabIndex = 1 };
        var cancel = new Button { Text = "取消", Bounds = new(252, 176, 104, 34), DialogResult = DialogResult.Cancel, TabIndex = 2 };
        var clear = new Button { Text = "移除密钥", Bounds = new(20, 176, 104, 34), DialogResult = DialogResult.Retry,
                                 Visible = canRemove, TabIndex = 3 };
        dialog.Controls.AddRange([
            new Label { Text = "请确认你信任下方地址或程序。密钥只在本次启动期间有效。", Bounds = new(20, 15, 465, 30) },
            new TextBox { Text = destination, ReadOnly = true, Multiline = true, ScrollBars = ScrollBars.Vertical,
                          Bounds = new(20, 47, 460, 58), TabStop = false },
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
    public event Action? RefreshRequested;
    private readonly ListView report = new()
    {
        Dock = DockStyle.Fill, View = View.Details, HeaderStyle = ColumnHeaderStyle.Nonclickable,
        FullRowSelect = true, BorderStyle = BorderStyle.None, ShowItemToolTips = true, MultiSelect = false
    };
    private readonly Label total = new() { AutoSize = true, Padding = new Padding(4, 6, 2, 0) };
    private static readonly Dictionary<string, string> Titles = new()
    {
        ["codex"] = "Codex", ["gravity"] = "Antigravity", ["dsh"] = "DeepSeek Harness", ["local"] = "本地模型"
    };
    private List<(string Name, string Value, string Detail)>? previous;
    private static double? Number(JsonNode? node) =>
        node is JsonValue v && v.TryGetValue<double>(out var n) && double.IsFinite(n) && n >= 0 ? n : null;

    public QuotaWindow()
    {
        Text = "The Hivemind  ·  额度与上下文";
        FormBorderStyle = FormBorderStyle.SizableToolWindow;
        StartPosition = FormStartPosition.Manual;
        TopMost = true;
        ShowInTaskbar = false;
        AutoScaleMode = AutoScaleMode.Dpi;
        ClientSize = new Size(428, 318);
        MinimumSize = new Size(386, 180);
        var buttons = new FlowLayoutPanel { Dock = DockStyle.Bottom, Height = 44, Padding = new Padding(5, 2, 5, 3) };
        var refresh = new Button { Text = "刷新", AutoSize = true };
        var details = new Button { Text = "用量详情", AutoSize = true };
        refresh.Click += (_, _) => RefreshRequested?.Invoke();
        details.Click += (_, _) => ShowDetails?.Invoke();
        report.DoubleClick += (_, _) => ShowDetails?.Invoke();
        buttons.Controls.AddRange([refresh, details, total]);
        report.Columns.Add("来源 / 成员", 166);
        report.Columns.Add("额度剩余 / 上下文", 225);
        report.Resize += (_, _) => report.Columns[1].Width = Math.Max(120, report.ClientSize.Width - report.Columns[0].Width - 6);
        Controls.Add(report);
        Controls.Add(buttons);
        FormClosing += (_, e) => { if (e.CloseReason == CloseReason.UserClosing) { e.Cancel = true; Hide(); } };
    }

    public void UpdateReport(JsonObject state)
    {
        // Retain only the numbers and short labels needed by the floating panel.
        var rows = new List<(string Name, string Value, string Detail)>();
        var now = DateTimeOffset.UtcNow;
        foreach (var key in state["preferences"]?["sources"]?.AsArray() ?? new JsonArray())
        {
            var name = key?.ToString() ?? "";
            if (!Titles.TryGetValue(name, out var label)) continue;
            var provider = state["providers"]?[name];
            int before = rows.Count;
            bool stale = Number(provider?["limitAt"]) is double at && at < now.ToUnixTimeMilliseconds() - 900_000;
            if (!stale && provider?["limits"] is JsonArray limits)
            {
                foreach (var limit in limits)
                {
                    if (Number(limit?["percent"]) is not double used || used > 100) continue;
                    var reset = Number(limit?["reset"]);
                    if (reset is > 0 && reset < now.ToUnixTimeSeconds()) continue;
                    var when = reset is > 0 and < 253402300799
                        ? " · " + DateTimeOffset.FromUnixTimeSeconds((long)reset.Value).ToLocalTime().ToString("MM-dd HH:mm") + " 重置" : "";
                    rows.Add((label, $"{limit?["name"]}  {100 - used:0.#}%", when.TrimStart(' ', '·')));
                }
            }
            if (rows.Count == before) rows.Add((label, stale ? "已过期" : "未上报额度", ""));
        }
        double tokens = 0;
        int reporters = 0;
        foreach (var bee in state["bees"]?.AsArray() ?? new JsonArray())
        {
            if (bee?["sourceDisabled"]?.GetValue<bool>() == true) continue;
            var usage = bee?["usage"];
            if (Number(usage?["total"]) is double count) { tokens += count; reporters++; }
            string value = "未上报";
            if (Number(usage?["context"]) is double used)
            {
                value = Number(usage?["window"]) is double size && size > 0
                    ? $"{used:N0} / {size:N0}  ({used / size:P0})" : $"{used:N0}";
                value = (bee?["contextLive"]?.GetValue<bool>() == true ? "当前 " : "上次 ") + value;
            }
            rows.Add((bee?["name"]?.ToString() ?? "", value, "上下文 Token"));
        }
        if (rows.Count == 0) rows.Add(("暂无数据", "请选择接入来源", ""));
        total.Text = reporters > 0 ? $"{tokens:N0} Token" : "Token 未上报";
        if (previous?.SequenceEqual(rows) == true) return;
        previous = rows;
        report.BeginUpdate();
        try
        {
            report.Items.Clear();
            foreach (var r in rows)
                report.Items.Add(new ListViewItem(new[] { r.Name, r.Value }) { ToolTipText = r.Detail });
        }
        finally { report.EndUpdate(); }
    }
}
