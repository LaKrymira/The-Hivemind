using System.Diagnostics;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace Hivemind;

internal sealed partial class MainWindow
{
    private static string Str(JsonNode? node, string key) =>
        node?[key] is JsonValue v && v.TryGetValue<string>(out var value) ? value : "";

    private static bool Flag(JsonNode? node, string key) =>
        node?[key] is JsonValue v && v.TryGetValue<bool>(out var value) && value;

    private void Notice(string text) => Post(new { type = "notice", text, error = true });

    private void SaveDisplay()
    {
        try { display.Save(stateFile); }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        { Notice("窗口偏好未能保存，请检查本机数据目录权限。"); }
    }

    private void EngineMessage(string line)
    {
        if (closing || failed) return;
        try
        {
            if (JsonNode.Parse(line) is not JsonObject packet) return;
            switch (Str(packet, "type"))
            {
                case "engine":
                    started = Flag(packet, "ready");
                    StartWork();
                    return;
                case "watch":
                    root = Str(packet, "path");
                    if (!DesktopState.SafeLocalPath(root)) { Fail("工作间路径无效。"); return; }
                    Text = "The Hivemind  ·  " + Path.GetFileName(root);
                    display.Recent = display.Recent.Prepend(root).Distinct(StringComparer.OrdinalIgnoreCase).Take(7).ToArray();
                    SaveDisplay();
                    StartWatch();
                    return;
                case "fatal": Fail(Str(packet, "text")); return;
                case "showDownload":
                    var package = Str(packet, "name");
                    if (System.Text.RegularExpressions.Regex.IsMatch(package,
                        @"\AThe-Hivemind-[0-9]+\.[0-9]+\.[0-9]+-win-x64(?:-framework-dependent)?\.zip\z"))
                    {
                        var folder = Path.Combine(dataDir, "downloads");
                        if (Directory.Exists(folder) && (File.GetAttributes(folder) & FileAttributes.ReparsePoint) == 0)
                            RevealUnder(folder, Path.Combine(folder, package));
                    }
                    return;
                case "showBook":
                    if (Str(packet, "root") == root)
                    {
                        var file = Str(packet, "path");
                        var parent = Path.GetDirectoryName(file);
                        if (parent != null && Path.GetDirectoryName(parent) == Path.Combine(dataDir, "handbooks") &&
                            file.EndsWith(".md", StringComparison.OrdinalIgnoreCase))
                            RevealUnder(Path.Combine(dataDir, "handbooks"), file);
                    }
                    return;
                case "inbox":
                    if (!ContainsFocus) Text = "● The Hivemind  ·  " + Path.GetFileName(root);
                    return;
                case "state":
                    busy = Flag(packet, "busy") || Flag(packet, "configuring");
                    preferences = packet["preferences"] as JsonObject ?? new();
                    quota.UpdateReport(packet);
                    packet["recent"] = JsonSerializer.SerializeToNode(display.Recent);
                    packet["fsPending"] = watchPending;
                    SetAppearance(packet);
                    startup.Visible = false;
                    break;
            }
            Post(packet);
        }
        catch (JsonException) { Fail("后台引擎返回了无法读取的消息。"); }
        catch (Exception ex) when (ex is ArgumentException or InvalidOperationException or IOException)
        { Notice("无法完成工作间操作，请重新打开文件夹。"); }
    }

    private void StartWatch()
    {
        watchPending = true;
        watcher.Start(root);
    }

    private void WatchMessage(object packet)
    {
        var message = JsonSerializer.SerializeToNode(packet) as JsonObject;
        if (message is null) return;
        Ui(() =>
        {
            if (Str(message, "root") != root) return;
            if (Str(message, "action") == "watching") watchPending = false;
            engine.Send(message);
        });
    }

    private void SetAppearance(JsonObject obj)
    {
        obj["theme"] = display.Theme;
        obj["pinned"] = TopMost;
        obj["quotaVisible"] = quota.Visible;
        obj["metricsMode"] = display.MetricsMode;
        obj["metricsContent"] = display.MetricsContent;
    }

    private void Appearance()
    {
        if (closing) return;
        var msg = new JsonObject { ["type"] = "appearance" };
        SetAppearance(msg);
        Post(msg);
    }

