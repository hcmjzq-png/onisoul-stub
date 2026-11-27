param(
    [Parameter(Mandatory=$true)][string]$Managed,
    [Parameter(Mandatory=$true)][string]$Fallback,
    [Parameter(Mandatory=$true)][string]$Cecil,
    [Parameter(Mandatory=$true)][string]$Out
)
$ErrorActionPreference = 'Stop'
if (Test-Path -LiteralPath $Out) { throw 'Create-only layout output required' }
Add-Type -Path $Cecil
Add-Type -Path (Join-Path $PSScriptRoot 'dump_legacy_unity_layout.cs') -ReferencedAssemblies @($Cecil, 'System.Core')
# IL metadata only; never execute the inspected game assemblies.
$names = @('SpriteText', 'SpriteTextSetFromMsgTable', 'UIButton', 'PackedSprite',
    'SimpleSprite', 'UIManager', 'SceneResources', 'SceneStarter',
    'giganticRaidBossRankingPicker', 'giganticRaidBossLogs', 'AsyncLoadSprite',
    'giganticRaidBossStatus', 'giganticRaidBossScene', 'giganticRaidBossInfo', 'NormRewardButtons')
$data = [DumpLegacyUnityLayout]::Read($Managed, $names, $Fallback)
[IO.File]::WriteAllText($Out, (ConvertTo-Json -InputObject $data -Depth 100), [Text.UTF8Encoding]::new($false))
