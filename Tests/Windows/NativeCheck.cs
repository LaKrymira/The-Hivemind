// Included only in the separate HiveIntegration build. No test endpoint in the app.
using System.Diagnostics;
using System.Text.Json;
using System.Text.Json.Nodes;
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
    private async Task CheckImagePipeAsync()
    {
        var script = Path.Combine(dataDir, "image-pipe.py");
        await File.WriteAllTextAsync(script, """
            import json, sys
            first = sys.stdin.buffer.readline()
            assert len(first) <= 2000000
            command = json.loads(first)
            assert command["images"][0]["data"] == "+/" * 800000
            assert command["text"] == "汉" * 12000
            assert json.loads(sys.stdin.buffer.readline())["action"] == "ready"
            assert json.loads(sys.stdin.buffer.readline())["action"] == "shutdown"
            print('{"ok":true}')
            """);
        var reply = new TaskCompletionSource<string>(TaskCreationOptions.RunContinuationsAsynchronously);
        await using var probe = new EngineBridge(line => reply.TrySetResult(line), error => reply.TrySetException(new IOException(error)));
        probe.Start(Path.Combine(AppContext.BaseDirectory, "Python", "python.exe"), script, dataDir);
        var image = string.Concat(Enumerable.Repeat("+/", 800_000));
        string Packet(int count) => JsonSerializer.Serialize(new
        {
            action = "send", text = new string('汉', count), images = new[] { new { mime = "image/png", data = image } }
        }, Json);
        if (!probe.TrySendWebCommand(Packet(12_000)) || probe.TrySendWebCommand(Packet(150_000)) ||
            probe.TrySendWebCommand("{}\n{}"))
            throw new InvalidDataException("Image UTF-8 envelope");
        probe.Send(new { action = "ready" });
        await probe.DisposeAsync().AsTask().WaitAsync(TimeSpan.FromSeconds(10));
        if (await reply.Task.WaitAsync(TimeSpan.FromSeconds(3)) != "{\"ok\":true}")
            throw new InvalidDataException("Image command order");
        NativeCheck.Log("PASS large image, UTF-8 limit, command order and shutdown");
    }

    private static async Task CheckConnectionToolsAsync(CoreWebView2 core)
    {
        // Capture requests inside this synchronous script. Synthetic desktop-only
        // actions must remain unavailable even when present in a restored snapshot.
        var result = await core.ExecuteScriptAsync("""
            (() => {
              const before=structuredClone(S), fixture=structuredClone(S), prompt=$('prompt'), draft=prompt.value;
              const bridge=window.webkit.messageHandlers.swarm, original=bridge.postMessage, sent=[];
              const q=s=>document.querySelector(s), top=$('repairConnections');
              const windowsOnly=()=>!q('#overlay :is([data-act="configure"],[data-act="copyJoin"],[data-act="attachSession"],[data-test-desktop],[data-undo-desktop],#testTab-cage)') &&
                !/Cage|桌面端|绑定桌面/.test($('modalContent').textContent);
              const expand=()=>{
                const guide=q('#modalContent .connectionHelp');
                if (!guide || guide.open || !guide.querySelector('summary .foldCue')) return false;
                guide.querySelector('summary').click();
                return guide.open && guide.textContent.includes('已就绪') && guide.textContent.includes('检查不会派工') &&
                  guide.querySelector('.whenOpen').getClientRects().length && windowsOnly();
              };
              bridge.postMessage=p=>sent.push(p);
              try {
                const actions=[{id:'bind',label:'绑定桌面'}];
                fixture.preferences.sources=['local','gravity','cage'];
                fixture.providers.gravity={available:true,actions,models:[],sessions:[],readonly:{available:false}};
                fixture.providers.cage={available:true,actions:[],models:[],sessions:[]};
                receive(fixture);
                if (!top?.closest('.bar') || top.disabled || !top.getClientRects().length ||
                    !top.textContent.includes('一键检查并修复')) return 'top button';
                prompt.value='仅用于离线检查的草稿'; prompt.dispatchEvent(new Event('input'));
                $('links').click();
                if (ui.dialog!=='links' || $('links').getAttribute('aria-expanded')!=='true' ||
                    !expand() || sent.length) return 'status guide';
                dismiss(); top.click();
                const request=sent[0];
                if (ui.dialog!=='connectionTest' || sent.length!==1 || request.action!=='testConnections' ||
                    request.repair!==true || !request.token || request.root!==before.root ||
                    Object.keys(request).sort().join()!=='action,repair,root,token' ||
                    !q('.modalFoot [data-act="repairLinks"]')?.disabled || !expand()) return 'repair request';
                receive({type:'connectionResult',root:request.root,token:request.token,repair:true,done:true,reports:[
                  {provider:'local',status:'ok',repair:{status:'ok'}},
                  {provider:'gravity',status:'ok',actions,repair:{status:'fixed',detail:'连接已恢复'}},
                  {provider:'cage',status:'fail',repair:{status:'manual'}}]});
                return windowsOnly() && q('.connectionHelp').open && !!q('#testResult .testRepair.fixed') &&
                  !q('.modalFoot [data-act="repairLinks"]').disabled && sent.length===1 && prompt.value==='仅用于离线检查的草稿';
              } finally {
                bridge.postMessage=original; dismiss(); prompt.value=draft; receive(before);
              }
            })()
            """);
        if (result != "true")
        {
            NativeCheck.Log("FAIL Windows connection controls " + result);
            throw new InvalidDataException("Windows connection controls");
        }
        NativeCheck.Log("PASS top-level repair, expandable guidance, retained draft and Windows-only controls");
    }

    private static void CheckProgress()
    {
        NativeCheck.Log("Checking native progress, approval boundaries and quota expiry");
        using var panel = new QuotaWindow();
        var project = panel.Controls.OfType<QuotaWindow.ProjectButton>().Single();
        var list = panel.Controls.OfType<ListView>().Single();
        var refresh = panel.Controls.OfType<FlowLayoutPanel>().Single().Controls.OfType<Button>().Single(b => b.Text == "刷新");
        int requests = 0, opened = 0;
        panel.RefreshRequested += () => requests++;
        panel.ShowProject += () => opened++;
        long now = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds();
        void Update(string stage, int done, int total, long until, int files = 0)
        {
            panel.UpdateReport(JsonSerializer.SerializeToNode(new
            {
                root = @"D:\fixture\示例", preferences = new { sources = new[] { "codex" } },
                projectProgress = new { name = "示例", stage, done, total, working = 2, waiting = 1,
                    assistants = 1, approvals = 2, approved = 1, files, tone = "active" },
                providers = new { codex = new { limitUntil = until, limits = new[] { new { name = "5 小时", percent = 25 } } } },
                bees = new[] { new { name = "Bee1", contextLive = false, usage = new { total = 901, context = 800, window = 1000 } } }
            })!.AsObject());
        }
        string Value(int n) => list.Items[n].SubItems[1].Text;
        Update("执行分工中", 2, 4, now + 60000);
        panel.Show();
        string detail = project.AccessibleDescription ?? "";
        if (!project.Visible || project.Text != "示例" || project.Fraction != 0.5 ||
            !detail.Contains("2/4") || !detail.Contains("1 待处理") || !detail.Contains("1 助手运行中") ||
            !detail.Contains("审批 1/2") || list.Items.Count != 2 || !Value(0).Contains("75%") ||
            !Value(1).Contains("上次") || !Value(1).Contains("800"))
            throw new InvalidDataException("Unexpected live snapshot");
        project.PerformClick();
        Update("已批准，待写入", 4, 4, now - 1);
        string pending = project.AccessibleDescription ?? "";
        if (opened != 1 || project.Fraction != 1 || !pending.Contains("待写入") || pending.Contains("已写入") ||
            Value(0) != "已过期" || requests != 0) throw new InvalidDataException("Premature publication or automatic lookup");
        panel.Hide();
        Update("正在规划", 0, 0, now + 60000);
        panel.Show();
        if (project.Fraction != null || requests != 0) throw new InvalidDataException("Guessed progress or request on open");
        refresh.PerformClick();
        Update("已写入项目", 4, 4, now + 60000, 2);
        if (requests != 1 || project.AccessibleDescription?.Contains("已写入 2 个文件") != true)
            throw new InvalidDataException("Manual refresh or file count");
        panel.UpdateReport(new JsonObject());
        if (project.Visible || project.Fraction != null || project.Text.Length != 0 || list.Items.Count != 1 ||
            Value(0) != "请选择接入来源") throw new InvalidDataException("Stale workspace");
        NativeCheck.Log("PASS native project progress, cached quota, manual refresh and workspace reset");
    }

    private static async Task CheckBalanceAsync()
    {
        // No bridge, screenshots or persistence for the account fixture.
        NativeCheck.Log("Checking native DeepSeek balance");
        using var panel = new QuotaWindow();
        var list = panel.Controls.OfType<ListView>().Single();
        var refresh = panel.Controls.OfType<FlowLayoutPanel>().Single().Controls.OfType<Button>().Single(b => b.Text == "刷新");
        int requests = 0;
        panel.RefreshRequested += () => requests++;
        void Update(string status, bool? available = true, long expiresAt = 0, string usd = "-0.000000000001")
        {
            var balance = new
            {
                status, available, detail = "离线测试", sampledAt = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() - 1000,
                expiresAt,
                items = new[]
                {
                    new { currency = "CNY", total = "50.30", toppedUp = "45.30", granted = "5.00" },
                    new { currency = "USD", total = usd, toppedUp = usd, granted = "0" }
                }
            };
            panel.UpdateReport(JsonSerializer.SerializeToNode(new
            {
                root = "", preferences = new { sources = new[] { "dsh" } },
                providers = new { dsh = new { available = false, limits = new[] { new { percent = 73 } }, balance } }
            })!.AsObject());
        }
        string Value(int n) => list.Items[n].SubItems[1].Text;
        Update("ready");
        if (!refresh.Enabled || list.Items.Count != 3 || list.Items[1].Text != "可用余额 · CNY" ||
            Value(1) != "50.30" || list.Items[2].Text != "可用余额 · USD" || Value(2) != "-0.000000000001" ||
            !list.Items[1].ToolTipText.Contains("充值余额 CNY 45.30") || !list.Items[1].ToolTipText.Contains("赠金余额 CNY 5.00") ||
            !list.Items[1].ToolTipText.Contains("更新时间") || !list.Items[2].ToolTipText.Contains("赠金余额 USD 0.00"))
            throw new InvalidDataException();
        Update("ready", false, usd: "-999999999999.123456789012");
        if (Value(0) != "余额不足" || Value(2) != "-999999999999.123456789012") throw new InvalidDataException();
        Update("error", null);
        if (Value(0) != "查询失败" || list.Items[1].Text != "上次余额 · CNY" || Value(1) != "50.30") throw new InvalidDataException();
        Update("loading");
        if (refresh.Enabled || Value(0) != "查询中" || list.Items[2].Text != "上次余额 · USD") throw new InvalidDataException();
        Update("missing", null);
        if (Value(0) != "未设置密钥" || list.Items.Count != 1) throw new InvalidDataException();
        Update("idle", null);
        if (Value(0) != "尚未查询" || list.Items.Count != 1) throw new InvalidDataException();
        Update("ready", expiresAt: DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() + 150);
        await Task.Delay(500);
        if (Value(0) != "记录已过期" || list.Items[1].Text != "上次余额 · CNY" || requests != 0)
            throw new InvalidDataException();
        NativeCheck.Log("PASS native DeepSeek balance, precision, status and local expiry");
    }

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
        if (!web.AllowExternalDrop || core.Settings.AreHostObjectsAllowed || core.Source != UiUrl)
            throw new InvalidDataException("Image drop or WebView2 isolation");
        await CheckImagePipeAsync();
        Task<string> Run(string code) => core.ExecuteScriptAsync(code);
        await UntilAsync("assembly version before setup",
            "!S.root && S.appUpdate?.current==='1.6.2' && S.appUpdate.automatic===true && !S.appUpdate.checkedAt");
        ActivateEngine(false);
        ActivateEngine(true);
        await Run("post('ready',{appVersion:'99.0.0'}); post('setAutoUpdate',{enabled:false})");
        await UntilAsync("trusted version and update toggle without a workspace",
            "!S.root && S.appUpdate.current==='1.6.2' && S.appUpdate.automatic===false");
        var updateFile = Path.Combine(dataDir, "updates.json");
        bool? SavedAutomatic() => JsonNode.Parse(File.ReadAllText(updateFile))?["automatic"]?.GetValue<bool>();
        if (SavedAutomatic() != false) throw new InvalidDataException();
        await Run("post('setAutoUpdate',{enabled:'true'})");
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
        await UntilAsync("local setup distinguishes configuration from a successful probe",
            "S.preferences.trimInternal && S.preferences.supervisorOnly && " +
            "!S.providers.local.probe && $('links').textContent.includes('已配置') && " +
            "document.querySelector('.welcome')?.textContent.includes('文字')");
        await CheckConnectionToolsAsync(core);
        await Run("team(); document.querySelector('[data-act=showSkill]').click()");
        await UntilAsync("bundled supervisor instructions via the Windows bridge",
            "ui.dialog==='supervisorSkill' && $('modalContent').textContent.includes('分工') && " +
            "$('modalContent').textContent.includes('验收') && !$('modalContent').textContent.includes('从桌面接入')");
        await Run("dismiss(); document.querySelector('.welcome [data-act=draft]').click(); $('send').click()");
        await UntilAsync("first project draft and two-person policy, no inference",
            "ui.dialog==='confirm' && $('prompt').value.includes('新项目') && " +
            "document.querySelector('[name=teamwork][value=shared]')?.disabled===false && !S.busy && " +
            "$('callLimit')?.max==='128' && !!document.querySelector('[name=helperLimit][value=\"16\"]')");
        await Run("dismiss(); $('prompt').value=''; sendState()");
        await Run("$('preferences').click(); $('prefTab-updates').click()");
        var edition = File.Exists(Path.Combine(AppContext.BaseDirectory, "coreclr.dll"))
            ? "win-x64" : "win-x64-framework-dependent";
        await UntilAsync("update settings reject non-boolean toggles and match the installed edition",
            "$('prefPanel-updates')?.textContent.includes('1.6.2') && S.appUpdate.automatic===false && " +
            "$('prefAutoUpdate')?.checked===false && $('prefCheckUpdate') && $('prefOpenRelease') && " +
            "S.appUpdate.download?.automatic===false && $('prefAutoDownload')?.disabled===true && " +
            $"S.appUpdate.download.edition==='{edition}'");
        await Run("$('prefCheckUpdate').click()");
        await UntilAsync("manual update check reports offline mode",
            "S.appUpdate.status==='error' && S.appUpdate.detail.includes('禁用联网检查') && " +
            "!S.appUpdate.available && !S.appUpdate.checkedAt && $('prefPanel-updates').textContent.includes('禁用联网检查')");
        await Run("$('prefAutoUpdate').click()");
        await UntilAsync("automatic update checks re-enabled",
            "S.appUpdate.automatic===true && $('prefAutoUpdate').checked");
        if (SavedAutomatic() != true) throw new InvalidDataException();
        await Run("dismiss()");
        await Run("post('metricsBar',{mode:'compact',content:'usage'});post('toggleQuota')");
        await UntilAsync("floating usage window", "S.metricsMode==='compact' && S.quotaVisible");
        if (!quota.Visible) throw new InvalidOperationException();
        var project = quota.Controls.OfType<QuotaWindow.ProjectButton>().Single();
        if (!project.Visible || project.Text != Path.GetFileName(folder)) throw new InvalidDataException();
        await Run("ui.right='quota'; ui.hidePanel=true; render()");
        project.PerformClick();
        await UntilAsync("project button returns to the conversation", "ui.right==='chat' && !ui.hidePanel");
        CheckProgress();
        await CheckBalanceAsync();
        var projected = await Run("""
            (() => {
              const before = structuredClone(S), draft = structuredClone(S), old = ui.right;
              try {
                draft.preferences.sources.push('dsh');
                draft.preferences.dsh.enabled = draft.preferences.credentials.dsh = true;
                draft.metricsMode='open'; draft.metricsContent='all';
                draft.providers.dsh={available:true, actions:[], models:[], sessions:[], balance:{
                  status:'ready', available:true, sampledAt:Date.now(), expiresAt:Date.now()+900000,
                  items:[{currency:'CNY', total:'50.30', granted:'5.00', toppedUp:'45.30'}]}};
                receive(draft);
                const tile=document.querySelector('#instruments .balanceInstrument');
                if (!tile || !tile.textContent.includes('50.30')) return false;
                tile.click();
                const body=document.querySelector('#meters [data-engine="dsh"]');
                return !!body && ['CNY','50.30','5.00','45.30','更新时间'].every(t=>body.textContent.includes(t))
                  && !body.textContent.includes('%');
              } finally { ui.right=old; receive(before); }
            })()
            """);
        if (projected != "true") throw new InvalidDataException();
        NativeCheck.Log("PASS synthetic WebView2 balance and details");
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
