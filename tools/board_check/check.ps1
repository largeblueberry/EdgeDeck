# Copies the checker to the board, starts it there, and opens the page through an SSH tunnel.
# Usage: powershell -ExecutionPolicy Bypass -File tools\board_check\check.ps1 -Board <user@ip or ssh host>
# Register an SSH key first, otherwise the password is asked three times.
# The page stays up while this window is open. Press Ctrl+C to stop.
param([Parameter(Mandatory = $true)][string]$Board, [int]$Port = 8090)

$here = Split-Path -Parent $MyInvocation.MyCommand.Path
ssh $Board "mkdir -p ~/board_check"
if ($LASTEXITCODE -ne 0) { Write-Host "Cannot connect to $Board"; exit 1 }
scp -q "$here\board_check.py" "$here\index.html" "${Board}:board_check/"
if ($LASTEXITCODE -ne 0) { Write-Host 'Copy failed'; exit 1 }

# Open the browser only after the page answers. 60 seconds leaves time to type a password.
$url = "http://127.0.0.1:$Port"
$opener = Start-Job -ArgumentList $url {
  param($url)
  foreach ($i in 1..120) {
    Start-Sleep -Milliseconds 500
    try { $null = Invoke-WebRequest $url -UseBasicParsing -TimeoutSec 2; Start-Process $url; return } catch {}
  }
}
Write-Host "Opening $url (Ctrl+C to stop)"
$code = 1
try {
  # The board listens only on its own 127.0.0.1; -L carries the page to this computer.
  # -t ties the server to this window, so it stops when the window closes.
  ssh -t -o ExitOnForwardFailure=yes -L "127.0.0.1:${Port}:127.0.0.1:${Port}" $Board "python3 ~/board_check/board_check.py --serve --port $Port"
  $code = $LASTEXITCODE
}
finally { Remove-Job $opener -Force }
if ($code -ne 0) {
  Write-Host "The checker stopped with exit code $code. See the message above."
  Write-Host "If the port could not be opened, run this again or add -Port with another number."
}
exit $code
