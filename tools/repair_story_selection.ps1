param(
    [Parameter(Mandatory)][string]$InputAssembly,
    [Parameter(Mandatory)][string]$ReferenceAssembly,
    [Parameter(Mandatory)][string]$OutputAssembly,
    [Parameter(Mandatory)][string]$CecilPath
)
$ErrorActionPreference='Stop'
$taskCecil=(Resolve-Path -LiteralPath $CecilPath).Path
[Reflection.Assembly]::LoadFrom($taskCecil) | Out-Null
$referenceRoot=Join-Path $PSHOME 'ref'
$compileReferences=if (Test-Path -LiteralPath $referenceRoot) {
    @(Get-ChildItem -LiteralPath $referenceRoot -Filter '*.dll' | ForEach-Object FullName)+@($taskCecil)
} else { @($taskCecil,'System.Core') }
Add-Type -Path (Join-Path $PSScriptRoot 'patch_native_story_client.cs') -ReferencedAssemblies $compileReferences
[PatchNativeStoryClient]::RepairInstalledSelection((Resolve-Path -LiteralPath $InputAssembly).Path,
    (Resolve-Path -LiteralPath $ReferenceAssembly).Path,[IO.Path]::GetFullPath($OutputAssembly))
