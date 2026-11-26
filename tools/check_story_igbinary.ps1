param(
    [Parameter(Mandatory=$true)][string]$ClientSource,
    [Parameter(Mandatory=$true)][string]$InputDirectory
)
$ErrorActionPreference = 'Stop'
# Compile the original decoder in this process only. No client DLL or runtime
# is patched. The decompiler emitted a file-scoped namespace (C# 10); adapt its
# syntax for the Windows PowerShell compiler without changing decoder logic.
$source = [IO.File]::ReadAllText((Join-Path $ClientSource 'IgBinary/Unserializer.cs'))
$source = $source.Replace('namespace IgBinary;', 'namespace IgBinary {')
$source = $source.Replace('internal class Unserializer', 'public class Unserializer') + "`n}"
Add-Type -TypeDefinition $source -IgnoreWarnings
$count = 0
foreach ($file in Get-ChildItem -LiteralPath $InputDirectory -Filter '*.igb') {
    $decoder = New-Object IgBinary.Unserializer
    $decoded = $decoder.unserialize([IO.File]::ReadAllBytes($file.FullName))
    $json = ConvertTo-Json -InputObject $decoded -Depth 100 -Compress
    [IO.File]::WriteAllText(($file.FullName + '.json'), $json, (New-Object Text.UTF8Encoding $false))
    $count++
}
Write-Output "original IgBinary decoder: $count battle feeds decoded"
