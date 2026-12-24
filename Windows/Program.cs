using System.Text.Json;
using System.Text.Json.Nodes;
using System.Security.Principal;

namespace Hivemind;

internal static class Program
{
    [STAThread]
    private static int Main(string[] args)
    {
        ApplicationConfiguration.Initialize();
        // Keep a separate test data root, even on a developer PC.
#if HIVE_TESTS
        return NativeCheck.Run();
#else
        var user = WindowsIdentity.GetCurrent().User?.Value;
        using var instance = new Mutex(true, @"Local\TheHivemind.Desktop." + user, out var first);
        if (!first)
        {
            MessageBox.Show("The Hivemind 已在运行，请返回现有窗口。", "The Hivemind");
            return 0;
        }
        try
        {
            string appData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            if (string.IsNullOrEmpty(appData)) throw new IOException();
            var home = Path.Combine(appData, "The Hivemind");
            var open = args switch { [var dir] => dir, ["--workspace", var dir] => dir, _ => null };
            using var window = new MainWindow(home, open);
            Application.Run(window);
            return 0;
        }
        catch (Exception)
        {
            MessageBox.Show("启动失败。请完整解压应用，并检查本机的数据目录权限。", "The Hivemind",
                MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
#endif
    }
}

internal sealed class DesktopState
{
    public string Theme { get; set; } = "system";
    public string MetricsMode { get; set; } = "open";
    public string MetricsContent { get; set; } = "all";
    public bool Pinned { get; set; }
    public string[] Recent { get; set; } = [];

    public static DesktopState Load(string file)
    {
        try
        {
            if (File.Exists(file) && new FileInfo(file).Length < 128_000 &&
                JsonSerializer.Deserialize<DesktopState>(File.ReadAllBytes(file)) is { } saved)
            {
                saved.Recent = (saved.Recent ?? []).Where(SafeLocalPath).Take(7).ToArray();
                if (saved.Theme is not ("light" or "dark" or "system")) saved.Theme = "system";
                if (saved.MetricsMode is not ("open" or "compact" or "hidden")) saved.MetricsMode = "open";
                if (saved.MetricsContent is not ("usage" or "quota" or "all")) saved.MetricsContent = "all";
                return saved;
            }
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or JsonException) { }
        return new DesktopState();
    }

    public static bool SafeLocalPath(string? path) =>
        path is { Length: > 3 } && Path.IsPathFullyQualified(path) &&
        char.IsAsciiLetter(path[0]) && path[1] == ':' && path[2] is '\\' or '/' &&
        !path.AsSpan(2).Contains(':');

    public void Save(string file)
    {
        var temp = file + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            using (var stream = new FileStream(temp, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                JsonSerializer.Serialize(stream, this);
            File.Move(temp, file, true);
        }
        finally { File.Delete(temp); }
    }
}
