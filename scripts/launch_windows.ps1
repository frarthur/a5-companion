<#
.SYNOPSIS
  Lanceur bureau A5 Companion depuis Windows (via WSL + fenêtre application Edge/Chrome).

.DESCRIPTION
  Démarre le serveur local dans WSL (instance unique), attend /api/state puis
  ouvre une fenêtre application dédiée (--app=http://127.0.0.1:<port>) ou le
  navigateur par défaut.  Par défaut le lanceur autorise l'écriture côté
  serveur ; l'interface demande une confirmation explicite avant chaque
  écriture appareil.  Utilisez -ReadOnly pour un démarrage en lecture seule.

.PARAMETER Backend
  auto (défaut), mock, pymobiledevice3 ou real (alias de pymobiledevice3).

.PARAMETER Port
  Port local (défaut 8765).

.PARAMETER ReadOnly
  Démarre en lecture seule (aucune écriture appareil).

.PARAMETER NoWindow
  Ne pas ouvrir de fenêtre navigateur (serveur seulement).

.PARAMETER Stop
  Arrête le serveur A5 Companion en cours sur ce port.

.PARAMETER Status
  Affiche l'état JSON du serveur.

.PARAMETER Distro
  Distribution WSL ciblée (défaut : variable A5_WSL_DISTRO ou distribution par défaut).

.EXAMPLE
  .\scripts\launch_windows.ps1

.EXAMPLE
  .\scripts\launch_windows.ps1 -Backend mock -ReadOnly

.EXAMPLE
  .\scripts\launch_windows.ps1 -Stop
#>
[CmdletBinding()]
param(
    [ValidateSet("auto", "mock", "pymobiledevice3", "real")]
    [string]$Backend = "auto",

    [ValidateRange(1, 65535)]
    [int]$Port = 8765,

    [switch]$ReadOnly,
    [switch]$NoWindow,
    [switch]$Stop,
    [switch]$Status,
    [string]$Distro = ""
)

function Fail([string]$Message) {
    [Console]::Error.WriteLine("Erreur : " + $Message)
    exit 1
}

$wsl = Get-Command "wsl.exe" -ErrorAction SilentlyContinue
if ($null -eq $wsl) {
    Fail "wsl.exe est introuvable. Installez WSL 2 (Ubuntu) puis réessayez."
}

$projectRoot = Split-Path -Parent $PSScriptRoot
$rootForWsl = $projectRoot.Replace('\', '/')
$wslPrefix = @()
if (-not [string]::IsNullOrWhiteSpace($Distro)) {
    $wslPrefix = @("-d", $Distro)
} elseif (-not [string]::IsNullOrWhiteSpace($env:A5_WSL_DISTRO)) {
    $wslPrefix = @("-d", $env:A5_WSL_DISTRO)
}

$oldEncoding = [Console]::OutputEncoding
$wslRoot = $null
try {
    [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
    $wslRoot = (& wsl.exe @wslPrefix -- wslpath -a -u $rootForWsl 2>&1 | Out-String).Trim()
} catch {
    Fail ("Impossible d'appeler wsl.exe : " + $_.Exception.Message)
} finally {
    [Console]::OutputEncoding = $oldEncoding
}
if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($wslRoot)) {
    Fail "Impossible de convertir le chemin du projet via wslpath. Vérifiez 'wsl -l -v'."
}

$launchArgs = @()
if ($Stop) {
    $launchArgs = @("--stop", "--port", "$Port")
} elseif ($Status) {
    $launchArgs = @("--status", "--port", "$Port")
} else {
    $launchArgs = @("--backend", $Backend, "--port", "$Port")
    if ($ReadOnly) { $launchArgs += "--read-only" }
    if ($NoWindow) { $launchArgs += "--no-window" }
}

$bridge = "$wslRoot/scripts/launch_from_windows.sh"
Write-Host "[info] A5 Companion - lanceur bureau (WSL : $wslRoot)" -ForegroundColor DarkGray
$exitCode = 0
$oldEncoding2 = [Console]::OutputEncoding
try {
    [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
    & wsl.exe @wslPrefix -- bash $bridge @launchArgs
    $exitCode = $LASTEXITCODE
} finally {
    [Console]::OutputEncoding = $oldEncoding2
}
exit $exitCode
