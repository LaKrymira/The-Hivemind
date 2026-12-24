namespace Hivemind;

internal sealed class WorkspaceWatcher : IDisposable
{
    private const int MaxEntries = 320;
    private const int DebounceMs = 220;
    private const int MaxBatchDelayMs = 650;
    private const int WatcherBufferBytes = 65_536;

    private static readonly HashSet<string> ExcludedSegments = new(StringComparer.OrdinalIgnoreCase)
    {
        ".git", ".svn", ".hg", "node_modules", ".venv", "__pycache__", ".DS_Store",
        ".next", ".cache", ".build", ".swiftpm", ".idea", ".pytest_cache", ".vscode",
        "DerivedData", "dist", "build", "coverage", ".turbo", "target", ".aws", ".ssh"
    };

    private readonly Action<object> _onSend;
    private readonly object _gate = new();

    private FileSystemWatcher? _watcher;
    private System.Threading.Timer? _timer;
    private long _generation;
    private bool _disposed;

    private string _root = string.Empty;
    private string _fullRoot = string.Empty;
    private string _fullRootPrefix = string.Empty;

    private readonly Dictionary<string, string> _pendingItems = new(StringComparer.Ordinal);
    private readonly Dictionary<string, (string Kind, string? Other)> _pendingDirs = new(StringComparer.Ordinal);
    private readonly List<string> _itemOrder = new();
    private readonly List<string> _dirOrder = new();
    private readonly HashSet<string> _knownDirs = new(StringComparer.Ordinal);

    private bool _pendingForce;
    private bool _pendingLost;
    private bool _timerArmed;
    private long _batchStartTick;

    public WorkspaceWatcher(Action<object> onSend)
    {
        _onSend = onSend ?? throw new ArgumentNullException(nameof(onSend));
    }

    public void Start(string root)
    {
        long generation;
        FileSystemWatcher? oldWatcher;
        System.Threading.Timer? oldTimer;

        lock (_gate)
        {
            if (_disposed)
            {
                throw new ObjectDisposedException(nameof(WorkspaceWatcher));
            }

            generation = Interlocked.Increment(ref _generation);
            oldWatcher = _watcher;
            oldTimer = _timer;
            _watcher = null;
            _timer = null;
            ClearPendingLocked();
            _knownDirs.Clear();
            _root = root ?? string.Empty;
            _fullRoot = string.Empty;
            _fullRootPrefix = string.Empty;
        }

        DisposeResources(oldWatcher, oldTimer);

        if (string.IsNullOrWhiteSpace(root))
        {
            _onSend(new { action = "watching", root = root ?? string.Empty, ok = false });
            return;
        }

        string fullRoot;
        try
        {
            fullRoot = Path.GetFullPath(root.Trim());
            if (!Directory.Exists(fullRoot))
            {
                _onSend(new { action = "watching", root, ok = false });
                return;
            }
        }
        catch
        {
            _onSend(new { action = "watching", root, ok = false });
            return;
        }

        string trimmedFull = fullRoot.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
        if (trimmedFull.Length == 2 && trimmedFull[1] == ':')
        {
            trimmedFull += Path.DirectorySeparatorChar;
        }
        string prefix = trimmedFull.EndsWith(Path.DirectorySeparatorChar)
            ? trimmedFull
            : trimmedFull + Path.DirectorySeparatorChar;

        FileSystemWatcher? watcher = null;
        System.Threading.Timer? timer = null;

        try
        {
            watcher = new FileSystemWatcher(fullRoot)
            {
                IncludeSubdirectories = true,
                InternalBufferSize = WatcherBufferBytes,
                NotifyFilter = NotifyFilters.FileName
                             | NotifyFilters.DirectoryName
                             | NotifyFilters.LastWrite
                             | NotifyFilters.Size
            };

            watcher.Created += (_, e) => OnFsEvent(generation, e.FullPath, "新增");
            watcher.Changed += (_, e) => OnFsEvent(generation, e.FullPath, "修改");
            watcher.Deleted += (_, e) => OnFsEvent(generation, e.FullPath, "删除");
            watcher.Renamed += (_, e) => OnRenameEvent(generation, e.OldFullPath, e.FullPath);
            watcher.Error += (_, e) => OnWatcherError(generation, e.GetException());

            timer = new System.Threading.Timer(
                state => FlushBatch((long)state!),
                generation,
                Timeout.Infinite,
                Timeout.Infinite);

            lock (_gate)
            {
                if (_disposed || Volatile.Read(ref _generation) != generation)
                {
                    DisposeResources(watcher, timer);
                    return;
                }

                _root = root;
                _fullRoot = fullRoot;
                _fullRootPrefix = prefix;
                _watcher = watcher;
                _timer = timer;
            }

            watcher.EnableRaisingEvents = true;
            _onSend(new { action = "watching", root, ok = true });
        }
        catch
        {
            lock (_gate)
            {
                if (Volatile.Read(ref _generation) == generation)
                {
                    _watcher = null;
                    _timer = null;
                }
            }
            DisposeResources(watcher, timer);
            if (!_disposed && Volatile.Read(ref _generation) == generation)
            {
                _onSend(new { action = "watching", root, ok = false });
            }
        }
    }

