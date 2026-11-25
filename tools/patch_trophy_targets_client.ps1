param(
    [Parameter(Mandatory)][string]$Original,
    [Parameter(Mandatory)][string]$Output,
    [Parameter(Mandatory)][string]$CecilPath,
    [Parameter(Mandatory)][string]$References
)
$ErrorActionPreference='Stop'
$taskCecil=(Resolve-Path -LiteralPath $CecilPath).Path
[System.Runtime.Loader.AssemblyLoadContext]::Default.LoadFromAssemblyPath($taskCecil) | Out-Null
$taskRefs=@(Get-ChildItem -LiteralPath (Join-Path $PSHOME 'ref') -Filter '*.dll' | ForEach-Object FullName)+@($taskCecil)
Add-Type -Path @((Join-Path $PSScriptRoot 'patch_mutation_client.cs'),(Join-Path $PSScriptRoot 'patch_trophy_targets_client.cs')) -ReferencedAssemblies $taskRefs
[PatchTrophyTargetsClient]::Run((Resolve-Path -LiteralPath $Original).Path,[IO.Path]::GetFullPath($Output),(Resolve-Path -LiteralPath $References).Path)
