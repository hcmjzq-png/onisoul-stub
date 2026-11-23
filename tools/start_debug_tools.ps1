param(
    [string]$Config = (Join-Path $env:LOCALAPPDATA 'OniSoul\environments\profiles.local.json')
)
$ErrorActionPreference = 'Stop'
$taskConfig = (Resolve-Path -LiteralPath $Config).Path
$taskSettings = Get-Content -LiteralPath $taskConfig -Raw -Encoding UTF8 | ConvertFrom-Json
$taskPython = $taskSettings.python
$taskLauncher = Join-Path $taskSettings.repo 'tools\game_environments.py'
# Reuse and, if necessary, repair/start the existing local backend.
& $taskPython $taskLauncher --config $taskConfig --action backend
if ($LASTEXITCODE -ne 0) { throw '本地测试端未就绪，请检查现有实例日志。' }
$taskPythonw = Join-Path (Split-Path -Parent $taskPython) 'pythonw.exe'
$taskTool = Join-Path $PSScriptRoot 'local_raid_debug.py'
Start-Process -FilePath $taskPythonw -ArgumentList @(('"{0}"' -f $taskTool), '--config', ('"{0}"' -f $taskConfig)) -WindowStyle Hidden -WorkingDirectory (Split-Path -Parent $PSScriptRoot)
