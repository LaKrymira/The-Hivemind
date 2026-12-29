using System.Diagnostics;
using System.Text.Encodings.Web;
using System.Text.Json;
using System.Text.Json.Nodes;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;
using Microsoft.Win32;

namespace Hivemind;

internal sealed partial class MainWindow : Form
{
    internal const string UiHost = "hivemind.invalid";
    internal const string UiUrl = "https://" + UiHost + "/index.html";
    private const string ReleaseUrl = "https://github.com/LaKrymira/The-Hivemind/releases/latest";
    private readonly WebView2 web = new() { Dock = DockStyle.Fill, DefaultBackgroundColor = Color.FromArgb(250, 248, 244) };
    private readonly string dataDir;
    private readonly string? initialFolder;
    private readonly string stateFile;
    private readonly DesktopState display;
    private readonly EngineBridge engine;
    private readonly WorkspaceWatcher watcher;
    private readonly QuotaWindow quota = new();
    private readonly Label startup = new()
    {
        Text = "正在打开 The Hivemind…", TextAlign = ContentAlignment.MiddleCenter,
        AutoSize = false, Dock = DockStyle.Fill, BackColor = Color.FromArgb(250, 248, 244)
    };

    private bool pageReady, started, launched, busy, watchPending, closing, canClose, failed;
    private bool formActive, suspended, updateForeground, lowPower;
    private string root = "";
    private JsonObject preferences = new();
    private static readonly JsonSerializerOptions Json = new() { Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping };
    private static readonly HashSet<string> Commands = new(StringComparer.Ordinal)
    {
        "setSources", "promote", "savePreferences", "testPreferences", "testConnections", "discover", "preview",
        "edit", "remove", "preset", "trust", "approve", "send", "pause", "stop", "returnBatch", "clear",
        "resumeMail", "layout", "handbook", "saveBook", "revealBook", "supervisorSkill", "historyPreview", "trimHistory"
    };

    // Only the packaged, top-level page receives a bridge. No application object
    // or filesystem path is exposed to web content as a native host object.
    private const string Bootstrap = """
        (() => {
          if (window !== window.top || location.href !== 'https://hivemind.invalid/index.html') return;
          const send = msg => {
            // WebMessageReceived has no browser-verified user gesture. Route
            // this one action through NewWindowRequested for IsUserInitiated.
            if (msg.action === 'openRelease') {
              if (navigator.userActivation.isActive) window.open('/open-release', '_blank');
              return;
            }
            window.chrome.webview.postMessage(msg);
          };
          Object.defineProperty(window, '__HIVEMIND_WINDOWS__', {value: true});
          Object.defineProperty(window, 'webkit', {value: {messageHandlers: {swarm: {postMessage: send}}}});
          window.chrome.webview.addEventListener('message', e => {
            const p = e.data;
            if (p.type === 'motion') window.setMotionEnvironment?.(p);
            else window.receive?.(p);
          });
          document.addEventListener('keydown', e => {
            if (!e.isTrusted || e.isComposing || !e.ctrlKey || e.altKey || e.metaKey) return;
            let key = e.key.toLowerCase();
            if (key === 'u' && e.shiftKey) key = 'quota';
            if (!['o', 'n', ',', 'quota', '0', '-', '+', '='].includes(key)) return;
            e.preventDefault();
            e.stopImmediatePropagation();
            if (!e.repeat || ['-', '+', '='].includes(key)) send({action:'hotkey', key});
          }, true);
        })();
        """;

