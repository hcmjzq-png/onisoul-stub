param(
    [ValidateRange(1024, 65535)][int]$Port = 18100,
    [switch]$LocalParcels,
    [switch]$LocalGigantic,
    [switch]$NoBrowser
)
$ErrorActionPreference = 'Stop'
$taskRoot = Split-Path -Parent $PSScriptRoot
$taskPython = Join-Path $taskRoot '.venv\Scripts\python.exe'
$taskUrl = "http://127.0.0.1:$Port/"
if (-not (Test-Path -LiteralPath $taskPython)) { throw '请先创建 .venv 并安装 requirements-portal.txt。' }
if (-not (Test-Path -LiteralPath (Join-Path $taskRoot 'portal\web\dist\index.html'))) {
    throw '请先在 portal/web 执行 pnpm install 和 pnpm run build。'
}
if ($LocalParcels) {
    $taskProfilePath = Join-Path $env:LOCALAPPDATA 'OniSoul\environments\profiles.local.json'
    $taskProfile = Get-Content -LiteralPath $taskProfilePath -Raw -Encoding UTF8 | ConvertFrom-Json
    $taskGameLauncher = Join-Path $taskProfile.repo 'tools\game_environments.py'
    & $taskProfile.python $taskGameLauncher --config $taskProfilePath --action backend
    if ($LASTEXITCODE -ne 0) { throw '本地测试服启动失败，请查看上面的错误和测试服日志。' }
}
$taskReady = $false
$taskResponded = $false
try {
    $taskConfig = Invoke-RestMethod -Uri ($taskUrl + 'portal-api/public/config') -TimeoutSec 2
    $taskResponded = $true
    $taskReady = [bool]$taskConfig.preview
} catch {}
if ($taskResponded -and -not $taskReady) { throw '目标端口不是本机预览模式。' }
if ($taskResponded -and ([bool]$taskConfig.local_parcels -ne [bool]$LocalParcels)) {
    throw '该端口的本机后台已在运行，发包开关与本次启动参数不同。'
}
if ($taskResponded -and ([bool]$taskConfig.local_gigantic -ne [bool]$LocalGigantic)) {
    throw '该端口的本机后台已在运行，巨恶热控开关与本次启动参数不同。'
}
if (-not $taskReady) {
    $taskLogs = Join-Path $taskRoot 'logs'
    New-Item -ItemType Directory -Force -Path $taskLogs | Out-Null
    $taskArguments = @('-m', 'portal.server', '--preview', '--host', '127.0.0.1', '--port', "$Port")
    if ($LocalParcels) { $taskArguments += '--local-parcels' }
    if ($LocalGigantic) { $taskArguments += '--local-gigantic' }
    $taskProcess = Start-Process -FilePath $taskPython -ArgumentList $taskArguments -WorkingDirectory $taskRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $taskLogs "portal-preview-$Port.out.log") -RedirectStandardError (Join-Path $taskLogs "portal-preview-$Port.err.log")
    for ($taskAttempt = 0; $taskAttempt -lt 30; $taskAttempt++) {
        if ($taskProcess.HasExited) { throw "预览启动失败，请查看 logs/portal-preview-$Port.err.log。" }
        try {
            $taskConfig = Invoke-RestMethod -Uri ($taskUrl + 'portal-api/public/config') -TimeoutSec 1
            if ($taskConfig.preview -and ([bool]$taskConfig.local_parcels -eq [bool]$LocalParcels) -and ([bool]$taskConfig.local_gigantic -eq [bool]$LocalGigantic)) { $taskReady = $true; break }
        } catch {}
        Start-Sleep -Milliseconds 200
    }
    if (-not $taskReady) { throw '预览服务未能及时就绪，请检查日志。' }
    Write-Host "预览进程 PID: $($taskProcess.Id)"
}
Write-Host "官网: $taskUrl"
Write-Host "后台: $($taskUrl)admin  (点击“进入本地预览”)"
if ($LocalParcels) { Write-Host "包裹发放: $($taskUrl)admin/parcels" }
if ($LocalGigantic) { Write-Host "巨恶热控: $($taskUrl)admin/gigantic" }
if (-not $NoBrowser) { Start-Process ($taskUrl + $(if ($LocalGigantic) { 'admin/gigantic' } elseif ($LocalParcels) { 'admin/parcels' })) }
