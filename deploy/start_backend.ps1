# Start C-Mitra long-running backend services for local/VM use (not Vercel).
# Run from repository root:  powershell -File deploy\start_backend.ps1

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$Py = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Py)) {
  throw "Missing virtualenv at .venv. Create with: python -m venv .venv && .\.venv\Scripts\python.exe -m pip install -r requirements.txt"
}

$Cors = $env:CMITRA_RASA_CORS
if (-not $Cors) {
  $Cors = "http://127.0.0.1:8080,http://localhost:8080"
}

Write-Host "Starting action server :5055"
Start-Process -FilePath $Py -ArgumentList "-m","rasa","run","actions" -WorkingDirectory $Root -WindowStyle Minimized

Write-Host "Starting document gateway :5056"
Start-Process -FilePath $Py -ArgumentList "document_gateway.py" -WorkingDirectory $Root -WindowStyle Minimized

Write-Host "Starting Rasa :5005 (cors=$Cors)"
Start-Process -FilePath $Py -ArgumentList "-m","rasa","run","--enable-api","--cors",$Cors,"--model","models" -WorkingDirectory $Root -WindowStyle Minimized

Write-Host "Backend start commands issued. Frontend (optional): $Py serve_frontend.py"
Write-Host "Configure deployed UI bases in frontend/config.js when a public HTTPS API exists."