    private void HandleWebMessage(string text)
    {
        try
        {
            if (JsonNode.Parse(text) is not JsonObject p) return;
            var action = Str(p, "action");
            if (action == "ready")
            {
                pageReady = true;
                StartWork();
                return;
            }
            if (!pageReady || !started || failed) return;
            switch (action)
            {
                case "hotkey": Hotkey(Str(p, "key")); break;
                case "choose": PickDirectory(Flag(p, "clone"), Flag(p, "create")); break;
                case "recent":
                    string path = Str(p, "path");
                    if (display.Recent.Contains(path) && !busy)
                        engine.Send(new { action = "open", path });
                    break;
                case "reveal":
                    var relative = Str(p, "path");
                    if (root.Length != 0 && !Path.IsPathRooted(relative) && !relative.Contains(':'))
                        RevealUnder(root, Path.GetFullPath(relative.Length == 0 ? "." : relative, root));
                    break;
                case "activated":
                    if (ContainsFocus && Str(p, "root") == root) ActivateEngine(false);
                    break;
                case "checkUpdate":
                case "downloadUpdate":
                case "cancelDownload":
                case "revealDownload":
                    engine.Send(new { action });
                    break;
                case "setAutoUpdate":
                case "setAutoDownload":
                    if (p["enabled"] is JsonValue value && value.TryGetValue<bool>(out var enabled))
                        engine.Send(new { action, enabled });
                    break;
                case "retryWatch":
                    if (root.Length > 0 && Str(p, "root") == root && !watchPending)
                    {
                        StartWatch();
                        StartWork();
                    }
                    break;
                case "toggleQuota": ToggleQuota(); break;
                case "pin": display.Pinned = TopMost = !TopMost; SaveDisplay(); Appearance(); break;
                case "theme":
                    string choice = Str(p, "value");
                    if (choice is "light" or "dark" or "system")
                    { display.Theme = choice; SaveDisplay(); Appearance(); }
                    break;
                case "metricsBar":
                    string mode = Str(p, "mode"), content = Str(p, "content");
                    if (mode is "open" or "compact" or "hidden" && content is "usage" or "quota" or "all")
                    {
                        display.MetricsMode = mode; display.MetricsContent = content;
                        SaveDisplay(); Appearance();
                    }
                    break;
                case "copy":
                    var copy = Str(p, "text");
                    if (copy.Length > 0) Clipboard.SetText(copy);
                    break;
                case "provideCredential": PromptCredential(Str(p, "provider")); break;
                default:
                    // Paths, raw credentials and lifecycle events always come from the native host.
                    if (Commands.Contains(action) && !engine.TrySendWebCommand(text))
                        Post(new { type = "notice", error = true, request = action, token = Str(p, "token"),
                                   text = "消息过大或格式无效，请减少图片或文字后重试。" });
                    break;
            }
        }
        catch (Exception ex) when (ex is JsonException or ArgumentException or InvalidOperationException or IOException or
            UnauthorizedAccessException or System.Runtime.InteropServices.ExternalException)
        { Notice("未能完成该操作，请检查文件和访问权限。"); }
    }

    private void OpenRelease()
    {
        if (!pageReady || !started || failed || closing) return;
        try
        {
            Process.Start(new ProcessStartInfo(ReleaseUrl) { UseShellExecute = true })?.Dispose();
        }
        catch (Exception ex) when (ex is System.ComponentModel.Win32Exception or InvalidOperationException or NotSupportedException)
        { Notice("无法打开发行页，请检查默认浏览器设置。"); }
    }

    private void Hotkey(string key)
    {
        if (Flag(preferences, "needsSetup")) return;
        switch (key)
        {
            case "o": PickDirectory(false); break;
            case "n": Post(new { type = "addBee" }); break;
            case ",": Post(new { type = "openPreferences" }); break;
            case "quota": ToggleQuota(); break;
            case "+": case "=": case "0": case "-":
                Post(new { type = "zoomBoard", value = key == "0" ? "reset" : key == "-" ? "out" : "in" });
                break;
        }
    }

    private void ToggleQuota()
    {
        if (quota.Visible) quota.Hide();
        else
        {
            var area = Screen.FromControl(this).WorkingArea;
            quota.Location = new Point(Math.Max(area.Left, Math.Min(Right - quota.Width - 16, area.Right - quota.Width)),
                Math.Max(area.Top, Math.Min(Top + 60, area.Bottom - quota.Height)));
            quota.Show();
        }
        Appearance();
    }

    private void PickDirectory(bool clone, bool create = false)
    {
        if (busy || Flag(preferences, "needsSetup")) { Notice("请先完成接入设置和当前任务。"); return; }
        var source = root;
        using var chooser = new FolderBrowserDialog
        {
            UseDescriptionForTitle = true,
            ShowNewFolderButton = true,
            Description = clone ? "沿用蜂群 · 选择新文件夹，成员从只读新会话开始"
                : create ? "新建工作间 · 点“新建文件夹”并命名，已有工作间保留原配置"
                : "打开已有项目文件夹",
            InitialDirectory = (create || clone) && source.Length > 0 ? Path.GetDirectoryName(source) ?? source : source
        };
        if (chooser.ShowDialog(this) != DialogResult.OK) return;
        var path = chooser.SelectedPath;
        if (!DesktopState.SafeLocalPath(path)) { Notice("请选取本机磁盘中的具体项目目录。"); return; }
        engine.Send(new { action = "open", path, copyFrom = clone && source.Length > 0 ? source : null });
    }

    private void RevealUnder(string folder, string target)
    {
        if (!DesktopState.SafeLocalPath(folder) || !DesktopState.SafeLocalPath(target)) return;
        var rel = Path.GetRelativePath(folder, target);
        if (Path.IsPathRooted(rel)) return;
        var full = folder;
        foreach (var part in rel.Split(Path.DirectorySeparatorChar))
        {
            if (part == ".") continue;
            if (part is "" or ".." || part.EndsWith(' ') || part.EndsWith('.')) return;
            full = Path.Combine(full, part);
            if (!File.Exists(full) && !Directory.Exists(full)) { full = Path.GetDirectoryName(full)!; break; }
            if ((File.GetAttributes(full) & FileAttributes.ReparsePoint) != 0) return;
        }
        if (!Directory.Exists(folder) || (File.GetAttributes(folder) & FileAttributes.ReparsePoint) != 0) return;
        var psi = new ProcessStartInfo(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows), "explorer.exe"))
            { UseShellExecute = false };
        if (!Directory.Exists(full)) psi.ArgumentList.Add("/select,");
        psi.ArgumentList.Add(full);
        Process.Start(psi)?.Dispose();
    }

    private void PromptCredential(string provider)
    {
        if (provider is not ("local" or "dsh")) return;
        var config = preferences[provider];
        var dest = provider == "local" ? Str(config, "baseURL") : Str(preferences, "dshPath");
        if (busy || !Flag(config, "enabled") || dest.Length == 0)
        { Notice("请先结束任务，保存设置并检查来源是否可用。"); return; }
        var secret = CredentialDialog.Read(this, provider, dest, Flag(preferences["credentials"], provider));
        if (secret is not null)
            engine.Send(new { action = "updateCredential", provider, destination = dest, value = secret });
    }
}
