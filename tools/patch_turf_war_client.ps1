param(
    [Parameter(Mandatory)][string]$Original,
    [Parameter(Mandatory)][string]$Output,
    [Parameter(Mandatory)][string]$References,
    [Parameter(Mandatory)][string]$Cecil,
    [switch]$FieldOnly
)
$ErrorActionPreference = 'Stop'
$cecilFile = (Resolve-Path -LiteralPath $Cecil).Path
if ($PSVersionTable.PSEdition -eq 'Core') {
    [System.Runtime.Loader.AssemblyLoadContext]::Default.LoadFromAssemblyPath($cecilFile) | Out-Null
    $assemblyReferences = @(Get-ChildItem -LiteralPath (Join-Path $PSHOME 'ref') -Filter '*.dll' | ForEach-Object FullName) + @($cecilFile)
} else {
    [Reflection.Assembly]::LoadFrom($cecilFile) | Out-Null
    $assemblyReferences = @($cecilFile, 'System.Core.dll')
}
Add-Type -Path (Join-Path $PSScriptRoot 'patch_turf_war_client.cs') -ReferencedAssemblies $assemblyReferences
[PatchTurfWarClient]::Run((Resolve-Path -LiteralPath $Original).Path, [IO.Path]::GetFullPath($Output), (Resolve-Path -LiteralPath $References).Path, $FieldOnly.IsPresent)
