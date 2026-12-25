<#
.SYNOPSIS
  Lance A5 Companion depuis Windows dans WSL via wsl.exe.

.DESCRIPTION
  Convertit le chemin du projet en chemin WSL (wslpath) puis appelle
  scripts/run_wsl.sh avec les paramètres backend/scenario/allow-write.
  Aucune dépendance n'est installée automatiquement.
  Par défaut : backend mock, scénario locked_ipod, lecture seule, port 8765.

.PARAMETER Backend
  Backend a5companion : mock (défaut), pymobiledevice3, auto ou real (alias de pymobiledevice3).

.PARAMETER Scenario
  Scénario mock (défaut : locked_ipod). Voir docs/RUNNING.md pour la liste.

.PARAMETER AllowWrite
  Autorise les écritures appareil (hacktivation locale). Désactivé par défaut.

.PARAMETER BindHost
  Adresse d'écoute (défaut : 127.0.0.1).

.PARAMETER Port
  Port d'écoute (défaut : 8765).

.PARAMETER Distro
  Distribution WSL à utiliser (défaut : variable A5_WSL_DISTRO, sinon distribution WSL par défaut).

.EXAMPLE
  .\scripts\run_windows.ps1

.EXAMPLE
  .\scripts\run_windows.ps1 -AllowWrite -Scenario locked_ipod

.EXAMPLE
  .\scripts\run_windows.ps1 -Backend pymobiledevice3 -AllowWrite -Distro Ubuntu
#>
[CmdletBinding()]
param(
    [ValidateSet("mock", "pymobiledevice3", "auto", "real")]
    [string]$Backend = "mock",

    [string]$Scenario = "locked_ipod",

    [switch]$AllowWrite,

    [string]$BindHost = "127.0.0.1",

    [ValidateRange(1, 65535)]
    [int]$Port = 8765,

    [string]$Distro = ""
)

function Fail([string]$Message) {
    [Console]::Error.WriteLine("Erreur : " + $Message)
    exit 1
}

$wslCommand = Get-Command "wsl.exe" -ErrorAction SilentlyContinue
if ($null -eq $wslCommand) {
    Fail "wsl.exe est introuvable. Installez WSL et une distribution Linux (par exemple Ubuntu)."
}

$scriptWin = Join-Path $PSScriptRoot "run_wsl.sh"
if (-not (Test-Path -LiteralPath $scriptWin -PathType Leaf)) {
    Fail "Script introuvable : $scriptWin"
}

if ([string]::IsNullOrWhiteSpace($Scenario)) {
    Fail "Le paramètre -Scenario ne peut pas être vide."
}

$wslPrefix = @()
if (-not [string]::IsNullOrWhiteSpace($Distro)) {
    $wslPrefix = @("-d", $Distro)
} elseif (-not [string]::IsNullOrWhiteSpace($env:A5_WSL_DISTRO)) {
    $wslPrefix = @("-d", $env:A5_WSL_DISTRO)
}

# Convertit le chemin Windows du script en chemin WSL (UTF-8).
# Les barres obliques évitent toute perte de backslash lors du passage à wsl.exe.
$scriptForWsl = $scriptWin.Replace('\', '/')
$oldEncoding = [Console]::OutputEncoding
$wslPathRaw = $null
$wslPathExit = 1
try {
    [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
    $wslPathRaw = & wsl.exe @wslPrefix -- wslpath -a -u $scriptForWsl 2>&1
    $wslPathExit = $LASTEXITCODE
} catch {
    Fail ("Impossible d'appeler wsl.exe : " + $_.Exception.Message)
} finally {
    [Console]::OutputEncoding = $oldEncoding
}

if ($wslPathExit -ne 0) {
    Fail ("wslpath a échoué (vérifiez la distribution WSL avec 'wsl -l -v') : " + (($wslPathRaw | Out-String).Trim()))
}

$wslScript = (($wslPathRaw | Out-String).Trim())
if ([string]::IsNullOrWhiteSpace($wslScript)) {
    Fail "wslpath n'a renvoyé aucun chemin."
}

$bashArgs = @("--backend", $Backend, "--scenario", $Scenario, "--host", $BindHost, "--port", "$Port")
if ($AllowWrite) {
    $bashArgs += "--allow-write"
}

Write-Host "[info] Commande WSL : bash $wslScript $($bashArgs -join ' ')" -ForegroundColor DarkGray
if (-not $AllowWrite) {
    Write-Host "[info] Mode lecture seule par défaut (utilisez -AllowWrite pour activer l'hacktivation locale)." -ForegroundColor Cyan
} else {
    Write-Host "[attention] Mode écriture : l'hacktivation locale peut modifier l'appareil et le redémarrer." -ForegroundColor Yellow
}
Write-Host "[info] Interface : http://${BindHost}:${Port}  (Ctrl+C pour arrêter)" -ForegroundColor Cyan

$exitCode = 0
$oldEncoding = [Console]::OutputEncoding
try {
    [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
    & wsl.exe @wslPrefix -- bash $wslScript @bashArgs
    $exitCode = $LASTEXITCODE
} finally {
    [Console]::OutputEncoding = $oldEncoding
}

exit $exitCode
