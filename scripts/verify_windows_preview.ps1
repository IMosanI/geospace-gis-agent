param([string]$PackageDirectory = $PSScriptRoot)
$ErrorActionPreference = 'Stop'
$receipt = Get-Content (Join-Path $PackageDirectory 'windows-preview.json') -Raw | ConvertFrom-Json
if ($receipt.schema -ne 1 -or $receipt.platform -ne 'win32-x64' -or $receipt.status -ne 'source-preview' -or $receipt.source_commit -notmatch '^[a-f0-9]{40}$') {
    throw 'Invalid preview manifest.'
}
if ($receipt.files.Count -ne 2 -or @($receipt.files | Where-Object kind -eq 'web').Count -ne 1 -or @($receipt.files | Where-Object kind -eq 'gis-runtime').Count -ne 1) { throw 'Expected a Web and one GIS runtime package.' }
foreach ($entry in $receipt.files) {
    if ($entry.filename -notmatch '^geospace-[A-Za-z0-9.-]+\.zip$' -or $entry.sha256 -notmatch '^[a-fA-F0-9]{64}$') { throw 'Invalid package file entry.' }
    $file = Join-Path $PackageDirectory $entry.filename
    if ((Get-Item -LiteralPath $file).Length -ne $entry.bytes) { throw "Size mismatch: $($entry.filename)" }
    if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant() -ne $entry.sha256.ToLowerInvariant()) { throw "SHA-256 mismatch: $($entry.filename)" }
    Write-Host "SHA-256 OK: $($entry.filename)"
}
Write-Host "Source commit: $($receipt.source_commit)"
Write-Host 'Cross-built source preview; installation and native execution need Windows x64 validation.'
