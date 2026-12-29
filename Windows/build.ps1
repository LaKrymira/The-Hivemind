#requires -Version 7.2
[CmdletBinding()]
param([string] $Python = 'python', [switch] $WithTests, [switch] $FrameworkDependent)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if (!$IsWindows -or [Runtime.InteropServices.RuntimeInformation]::OSArchitecture -ne 'X64') {
    throw 'Use Windows x64 and PowerShell 7.2 or newer.'
}
$root = Split-Path -Parent $PSScriptRoot
$project = Join-Path $PSScriptRoot 'TheHivemind.csproj'
$out = Join-Path $root 'build\windows'
$name = 'The-Hivemind-1.6.1-win-x64'
if ($FrameworkDependent) { $name += '-framework-dependent' }
$selfContained = if ($FrameworkDependent) { 'false' } else { 'true' }
$pythonHash = '52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964'
$pythonUrl = 'https://www.python.org/ftp/python/3.14.11/python-3.14.11-embed-amd64.zip'
$testFiles = @('NativeCheck.exe', 'NativeCheck.dll', 'NativeCheck.runtimeconfig.json', 'NativeCheck.deps.json')
$work = Join-Path $out ('.build-' + [guid]::NewGuid().ToString('N'))
$assets = Join-Path $work 'assets'
$portable = Join-Path $work 'The Hivemind'
$archive = Join-Path $work "$name.zip"
$assetTool = "import runpy,sys; sys.path.insert(0,sys.argv.pop(1)); runpy.run_module('windows_assets',run_name='__main__')"

function Copy-RuntimeNotices {
    $packages = if ($env:NUGET_PACKAGES) { $env:NUGET_PACKAGES } else { Join-Path $HOME '.nuget\packages' }
    $deps = Get-Content -LiteralPath (Join-Path $portable 'The Hivemind.deps.json') -Raw | ConvertFrom-Json -AsHashtable
    foreach ($id in $deps.libraries.Keys) {
        if ($id -match '^runtimepack\.(Microsoft\.(?:NETCore|WindowsDesktop)\.App\.Runtime\.win-x64)/([0-9.]+)$') {
            $pack = $Matches[1]
            $packDirectory = Join-Path $packages "$pack\$($Matches[2])"
            if (Test-Path -LiteralPath $packDirectory) {
                Get-ChildItem -LiteralPath $packDirectory -File |
                    Where-Object Name -Match '^(LICENSE|THIRD-PARTY-NOTICES|THIRDPARTYNOTICES)\.(txt|md)$' |
                    ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $portable "Licenses\$pack-$($_.Name)") }
            }
        }
    }
}

function Assert-Portable {
    $required = @('The Hivemind.exe', 'The Hivemind.dll', 'The Hivemind.runtimeconfig.json',
        'WebView2Loader.dll', 'Microsoft.Web.WebView2.Core.dll', 'Microsoft.Web.WebView2.WinForms.dll',
        'Web\index.html', 'Engine\main.py', 'Engine\attachments.py', 'Engine\balance.py', 'Engine\connection.py', 'Engine\updates.py',
        'Engine\downloads.py', 'Engine\packages.py', 'Engine\https_client.py', 'Engine\onboarding.py', 'Engine\winpaths.py',
        'Engine\adapters\codex.py', 'Engine\adapters\dsh.py', 'Engine\adapters\gravity_windows.py',
        'Engine\adapters\gravity_quota.py', 'Engine\adapters\local.py', 'Engine\adapters\file_events.py',
        'Engine\adapters\wincli.py', 'Engine\adapters\winjob.py', 'Engine\adapters\__init__.py',
        'Engine\Handbook\Models.md', 'Engine\Handbook\novice.md', 'Engine\Handbook\hivemind-supervisor\SKILL.md',
        'Python\python.exe', 'Python\LICENSE.txt', 'Licenses\WebView2-LICENSE.txt', 'Licenses\WebView2-NOTICE.txt')
    if (!$FrameworkDependent) {
        $required += 'Licenses\Microsoft.NETCore.App.Runtime.win-x64-LICENSE.TXT',
            'Licenses\Microsoft.NETCore.App.Runtime.win-x64-THIRD-PARTY-NOTICES.TXT'
    }
    foreach ($f in $required) {
        if (!(Test-Path -LiteralPath (Join-Path $portable $f) -PathType Leaf)) { throw "Missing $f" }
    }
    foreach ($dll in @('coreclr.dll', 'System.Windows.Forms.dll')) {
        if ((Test-Path -LiteralPath (Join-Path $portable $dll)) -eq $FrameworkDependent.IsPresent) {
            throw "Unexpected .NET deployment mode for $dll."
        }
    }
}

