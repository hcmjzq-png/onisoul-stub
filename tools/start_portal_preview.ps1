param(
    [ValidateRange(1024, 65535)][int]$Port = 18100,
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
$taskReady = $false
$taskResponded = $false
try {
    $taskConfig = Invoke-RestMethod -Uri ($taskUrl + 'portal-api/public/config') -TimeoutSec 2
    $taskResponded = $true
    $taskReady = [bool]$taskConfig.preview
} catch {}
if ($taskResponded -and -not $taskReady) { throw '目标端口不是本机预览模式。' }
if (-not $taskReady) {
    $taskLogs = Join-Path $taskRoot 'logs'
    New-Item -ItemType Directory -Force -Path $taskLogs | Out-Null
    $taskProcess = Start-Process -FilePath $taskPython -ArgumentList @('-m', 'portal.server', '--preview', '--host', '127.0.0.1', '--port', "$Port") -WorkingDirectory $taskRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $taskLogs "portal-preview-$Port.out.log") -RedirectStandardError (Join-Path $taskLogs "portal-preview-$Port.err.log")
    for ($taskAttempt = 0; $taskAttempt -lt 30; $taskAttempt++) {
        if ($taskProcess.HasExited) { throw "预览启动失败，请查看 logs/portal-preview-$Port.err.log。" }
        try {
            $taskConfig = Invoke-RestMethod -Uri ($taskUrl + 'portal-api/public/config') -TimeoutSec 1
            if ($taskConfig.preview) { $taskReady = $true; break }
        } catch {}
        Start-Sleep -Milliseconds 200
    }
    if (-not $taskReady) { throw '预览服务未能及时就绪，请检查日志。' }
    Write-Host "预览进程 PID: $($taskProcess.Id)"
}
Write-Host "官网: $taskUrl"
Write-Host "后台: $($taskUrl)admin  (点击“进入本地预览”)"
if (-not $NoBrowser) { Start-Process $taskUrl }
