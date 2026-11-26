param([Parameter(Mandatory)][string]$InputAssembly,
      [Parameter(Mandatory)][string]$OutputAssembly,
      [Parameter(Mandatory)][string]$CecilPath)
$ErrorActionPreference='Stop'
[System.Runtime.Loader.AssemblyLoadContext]::Default.LoadFromAssemblyPath((Resolve-Path -LiteralPath $CecilPath).Path) | Out-Null
$refs=@(Get-ChildItem -LiteralPath (Join-Path $PSHOME 'ref') -Filter '*.dll' | ForEach-Object FullName)+@($CecilPath)
Add-Type -Path (Join-Path $PSScriptRoot 'patch_patrol_client.cs') -ReferencedAssemblies $refs
[PatchPatrolClient]::Run((Resolve-Path -LiteralPath $InputAssembly).Path,[IO.Path]::GetFullPath($OutputAssembly))
