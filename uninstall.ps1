[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
$receipt = Join-Path $PSScriptRoot '.venv\launcher.json'
if (-not (Test-Path -LiteralPath $receipt)) { Write-Output 'Aucun lanceur installe par ce projet.'; return }
$data = Get-Content -Raw -LiteralPath $receipt | ConvertFrom-Json
$allowed = @((Join-Path $env:USERPROFILE '.local\bin\asclii.exe'),(Join-Path $env:APPDATA 'npm\asclii.exe'))
if ($allowed -notcontains $data.path) { throw 'Emplacement du lanceur inattendu.' }
if (Test-Path -LiteralPath $data.path) {
    if ((Get-FileHash -LiteralPath $data.path).Hash -ne $data.hash) { throw 'Lanceur modifie depuis son installation.' }
    Remove-Item -LiteralPath $data.path
}
Remove-Item -LiteralPath $receipt
Write-Output 'Lanceur retire. Le code, le coffre et les conversations sont conserves.'
