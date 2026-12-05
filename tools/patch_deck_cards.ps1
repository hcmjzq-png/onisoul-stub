param(
    [Parameter(Mandatory)][string]$Original,
    [Parameter(Mandatory)][string]$Helper,
    [Parameter(Mandatory)][string]$Output,
    [Parameter(Mandatory)][string]$CecilPath
)
$ErrorActionPreference = 'Stop'
[Reflection.Assembly]::LoadFrom((Resolve-Path -LiteralPath $CecilPath).Path) | Out-Null
Add-Type -Path @((Join-Path $PSScriptRoot 'client_il_support.cs'), (Join-Path $PSScriptRoot 'patch_deck_cards.cs')) `
    -ReferencedAssemblies @($CecilPath, 'System.Core.dll')
[PatchDeckCards]::Run($Original, $Helper, $Output)
