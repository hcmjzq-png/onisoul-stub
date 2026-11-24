param(
    [Parameter(Mandatory)][string]$Original,
    [Parameter(Mandatory)][string]$Output,
    [Parameter(Mandatory)][string]$CecilPath
)
$ErrorActionPreference = 'Stop'
$taskCecil = (Resolve-Path -LiteralPath $CecilPath).Path
[System.Runtime.Loader.AssemblyLoadContext]::Default.LoadFromAssemblyPath($taskCecil) | Out-Null
$taskReferences = @(Get-ChildItem -LiteralPath (Join-Path $PSHOME 'ref') -Filter '*.dll' | ForEach-Object FullName) + @($taskCecil)
Add-Type -Path (Join-Path $PSScriptRoot 'patch_collection_client.cs') -ReferencedAssemblies $taskReferences
[PatchCollectionClient]::Run((Resolve-Path -LiteralPath $Original).Path, [IO.Path]::GetFullPath($Output))
