param(
    [ValidateSet('Chrome','Edge','Firefox')][string]$Browser = 'Chrome',
    [string]$ExtensionId = '',
    [switch]$Unregister
)
$ErrorActionPreference = 'Stop'
$Name = 'com.galaxy_downloader.local_engine'
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Exe = Join-Path $Root 'GalaxyNativeHost.exe'
$Registry = switch ($Browser) {
    'Chrome' { "HKCU:\Software\Google\Chrome\NativeMessagingHosts\$Name" }
    'Edge' { "HKCU:\Software\Microsoft\Edge\NativeMessagingHosts\$Name" }
    'Firefox' { "HKCU:\Software\Mozilla\NativeMessagingHosts\$Name" }
}
$ManifestPath = Join-Path $Root ("native-host-" + $Browser.ToLowerInvariant() + ".json")
if ($Unregister) {
    if (Test-Path $Registry) {
        $Existing = (Get-Item $Registry).GetValue('')
        if ($Existing -eq $ManifestPath) { Remove-Item -LiteralPath $Registry -Force }
    }
    Remove-Item -LiteralPath $ManifestPath -Force -ErrorAction SilentlyContinue
    Write-Host "Unregistered $Browser host for this installation."
    exit 0
}
if (-not (Test-Path -LiteralPath $Exe -PathType Leaf)) { throw 'GalaxyNativeHost.exe is missing; extract the complete release first.' }
$Manifest = [ordered]@{ name=$Name; description='Galaxy Local Engine browser connector'; path=$Exe; type='stdio' }
if ($Browser -eq 'Firefox') {
    if ($ExtensionId -and $ExtensionId -ne 'galaxy-media-capture@galaxy-downloader') { throw 'Unexpected Firefox extension ID.' }
    $Manifest.allowed_extensions = @('galaxy-media-capture@galaxy-downloader')
} else {
    if ($ExtensionId -notmatch '^[a-p]{32}$') { throw 'Copy the exact extension ID from the Galaxy extension or browser extensions page.' }
    $Manifest.allowed_origins = @("chrome-extension://$ExtensionId/")
}
$Json = $Manifest | ConvertTo-Json -Depth 4
[System.IO.File]::WriteAllText($ManifestPath, $Json, (New-Object System.Text.UTF8Encoding($false)))
New-Item -Path $Registry -Force | Out-Null
Set-Item -Path $Registry -Value $ManifestPath
Write-Host "Registered $Browser host for the selected extension only. Start Galaxy Local Engine and click Connect."
