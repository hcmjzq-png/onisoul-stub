param(
    [Parameter(Mandatory)][string]$Original,
    [Parameter(Mandatory)][string]$Helper,
    [Parameter(Mandatory)][string]$Output,
    [Parameter(Mandatory)][string]$CecilPath,
    [switch]$Replace,
    [switch]$Daily
)
$ErrorActionPreference = 'Stop'
$taskCecil = (Resolve-Path -LiteralPath $CecilPath).Path
[System.Runtime.Loader.AssemblyLoadContext]::Default.LoadFromAssemblyPath($taskCecil) | Out-Null
$taskReferences = @(Get-ChildItem -LiteralPath (Join-Path $PSHOME 'ref') -Filter '*.dll' | ForEach-Object FullName) + @($taskCecil)
Add-Type -Path (Join-Path $PSScriptRoot 'patch_debug_surface.cs') -ReferencedAssemblies $taskReferences
[PatchDebugSurface]::Run((Resolve-Path -LiteralPath $Original).Path, (Resolve-Path -LiteralPath $Helper).Path, [IO.Path]::GetFullPath($Output), $true, $Replace.IsPresent, $Daily.IsPresent)
