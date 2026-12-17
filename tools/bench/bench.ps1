# Copies the benchmark to the board, runs it there, and brings the results back to tools\bench\results.
# Usage: powershell -ExecutionPolicy Bypass -File tools\bench\bench.ps1 -Board <user@ip or ssh host> -Model yolo26n.onnx
# The model must already be in ~/bench/models on the board. The first run per precision builds the engine (minutes).
param(
  [Parameter(Mandatory = $true)][string]$Board,
  [Parameter(Mandatory = $true)][ValidatePattern('^[\w.-]+$')][string]$Model,
  [ValidateSet('fp16', 'fp32')][string]$Precision = 'fp16',
  [int]$Seconds = 30,
  [ValidateRange(0, 1000)][int]$Fps = 0,  # 0 = back to back (maximum speed). 30 = one inference every 1/30 s
  [ValidateRange(0, 6)][int]$CpuLoad = 0  # CPU cores kept at 100% during the run. Needs -Fps
)
if ($CpuLoad -gt 0 -and $Fps -eq 0) { Write-Host '-CpuLoad needs -Fps'; exit 1 }
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$pace = if ($Fps -gt 0) { "--fps $Fps --cpu-load $CpuLoad" } else { '' }
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
ssh $Board "mkdir -p ~/bench/models ~/board_check"
if ($LASTEXITCODE -ne 0) { Write-Host "Cannot connect to $Board"; exit 1 }
scp -q "$here\bench.py" "${Board}:bench/"
if ($LASTEXITCODE -ne 0) { Write-Host 'Copy failed'; exit 1 }
scp -q "$here\..\board_check\board_check.py" "${Board}:board_check/"
if ($LASTEXITCODE -ne 0) { Write-Host 'Copy failed'; exit 1 }
# Building an engine prints nothing for minutes, so keep the connection alive
ssh -o ServerAliveInterval=30 -o ServerAliveCountMax=3 $Board "cd ~/bench && python3 bench.py models/$Model --precision $Precision --seconds $Seconds $pace"
if ($LASTEXITCODE -ne 0) { Write-Host 'Benchmark failed. See the message above.'; exit 1 }
scp -q -r "${Board}:bench/results" "$here"
if ($LASTEXITCODE -ne 0) { Write-Host 'Measured, but copying the results back failed'; exit 1 }
Write-Host "Results: $here\results"
