param(
    [Parameter(Mandatory)][string]$Original,
    [Parameter(Mandatory)][string]$Output,
    [Parameter(Mandatory)][string]$CecilPath
)
$ErrorActionPreference = 'Stop'
[Reflection.Assembly]::LoadFrom((Resolve-Path -LiteralPath $CecilPath).Path) | Out-Null
Add-Type -Path @((Join-Path $PSScriptRoot 'client_il_support.cs'), (Join-Path $PSScriptRoot 'patch_onikuji_icons.cs')) `
    -ReferencedAssemblies @($CecilPath, 'System.Core.dll')
[PatchOnikujiIcons]::Run($Original, $Output)
