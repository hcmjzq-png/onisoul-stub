param(
    [Parameter(Mandatory)][string]$Original,
    [Parameter(Mandatory)][string]$Output,
    [Parameter(Mandatory)][string]$CecilPath,
    [switch]$Verify
)
$ErrorActionPreference = 'Stop'
$taskCecil = (Resolve-Path -LiteralPath $CecilPath).Path
if ($PSVersionTable.PSEdition -eq 'Core') {
    [System.Runtime.Loader.AssemblyLoadContext]::Default.LoadFromAssemblyPath($taskCecil) | Out-Null
    $taskRefs = @(Get-ChildItem -LiteralPath (Join-Path $PSHOME 'ref') -Filter '*.dll' | ForEach-Object FullName) + @($taskCecil)
} else {
    # Windows PowerShell requires the net40 Cecil build, not ILSpy's netstandard build.
    [Reflection.Assembly]::LoadFrom($taskCecil) | Out-Null
    $taskRefs = @($taskCecil, 'System.Core.dll')
}
Add-Type -Path (Join-Path $PSScriptRoot 'patch_item25_client.cs') -ReferencedAssemblies $taskRefs
[PatchItem25Client]::Run((Resolve-Path -LiteralPath $Original).Path, [IO.Path]::GetFullPath($Output), $Verify.IsPresent)
