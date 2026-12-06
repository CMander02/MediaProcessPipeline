[CmdletBinding()]
param(
    [switch]$Build,
    [switch]$Pack,
    [switch]$Install
)

$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path $PSScriptRoot -Parent
$DesktopDirectory = Join-Path $ProjectRoot 'desktop'
$UnpackedExe = Join-Path $DesktopDirectory 'dist/win-unpacked/MPP Desktop.exe'

function Find-InstalledDesktopExe {
    $regRoots = @(
        'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*',
        'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*'
    )
    foreach ($root in $regRoots) {
        $entry = Get-ItemProperty $root -ErrorAction SilentlyContinue |
            Where-Object { $_.DisplayName -like 'MPP Desktop*' -and $_.InstallLocation } |
            Select-Object -First 1
        if ($entry) {
            $candidate = Join-Path $entry.InstallLocation 'MPP Desktop.exe'
            if (Test-Path -LiteralPath $candidate -PathType Leaf) {
                return $candidate
            }
        }
    }
    $fallbackCandidates = @(
        (Join-Path $env:LOCALAPPDATA 'Programs\MPP Desktop\MPP Desktop.exe'),
        (Join-Path $env:LOCALAPPDATA 'Programs\mpp-desktop\MPP Desktop.exe')
    )
    foreach ($candidate in $fallbackCandidates) {
        if ($candidate -and (Test-Path -LiteralPath $candidate -PathType Leaf)) {
            return $candidate
        }
    }
    return $null
}

if ($Install) {
    if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
        throw 'Node.js 22.12+ is required to build the desktop installer.'
    }
    Push-Location $DesktopDirectory
    try {
        if (-not (Test-Path -LiteralPath (Join-Path $DesktopDirectory 'node_modules/electron/dist/electron.exe'))) {
            & npm ci
            if ($LASTEXITCODE -ne 0) { throw 'Desktop dependency installation failed.' }
        }
        & npm run dist
        if ($LASTEXITCODE -ne 0) { throw 'Desktop installer build failed.' }
    } finally { Pop-Location }

    $setupExe = Get-ChildItem -LiteralPath (Join-Path $DesktopDirectory 'dist') -Filter 'MPP-Desktop-*-Setup.exe' -File |
        Sort-Object LastWriteTime -Descending |
        Select-Object -First 1
    if (-not $setupExe) {
        throw 'Built NSIS installer (MPP-Desktop-*-Setup.exe) was not found in desktop/dist.'
    }

    # Stop any running installed desktop instance before silent in-place upgrade.
    Get-Process -Name 'MPP Desktop' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 400

    $proc = Start-Process -FilePath $setupExe.FullName -ArgumentList @('/S') -PassThru -Wait
    if ($proc.ExitCode -ne 0) {
        throw "NSIS silent install failed with exit code $($proc.ExitCode)."
    }

    $installedExe = Find-InstalledDesktopExe
    if (-not $installedExe) {
        throw 'Installed MPP Desktop.exe was not found after NSIS installation.'
    }
    Start-Process -FilePath $installedExe -ArgumentList @("--project=$ProjectRoot")
    exit 0
}

if ($Pack) {
    if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
        throw 'Node.js 22.12+ is required to pack the desktop app.'
    }
    Push-Location $DesktopDirectory
    try {
        if (-not (Test-Path -LiteralPath (Join-Path $DesktopDirectory 'node_modules/electron/dist/electron.exe'))) {
            & npm ci
            if ($LASTEXITCODE -ne 0) { throw 'Desktop dependency installation failed.' }
        }
        & npm run pack
        if ($LASTEXITCODE -ne 0) { throw 'Desktop unpacked build failed.' }
    } finally { Pop-Location }
}

if (-not $Build -and -not $Pack) {
    $installedExe = Find-InstalledDesktopExe
    if ($installedExe) {
        Start-Process -FilePath $installedExe -ArgumentList @("--project=$ProjectRoot")
        exit 0
    }
}

if (-not $Build -and (Test-Path -LiteralPath $UnpackedExe -PathType Leaf)) {
    # Unpacked directory build launches directly without NSIS portable extraction overhead.
    Start-Process -FilePath $UnpackedExe -ArgumentList @("--project=$ProjectRoot")
    exit 0
}

if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
    throw 'Node.js 22.12+ is required to start the desktop app from source.'
}

Push-Location $DesktopDirectory
try {
    if (-not (Test-Path -LiteralPath (Join-Path $DesktopDirectory 'node_modules/electron/dist/electron.exe'))) {
        & npm ci
        if ($LASTEXITCODE -ne 0) { throw 'Desktop dependency installation failed.' }
    }
    if ($Build -or -not (Test-Path -LiteralPath (Join-Path $ProjectRoot 'web/dist/index.html'))) {
        Push-Location (Join-Path $ProjectRoot 'web')
        try {
            if (-not (Test-Path -LiteralPath 'node_modules')) {
                & npm ci
                if ($LASTEXITCODE -ne 0) { throw 'Frontend dependency installation failed.' }
            }
            & npm run build
            if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed.' }
        } finally { Pop-Location }
    }
    # Node spawn preserves spaces/Unicode in the project path and detaches the UI
    # so the batch launcher can close its console immediately after startup.
    & node (Join-Path $DesktopDirectory 'scripts/start.cjs')
    if ($LASTEXITCODE -ne 0) { throw 'Desktop launch failed.' }
} finally { Pop-Location }
