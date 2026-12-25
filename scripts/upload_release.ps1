param(
    [Parameter(Mandatory = $true)]
    [string]$ZipPath,
    [string]$Tag = ("backup-" + (Get-Date -Format "yyyyMMdd-HHmmss")),
    [string]$Notes = "Automated compressed Minecraft world backup"
)

if (-not (Test-Path $ZipPath)) {
    Write-Error "Backup zip not found: $ZipPath"
    exit 1
}

gh release create $Tag $ZipPath --title "Minecraft Backup $Tag" --notes $Notes
