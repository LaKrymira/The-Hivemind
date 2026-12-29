using System.Diagnostics;
using System.Text;
using System.Text.Encodings.Web;
using System.Text.Json;
using System.Threading.Channels;

namespace Hivemind;

internal sealed class EngineBridge : IAsyncDisposable
{
    private const int MaxStdinLineBytes = 2_000_000;
    private const int MaxStdoutLineBytes = 16_000_000;
    private static readonly Encoding Utf8NoBom = new UTF8Encoding(encoderShouldEmitUTF8Identifier: false);
    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping
    };

    private readonly Action<string> _onJson;
    private readonly Action<string> _onError;
    private readonly object _gate = new();

    private Process? _process;
    private Channel<byte[]>? _writeChannel;
    private CancellationTokenSource? _ioCts;
    private Task? _writeTask;
    private Task? _readTask;
    private Task? _stderrTask;
    private bool _started;
    private int _disposing;

    public EngineBridge(Action<string> onJson, Action<string> onError)
    {
        _onJson = onJson ?? throw new ArgumentNullException(nameof(onJson));
        _onError = onError ?? throw new ArgumentNullException(nameof(onError));
    }

    public void Start(string pythonExe, string mainPy, string dataDir)
    {
        if (Volatile.Read(ref _disposing) != 0)
        {
            throw new ObjectDisposedException(nameof(EngineBridge));
        }
        if (string.IsNullOrWhiteSpace(pythonExe))
        {
            _onError("未指定 Python 可执行文件路径。");
            return;
        }
        if (string.IsNullOrWhiteSpace(mainPy))
        {
            _onError("未指定引擎入口脚本路径。");
            return;
        }
        if (string.IsNullOrWhiteSpace(dataDir))
        {
            _onError("未指定应用数据目录。");
            return;
        }

        lock (_gate)
        {
            if (Volatile.Read(ref _disposing) != 0)
            {
                throw new ObjectDisposedException(nameof(EngineBridge));
            }
            if (_started)
            {
                throw new InvalidOperationException("引擎进程已经启动。");
            }

            var psi = new ProcessStartInfo
            {
                FileName = pythonExe,
                WorkingDirectory = AppContext.BaseDirectory,
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardInput = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                StandardOutputEncoding = Utf8NoBom,
                StandardErrorEncoding = Utf8NoBom
            };
            psi.ArgumentList.Add("-I");
            psi.ArgumentList.Add("-B");
            psi.ArgumentList.Add("-u");
            psi.ArgumentList.Add("-X");
            psi.ArgumentList.Add("utf8");
            psi.ArgumentList.Add(mainPy);
            psi.Environment["SWARM_STUDIO_HOME"] = dataDir;

            Process process;
            try
            {
                process = Process.Start(psi) ?? throw new InvalidOperationException("无法创建引擎进程。");
            }
            catch (Exception)
            {
                _onError("无法启动后台 Python 引擎。");
                return;
            }

            var cts = new CancellationTokenSource();
            var channel = Channel.CreateUnbounded<byte[]>(new UnboundedChannelOptions
            {
                SingleReader = true,
                SingleWriter = false,
                AllowSynchronousContinuations = false
            });

            _process = process;
            _ioCts = cts;
            _writeChannel = channel;
            _started = true;

            _writeTask = Task.Run(() => WriteLoopAsync(process, channel.Reader, cts.Token));
            _readTask = Task.Run(() => ReadStdoutLoopAsync(process, cts.Token));
            _stderrTask = Task.Run(() => DrainStderrLoopAsync(process, cts.Token));
        }
    }

    // Called only after the top-level page, JSON object and command allowlist
    // have been checked. Preserve WebView2's JSON so base64 and Unicode do not
    // grow through a second escaping pass. Stdin accepts exactly one line.
    internal bool TrySendWebCommand(string json)
    {
        if (json.Contains('\n') || json.Contains('\r')) return false;
        int bytes = Utf8NoBom.GetByteCount(json);
        if (bytes >= MaxStdinLineBytes) return false;
        byte[] line = new byte[bytes + 1];
        Utf8NoBom.GetBytes(json.AsSpan(), line.AsSpan());
        return EnqueueLine(line);
    }

    private bool EnqueueLine(byte[] line)
    {
        line[^1] = (byte)'\n';
        lock (_gate)
        {
            return _started && Volatile.Read(ref _disposing) == 0 && _writeChannel?.Writer.TryWrite(line) == true;
        }
    }

    public void Send(object command)
    {
        if (command is null || Volatile.Read(ref _disposing) != 0)
        {
            return;
        }

        byte[] line;
        try
        {
            byte[] payload = JsonSerializer.SerializeToUtf8Bytes(command, command.GetType(), JsonOptions);
            if (payload.Length >= MaxStdinLineBytes) throw new JsonException();
            line = new byte[payload.Length + 1];
            Buffer.BlockCopy(payload, 0, line, 0, payload.Length);
        }
        catch (Exception)
        {
            _onError("发送给引擎的命令格式无效。");
            return;
        }

        EnqueueLine(line);
    }

    public async ValueTask DisposeAsync()
    {
        if (Interlocked.Exchange(ref _disposing, 1) != 0)
        {
            return;
        }

        Process? process;
        Channel<byte[]>? channel;
        CancellationTokenSource? cts;
        Task? writeTask;
        Task? readTask;
        Task? stderrTask;

        lock (_gate)
        {
            process = _process;
            channel = _writeChannel;
            cts = _ioCts;
            writeTask = _writeTask;
            readTask = _readTask;
            stderrTask = _stderrTask;
        }

        if (channel is not null)
        {
            try
            {
                byte[] shutdownLine = Utf8NoBom.GetBytes("{\"action\":\"shutdown\"}\n");
                channel.Writer.TryWrite(shutdownLine);
            }
            catch
            {
                // Ignore if already completed.
            }
            channel.Writer.TryComplete();
        }

        if (writeTask is not null)
        {
            await WaitBoundedAsync(writeTask, TimeSpan.FromMilliseconds(1500)).ConfigureAwait(false);
        }

        if (process is not null)
        {
            bool exited = false;
            try
            {
                if (!process.HasExited)
                {
                    using var exitCts = new CancellationTokenSource(TimeSpan.FromSeconds(3));
                    await process.WaitForExitAsync(exitCts.Token).ConfigureAwait(false);
                }
                exited = true;
            }
            catch
            {
                // Timeout or race while exiting.
            }

            if (!exited)
            {
                try
                {
                    if (!process.HasExited)
                    {
                        process.Kill(entireProcessTree: true);
                    }
                }
                catch
                {
                    // Process may have exited concurrently.
                }

                try
                {
                    using var killCts = new CancellationTokenSource(TimeSpan.FromSeconds(2));
                    await process.WaitForExitAsync(killCts.Token).ConfigureAwait(false);
                }
                catch
                {
                    // Bounded wait to guarantee release without hanging.
                }
            }
        }

        try
        {
            cts?.Cancel();
        }
        catch
        {
            // Ignore cancellation errors.
        }

        if (writeTask is { IsCompleted: false })
        {
            await WaitBoundedAsync(writeTask, TimeSpan.FromMilliseconds(500)).ConfigureAwait(false);
        }
        if (readTask is not null)
        {
            await WaitBoundedAsync(readTask, TimeSpan.FromMilliseconds(800)).ConfigureAwait(false);
        }
        if (stderrTask is not null)
        {
            await WaitBoundedAsync(stderrTask, TimeSpan.FromMilliseconds(500)).ConfigureAwait(false);
        }

        process?.Dispose();
        cts?.Dispose();
    }

    private async Task WriteLoopAsync(Process process, ChannelReader<byte[]> reader, CancellationToken ct)
    {
        try
        {
            Stream stdin = process.StandardInput.BaseStream;
            await foreach (byte[] line in reader.ReadAllAsync(ct).ConfigureAwait(false))
            {
                await stdin.WriteAsync(line, ct).ConfigureAwait(false);
                await stdin.FlushAsync(ct).ConfigureAwait(false);
            }
        }
        catch (OperationCanceledException)
        {
            // Expected during shutdown.
        }
        catch (Exception)
        {
            if (Volatile.Read(ref _disposing) == 0)
            {
                _onError("写入引擎通道失败。");
            }
        }
        finally
        {
            // Only the writer closes stdin. A large write may still be blocked
            // when the shutdown timeout expires and the process has to be killed.
            try { process.StandardInput.Close(); }
            catch { /* Already exited. */ }
        }
    }

    private async Task ReadStdoutLoopAsync(Process process, CancellationToken ct)
    {
        byte[] chunk = new byte[16_384];
        using var lineBuffer = new MemoryStream(4096);
        bool exceeded = false;

        try
        {
            Stream stdout = process.StandardOutput.BaseStream;
            while (true)
            {
                int read = await stdout.ReadAsync(chunk.AsMemory(), ct).ConfigureAwait(false);
                if (read == 0)
                {
                    break;
                }

                int start = 0;
                for (int i = 0; i < read; i++)
                {
                    if (chunk[i] != (byte)'\n')
                    {
                        continue;
                    }

                    int partLen = i - start;
                    if (!exceeded && lineBuffer.Length + partLen <= MaxStdoutLineBytes)
                    {
                        if (partLen > 0)
                        {
                            lineBuffer.Write(chunk, start, partLen);
                        }
                        EmitLine(lineBuffer);
                    }
                    else
                    {
                        lineBuffer.SetLength(0);
                        exceeded = false;
                        if (Volatile.Read(ref _disposing) == 0)
                        {
                            _onError("引擎返回消息过长，已跳过异常行。");
                        }
                    }

                    start = i + 1;
                }

                int tail = read - start;
                if (tail > 0)
                {
                    if (!exceeded && lineBuffer.Length + tail <= MaxStdoutLineBytes)
                    {
                        lineBuffer.Write(chunk, start, tail);
                    }
                    else
                    {
                        lineBuffer.SetLength(0);
                        exceeded = true;
                    }
                }
            }

            if (!exceeded && lineBuffer.Length > 0)
            {
                EmitLine(lineBuffer);
            }
        }
        catch (OperationCanceledException)
        {
            // Expected during shutdown.
        }
        catch (Exception)
        {
            if (Volatile.Read(ref _disposing) == 0)
            {
                _onError("读取引擎输出失败。");
            }
            return;
        }

        if (Volatile.Read(ref _disposing) == 0)
        {
            try
            {
                using var waitCts = new CancellationTokenSource(TimeSpan.FromMilliseconds(500));
                if (!process.HasExited)
                {
                    await process.WaitForExitAsync(waitCts.Token).ConfigureAwait(false);
                }
            }
            catch
            {
                // Best effort before reporting exit.
            }

            if (Volatile.Read(ref _disposing) == 0)
            {
                _onError("后台 Python 引擎已退出。");
            }
        }
    }

    private void EmitLine(MemoryStream lineBuffer)
    {
        if (lineBuffer.Length == 0)
        {
            return;
        }

        byte[] raw = lineBuffer.GetBuffer();
        int len = (int)lineBuffer.Length;
        if (len > 0 && raw[len - 1] == (byte)'\r')
        {
            len--;
        }

        if (len > 0)
        {
            string json = Utf8NoBom.GetString(raw, 0, len);
            if (!string.IsNullOrWhiteSpace(json))
            {
                try
                {
                    _onJson(json);
                }
                catch
                {
                    if (Volatile.Read(ref _disposing) == 0)
                    {
                        _onError("处理引擎消息失败。");
                    }
                }
            }
        }

        lineBuffer.SetLength(0);
    }

    private static async Task DrainStderrLoopAsync(Process process, CancellationToken ct)
    {
        byte[] discard = new byte[4096];
        try
        {
            Stream stderr = process.StandardError.BaseStream;
            while (await stderr.ReadAsync(discard.AsMemory(), ct).ConfigureAwait(false) > 0)
            {
                // Intentionally discard stderr to avoid pipe backpressure or leaking secrets.
            }
        }
        catch
        {
            // Ignore errors during drain or shutdown.
        }
    }

    private static async Task WaitBoundedAsync(Task task, TimeSpan timeout)
    {
        try
        {
            await task.WaitAsync(timeout).ConfigureAwait(false);
        }
        catch
        {
            // Never propagate disposal timeouts.
        }
    }
}
