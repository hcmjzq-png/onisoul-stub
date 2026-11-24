param(
    [string] $Config = (Join-Path $env:LOCALAPPDATA 'OniSoul\environments\profiles.local.json')
)

$ErrorActionPreference = 'Stop'
$Config = (Resolve-Path -LiteralPath $Config).Path
$settings = Get-Content -LiteralPath $Config -Raw | ConvertFrom-Json
$pythonw = Join-Path (Split-Path -Parent $settings.python) 'pythonw.exe'
$tool = Join-Path $PSScriptRoot 'local_raid_debug.py'
Start-Process -FilePath $pythonw -ArgumentList @(('"{0}"' -f $tool), '--config', ('"{0}"' -f $Config))
