[CmdletBinding()]
param(
    [string]$Python = (Join-Path $PSScriptRoot '.venv\Scripts\python.exe'),
    [string]$Destination = (Join-Path $PSScriptRoot 'dist'),
    [string]$Work = (Join-Path $PSScriptRoot 'build'),
    [switch]$SingleFile
)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$mode = if ($SingleFile) { '--onefile' } else { '--onedir' }
if (Test-Path -LiteralPath (Join-Path $Destination 'asclii')) {
    throw 'Choisir un nouveau dossier de compilation pour ne pas ecraser une distribution existante.'
}
$null = New-Item -ItemType Directory -Force -Path $Destination,$Work
$source = Join-Path $root 'src'
$catalog = Join-Path $source 'asclii\catalog.json'
$flower = Join-Path $source 'asclii\lys.art'
$version = Join-Path $root 'packaging\windows-version.txt'
$entry = Join-Path $root 'packaging\entry.py'
$icon = Join-Path $Destination 'asclii.ico'
& $Python (Join-Path $root 'packaging\icon.py') $icon
if ($LASTEXITCODE -ne 0) { throw 'Echec de la construction icone.' }
& $Python -m PyInstaller $mode --console --noupx --name asclii --icon $icon --log-level WARN --version-file $version --paths $source --add-data "$catalog;asclii" --add-data "$flower;asclii" --hidden-import asclii.screen --collect-submodules asclii.commands --collect-submodules pygments.lexers --collect-submodules pygments.styles --hidden-import asclii.editor --hidden-import asclii.media --collect-all playwright --hidden-import sounddevice --distpath $Destination --workpath $Work --specpath $Work $entry
if ($LASTEXITCODE -ne 0) { throw 'Echec PyInstaller.' }
$exe = if ($SingleFile) { Join-Path $Destination 'asclii.exe' } else { Join-Path $Destination 'asclii\asclii.exe' }
& $exe --version
if ($LASTEXITCODE -ne 0) { throw 'Lancement impossible.' }
Write-Output $exe
