param(
    [Parameter(Mandatory)][string]$Original,
    [Parameter(Mandatory)][string]$Helper,
    [Parameter(Mandatory)][string]$Output,
    [Parameter(Mandatory)][string]$CecilPath,
    [string]$PaidHelper
)
$ErrorActionPreference = 'Stop'
$taskCecil = (Resolve-Path -LiteralPath $CecilPath).Path
if ($PSVersionTable.PSEdition -eq 'Desktop') {
    [Reflection.Assembly]::LoadFrom($taskCecil) | Out-Null
    $taskReferences = @([Uri].Assembly.Location, [Linq.Enumerable].Assembly.Location, $taskCecil)
} else {
    [System.Runtime.Loader.AssemblyLoadContext]::Default.LoadFromAssemblyPath($taskCecil) | Out-Null
    $taskReferences = @(Get-ChildItem -LiteralPath (Join-Path $PSHOME 'ref') -Filter '*.dll' | ForEach-Object FullName) + @($taskCecil)
}
Add-Type -Path (Join-Path $PSScriptRoot 'patch_debug_surface.cs') -ReferencedAssemblies $taskReferences
if ($PaidHelper) {
    [PatchDebugSurface]::Upgrade($Original, $Helper, $PaidHelper, $Output)
} else {
    [PatchDebugSurface]::Run((Resolve-Path -LiteralPath $Original).Path, (Resolve-Path -LiteralPath $Helper).Path, [IO.Path]::GetFullPath($Output))
}
