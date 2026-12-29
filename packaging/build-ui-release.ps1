param([string]$Python = '', [switch]$SkipInstaller)
# Compatibility entry point. The core build no longer prepares separate AI workers.
& (Join-Path $PSScriptRoot 'build.ps1') -Python $Python -SkipInstaller:$SkipInstaller
