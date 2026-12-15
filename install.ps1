[CmdletBinding()]
param([switch]$LocalOnly, [switch]$Dev, [switch]$FromSource)

$ErrorActionPreference = 'Stop'
if (-not ($LocalOnly -or $Dev -or $FromSource)) {
    # Installation Windows standard, sans Git ni Python.
    if (-not [Environment]::Is64BitOperatingSystem -or $env:OS -ne 'Windows_NT') {
        throw 'Cette distribution requiert Windows x64.'
    }
    $ProgressPreference = 'SilentlyContinue'
    $headers = @{ 'User-Agent' = 'asclii-install'; 'Accept' = 'application/vnd.github+json' }
    $release = Invoke-RestMethod -Uri 'https://api.github.com/repos/mertioz/asclii/releases/latest' -Headers $headers -TimeoutSec 25 -MaximumRedirection 0
    $asset = @($release.assets | Where-Object { $_.name -ceq 'asclii-setup-x64.exe' })
    $url = 'https://github.com/mertioz/asclii/releases/download/' + $release.tag_name + '/asclii-setup-x64.exe'
    if ($release.tag_name -cnotmatch '^v[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}$' -or
        $release.draft -ne $false -or $release.prerelease -ne $false -or
        $asset.Count -ne 1 -or $asset[0].browser_download_url -cne $url -or
        $asset[0].state -cne 'uploaded' -or $asset[0].digest -cnotmatch '^sha256:[0-9a-f]{64}$' -or
        $asset[0].size -le 0 -or $asset[0].size -gt 200MB) {
        throw 'Installation annulee. Publication GitHub ou empreinte SHA-256 incorrecte.'
    }
    $temp = Join-Path ([IO.Path]::GetTempPath()) ('asclii-' + [Guid]::NewGuid().ToString('N'))
    $null = New-Item -ItemType Directory -Path $temp
    $setup = Join-Path $temp 'asclii-setup-x64.exe'
    try {
        Write-Output ("ASCLII " + $release.tag_name + ' - telechargement depuis mertioz/asclii')
        Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $setup -TimeoutSec 180
        if ((Get-Item -LiteralPath $setup).Length -ne $asset[0].size -or
            (Get-FileHash -LiteralPath $setup -Algorithm SHA256).Hash -ne $asset[0].digest.Substring(7)) {
            throw 'Empreinte SHA-256 incorrecte. Installation annulee.'
        }
        $process = Start-Process -FilePath $setup -WorkingDirectory $temp -WindowStyle Hidden -Wait -PassThru -ArgumentList @('/VERYSILENT','/SP-','/SUPPRESSMSGBOXES','/NORESTART','/NOCLOSEAPPLICATIONS')
        if ($process.ExitCode -ne 0) { throw "Echec de l'installation (code $($process.ExitCode))." }
        $bin = Join-Path $env:LOCALAPPDATA 'Programs\ASCLII\bin'
        if (($env:Path -split ';') -notcontains $bin) { $env:Path = "$bin;$env:Path" }
        & (Join-Path $bin 'asclii.exe') --version
        if ($LASTEXITCODE -ne 0) { throw 'Lanceur indisponible.' }
        Write-Output 'Tape asclii puis /connect openai ou /connect deepseek.'
    } finally {
        if (Test-Path -LiteralPath $setup) { Remove-Item -LiteralPath $setup -Force }
        if ((Test-Path -LiteralPath $temp) -and -not (Get-ChildItem -LiteralPath $temp -Force)) {
            Remove-Item -LiteralPath $temp
        }
    }
    return
}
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
        if ($LASTEXITCODE -ne 0) { & py.exe -3 -m venv $venv }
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
if ($LocalOnly -or ($Dev -and -not $FromSource)) {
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
