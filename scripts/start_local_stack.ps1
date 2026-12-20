<#
.SYNOPSIS
  Start, stop or inspect the isolated local AWRE + n8n stack (Windows PowerShell 5.1 or later).

.DESCRIPTION
  start   Verifies the dependencies, starts AWRE (offline, SIMULATED extraction) and the pinned n8n
          from the git-ignored runtime directory, imports and publishes the workflow
          integrations\n8n\workflows\awre-document-processing.json, waits until both are ready and
          prints the URLs. Both services listen on 127.0.0.1 only.
  stop    Stops only the processes that `start` recorded in runtime\n8n\stack\pids.json.
  status  Shows whether the two recorded services respond.

  Safety properties (implemented in integrations\n8n\stack.py, which this script calls):
    * The child processes get a minimal explicit environment. Nothing from this shell is inherited,
      so no Gemini key and no other credential can reach AWRE or n8n.
    * The owner's .env is never read, printed or passed on. AWRE runs in offline mode.
    * An occupied port is reported as an error. No process that this script did not start is ever
      stopped.
    * No administrator rights, no global install, no public tunnel, no external account.

  One-time prerequisite: scripts\install_local_n8n.ps1 (pinned portable Node.js and n8n, no admin).
  Optional one-time step, only if you want to open the n8n editor: n8n asks you to create a local
  owner account in the browser the first time. That account lives only in the isolated n8n data
  folder. The webhook does not need it, and it cannot be automated here without storing a password.

.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start_local_stack.ps1
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start_local_stack.ps1 -Action stop
#>
[CmdletBinding()]
param(
    [ValidateSet('start', 'stop', 'status')]
    [string]$Action = 'start',
    [ValidateRange(1024, 65535)]
    [int]$AwrePort = 8000,
    [ValidateRange(1024, 65535)]
    [int]$N8nPort = 5678
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$python = Join-Path $repo '.venv\Scripts\python.exe'
$stack = Join-Path $repo 'integrations\n8n\stack.py'

if (-not (Test-Path -LiteralPath $python)) {
    Write-Error "The project virtual environment was not found at .venv. Create it and install: python -m venv .venv ; .\.venv\Scripts\python.exe -m pip install -e '.[api,dev]'"
    exit 2
}
if ($AwrePort -ne 8000) {
    Write-Host "The committed workflow export calls http://127.0.0.1:8000/api/v1/workflows. The launcher rewrites only the imported local copy to http://127.0.0.1:$AwrePort/api/v1/workflows. A webhook caller cannot choose the destination."
}

& $python $stack $Action --awre-port $AwrePort --n8n-port $N8nPort
$code = $LASTEXITCODE

if ($Action -eq 'start' -and $code -eq 0) {
    Write-Host ''
    Write-Host "AWRE Swagger UI : http://127.0.0.1:$AwrePort/docs"
    Write-Host "n8n editor      : http://127.0.0.1:$N8nPort   (first visit asks for a local owner account; see the README)"
    Write-Host "Webhook (POST)  : http://127.0.0.1:$N8nPort/webhook/awre-submit"
    Write-Host 'Extraction is SIMULATED (offline demo provider). Nothing here is production-ready.'
}
exit $code
