[CmdletBinding()]
param(
    [string]$Python = (Join-Path $PSScriptRoot '.venv\Scripts\python.exe'),
    [string]$Destination = (Join-Path $PSScriptRoot 'dist'),
    [string]$Compiler
)
$ErrorActionPreference = 'Stop'
$destination = (Resolve-Path -LiteralPath $Destination).Path
$csc = Join-Path $env:SystemRoot 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
if (-not $Compiler) {
    $choices = @(
        (Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe'),
        (Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe')
    )
    $Compiler = $choices | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
}
if (-not $Compiler) { throw 'Inno Setup 6 est requis pour compiler le programme Windows.' }
$launcher = Join-Path $destination 'launcher.exe'
$icon = Join-Path $destination 'asclii.ico'
& $csc /nologo /target:exe /platform:anycpu /optimize+ "/win32icon:$icon" "/out:$launcher" (Join-Path $PSScriptRoot 'packaging\Launcher.cs')
if ($LASTEXITCODE -ne 0) { throw 'Compilation du lanceur impossible.' }
& $Python (Join-Path $PSScriptRoot 'packaging\release.py') $destination
if ($LASTEXITCODE -ne 0) { throw 'Construction du ZIP impossible.' }
$version = (Get-Content -Raw -LiteralPath (Join-Path $destination 'current.txt')).Trim()
$exe = Join-Path $destination 'asclii\asclii.exe'
$check = & $exe --verify-install
if ($LASTEXITCODE -ne 0 -or $check -ne "asclii $version") { throw 'Version du binaire incoherente.' }
& $Compiler /Q "/DSource=$destination" "/DVersion=$version" "/O$destination" (Join-Path $PSScriptRoot 'packaging\windows.iss')
if ($LASTEXITCODE -ne 0) { throw 'Echec de la construction Inno Setup.' }
$lines = foreach ($name in 'asclii-setup-x64.exe','asclii-windows-x64.zip') {
    (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $destination $name)).Hash.ToLowerInvariant() + "  $name"
}
$lines | Set-Content -LiteralPath (Join-Path $destination 'SHA256SUMS.txt') -Encoding ascii
$lines
