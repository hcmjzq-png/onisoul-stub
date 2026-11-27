param(
    [Parameter(Mandatory)][string]$Managed,
    [Parameter(Mandatory)][string]$Fallback,
    [Parameter(Mandatory)][string]$Cecil,
    [Parameter(Mandatory)][string]$Output
)
$ErrorActionPreference = 'Stop'
if (Test-Path -LiteralPath $Output) { throw 'Refusing to overwrite source evidence' }
$taskCecil = (Resolve-Path -LiteralPath $Cecil).Path
if ($PSVersionTable.PSVersion.Major -ge 7) {
    [System.Runtime.Loader.AssemblyLoadContext]::Default.LoadFromAssemblyPath($taskCecil) | Out-Null
    $taskReferences = @(Get-ChildItem -LiteralPath (Join-Path $PSHOME 'ref') -Filter '*.dll' | ForEach-Object FullName) + @($taskCecil)
} else {
    [System.Reflection.Assembly]::LoadFrom($taskCecil) | Out-Null
    $taskReferences = @($taskCecil)
}
Add-Type -Path (Join-Path $PSScriptRoot 'dump_legacy_unity_layout.cs') -ReferencedAssemblies $taskReferences
$taskNames = @('AsyncLoadSprite', 'vsSetting_SiegeBattleField', 'minoObj', 'RaidBossMonsterInfo', 'onikujiWork')
$taskLayouts = [DumpLegacyUnityLayout]::Read($Managed, $taskNames, $Fallback)
$taskJson = $taskLayouts | ConvertTo-Json -Depth 100
[System.IO.File]::WriteAllText($Output, $taskJson, (New-Object System.Text.UTF8Encoding $false))
