param(
    [Parameter(Mandatory)][string]$Managed,
    [Parameter(Mandatory)][string]$Fallback,
    [Parameter(Mandatory)][string]$Cecil,
    [Parameter(Mandatory)][string]$Output,
    [switch]$Console
)
$ErrorActionPreference = 'Stop'
if (Test-Path -LiteralPath $Output) { throw 'Layout output already exists' }
$cecilFile = (Resolve-Path -LiteralPath $Cecil).Path
if ($PSVersionTable.PSEdition -eq 'Core') {
    [System.Runtime.Loader.AssemblyLoadContext]::Default.LoadFromAssemblyPath($cecilFile) | Out-Null
    $references = @(Get-ChildItem -LiteralPath (Join-Path $PSHOME 'ref') -Filter '*.dll' | ForEach-Object FullName) + @($cecilFile)
} else {
    [Reflection.Assembly]::LoadFrom($cecilFile) | Out-Null
    $references = @($cecilFile, 'System.Core.dll')
}
Add-Type -Path (Join-Path $PSScriptRoot 'dump_legacy_unity_layout.cs') -ReferencedAssemblies $references
$names = @('SceneResources', 'SceneStarter', 'UIManager', 'PackedSprite', 'SimpleSprite', 'SpriteText',
    'UIButton', 'UIRadioBtn', 'BattleCost', 'NormRewardButtons', 'RagioButtonLayerChange',
    'SpriteTextSetFromMsgTable', 'siegeBriefBg', 'siegeBriefMenu', 'vsSetting_Siege', 'siegeBriefCountryInfo',
    'siegeBriefPlateBustUp', 'siegeBriefPlateCountry')
if ($Console) {
    $names += @('SiegeVSListListItem', 'SiegeVSListWindow', 'UIListItemContainer', 'UIScrollList', 'UISlider')
}
$data = [DumpLegacyUnityLayout]::Read($Managed, $names, $Fallback)
[IO.File]::WriteAllText($Output, (ConvertTo-Json -InputObject $data -Depth 100), [Text.UTF8Encoding]::new($false))