    public MainWindow(string home, string? initial)
    {
        dataDir = Path.GetFullPath(home);
        if ((Directory.CreateDirectory(dataDir).Attributes & FileAttributes.ReparsePoint) != 0)
            throw new IOException("请选择独立的本机数据目录。");
        stateFile = Path.Combine(dataDir, "desktop.json");
        display = DesktopState.Load(stateFile);
        initialFolder = initial;
        engine = new EngineBridge(line => Ui(() => EngineMessage(line)), text => Ui(() => Fail(text)));
        watcher = new WorkspaceWatcher(WatchMessage);
        AutoScaleMode = AutoScaleMode.Dpi;
        Text = "The Hivemind";
        StartPosition = FormStartPosition.CenterScreen;
        MinimumSize = new Size(800, 618);
        ClientSize = new Size(1220, 790);
        TopMost = display.Pinned;
        Icon = System.Drawing.Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        Controls.Add(web);
        Controls.Add(startup);
        startup.BringToFront();
        Shown += async (_, _) => await StartAsync();
        Activated += (_, _) => { formActive = true; Motion(); ActivateEngine(false); };
        Deactivate += (_, _) => { formActive = false; Motion(); };
        Resize += (_, _) => Motion();
        VisibleChanged += (_, _) => SyncUpdateForeground();
        quota.VisibleChanged += (_, _) => Appearance();
        void FocusWorkspace()
        {
            if (WindowState == FormWindowState.Minimized) WindowState = FormWindowState.Normal;
            Activate();
            web.Focus();
        }
        quota.ShowDetails += () => { FocusWorkspace(); Post(new { type = "showQuota" }); };
        quota.ShowProject += () => { FocusWorkspace(); Post(new { type = "showProject" }); };
        quota.RefreshRequested += () =>
        {
            if (root.Length > 0) engine.Send(new { action = "discover", root });
            else if (preferences["sources"] is JsonArray sources && sources.Any(s => s?.ToString() == "dsh"))
                engine.Send(new { action = "discover", root = "", provider = "dsh" });
        };
        FormClosing += CloseAsync;
        SystemEvents.PowerModeChanged += PowerChanged;
    }

    private void Ui(Action task)
    {
        if (IsDisposed || !IsHandleCreated || closing) return;
        try { BeginInvoke(() => { if (!closing && !IsDisposed) task(); }); }
        catch (InvalidOperationException) when (closing || IsDisposed || !IsHandleCreated) { }
    }

    private async Task StartAsync()
    {
        try
        {
            var dir = AppContext.BaseDirectory;
            var exe = Path.Combine(dir, "Python", "python.exe");
            var main = Path.Combine(dir, "Engine", "main.py");
            var html = Path.Combine(dir, "Web", "index.html");
            if (!File.Exists(exe) || !File.Exists(main) || !File.Exists(html))
            {
                Fail("找不到完整的运行文件。请解压整个 Windows 压缩包后再启动。");
                return;
            }
            var env = await CoreWebView2Environment.CreateAsync(null, Path.Combine(dataDir, "WebView2"));
            if (closing) return;
            await web.EnsureCoreWebView2Async(env);
            if (closing) return;
            var core = web.CoreWebView2;
            core.Settings.AreDefaultContextMenusEnabled = false;
            core.Settings.AreDevToolsEnabled = false;
            core.Settings.AreHostObjectsAllowed = false;
            core.Settings.AreBrowserAcceleratorKeysEnabled = false;
            core.Settings.IsZoomControlEnabled = false;
            core.Settings.IsPinchZoomEnabled = false;
            core.Settings.IsSwipeNavigationEnabled = false;
            core.Settings.IsGeneralAutofillEnabled = false;
            core.Settings.IsPasswordAutosaveEnabled = false;
            core.Settings.IsStatusBarEnabled = false;
            // Deliver dropped files to the page's image input. Navigations (including
            // file URLs), downloads, permissions and native host objects stay blocked.
            web.AllowExternalDrop = true;
            core.SetVirtualHostNameToFolderMapping(UiHost, Path.GetDirectoryName(html)!,
                CoreWebView2HostResourceAccessKind.Deny);
            core.NavigationStarting += (_, e) => { if (e.Uri != UiUrl || e.IsRedirected) e.Cancel = true; };
            core.FrameNavigationStarting += (_, e) => e.Cancel = true;
            core.NavigationCompleted += (_, e) => { if (!e.IsSuccess && !closing && !pageReady) Fail("无法载入本地界面。"); };
            core.NewWindowRequested += (_, e) =>
            {
                e.Handled = true;
                if (e.IsUserInitiated && e.Uri == "https://" + UiHost + "/open-release")
                    Ui(OpenRelease);
            };
            core.DownloadStarting += (_, e) => e.Cancel = true;
            core.PermissionRequested += (_, e) => e.State = CoreWebView2PermissionState.Deny;
            core.ProcessFailed += (_, e) =>
            {
                if (e.ProcessFailedKind is CoreWebView2ProcessFailedKind.BrowserProcessExited
                    or CoreWebView2ProcessFailedKind.RenderProcessExited)
                    Ui(() => Fail("界面进程已关闭，请重新启动 The Hivemind。"));
            };
            core.WebMessageReceived += (_, e) =>
            {
                if (e.Source != UiUrl || closing || failed) return;
                var body = e.WebMessageAsJson;
                // A native modal dialog must never re-enter a WebView2 callback.
                if (body.Length <= 2_000_000) Ui(() => HandleWebMessage(body));
            };
            await core.AddScriptToExecuteOnDocumentCreatedAsync(Bootstrap);
            if (closing) return;
            engine.Start(exe, main, dataDir);
            core.Navigate(UiUrl);
        }
        catch (WebView2RuntimeNotFoundException)
        {
            Fail("需要 Microsoft Edge WebView2 运行时。安装 Evergreen Runtime 后请重新打开。");
            var download = new LinkLabel { AutoSize = true, Text = "前往微软官方下载页", Parent = startup };
            download.LinkClicked += (_, _) => Process.Start(new ProcessStartInfo(
                "https://developer.microsoft.com/microsoft-edge/webview2/") { UseShellExecute = true });
            void Align() => download.Location = new Point((startup.Width - download.Width) / 2, startup.Height / 2 + 29);
            startup.Resize += (_, _) => Align();
            Align();
        }
        catch (Exception ex)
        {
            Fail("Windows 窗口无法启动。请检查 WebView2 运行时和数据目录。" + $" ({ex.HResult:X8})");
        }
    }

