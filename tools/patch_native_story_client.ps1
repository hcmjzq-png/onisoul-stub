[CmdletBinding(DefaultParameterSetName='Fixture')]
param(
    [Parameter(Mandatory)][string]$Original,
    [Parameter(Mandatory)][string]$Helper,
    [Parameter(Mandatory)][string]$Output,
    [Parameter(Mandatory,ParameterSetName='Fixture')][int]$QaPort,
    [Parameter(Mandatory,ParameterSetName='ExistingEndpoints')][switch]$KeepOriginalEndpoints,
    [Parameter(Mandatory)][string]$CecilPath,
    [switch]$ChapterPreview
)
$ErrorActionPreference = 'Stop'
[System.Runtime.Loader.AssemblyLoadContext]::Default.LoadFromAssemblyPath((Resolve-Path -LiteralPath $CecilPath).Path) | Out-Null
$compileRefs = @(Get-ChildItem -LiteralPath (Join-Path $PSHOME 'ref') -Filter '*.dll' | ForEach-Object FullName) + @($CecilPath)
Add-Type -Path (Join-Path $PSScriptRoot 'patch_native_story_client.cs') -ReferencedAssemblies $compileRefs
[PatchNativeStoryClient]::Run((Resolve-Path -LiteralPath $Original).Path, (Resolve-Path -LiteralPath $Helper).Path, [IO.Path]::GetFullPath($Output), $QaPort, $ChapterPreview.IsPresent, $KeepOriginalEndpoints.IsPresent)
