param([string]$Python = '', [string]$ISCC = '', [switch]$SkipInstaller)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
if (-not $Python) { $Python = Join-Path $projectRoot '.venv\Scripts\python.exe' }
Push-Location $projectRoot
try {
    $releaseVersion = (& $Python -c "import videodock; print(videodock.__version__)").Trim()
    $releaseFolder = [IO.Path]::GetFullPath((Join-Path $projectRoot "dist\VideoDock-$releaseVersion"))
    foreach ($target in @($releaseFolder, (Join-Path $projectRoot "dist\VideoDock-Setup-$releaseVersion.exe"),
                          (Join-Path $projectRoot "dist\VideoDock-$releaseVersion-SHA256SUMS.txt"),
                          (Join-Path $projectRoot "dist\VideoDock-$releaseVersion-SHA256FILES.txt"))) {
        if (Test-Path -LiteralPath $target) { throw 'Release artifacts already exist. Use a new version and output folder.' }
    }
    & $Python tools/fetch_dependencies.py
    if ($LASTEXITCODE -ne 0) { throw 'Verified media tools are required.' }
    & $Python tools/build_portable.py
    if ($LASTEXITCODE -ne 0) { throw 'Desktop build or packaged acceptance check failed.' }
    if ($SkipInstaller) { return }
    if (-not $ISCC) {
        $compiler = Get-Command ISCC.exe -ErrorAction SilentlyContinue
        if ($compiler) { $ISCC = $compiler.Source }
        if (-not $ISCC) {
            $candidate = Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe'
            if (Test-Path -LiteralPath $candidate) { $ISCC = $candidate }
        }
    }
    if (-not $ISCC -and (Test-Path -LiteralPath 'build\inno\ISCC.exe')) {
        $ISCC = Join-Path $projectRoot 'build\inno\ISCC.exe'
    }
    if (-not $ISCC) {
        & $Python tools/fetch_compiler.py
        if ($LASTEXITCODE -ne 0) { throw 'Portable compiler setup failed.' }
        $ISCC = Join-Path $projectRoot 'build\inno\ISCC.exe'
    }
    & $ISCC packaging/VideoDock.iss
    if ($LASTEXITCODE -ne 0) { throw 'Installer build failed.' }
    & $Python tools/write_release_checksums.py
    if ($LASTEXITCODE -ne 0) { throw 'Release checksum generation failed.' }
} finally {
    Pop-Location
}

