#requires -Version 7.2
# Run after Windows/build.ps1 -WithTests. Uses only synthetic test projects.
[CmdletBinding()]
param([string] $Python = 'python', [switch] $TestFreshRunner)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$output = Join-Path $root 'build\windows'
$archive = Join-Path $output 'The-Hivemind-1.5.2-win-x64.zip'
$extract = Join-Path $output ("check-" + [guid]::NewGuid().ToString('N').Substring(0,8))
$bundle = Join-Path $extract 'The Hivemind'
$hash = (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant()
$expected = "$hash  $(Split-Path -Leaf $archive)`n"
if ([Text.Encoding]::ASCII.GetString([IO.File]::ReadAllBytes("$archive.sha256")) -cne $expected) {
    throw 'Expected the archive SHA-256 and filename with a single LF.'
}
[IO.Compression.ZipFile]::ExtractToDirectory($archive, $extract)
$testHost = Join-Path $output 'NativeCheck\The Hivemind.exe'
$testReport = Join-Path $output 'NativeCheck.log'
$prev = @{}
foreach ($key in @('PYTHONPATH', 'HIVE_TEST_PYTHON', 'HIVE_TEST_ENTRY', 'HIVE_TEST_REPORT',
                   'DEEPSEEK_API_KEY', 'SWARM_STUDIO_HOME', 'SWARM_DEBUG')) {
    $prev[$key] = [Environment]::GetEnvironmentVariable($key)
    [Environment]::SetEnvironmentVariable($key, $null)
}
try {
    $assembly = [Reflection.AssemblyName]::GetAssemblyName((Join-Path $bundle 'The Hivemind.dll'))
    if ($assembly.Version.ToString(3) -cne '1.5.2') { throw 'Release assembly version mismatch.' }
    $env:PYTHONPATH = Join-Path $root 'Engine'
    $env:HIVE_TEST_PYTHON = Join-Path $bundle 'Python\python.exe'
    $env:HIVE_TEST_ENTRY = Join-Path $bundle 'Engine\main.py'
    $env:HIVE_TEST_REPORT = $testReport
    $failures = @()
    & $Python -B -X utf8 -W error::ResourceWarning -m unittest discover -s (Join-Path $root 'Tests') -p 'test_win_*.py' -v
    if ($LASTEXITCODE) { $failures += 'Python' }

    if (Test-Path -LiteralPath $testReport) { Remove-Item -LiteralPath $testReport }
    $check = Start-Process -FilePath $testHost -WorkingDirectory (Split-Path $testHost) -PassThru
    try {
        if (!$check.WaitForExit(110000)) { throw 'Native integration timed out.' }
        if ($check.ExitCode -ne 0) { $failures += 'WebView2 integration' }
    } finally {
        if (!$check.HasExited) { $check.Kill($true) }
        if (Test-Path -LiteralPath $testReport) { Get-Content -LiteralPath $testReport }
        $check.Dispose()
    }
    # The actual release uses the Windows user's data directory. Only exercise
    # it automatically on a clean, disposable GitHub-hosted machine.
    if ($TestFreshRunner) {
        if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or
                (Test-Path -LiteralPath (Join-Path $env:LOCALAPPDATA 'The Hivemind'))) {
            throw 'Fresh-runner test requires a clean GitHub-hosted profile.'
        }
        $release = Start-Process -FilePath (Join-Path $bundle 'The Hivemind.exe') -WorkingDirectory $bundle -PassThru
        try {
            [void]$release.WaitForInputIdle(20000)
            $limit = [datetime]::UtcNow.AddSeconds(35)
            $children = @()
            do {
                if ($release.WaitForExit(400)) { throw 'Release exited before first launch.' }
                $release.Refresh()
                $children = @(Get-CimInstance -ClassName Win32_Process -Filter "ParentProcessId = $($release.Id)")
                $childNames = @($children | ForEach-Object { $_.Name })
            } until (($release.MainWindowHandle -and $childNames -contains 'python.exe' -and
                    $childNames -contains 'msedgewebview2.exe') -or [datetime]::UtcNow -gt $limit)
            $pythonProcess = $children | Where-Object Name -eq 'python.exe' | Select-Object -First 1
            if (!$pythonProcess -or $childNames -notcontains 'msedgewebview2.exe') {
                throw 'Release did not launch its embedded engine and renderer.'
            }
            if ($release.WaitForExit(2000) -or !$release.CloseMainWindow() -or !$release.WaitForExit(12000) -or
                    $release.ExitCode -ne 0 -or (Get-Process -Id $pythonProcess.ProcessId -ErrorAction SilentlyContinue)) {
                throw 'Release failed the graceful shutdown test.'
            }
            if (Test-Path -LiteralPath (Join-Path $env:LOCALAPPDATA 'The Hivemind\updates.json')) {
                throw 'Unexpected update data before initial agent selection.'
            }
            Write-Host 'PASS extracted release started WebView2 and Python and closed cleanly without an update record.'
        } finally {
            if (!$release.HasExited) { $release.Kill($true) }
            $release.Dispose()
        }
    }
    if ($failures.Count -gt 0) { throw "Verification failed in $($failures -join ', ')." }
} finally {
    foreach ($entry in $prev.GetEnumerator()) { [Environment]::SetEnvironmentVariable($entry.Key, $entry.Value) }
    if (Test-Path -LiteralPath $extract) { Remove-Item -LiteralPath $extract -Recurse -Force }
}
