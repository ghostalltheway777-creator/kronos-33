# Kronos — Cloudflare Workers AI opsætning
# Gemmer token + konto-ID som miljøvariabler. Tokenen vises/gemmes ALDRIG andre steder.
Write-Host ""
Write-Host "=== KRONOS — Cloudflare Workers AI ===" -ForegroundColor Cyan
Write-Host ""
Write-Host "1. Browseren har aabnet: dash.cloudflare.com/profile/api-tokens"
Write-Host "2. Tryk 'Create Token'"
Write-Host "3. Find skabelonen 'Workers AI' -> 'Use template'"
Write-Host "4. Tryk 'Continue to summary' -> 'Create Token'"
Write-Host "5. Kopier tokenen og saet den ind herunder"
Write-Host ""
$token = Read-Host "Indsaet din Workers AI token her"
$token = $token.Trim()
if (-not $token) { Write-Host "Ingen token - afbryder" -ForegroundColor Red; pause; exit 1 }

Write-Host "Tjekker token..." -ForegroundColor Yellow
try {
    $resp = Invoke-RestMethod -Uri "https://api.cloudflare.com/client/v4/accounts" -Headers @{ Authorization = "Bearer $token" } -TimeoutSec 15
} catch {
    Write-Host "Token virker ikke: $($_.Exception.Message)" -ForegroundColor Red; pause; exit 1
}
if (-not $resp.success -or -not $resp.result) {
    Write-Host "Token afvist af Cloudflare" -ForegroundColor Red; pause; exit 1
}
$accountId = $resp.result[0].id
$accountName = $resp.result[0].name

[System.Environment]::SetEnvironmentVariable("CLOUDFLARE_API_TOKEN", $token, "User")
[System.Environment]::SetEnvironmentVariable("CLOUDFLARE_ACCOUNT_ID", $accountId, "User")

Write-Host ""
Write-Host "GEMT! Konto: $accountName" -ForegroundColor Green
Write-Host "gpt-oss-120b er nu tilgaengelig i Kronos efter genstart af appen." -ForegroundColor Green
Write-Host ""
pause
