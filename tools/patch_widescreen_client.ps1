param([Parameter(Mandatory)][string]$Original, [Parameter(Mandatory)][string]$Output,
      [Parameter(Mandatory)][string]$CecilPath, [Parameter(Mandatory)][string]$Helper)
$ErrorActionPreference = 'Stop'
[Reflection.Assembly]::LoadFrom((Resolve-Path -LiteralPath $CecilPath).Path) | Out-Null
Add-Type -Path @((Join-Path $PSScriptRoot 'client_il_support.cs'), (Join-Path $PSScriptRoot 'patch_widescreen_client.cs')) -ReferencedAssemblies @($CecilPath, 'System.Core.dll')
[PatchWidescreenClient]::Run((Resolve-Path -LiteralPath $Original).Path, [IO.Path]::GetFullPath($Output), (Resolve-Path -LiteralPath $Helper).Path)
