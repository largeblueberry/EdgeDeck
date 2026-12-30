# Copies the benchmark to the board, runs it there, and brings the results back to -Out (default tools\bench\results).
# Jetson Ops' lab passes its data folder as -Out, so the app folder is never written to.
# Usage: powershell -ExecutionPolicy Bypass -File tools\bench\bench.ps1 -Board <user@ip or ssh host> -Model yolo26n.onnx
# The model must already be in ~/bench/models on the board. The first run per precision builds the engine (minutes).
param(
  [Parameter(Mandatory = $true)][string]$Board,
  [Parameter(Mandatory = $true)][ValidatePattern('^[\w.-]+$')][string]$Model,
  [ValidateSet('fp16', 'fp32')][string]$Precision = 'fp16',
  [int]$Seconds = 30,
  [ValidateRange(0, 1000)][int]$Fps = 0,  # 0 = back to back (maximum speed). 30 = one inference every 1/30 s
  [ValidateRange(0, 6)][int]$CpuLoad = 0,  # CPU cores kept at 100% during the run.
  [string]$Out = ''  # where the result JSON files go. Empty = tools\bench\results
)
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$pace = "--cpu-load $CpuLoad"
if ($Fps -gt 0) { $pace += " --fps $Fps" }
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not $Out) { $Out = Join-Path $here 'results' }
New-Item -ItemType Directory -Force $Out | Out-Null
ssh $Board "mkdir -p ~/bench/models ~/board_check"
if ($LASTEXITCODE -ne 0) { Write-Host "Cannot connect to $Board"; exit 1 }
scp -q "$here\bench.py" "$here\..\..\targets\jetson\inference.py" "${Board}:bench/"
if ($LASTEXITCODE -ne 0) { Write-Host 'Copy failed'; exit 1 }
scp -q "$here\..\board_check\board_check.py" "${Board}:board_check/"
if ($LASTEXITCODE -ne 0) { Write-Host 'Copy failed'; exit 1 }
# Building an engine prints nothing for minutes, so keep the connection alive
ssh -o ServerAliveInterval=30 -o ServerAliveCountMax=3 $Board "cd ~/bench && python3 bench.py models/$Model --precision $Precision --seconds $Seconds $pace"
if ($LASTEXITCODE -ne 0) { Write-Host 'Benchmark failed. See the message above.'; exit 1 }
scp -q "${Board}:bench/results/*.json" "$Out"
if ($LASTEXITCODE -ne 0) { Write-Host 'Measured, but copying the results back failed'; exit 1 }
Write-Host "Results: $Out"