function Build-TestHost {
    # Keep only the four host files. Verification reuses the extracted release's
    # runtime, Python, WebView2, engine and web assets. Nothing enters the release ZIP.
    $compiled = Join-Path $work 'debug'
    dotnet build $project --nologo -c Debug -r win-x64 --self-contained $selfContained `
        --artifacts-path (Join-Path $work 'artifacts') "-p:HiveAssets=$assets" `
        -p:HiveIntegration=true -p:AssemblyName=NativeCheck -p:CopyLocalLockFileAssemblies=false `
        -p:ContinuousIntegrationBuild=true -o $compiled
    if ($LASTEXITCODE) { throw 'Failed to build native test host.' }
    $checks = Join-Path $work 'checks'
    [void][IO.Directory]::CreateDirectory($checks)
    foreach ($f in $testFiles) { [IO.File]::Move((Join-Path $compiled $f), (Join-Path $checks $f)) }
    Copy-Item -LiteralPath "$archive.sha256" -Destination $checks
    [IO.Compression.ZipFile]::CreateFromDirectory($checks, (Join-Path $work "$name.NativeCheck.zip"))
}

function Install-Outputs([string[]]$Files) {
    # Only replace a matching ZIP/checksum pair. Never move arbitrary folders or
    # follow links, and retain the old files until all replacements succeed.
    foreach ($f in $Files) {
        $path = Join-Path $out $f
        if (Test-Path -LiteralPath $path) {
            $item = Get-Item -LiteralPath $path -Force
            if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                throw "Refusing to replace $path."
            }
        }
    }
    $old = Join-Path $out "$name.zip"
    if ((Test-Path -LiteralPath $old) -or (Test-Path -LiteralPath "$old.sha256")) {
        $hash = (Get-FileHash -LiteralPath $old -Algorithm SHA256).Hash.ToLowerInvariant()
        if ([IO.File]::ReadAllText("$old.sha256") -cne "$hash  $name.zip`n") {
            throw "Existing checksum mismatch. Leaving $old untouched."
        }
        $zip = [IO.Compression.ZipFile]::OpenRead($old)
        try {
            if (!$zip.GetEntry('The Hivemind/The Hivemind.exe') -or !$zip.GetEntry('The Hivemind/Engine/main.py')) {
                throw "Unrecognized archive at $old."
            }
        } finally { $zip.Dispose() }
    }
    $previousCheck = Join-Path $out "$name.NativeCheck.zip"
    if ($WithTests -and (Test-Path -LiteralPath $previousCheck)) {
        $zip = [IO.Compression.ZipFile]::OpenRead($previousCheck)
        try {
            if (Compare-Object ($testFiles + "$name.zip.sha256") $zip.Entries.FullName -CaseSensitive) {
                throw "Unrecognized test package at $previousCheck."
            }
        } finally { $zip.Dispose() }
    }
    $installed = @()
    try {
        foreach ($f in $Files) {
            $new = Join-Path $work $f
            $dest = Join-Path $out $f
            if ([IO.File]::Exists($dest)) { [IO.File]::Replace($new, $dest, "$new.old") }
            else { [IO.File]::Move($new, $dest) }
            $installed += $f
        }
    } catch {
        $script:keepRecovery = $true
        foreach ($f in $installed) {
            $backup = Join-Path $work "$f.old"
            $dest = Join-Path $out $f
            if ([IO.File]::Exists($backup)) { [IO.File]::Move($backup, $dest, $true) }
            else { [IO.File]::Delete($dest) }
        }
        $script:keepRecovery = $false
        throw
    }
}

$ProgressPreference = 'SilentlyContinue'
foreach ($dir in @((Join-Path $root 'build'), $out)) {
    if ([IO.Directory]::CreateDirectory($dir).Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw "Output path is a link: $dir"
    }
}
$keepRecovery = $false
[void](New-Item -ItemType Directory -Path $work)
try {
    & $Python -I -B -X utf8 -c $assetTool (Join-Path $root 'Tools') $assets
    if ($LASTEXITCODE) { throw 'Failed to build offline interface.' }
    # A verified local copy from older builds can be reused without modifying it.
    $embedded = Join-Path $out 'python-3.14.11-embed-amd64.zip'
    if (!(Test-Path -LiteralPath $embedded -PathType Leaf) -or (Get-FileHash -LiteralPath $embedded).Hash -ne $pythonHash) {
        $embedded = Join-Path $work 'python.zip'
        Invoke-WebRequest -Uri $pythonUrl -OutFile $embedded -MaximumRetryCount 2 -RetryIntervalSec 3
    }
    if ((Get-FileHash -LiteralPath $embedded -Algorithm SHA256).Hash -ne $pythonHash) {
        throw 'CPython archive checksum mismatch. Nothing was extracted.'
    }
    dotnet publish $project --nologo -c Release -r win-x64 --self-contained $selfContained `
        --artifacts-path (Join-Path $work 'artifacts') "-p:HiveAssets=$assets" `
        -p:HiveIntegration=false -p:ContinuousIntegrationBuild=true -o $portable
    if ($LASTEXITCODE) { throw 'Failed to publish desktop host.' }
    [IO.Compression.ZipFile]::ExtractToDirectory($embedded, (Join-Path $portable 'Python'))
    Copy-RuntimeNotices
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'README.md') -Destination $portable
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'ThirdPartyNotices.md') -Destination $portable
    Assert-Portable
    & $Python -I -B -X utf8 -c $assetTool (Join-Path $root 'Tools') $archive --zip-dir $portable
    if ($LASTEXITCODE) { throw 'Failed to package the Windows application.' }
    $sha = (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant()
    [IO.File]::WriteAllText("$archive.sha256", "$sha  $name.zip`n", [Text.Encoding]::ASCII)
    $outputs = @("$name.zip", "$name.zip.sha256")
    if ($WithTests) {
        Build-TestHost
        $outputs += "$name.NativeCheck.zip"
    }
    # Serialize the short replacement step even when two builds overlap.
    $lock = [IO.FileStream]::new((Join-Path $out ".$name.lock"), [IO.FileMode]::CreateNew,
        [IO.FileAccess]::Write, [IO.FileShare]::None, 1, [IO.FileOptions]::DeleteOnClose)
    try { Install-Outputs $outputs }
    finally { $lock.Dispose() }
    Write-Host "$name.zip SHA256 $sha"
} finally {
    if ($keepRecovery) { Write-Warning "Could not restore previous outputs. Recovery files retained at $work." }
    else { Remove-Item -LiteralPath $work -Recurse -Force }
}
