#requires -Version 7.2
# Run after Windows/build.ps1 -WithTests. Uses only synthetic test projects.
[CmdletBinding()]
param([string] $Python = 'python', [switch] $TestFreshRunner, [switch] $FrameworkDependent)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$output = Join-Path $root 'build\windows'
$name = 'The-Hivemind-1.6.0-win-x64'
if ($FrameworkDependent) { $name += '-framework-dependent' }
$archive = Join-Path $output "$name.zip"
$checkZip = Join-Path $output "$name.NativeCheck.zip"
$extract = Join-Path ([IO.Path]::GetTempPath()) ('HiveCheck-' + [guid]::NewGuid().ToString('N'))
$bundle = Join-Path $extract 'The Hivemind'
$testHost = Join-Path $bundle 'NativeCheck.exe'
$testReport = Join-Path $extract 'NativeCheck.log'
$testFiles = @('NativeCheck.exe', 'NativeCheck.dll', 'NativeCheck.runtimeconfig.json', 'NativeCheck.deps.json')
$prev = @{}
[void](New-Item -ItemType Directory -Path $extract)
try {
    # Consume only a recognized test package.  Old build folders and unrelated
    # artifacts are never swept, even if a verification step fails.
    if ((Get-Item -LiteralPath $checkZip -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw 'Test package is a link.'
    }
    $zip = [IO.Compression.ZipFile]::OpenRead($checkZip)
    try {
        if (Compare-Object ($testFiles + "$name.zip.sha256") $zip.Entries.FullName -CaseSensitive) {
            throw "Unrecognized native test package at $checkZip."
        }
    } finally { $zip.Dispose() }
    $checks = Join-Path $extract 'test-host'
    [IO.File]::Move($checkZip, "$checks.zip")
    [IO.Compression.ZipFile]::ExtractToDirectory("$checks.zip", $checks)
    $hash = (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant()
    $expected = "$hash  $name.zip`n"
    foreach ($file in @("$archive.sha256", (Join-Path $checks "$name.zip.sha256"))) {
        if ([Text.Encoding]::ASCII.GetString([IO.File]::ReadAllBytes($file)) -cne $expected) {
            throw 'Expected matching release and test host SHA-256 files with a single LF.'
        }
    }
    if ($FrameworkDependent -and !((dotnet --list-runtimes) -match '^Microsoft\.WindowsDesktop\.App 10\.0\.\d+ ')) {
        throw 'Install the .NET 10 Desktop Runtime (Windows x64) to test this package.'
    }
    [IO.Compression.ZipFile]::ExtractToDirectory($archive, $extract)
    foreach ($key in @('PYTHONPATH', 'HIVE_TEST_PYTHON', 'HIVE_TEST_ENTRY', 'HIVE_TEST_REPORT',
                       'DEEPSEEK_API_KEY', 'SWARM_STUDIO_HOME', 'SWARM_DEBUG', 'TMP', 'TEMP', 'TMPDIR')) {
        $prev[$key] = [Environment]::GetEnvironmentVariable($key)
        [Environment]::SetEnvironmentVariable($key, $null)
    }
    $scratch = [IO.Directory]::CreateDirectory((Join-Path $extract 'scratch')).FullName
    $env:TEMP = $env:TMP = $env:TMPDIR = $scratch
    $assembly = [Reflection.AssemblyName]::GetAssemblyName((Join-Path $bundle 'The Hivemind.dll'))
    if ($assembly.Version.ToString(3) -cne '1.6.0') { throw 'Release assembly version mismatch.' }
    $env:PYTHONPATH = Join-Path $root 'Engine'
    $env:HIVE_TEST_PYTHON = Join-Path $bundle 'Python\python.exe'
    $env:HIVE_TEST_ENTRY = Join-Path $bundle 'Engine\main.py'
    $env:HIVE_TEST_REPORT = $testReport
    $failures = @()
    & $Python -B -X utf8 -W error::ResourceWarning -m unittest discover -s (Join-Path $root 'Tests') -p 'test_win_*.py' -v
    if ($LASTEXITCODE) { $failures += 'Python' }

    foreach ($f in $testFiles) { [IO.File]::Move((Join-Path $checks $f), (Join-Path $bundle $f)) }
    $check = Start-Process -FilePath $testHost -WorkingDirectory (Split-Path $testHost) -PassThru
    try {
        if (!$check.WaitForExit(110000)) { throw 'Native integration timed out.' }
        if ($check.ExitCode -ne 0) { $failures += 'WebView2 integration' }
    } finally {
        if (!$check.HasExited) { $check.Kill($true); [void]$check.WaitForExit(5000) }
        if (Test-Path -LiteralPath $testReport) { Get-Content -LiteralPath $testReport }
        $check.Dispose()
    }
    foreach ($f in $testFiles) { [IO.File]::Delete((Join-Path $bundle $f)) }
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
            if (!$release.HasExited) { $release.Kill($true); [void]$release.WaitForExit(5000) }
            $release.Dispose()
        }
    }
    if ($failures.Count -gt 0) { throw "Verification failed in $($failures -join ', ')." }
    if ($TestFreshRunner -and !$FrameworkDependent) {
        [IO.File]::Move((Join-Path $extract 'NativeCheck.png'), (Join-Path $output 'NativeCheck.png'))
    }
} finally {
    foreach ($entry in $prev.GetEnumerator()) { [Environment]::SetEnvironmentVariable($entry.Key, $entry.Value) }
    # WebView2 can release files just after its host exits.
    for ($attempt = 0; (Test-Path -LiteralPath $extract); $attempt++) {
        try { Remove-Item -LiteralPath $extract -Recurse -Force }
        catch {
            if ($attempt -ge 20) { throw }
            Start-Sleep -Milliseconds 250
        }
    }
}
