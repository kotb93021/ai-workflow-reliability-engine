<#
.SYNOPSIS
  One-time, isolated, non-administrator install of a pinned Node.js and a pinned n8n under runtime\n8n.

.DESCRIPTION
  Nothing is installed globally. No system PATH, registry or security setting is changed, and no
  administrator rights are needed. Everything lives in the git-ignored runtime\n8n directory:

    runtime\n8n\node        portable Node.js (official zip, SHA-256 verified against nodejs.org)
    runtime\n8n\app         the npm install of the pinned n8n version
    runtime\n8n\npm-cache   npm cache for this install only
    runtime\n8n\versions.json  the exact versions that were installed

  Network access: nodejs.org (the Node.js zip and its checksum file) and registry.npmjs.org (n8n and its
  dependencies). No account is created and nothing is paid for.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\install_local_n8n.ps1
#>
[CmdletBinding()]
param(
    [string]$NodeVersion = "v24.24.0",
    [string]$N8nVersion = "2.50.16",
    [string]$RuntimeDir = ""
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
if (-not $RuntimeDir) { $RuntimeDir = Join-Path (Split-Path $PSScriptRoot -Parent) "runtime\n8n" }

New-Item -ItemType Directory -Force $RuntimeDir | Out-Null
$nodeDir = Join-Path $RuntimeDir "node"
$appDir = Join-Path $RuntimeDir "app"
$downloads = Join-Path $RuntimeDir "downloads"
$npmCache = Join-Path $RuntimeDir "npm-cache"
New-Item -ItemType Directory -Force $downloads, $appDir | Out-Null

# --- Node.js (portable zip) -------------------------------------------------------------------
if (-not (Test-Path (Join-Path $nodeDir "node.exe"))) {
    $zipName = "node-$NodeVersion-win-x64.zip"
    $zipPath = Join-Path $downloads $zipName
    Write-Host "Downloading $zipName from nodejs.org ..."
    Invoke-WebRequest "https://nodejs.org/dist/$NodeVersion/$zipName" -OutFile $zipPath -UseBasicParsing
    $sums = (Invoke-WebRequest "https://nodejs.org/dist/$NodeVersion/SHASUMS256.txt" -UseBasicParsing).Content
    $expected = ($sums -split "`n" | Where-Object { $_ -match [regex]::Escape($zipName) } | Select-Object -First 1)
    if (-not $expected) { throw "No checksum line for $zipName in SHASUMS256.txt" }
    $expectedHash = ($expected -split "\s+")[0].ToLower()
    $actualHash = (Get-FileHash $zipPath -Algorithm SHA256).Hash.ToLower()
    if ($expectedHash -ne $actualHash) { throw "SHA-256 mismatch for $zipName (expected $expectedHash, got $actualHash)" }
    Write-Host "SHA-256 verified: $actualHash"
    $extract = Join-Path $RuntimeDir "node-extract"
    if (Test-Path $extract) { Remove-Item $extract -Recurse -Force }
    Expand-Archive $zipPath -DestinationPath $extract -Force
    Move-Item (Join-Path $extract "node-$NodeVersion-win-x64") $nodeDir
    Remove-Item $extract -Recurse -Force
}
$nodeExe = Join-Path $nodeDir "node.exe"
$npmCmd = Join-Path $nodeDir "npm.cmd"
$installedNode = (& $nodeExe --version).Trim()
if ($installedNode -ne $NodeVersion) { throw "Expected Node.js $NodeVersion but found $installedNode in $nodeDir" }

# --- n8n (pinned, local to runtime\n8n\app) ---------------------------------------------------
$packageJson = Join-Path $appDir "package.json"
if (-not (Test-Path $packageJson)) {
    Set-Content -Path $packageJson -Value '{"name":"awre-local-n8n-runtime","version":"0.0.0","private":true}' -Encoding ascii
}
$n8nPackage = Join-Path $appDir "node_modules\n8n\package.json"
$needInstall = $true
if (Test-Path $n8nPackage) {
    $have = (Get-Content $n8nPackage -Raw | ConvertFrom-Json).version
    if ($have -eq $N8nVersion) { $needInstall = $false }
}
if ($needInstall) {
    Write-Host "Installing n8n@$N8nVersion into $appDir (this takes several minutes) ..."
    $env:PATH = "$nodeDir;$env:PATH"
    $env:npm_config_cache = $npmCache
    $env:N8N_DIAGNOSTICS_ENABLED = "false"
    $log = Join-Path $RuntimeDir "npm-install.log"
    $err = Join-Path $RuntimeDir "npm-install.err.log"
    $process = Start-Process -FilePath $npmCmd -WorkingDirectory $appDir -Wait -PassThru -NoNewWindow `
        -ArgumentList @("install", "n8n@$N8nVersion", "--save-exact", "--no-audit", "--no-fund", "--loglevel=warn") `
        -RedirectStandardOutput $log -RedirectStandardError $err
    if ($process.ExitCode -ne 0) {
        Get-Content $err -Tail 30
        throw "npm install failed with exit code $($process.ExitCode). See $err"
    }
}

$n8nBin = Join-Path $appDir "node_modules\n8n\bin\n8n"
if (-not (Test-Path $n8nBin)) { throw "n8n entry point not found at $n8nBin" }
$installedN8n = (Get-Content $n8nPackage -Raw | ConvertFrom-Json).version
$npmVersion = (& $npmCmd --version).Trim()
$versions = [ordered]@{
    node = $installedNode
    npm = $npmVersion
    n8n = $installedN8n
    method = "portable Node.js zip + local npm install (no global install, no Docker)"
}
$versions | ConvertTo-Json | Set-Content (Join-Path $RuntimeDir "versions.json") -Encoding ascii
Write-Host "Node.js $installedNode, npm $npmVersion, n8n $installedN8n installed under $RuntimeDir"