    public void Dispose()
    {
        FileSystemWatcher? watcher;
        System.Threading.Timer? timer;

        lock (_gate)
        {
            if (_disposed)
            {
                return;
            }

            _disposed = true;
            Interlocked.Increment(ref _generation);
            watcher = _watcher;
            timer = _timer;
            _watcher = null;
            _timer = null;
            ClearPendingLocked();
            _knownDirs.Clear();
        }

        DisposeResources(watcher, timer);
    }

    private void OnFsEvent(long generation, string fullPath, string kind)
    {
        lock (_gate)
        {
            if (!IsActiveLocked(generation))
            {
                return;
            }

            if (!TryGetRelativePath(fullPath, out string rel))
            {
                return;
            }

            if (HandleGitPathLocked(rel))
            {
                ArmDebounceLocked();
                return;
            }

            if (!IsAllowedRelativePath(rel))
            {
                return;
            }

            bool isDir = ClassifyIsDirectoryLocked(fullPath, rel, kind);
            if (isDir)
            {
                if (kind == "修改")
                {
                    return;
                }
                RecordDirectoryLocked(rel, kind, other: null);
            }
            else
            {
                RecordItemLocked(rel, kind);
            }

            ArmDebounceLocked();
        }
    }

    private void OnRenameEvent(long generation, string oldFullPath, string newFullPath)
    {
        lock (_gate)
        {
            if (!IsActiveLocked(generation))
            {
                return;
            }

            bool hasOld = TryGetRelativePath(oldFullPath, out string oldRel);
            bool hasNew = TryGetRelativePath(newFullPath, out string newRel);

            bool gitTouched = (hasOld && HandleGitPathLocked(oldRel)) | (hasNew && HandleGitPathLocked(newRel));
            bool oldAllowed = hasOld && IsAllowedRelativePath(oldRel);
            bool newAllowed = hasNew && IsAllowedRelativePath(newRel);

            if (!oldAllowed && !newAllowed)
            {
                if (gitTouched)
                {
                    ArmDebounceLocked();
                }
                return;
            }

            bool isDir = newAllowed
                ? ClassifyIsDirectoryLocked(newFullPath, newRel, "更名")
                : ClassifyIsDirectoryLocked(oldFullPath, oldRel, "删除");

            if (isDir)
            {
                if (oldAllowed)
                {
                    _knownDirs.Remove(oldRel);
                    if (_pendingDirs.TryGetValue(oldRel, out var prevDir) && prevDir.Kind == "新增")
                    {
                        RemoveDirectoryLocked(oldRel);
                        if (newAllowed)
                        {
                            RecordDirectoryLocked(newRel, "新增", other: null);
                        }
                        ArmDebounceLocked();
                        return;
                    }
                    if (!newAllowed)
                    {
                        RecordDirectoryLocked(oldRel, "删除", other: null);
                    }
                }

                if (newAllowed)
                {
                    RecordDirectoryLocked(newRel, "更名", oldAllowed ? oldRel : null);
                }
                ArmDebounceLocked();
                return;
            }

            if (oldAllowed && _pendingItems.TryGetValue(oldRel, out string? oldKind) && oldKind == "新增")
            {
                // Coalesce atomic temp-file save (Created tmp -> Renamed target) into a single target change.
                RemoveItemLocked(oldRel);
                if (newAllowed)
                {
                    string merged = _pendingItems.TryGetValue(newRel, out string? existing) && existing == "删除"
                        ? "修改"
                        : "新增";
                    RecordItemLocked(newRel, merged);
                }
            }
            else
            {
                if (oldAllowed)
                {
                    RecordItemLocked(oldRel, "删除");
                }
                if (newAllowed)
                {
                    RecordItemLocked(newRel, "更名");
                }
            }

            ArmDebounceLocked();
        }
    }

