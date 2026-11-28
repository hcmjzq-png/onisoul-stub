param([Parameter(Mandatory)][string]$Original, [Parameter(Mandatory)][string]$Output,
      [Parameter(Mandatory)][string]$CecilPath, [Parameter(Mandatory)][string]$Helper,
      [Parameter(Mandatory)][string]$Proof,
      [Parameter(Mandatory)][string]$Wave4, [Parameter(Mandatory)][string]$LayerProof)
$ErrorActionPreference = 'Stop'
[Reflection.Assembly]::LoadFrom((Resolve-Path -LiteralPath $CecilPath).Path) | Out-Null
Add-Type -Path @((Join-Path $PSScriptRoot 'client_il_support.cs'), (Join-Path $PSScriptRoot 'patch_perf_tier3.cs')) -ReferencedAssemblies @($CecilPath, 'System.Core.dll')
[PatchPerfTier3]::Run((Resolve-Path -LiteralPath $Original).Path, [IO.Path]::GetFullPath($Output), (Resolve-Path -LiteralPath $Helper).Path, [IO.Path]::GetFullPath($Proof))
[PatchPerfTier3]::Audit((Resolve-Path -LiteralPath $Wave4).Path, (Resolve-Path -LiteralPath $Original).Path, [IO.Path]::GetFullPath($LayerProof))
