param([ValidateRange(1, 65535)][int]$Port = 8010)

Set-Location -LiteralPath $PSScriptRoot
$env:PYTHONPATH = Join-Path $PSScriptRoot '.packages'
$url = "http://127.0.0.1:$Port"
$listeners = [System.Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners()
if ($listeners | Where-Object { $_.Port -eq $Port -and $_.Address.ToString() -in @('127.0.0.1', '0.0.0.0', '::') }) {
    $schema = $null
    try {
        $schema = Invoke-RestMethod "$url/openapi.json" -TimeoutSec 3 -ErrorAction Stop
    } catch {
        # A listener may be a non-HTTP service or an app still starting.
    }
    if ($schema.info.title -eq 'PizzaDesk' -and $schema.paths.'/api/profile') {
        Write-Host "PizzaDesk is already running. Open $url in your browser."
        exit 0
    }
    Write-Error "Port $Port is busy. Try another free port, for example: .\start.ps1 -Port $(if ($Port -eq 8011) { 8012 } else { 8011 })"
    exit 1
}
python -m uvicorn app:app --host 127.0.0.1 --port $Port
exit $LASTEXITCODE

