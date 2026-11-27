param(
    [Parameter(Mandatory=$true)][string]$Managed,
    [Parameter(Mandatory=$true)][string]$Fallback,
    [Parameter(Mandatory=$true)][string]$Cecil,
    [Parameter(Mandatory=$true)][string]$Out,
    [switch]$PC
)
$ErrorActionPreference = 'Stop'
if (Test-Path -LiteralPath $Out) { throw 'Create-only layout output required' }
Add-Type -Path $Cecil
Add-Type -Path (Join-Path $PSScriptRoot 'dump_legacy_unity_layout.cs') -ReferencedAssemblies @($Cecil, 'System.Core')
$names = @('QuestFullAutoSkipCaution', 'TreasureIndivisualBase', 'BattleEffectSEPlayerCS',
    'TreasureIconAmountItem', 'TreasureWindowBase', 'ToggleButton', 'AsyncLoadSprite',
    'PackedSprite', 'SimpleSprite', 'SpriteText', 'UIButton', 'UIListItemContainer',
    'UIScrollList', 'UISlider', 'UIManager')
if ($PC) { $names = $names | Where-Object { $_ -notin @('TreasureIndivisualBase', 'TreasureIconAmountItem', 'TreasureWindowBase') } }
$data = [DumpLegacyUnityLayout]::Read($Managed, $names, $Fallback)
$json = ConvertTo-Json -InputObject $data -Depth 100
[IO.File]::WriteAllText($Out, $json, [Text.UTF8Encoding]::new($false))
