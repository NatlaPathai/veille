param([switch]$PrepareOnly)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
if (-not (Test-Path -LiteralPath '.env')) {
    function New-RandomSecret {
        $bytes = New-Object byte[] 48
        $generator = [Security.Cryptography.RandomNumberGenerator]::Create()
        $generator.GetBytes($bytes)
        $generator.Dispose()
        return [Convert]::ToBase64String($bytes)
    }
    $text = [IO.File]::ReadAllText((Join-Path $PSScriptRoot '.env.example'))
    $text = $text.Replace('REPLACE_WITH_A_LONG_RANDOM_VALUE', (New-RandomSecret)).Replace('REPLACE_WITH_ANOTHER_RANDOM_VALUE', (New-RandomSecret))
    [IO.File]::WriteAllText((Join-Path $PSScriptRoot '.env'), $text)
    Write-Host 'Configuration locale creee. Les secrets sont propres a cette installation.'
}
if ($PrepareOnly) { exit 0 }
docker compose up --build -d
if ($LASTEXITCODE -ne 0) { throw 'Docker ne demarre pas. Verifiez que Docker Desktop est lance.' }
Write-Host 'Application : http://localhost:8000'
Write-Host 'Pour installer le modele IA : docker compose exec ollama ollama pull qwen3:1.7b'
