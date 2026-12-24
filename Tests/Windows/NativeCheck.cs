// Included only in the separate HiveIntegration build. No test endpoint in the app.
using System.Diagnostics;
using System.Text.Json;
using Microsoft.Web.WebView2.Core;

namespace Hivemind;

internal static class NativeCheck
{
    private static readonly string Report = Environment.GetEnvironmentVariable("HIVE_TEST_REPORT")
        ?? throw new InvalidOperationException("Specify a disposable report path.");

    internal static void Log(string stage) => File.AppendAllText(Report, stage + Environment.NewLine);

    internal static int Run()
    {
        var work = Directory.CreateTempSubdirectory("Hivemind-").FullName;
        var home = Path.Combine(work, "本机 数据");
        var folder = Directory.CreateDirectory(Path.Combine(work, "项目 空格")).FullName;
        bool ok = false;
        using var window = new MainWindow(home, folder);
        window.Shown += async (_, _) =>
        {
            try
            {
                await window.CheckAsync(folder, Path.ChangeExtension(Report, "png"));
                ok = true;
            }
            catch (Exception ex)
            {
                Log($"FAIL {ex.GetType().Name} ({ex.HResult:X8})");
            }
            finally { window.Close(); }
        };
        Application.Run(window);
        if (!ok) return 1;
        Log("PASS released window and engine");
        return 0;
    }
}

internal sealed partial class MainWindow
{
    // Synchronize assertions with rendered UI state only. The host receives
    // filesystem events directly from Windows and does no background polling.
    private async Task UntilAsync(string description, string expression)
    {
        NativeCheck.Log("Checking " + description);
        var timer = Stopwatch.StartNew();
        while (timer.Elapsed < TimeSpan.FromSeconds(25))
        {
            if (failed || closing)
            {
                NativeCheck.Log("Startup failed before " + description);
                throw new InvalidOperationException();
            }
            if (pageReady && web.CoreWebView2 is { } core &&
                await core.ExecuteScriptAsync("Boolean(" + expression + ")") == "true")
            {
                NativeCheck.Log("PASS " + description);
                return;
            }
            await Task.Delay(100);
        }
        NativeCheck.Log($"UI ready {pageReady}, engine ready {started}, workspace {root.Length > 0}, watching {!watchPending}");
        throw new TimeoutException();
    }

    internal async Task CheckAsync(string folder, string image)
    {
        await UntilAsync("first launch with no sources or pairing",
            "window.__HIVEMIND_WINDOWS__ && ui.dialog==='sources' && !S.relay && !S.bees.length && " +
            "document.querySelector('[data-source=cage]')?.disabled && $('sourceSave').disabled");
        var core = web.CoreWebView2!;
        Task<string> Run(string code) => core.ExecuteScriptAsync(code);
        await Run("document.querySelector('[data-src-row=local]').click(); $('sourceSave').click()");
        await UntilAsync("four members, local folder, native watcher",
            "S.fs && !S.fsPending && S.root && S.bees.length===4 && S.bees.every(x=>x.provider==='local')");
        if (!StringComparer.OrdinalIgnoreCase.Equals(root, folder)) throw new IOException();
        await UntilAsync("local provider preferences", "ui.dialog==='preferences' && $('prefLocalModel')");
        await Run("""
            (()=>{const f=$('prefLocalModel');f.value='offline-fixture';
              for(const n of ['input','change'])f.dispatchEvent(new Event(n,{bubbles:true}));
              document.querySelector('[data-pref-act=save]').click()})()
            """);
        await UntilAsync("save model without making a call",
            "!ui.dialog && S.preferences.local.model==='offline-fixture' && S.providers.local.available");
        await Run("post('metricsBar',{mode:'compact',content:'usage'});post('toggleQuota')");
        await UntilAsync("floating usage window", "S.metricsMode==='compact' && S.quotaVisible");
        if (!quota.Visible) throw new InvalidOperationException();
        await Run("post('toggleQuota'); post('hotkey',{key:'n'})");
        await UntilAsync("add member accelerator", "ui.dialog==='edit' && $('session').disabled && !S.quotaVisible");
        await Run("dismiss();post('metricsBar',{mode:'open',content:'all'})");
        // Only a synthetic value. A web document cannot submit a raw API key.
        await Run("""
            post('updateCredential',{provider:'local', destination:S.preferences.local.baseURL, value:'fixture-only'})
            """);
        var file = Path.Combine(folder, "文件 测试.md");
        await File.WriteAllTextAsync(Path.Combine(folder, ".env"), "ignored");
        await File.WriteAllTextAsync(file, "offline preview");
        await UntilAsync("native create event and credential boundary",
            "S.files.some(x=>x.path==='文件 测试.md') && !S.files.some(x=>x.path==='.env') && !S.preferences.credentials.local");
        await Run("post('preview',{path:'文件 测试.md'})");
        await UntilAsync("UTF-8 preview", "ui.dialog==='preview' && $('modalContent').textContent.includes('offline preview')");
        await Run("dismiss()");
        var renamed = Path.Combine(folder, "已更名.md");
        File.Move(file, renamed);
        await UntilAsync("native rename", "S.files.some(x=>x.path==='已更名.md')");
        File.Delete(renamed);
        await UntilAsync("native deletion", "S.files.some(x=>x.path==='已更名.md' && ['删除','已移除'].includes(x.kind))");
        if (!File.Exists(stateFile) || DesktopState.Load(stateFile).Recent.FirstOrDefault() != root)
            throw new InvalidDataException();
        await Run("if(typeof taskActions!=='undefined')taskActions.fit(); $('toast').hidden=true");
        await Task.Delay(350);
        using var png = File.Create(image);
        await core.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png, png);
        if (png.Length < 8192) throw new InvalidDataException();
        NativeCheck.Log("PASS WebView2 preview and desktop settings");
    }
}
