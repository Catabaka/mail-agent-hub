param([string]$Version = '1.0.1')
$ErrorActionPreference = 'Stop'
if ($Version -notmatch '^\d+\.\d+\.\d+$') { throw 'Version must be major.minor.patch' }
$projectRoot = Split-Path $PSScriptRoot -Parent
Set-Location $projectRoot
$python = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (!(Test-Path $python)) { throw 'Run setup.bat first.' }
$toolsDir = Join-Path $projectRoot 'build\tools'
New-Item -ItemType Directory -Force $toolsDir | Out-Null

function Get-SignedTool([string]$Url, [string]$Path, [string]$Publisher) {
    if (!(Test-Path $Path)) { Invoke-WebRequest $Url -OutFile $Path -UseBasicParsing }
    $signature = Get-AuthenticodeSignature -LiteralPath $Path
    if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch $Publisher) {
        throw "Invalid publisher signature: $Path"
    }
}

& $python -m pip install -r packaging/requirements-build.txt
if ($LASTEXITCODE) { throw 'Build dependency installation failed' }
Push-Location frontend
try {
    & npm.cmd ci
    if ($LASTEXITCODE) { throw 'npm ci failed' }
    & npm.cmd run build
    if ($LASTEXITCODE) { throw 'Frontend build failed' }
} finally { Pop-Location }
& $python -m PyInstaller --noconfirm packaging/mailagent.spec
if ($LASTEXITCODE) { throw 'PyInstaller failed' }

$iscc = Join-Path $toolsDir 'InnoSetup\ISCC.exe'
if (!(Test-Path $iscc)) {
    $innoSetup = Join-Path $toolsDir 'innosetup.exe'
    Get-SignedTool 'https://github.com/jrsoftware/issrc/releases/download/is-6_7_4/innosetup-6.7.4.exe' $innoSetup 'Pyrsys B.V.'
    $toolInstall = Start-Process -FilePath $innoSetup -ArgumentList @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/CURRENTUSER', '/NOICONS', ('/DIR="' + (Join-Path $toolsDir 'InnoSetup') + '"')) -WindowStyle Hidden -Wait -PassThru
    if ($toolInstall.ExitCode) { throw 'Inno Setup installation failed' }
}
Get-SignedTool 'https://go.microsoft.com/fwlink/p/?LinkId=2124703' (Join-Path $toolsDir 'MicrosoftEdgeWebview2Setup.exe') 'Microsoft Corporation'
& $iscc "/DAppVersion=$Version" packaging/installer.iss
if ($LASTEXITCODE) { throw 'Installer compilation failed' }
$installer = Join-Path $projectRoot "release\MailAgentHub-$Version-Setup-x64.exe"
$hash = (Get-FileHash $installer -Algorithm SHA256).Hash
Set-Content -LiteralPath "$installer.sha256" -Value "$hash  $(Split-Path $installer -Leaf)" -Encoding ascii
Write-Host "Installer: $installer"
