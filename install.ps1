[CmdletBinding()]
param([switch]$LocalOnly, [switch]$Dev)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$venv = Join-Path $root '.venv'
$python = Join-Path $venv 'Scripts\python.exe'
$entry = Join-Path $venv 'Scripts\asclii.exe'
$receipt = Join-Path $venv 'launcher.json'

function Confirm-AscliiExitCode {
    if ($LASTEXITCODE -ne 0) { throw "Echec de la commande (code $LASTEXITCODE)." }
}

if (-not (Test-Path -LiteralPath $python)) {
    if (Get-Command py.exe -ErrorAction SilentlyContinue) {
        & py.exe -3.12 -m venv $venv
    } else {
        & python.exe -m venv $venv
    }
    Confirm-AscliiExitCode
}
& $python -c "import sys; sys.exit(0 if sys.version_info >= (3,12) else 1)"
if ($LASTEXITCODE -ne 0) { throw 'Il faut Python 3.12 ou plus recent.' }
$pipArgs = @('--disable-pip-version-check','--quiet')
$wheels = Join-Path $root 'wheels'
if (Test-Path -LiteralPath $wheels) {
    $pipArgs += @('--no-index','--find-links',$wheels)
}
& $python -m pip install @pipArgs -r (Join-Path $root 'requirements.lock')
Confirm-AscliiExitCode
& $python -m pip install @pipArgs --no-build-isolation --no-deps --editable $root
Confirm-AscliiExitCode
if ($Dev) {
    & $python -m pip install --disable-pip-version-check --quiet --no-build-isolation --editable "$root[test]"
    Confirm-AscliiExitCode
}
& $entry --version
Confirm-AscliiExitCode
if ($LocalOnly) {
    Write-Output "Installation locale disponible via $entry"
    return
}

$userPath = [Environment]::GetEnvironmentVariable('Path','User')
$paths = @($userPath -split ';' | Where-Object { $_ } | ForEach-Object { [Environment]::ExpandEnvironmentVariables($_).TrimEnd('\') })
$targets = @((Join-Path $env:USERPROFILE '.local\bin'),(Join-Path $env:APPDATA 'npm'))
$bin = $targets | Where-Object { $paths -contains $_ } | Select-Object -First 1
if (-not $bin) {
    Write-Output "Le PATH utilisateur reste inchange. Utilise $entry ou .\asclii.cmd depuis le projet."
    return
}
$null = New-Item -ItemType Directory -Path $bin -Force
$dest = Join-Path $bin 'asclii.exe'
if (Test-Path -LiteralPath $dest) {
    if (-not (Test-Path -LiteralPath $receipt)) { throw "Le fichier $dest existe deja. Copie refusee." }
    $installed = Get-Content -Raw -LiteralPath $receipt | ConvertFrom-Json
    if ($installed.path -ne $dest -or (Get-FileHash -LiteralPath $dest).Hash -ne $installed.hash) {
        throw 'Le lanceur actuel appartient a une autre installation.'
    }
}
Copy-Item -LiteralPath $entry -Destination $dest -Force
$hash = (Get-FileHash -LiteralPath $dest).Hash
@{path=$dest;hash=$hash} | ConvertTo-Json | Set-Content -LiteralPath $receipt -Encoding UTF8
& $dest --version
Confirm-AscliiExitCode
Write-Output "Commande disponible dans PowerShell : asclii"
Write-Output "Lanceur : $dest"