    private void OnWatcherError(long generation, Exception ex)
    {
        string? lostRoot = null;
        FileSystemWatcher? watcherToDispose = null;
        System.Threading.Timer? timerToDispose = null;

        lock (_gate)
        {
            if (!IsActiveLocked(generation))
            {
                return;
            }

            bool rootMissing = false;
            try
            {
                rootMissing = string.IsNullOrEmpty(_fullRoot) || !Directory.Exists(_fullRoot);
            }
            catch
            {
                rootMissing = true;
            }

            if (rootMissing || ex is not InternalBufferOverflowException)
            {
                lostRoot = _root;
                Interlocked.Increment(ref _generation);
                watcherToDispose = _watcher;
                timerToDispose = _timer;
                _watcher = null;
                _timer = null;
                ClearPendingLocked();
                _knownDirs.Clear();
            }
            else
            {
                _pendingLost = true;
                _pendingForce = true;
                ArmDebounceLocked();
            }
        }

        if (lostRoot is not null)
        {
            DisposeResources(watcherToDispose, timerToDispose);
            _onSend(new { action = "watching", root = lostRoot, ok = false });
        }
    }

    private void FlushBatch(long generation)
    {
        string root;
        object[] items;
        object[] directories;
        bool force;
        bool lost;

        lock (_gate)
        {
            _timerArmed = false;
            if (!IsActiveLocked(generation))
            {
                return;
            }

            if (_itemOrder.Count == 0 && _dirOrder.Count == 0 && !_pendingForce && !_pendingLost)
            {
                return;
            }

            root = _root;
            items = new object[_itemOrder.Count];
            for (int i = 0; i < _itemOrder.Count; i++)
            {
                string path = _itemOrder[i];
                items[i] = new { path, kind = _pendingItems[path] };
            }

            directories = new object[_dirOrder.Count];
            for (int i = 0; i < _dirOrder.Count; i++)
            {
                string path = _dirOrder[i];
                var entry = _pendingDirs[path];
                directories[i] = entry.Other is not null
                    ? new { path, kind = entry.Kind, other = entry.Other }
                    : new { path, kind = entry.Kind };
            }

            force = _pendingForce || _pendingLost;
            lost = _pendingLost;

            ClearPendingLocked();
        }

        _onSend(new
        {
            action = "files",
            root,
            items,
            directories,
            force,
            lost
        });
    }

    private bool IsActiveLocked(long generation) =>
        !_disposed && Volatile.Read(ref _generation) == generation;

    private bool TryGetRelativePath(string fullPath, out string relative)
    {
        relative = string.Empty;
        if (string.IsNullOrWhiteSpace(fullPath) || string.IsNullOrEmpty(_fullRootPrefix))
        {
            return false;
        }

        string resolved;
        try
        {
            resolved = Path.GetFullPath(fullPath);
        }
        catch
        {
            return false;
        }

        if (!resolved.StartsWith(_fullRootPrefix, StringComparison.OrdinalIgnoreCase))
        {
            return false;
        }

        string raw = resolved[_fullRootPrefix.Length..]
            .Replace('\\', '/')
            .Trim('/');

        if (raw.Length == 0 || raw.Length > 4096)
        {
            return false;
        }

        // NTFS can distinguish composed and decomposed filenames. Keep the spelling
        // from the OS so preview and rename target the same file.
        relative = raw;
        return true;
    }

    private static bool HandleGitPathLockedOrStatic(string relative, out bool shouldForce)
    {
        if (relative.Equals(".git", StringComparison.OrdinalIgnoreCase) ||
            relative.StartsWith(".git/", StringComparison.OrdinalIgnoreCase))
        {
            shouldForce =
                relative.Equals(".git", StringComparison.OrdinalIgnoreCase) ||
                relative.Equals(".git/index", StringComparison.OrdinalIgnoreCase) ||
                relative.Equals(".git/HEAD", StringComparison.OrdinalIgnoreCase) ||
                relative.Equals(".git/packed-refs", StringComparison.OrdinalIgnoreCase) ||
                relative.StartsWith(".git/refs/heads/", StringComparison.OrdinalIgnoreCase);
            return true;
        }

        shouldForce = false;
        return false;
    }

    private bool HandleGitPathLocked(string relative)
    {
        if (!HandleGitPathLockedOrStatic(relative, out bool shouldForce))
        {
            return false;
        }

        if (shouldForce)
        {
            _pendingForce = true;
        }
        return true;
    }

