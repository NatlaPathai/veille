param([string]$Python = 'py', [int]$Port = 8000)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
if (-not (Test-Path -LiteralPath '.venv/Scripts/python.exe')) {
    & $Python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Python 3.12 ou plus recent est necessaire.' }
}
$appPython = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
& $appPython -m pip install -r requirements.lock.txt
if ($LASTEXITCODE -ne 0) { throw 'Installation des dependances impossible.' }
& $appPython manage.py migrate --noinput
if ($LASTEXITCODE -ne 0) { throw 'Initialisation impossible.' }
& $appPython manage.py collectstatic --noinput
$workerProcess = Start-Process -FilePath $appPython -ArgumentList @('manage.py', 'run_huey', '--flush-locks') -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput 'data/worker.log' -RedirectStandardError 'data/worker-error.log'
try {
    Write-Host "Application : http://localhost:$Port - Ctrl+C pour arreter."
    & $appPython manage.py runserver "127.0.0.1:$Port" --noreload
} finally {
    if (-not $workerProcess.HasExited) { Stop-Process -Id $workerProcess.Id }
}
