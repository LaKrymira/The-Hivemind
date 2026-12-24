#requires -Version 7.2
[CmdletBinding()]
param([string] $Python = 'python', [switch] $WithTests)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if (!$IsWindows -or [Runtime.InteropServices.RuntimeInformation]::OSArchitecture -ne 'X64') {
    throw 'Use Windows x64 and PowerShell 7.2 or newer.'
}
$root = Split-Path -Parent $PSScriptRoot
$project = Join-Path $PSScriptRoot 'TheHivemind.csproj'
$out = Join-Path $root 'build\windows'
$portable = Join-Path $out 'portable\The Hivemind'
$embedded = Join-Path $out 'python-3.14.11-embed-amd64.zip'
$archive = Join-Path $out 'The-Hivemind-1.5.2-win-x64.zip'
$pythonHash = '52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964'
$pythonUrl = 'https://www.python.org/ftp/python/3.14.11/python-3.14.11-embed-amd64.zip'

function Publish-Hive([string]$Destination, [string]$Configuration, [string]$TestHost) {
    # Publish to a fresh folder so a developer's old output can never enter a new zip.
    if (Test-Path -LiteralPath $Destination) {
        $item = Get-Item -LiteralPath $Destination -Force
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Output path is a link.' }
        Move-Item -LiteralPath $Destination -Destination (Join-Path $out ("previous-" + [guid]::NewGuid().ToString('N')))
    }
    dotnet publish $project --nologo -c $Configuration -r win-x64 --self-contained true `
        "-p:HiveIntegration=$TestHost" -p:ContinuousIntegrationBuild=true -o $Destination
    if ($LASTEXITCODE) { throw 'Failed to publish desktop host.' }
    [IO.Compression.ZipFile]::ExtractToDirectory($embedded, (Join-Path $Destination 'Python'))
    $packages = if ($env:NUGET_PACKAGES) { $env:NUGET_PACKAGES } else { Join-Path $HOME '.nuget\packages' }
    $deps = Get-Content -LiteralPath (Join-Path $Destination 'The Hivemind.deps.json') -Raw | ConvertFrom-Json -AsHashtable
    foreach ($id in $deps.libraries.Keys) {
        if ($id -match '^runtimepack\.(Microsoft\.(?:NETCore|WindowsDesktop)\.App\.Runtime\.win-x64)/([0-9.]+)$') {
            $pack = $Matches[1]
            $packDirectory = Join-Path $packages "$pack\$($Matches[2])"
            if (Test-Path -LiteralPath $packDirectory) {
                Get-ChildItem -LiteralPath $packDirectory -File |
                    Where-Object Name -Match '^(LICENSE|THIRD-PARTY-NOTICES|THIRDPARTYNOTICES)\.(txt|md)$' |
                    ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $Destination "Licenses\$pack-$($_.Name)") }
            }
        }
    }
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'README.md') -Destination $Destination
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'ThirdPartyNotices.md') -Destination $Destination
    foreach ($f in @('The Hivemind.exe', 'The Hivemind.dll', 'WebView2Loader.dll',
            'Web\index.html', 'Engine\main.py', 'Engine\balance.py', 'Engine\updates.py',
            'Engine\https_client.py', 'Engine\Handbook\Models.md',
            'Python\python.exe', 'Python\LICENSE.txt', 'Licenses\WebView2-LICENSE.txt',
            'Licenses\WebView2-NOTICE.txt', 'coreclr.dll', 'System.Windows.Forms.dll')) {
        if (!(Test-Path -LiteralPath (Join-Path $Destination $f) -PathType Leaf)) { throw "Missing $f" }
    }
}

$ProgressPreference = 'SilentlyContinue'
[void][IO.Directory]::CreateDirectory($out)
& $Python -I -B -X utf8 -c "import runpy,sys; sys.path.insert(0,sys.argv[1]); runpy.run_module('windows_assets',run_name='__main__')" (Join-Path $root 'Tools')
if ($LASTEXITCODE) { throw 'Failed to build offline interface.' }
if (!(Test-Path -LiteralPath $embedded) -or (Get-FileHash $embedded).Hash -ne $pythonHash) {
    Invoke-WebRequest -Uri $pythonUrl -OutFile $embedded -MaximumRetryCount 2 -RetryIntervalSec 3
}
if ((Get-FileHash -LiteralPath $embedded -Algorithm SHA256).Hash -ne $pythonHash) {
    throw 'CPython archive checksum mismatch. Nothing was extracted.'
}
Publish-Hive $portable 'Release' 'false'
if (Test-Path -LiteralPath $archive) { Remove-Item -LiteralPath $archive }
[IO.Compression.ZipFile]::CreateFromDirectory($portable, $archive, [IO.Compression.CompressionLevel]::Optimal, $true)
$sha = (Get-FileHash -LiteralPath $archive).Hash.ToLowerInvariant()
[IO.File]::WriteAllText("$archive.sha256", "$sha  $(Split-Path -Leaf $archive)`n", [Text.Encoding]::ASCII)
Write-Host "The Hivemind win-x64 SHA256 $sha"
if ($WithTests) { Publish-Hive (Join-Path $out 'NativeCheck') 'Debug' 'true' }
