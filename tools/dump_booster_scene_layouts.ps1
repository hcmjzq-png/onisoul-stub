param(
    [Parameter(Mandatory)][string]$Ps3Managed,
    [Parameter(Mandatory)][string]$PcManaged,
    [Parameter(Mandatory)][string]$Cecil,
    [Parameter(Mandatory)][string]$Out
)
$ErrorActionPreference = 'Stop'
$ps3Path = Join-Path $Out 'ps3-layout.json'
$pcPath = Join-Path $Out 'pc-layout.json'
if ((Test-Path -LiteralPath $ps3Path) -or (Test-Path -LiteralPath $pcPath)) { throw 'Choose a new layout output directory' }
$cecilPath = (Resolve-Path -LiteralPath $Cecil).Path
[System.Runtime.Loader.AssemblyLoadContext]::Default.LoadFromAssemblyPath($cecilPath) | Out-Null
$references = @(Get-ChildItem -LiteralPath (Join-Path $PSHOME 'ref') -Filter '*.dll' | ForEach-Object FullName) + @($cecilPath)
Add-Type -Path (Join-Path $PSScriptRoot 'dump_legacy_unity_layout.cs') -ReferencedAssemblies $references
$names = @('AsyncLoadSprite', 'BattleEffectSEPlayerCS', 'BattleFixedChar', 'BattleFixedString', 'BoosterPackItem',
    'BoosterPackItemParam', 'BoosterPackNavigator', 'BoosterPackObject', 'BoosterPackResultObj', 'BoosterPackResultWindow',
    'BoosterPackScene', 'BoosterPack_BuyButton', 'BoosterPack_Work', 'CharacterConflatePreviewSkillType', 'GlowEffect',
    'MotionBlur', 'PackedSprite', 'SceneResources', 'SceneStarter', 'SimpleSprite', 'SpriteText', 'SpriteTextSetFromMsgTable',
    'UIButton', 'UIListItemContainer', 'UIManager', 'UIScrollList', 'UISlider', 'boosterPackChara', 'boosterPackParam',
    'eff_BP_EffectEvent_CS', 'eff_BP_Effect_Destroy_CS')
$ps3 = [DumpLegacyUnityLayout]::Read($Ps3Managed, $names, $PcManaged)
$pc = [DumpLegacyUnityLayout]::Read($PcManaged, $names, $Ps3Managed)
New-Item -ItemType Directory -Path $Out -Force | Out-Null
[IO.File]::WriteAllText($ps3Path, (ConvertTo-Json -InputObject $ps3 -Depth 100))
[IO.File]::WriteAllText($pcPath, (ConvertTo-Json -InputObject $pc -Depth 100))
