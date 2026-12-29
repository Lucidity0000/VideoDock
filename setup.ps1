param([string]$Python = 'python', [switch]$Lightweight, [switch]$DeveloperRuntime)
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    if (-not (Test-Path -LiteralPath '.venv\Scripts\python.exe')) {
        & $Python -m venv .venv
        if ($LASTEXITCODE -ne 0) { throw 'Python 3.11+ is required. Pass its executable using -Python.' }
    }
    # Keep -Lightweight working for earlier setup scripts. The core is now the default.
    if ($DeveloperRuntime -and $Lightweight) { throw 'Choose either the core or the developer runtime.' }
    if (-not $DeveloperRuntime) {
        & '.\.venv\Scripts\python.exe' -c "import sys, sysconfig; sys.exit(0 if sys.version_info[:2] == (3,12) and sysconfig.get_platform() == 'win-amd64' else 1)"
        if ($LASTEXITCODE -ne 0) { throw 'Components require Windows x64 CPython 3.12. Use a 3.12 virtual environment or pass -DeveloperRuntime for preinstalled inference dependencies.' }
    }
    $requirements = if ($DeveloperRuntime) { 'requirements.txt' } else { 'requirements-core.txt' }
    & '.\.venv\Scripts\python.exe' -m pip install --index-url https://pypi.org/simple --no-input --keyring-provider disabled --disable-pip-version-check -r $requirements
    if ($LASTEXITCODE -ne 0) { throw 'Python dependency installation failed.' }
    & '.\.venv\Scripts\python.exe' tools/fetch_dependencies.py
    if ($LASTEXITCODE -ne 0) { throw 'Verified tool installation failed.' }
    $marker = Join-Path $PSScriptRoot '.venv\videodock-modular'
    if ($DeveloperRuntime) {
        & '.\.venv\Scripts\python.exe' tools/setup_inference.py
        if ($LASTEXITCODE -ne 0) { throw 'Verified local inference runtime installation failed.' }
        if (Test-Path -LiteralPath $marker) { Remove-Item -LiteralPath $marker }
    } else {
        Set-Content -LiteralPath $marker -Value 'win64-py312-v1' -Encoding ASCII
        Write-Output 'Video and audio tools are ready. Choose optional local engines under Models > Components.'
    }
    Write-Output 'Ready. Run .\start.ps1 to open VideoDock.'
} finally {
    Pop-Location
}

