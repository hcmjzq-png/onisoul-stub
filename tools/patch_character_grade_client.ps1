param(
    [Parameter(Mandatory)][string]$Original,
    [Parameter(Mandatory)][string]$Output,
    [Parameter(Mandatory)][string]$CecilPath,
    [Parameter(Mandatory)][int]$OpenGrade
)
$ErrorActionPreference = 'Stop'
[Reflection.Assembly]::LoadFrom((Resolve-Path -LiteralPath $CecilPath).Path) | Out-Null
Add-Type -Path @((Join-Path $PSScriptRoot 'client_il_support.cs'), (Join-Path $PSScriptRoot 'patch_character_grade_client.cs')) `
    -ReferencedAssemblies @($CecilPath, 'System.Core.dll')
[PatchCharacterGradeClient]::Run($Original, $Output, $OpenGrade)