    private void Fail(string message)
    {
        if (closing || failed) return;
        failed = true;
        SyncUpdateForeground();
        startup.Text = message;
        startup.Visible = true;
        startup.BringToFront();
    }

    private void Post(object message)
    {
        if (closing || failed || !pageReady || web.CoreWebView2 is null) return;
        web.CoreWebView2.PostWebMessageAsJson(JsonSerializer.Serialize(message, Json));
    }

    private void StartWork()
    {
        if (!pageReady || !started || closing || failed) return;
        var appVersion = typeof(MainWindow).Assembly.GetName().Version!.ToString(3);
        updateForeground = IsUpdateForeground;
        lowPower = OnBattery;
#if HIVE_TESTS
        engine.Send(new { action = "ready", appVersion, updateForeground, lowPower, updatesOffline = true });
#else
        engine.Send(new { action = "ready", appVersion, updateForeground, lowPower });
#endif
        Motion();
        if (launched) return;
        launched = true;
        var first = initialFolder ?? display.Recent.FirstOrDefault();
        if (DesktopState.SafeLocalPath(first) && Directory.Exists(first))
            engine.Send(new { action = "open", path = first });
    }

    // The form remains active when keyboard focus moves into its WebView2 child.
    private bool IsUpdateForeground => formActive && Visible && WindowState != FormWindowState.Minimized &&
                                       !suspended && !failed;

    private static bool OnBattery => SystemInformation.PowerStatus.PowerLineStatus == PowerLineStatus.Offline;

    private void SyncUpdateForeground()
    {
        if (!launched || closing) return;
        var battery = OnBattery;
        if (updateForeground == IsUpdateForeground && lowPower == battery) return;
        updateForeground = IsUpdateForeground;
        lowPower = battery;
        engine.Send(new { action = "updateForeground", active = updateForeground, lowPower });
    }

    private void Motion()
    {
        if (!pageReady) return;
        SyncUpdateForeground();
        bool active = ContainsFocus && Visible && WindowState != FormWindowState.Minimized;
        Post(new { type = "motion", active, lowPower });
    }

    private void PowerChanged(object sender, PowerModeChangedEventArgs e) =>
        Ui(() =>
        {
            if (e.Mode == PowerModes.Suspend) suspended = true;
            if (e.Mode == PowerModes.Resume)
            {
                suspended = false;
                quota.CheckExpiry();
            }
            Motion();
            if (e.Mode == PowerModes.Resume) ActivateEngine(true);
        });

    private void ActivateEngine(bool wake)
    {
        if (!closing && !failed && started && launched)
            engine.Send(new { action = "activated", root, wake });
    }

    private async void CloseAsync(object? sender, FormClosingEventArgs e)
    {
        if (canClose) return;
        e.Cancel = true;
        if (closing) return;
        if (busy && e.CloseReason == CloseReason.UserClosing &&
            MessageBox.Show(this, "仍有任务在运行。退出会停止派工和本机等待，已写入的文件会保留。继续退出吗？",
                "The Hivemind", MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2)
                != DialogResult.Yes) return;
        closing = true;
        SystemEvents.PowerModeChanged -= PowerChanged;
        quota.Dispose();
        watcher.Dispose();
        await Task.Yield();
        try { await engine.DisposeAsync(); }
        finally { canClose = true; Close(); }
    }
}
