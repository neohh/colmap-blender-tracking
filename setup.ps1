# setup.ps1 - downloads the external tools into the pipeline folder layout.
#   .\01 COLMAP    COLMAP 4.2.1 (Windows, CUDA build; includes global_mapper = GLOMAP)
#   .\03 FFMPEG    FFmpeg essentials build (ffmpeg.exe / ffprobe.exe)
#   .\05 SCRIPT\photogrammetry_importer.zip   Blender addon "Photogrammetry Importer" (built from upstream source)
# Also creates 02 VIDEOS and 04 SCENES.
#
# Usage:  powershell -ExecutionPolicy Bypass -File .\setup.ps1
# Needs:  internet, ~1 GB free disk space, PowerShell 5+.
# Python deps (for track_video.py):  pip install numpy pillow opencv-python

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$colmapUrl = 'https://github.com/colmap/colmap/releases/download/4.2.1/colmap-x64-windows-cuda.zip'
$ffmpegUrl = 'https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip'
$addonUrl  = 'https://github.com/SBCV/Blender-Addon-Photogrammetry-Importer/archive/refs/heads/master.zip'

$tmp = Join-Path $env:TEMP 'tracking_setup'
New-Item -ItemType Directory -Force -Path $tmp, (Join-Path $root '02 VIDEOS'), (Join-Path $root '04 SCENES'), (Join-Path $root '05 SCRIPT') | Out-Null

function Get-Zip($url, $dest) {
    if (Test-Path $dest) { Remove-Item $dest -Force }
    Write-Host "Downloading $url"
    & curl.exe -L --retry 3 -sS -o $dest $url
    if ($LASTEXITCODE -ne 0) { throw "download failed: $url" }
}

# 1. COLMAP -------------------------------------------------------------------
$colmapDir = Join-Path $root '01 COLMAP'
if (-not (Test-Path (Join-Path $colmapDir 'bin\colmap.exe'))) {
    $zip = Join-Path $tmp 'colmap.zip'
    Get-Zip $colmapUrl $zip
    New-Item -ItemType Directory -Force -Path $colmapDir | Out-Null
    Expand-Archive -Path $zip -DestinationPath $colmapDir -Force
    Write-Host "COLMAP -> $colmapDir"
} else { Write-Host "COLMAP already present: $colmapDir" }

# 2. FFmpeg -------------------------------------------------------------------
$ffDir = Join-Path $root '03 FFMPEG'
if (-not (Test-Path (Join-Path $ffDir 'bin\ffmpeg.exe'))) {
    $zip = Join-Path $tmp 'ffmpeg.zip'
    Get-Zip $ffmpegUrl $zip
    $ext = Join-Path $tmp 'ffmpeg_ext'
    if (Test-Path $ext) { Remove-Item $ext -Recurse -Force }
    Expand-Archive -Path $zip -DestinationPath $ext -Force
    $ff = Get-ChildItem $ext -Recurse -Filter 'ffmpeg.exe' | Select-Object -First 1
    $ffbin = Split-Path -Parent $ff.FullName
    $ffroot = Split-Path -Parent $ffbin
    New-Item -ItemType Directory -Force -Path $ffDir | Out-Null
    Copy-Item (Join-Path $ffroot '*') $ffDir -Recurse -Force
    Write-Host "FFmpeg -> $ffDir"
} else { Write-Host "FFmpeg already present: $ffDir" }

# 3. Photogrammetry Importer addon (zip with photogrammetry_importer/ package) ---
$addonZip = Join-Path $root '05 SCRIPT\photogrammetry_importer.zip'
if (-not (Test-Path $addonZip)) {
    $zip = Join-Path $tmp 'addon_src.zip'
    Get-Zip $addonUrl $zip
    $ext = Join-Path $tmp 'addon_ext'
    if (Test-Path $ext) { Remove-Item $ext -Recurse -Force }
    Expand-Archive -Path $zip -DestinationPath $ext -Force
    $pkg = Get-ChildItem $ext -Recurse -Directory -Filter 'photogrammetry_importer' |
        Where-Object { Test-Path (Join-Path $_.FullName '__init__.py') } | Select-Object -First 1
    if (-not $pkg) { throw 'photogrammetry_importer package not found in upstream archive' }
    Compress-Archive -Path $pkg.FullName -DestinationPath $addonZip -Force
    Write-Host "Addon zip -> $addonZip"
} else { Write-Host "Addon zip already present: $addonZip" }

Write-Host ''
Write-Host 'Done. Next steps:'
Write-Host '  1) pip install numpy pillow opencv-python'
Write-Host '  2) put a video into 02 VIDEOS'
Write-Host '  3) run 05 SCRIPT\run_track.bat   (or: python "05 SCRIPT\track_video.py")'
Write-Host 'Blender: set env BLENDER=path\to\blender.exe or install to a standard location.'
