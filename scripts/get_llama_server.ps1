# Downloads the official llama.cpp Windows CPU build (llama-server.exe) into ..\llama-server
#   powershell -ExecutionPolicy Bypass -File scripts\get_llama_server.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$dest = Join-Path $root "llama-server"
Write-Host "Looking up the latest llama.cpp release..."
$page = (Invoke-WebRequest -Uri "https://github.com/ggml-org/llama.cpp/releases" -UseBasicParsing).Content
$m = [regex]::Match($page, 'releases/tag/(b\d+)')
if (-not $m.Success) {
  throw "Could not find the latest release automatically. Download 'llama-<version>-bin-win-cpu-x64.zip' from https://github.com/ggml-org/llama.cpp/releases and unzip it into $dest"
}
$tag = $m.Groups[1].Value
$url = "https://github.com/ggml-org/llama.cpp/releases/download/$tag/llama-$tag-bin-win-cpu-x64.zip"
$zip = Join-Path $env:TEMP "llama-$tag-win-cpu-x64.zip"
Write-Host "Downloading $url"
Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing
if (Test-Path $dest) { Remove-Item $dest -Recurse -Force }
Expand-Archive -Path $zip -DestinationPath $dest -Force
$exe = Get-ChildItem -Path $dest -Recurse -Filter "llama-server.exe" | Select-Object -First 1
if (-not $exe) { throw "llama-server.exe was not found in the download." }
if ($exe.DirectoryName -ne $dest) { Get-ChildItem $exe.DirectoryName | Move-Item -Destination $dest -Force }
Write-Host "Installed: $dest\llama-server.exe  (release $tag)"