    private static bool IsAllowedRelativePath(string relative)
    {
        if (string.IsNullOrEmpty(relative) || relative.Length > 4096)
        {
            return false;
        }

        for (int i = 0; i < relative.Length; i++)
        {
            char c = relative[i];
            if (c < 32)
            {
                return false;
            }
            if (char.IsHighSurrogate(c))
            {
                if (i + 1 >= relative.Length || !char.IsLowSurrogate(relative[i + 1]))
                {
                    return false;
                }
                i++;
            }
            else if (char.IsLowSurrogate(c))
            {
                return false;
            }
        }

        int start = 0;
        while (start <= relative.Length)
        {
            int slash = relative.IndexOf('/', start);
            string segment = slash < 0 ? relative[start..] : relative[start..slash];
            if (segment.Length == 0 || segment == "." || segment == ".." || ExcludedSegments.Contains(segment))
            {
                return false;
            }
            if (slash < 0)
            {
                break;
            }
            start = slash + 1;
        }

        return true;
    }

    private bool ClassifyIsDirectoryLocked(string fullPath, string relative, string kind)
    {
        if (kind == "删除")
        {
            return _knownDirs.Remove(relative) || _pendingDirs.ContainsKey(relative);
        }

        try
        {
            if (Directory.Exists(fullPath))
            {
                if (_knownDirs.Count >= MaxEntries * 2)
                {
                    _knownDirs.Clear();
                }
                _knownDirs.Add(relative);
                return true;
            }
            if (File.Exists(fullPath))
            {
                _knownDirs.Remove(relative);
                return false;
            }
        }
        catch
        {
            // Fall back to tracked directory state when path vanished mid-event.
        }

        return _knownDirs.Contains(relative) || _pendingDirs.ContainsKey(relative);
    }

    private void RecordItemLocked(string path, string kind)
    {
        if (_pendingItems.TryGetValue(path, out string? prev))
        {
            _pendingItems[path] = MergeKind(prev, kind);
            return;
        }

        if (_itemOrder.Count + _dirOrder.Count >= MaxEntries)
        {
            _pendingLost = true;
            _pendingForce = true;
            return;
        }

        _pendingItems[path] = kind;
        _itemOrder.Add(path);
    }

    private void RemoveItemLocked(string path)
    {
        if (_pendingItems.Remove(path))
        {
            _itemOrder.Remove(path);
        }
    }

    private void RecordDirectoryLocked(string path, string kind, string? other)
    {
        if (_pendingDirs.TryGetValue(path, out var prev))
        {
            string merged = MergeKind(prev.Kind, kind);
            _pendingDirs[path] = (merged, other ?? prev.Other);
            return;
        }

        if (_itemOrder.Count + _dirOrder.Count >= MaxEntries)
        {
            _pendingLost = true;
            _pendingForce = true;
            return;
        }

        _pendingDirs[path] = (kind, other);
        _dirOrder.Add(path);
    }

    private void RemoveDirectoryLocked(string path)
    {
        if (_pendingDirs.Remove(path))
        {
            _dirOrder.Remove(path);
        }
    }

    private static string MergeKind(string previous, string current)
    {
        if (current == "删除")
        {
            return "删除";
        }
        if (previous == "删除" && current == "新增")
        {
            return "修改";
        }
        if (previous == "新增" && current == "修改")
        {
            return "新增";
        }
        return current;
    }

    private void ArmDebounceLocked()
    {
        if (_timer is null)
        {
            return;
        }

        long now = Environment.TickCount64;
        if (!_timerArmed)
        {
            _timerArmed = true;
            _batchStartTick = now;
            try
            {
                _timer.Change(DebounceMs, Timeout.Infinite);
            }
            catch
            {
                _timerArmed = false;
            }
            return;
        }

        // Prevent continuous high-load bursts from delaying flush indefinitely.
        if (now - _batchStartTick < MaxBatchDelayMs && _itemOrder.Count + _dirOrder.Count < MaxEntries)
        {
            try
            {
                _timer.Change(DebounceMs, Timeout.Infinite);
            }
            catch
            {
                // Timer may be disposing concurrently.
            }
        }
    }

    private void ClearPendingLocked()
    {
        _pendingItems.Clear();
        _pendingDirs.Clear();
        _itemOrder.Clear();
        _dirOrder.Clear();
        _pendingForce = false;
        _pendingLost = false;
        _timerArmed = false;
    }

    private static void DisposeResources(FileSystemWatcher? watcher, System.Threading.Timer? timer)
    {
        if (watcher is not null)
        {
            try
            {
                watcher.EnableRaisingEvents = false;
                watcher.Dispose();
            }
            catch
            {
                // Ignore disposal exceptions.
            }
        }

        if (timer is not null)
        {
            try
            {
                timer.Dispose();
            }
            catch
            {
                // Ignore disposal exceptions.
            }
        }
    }
}
