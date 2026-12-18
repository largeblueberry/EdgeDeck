# Adds a separate "EdgeDeck (Dev)" shortcut on the desktop (port 8093).
# Does NOT touch the installed production "EdgeDeck" (port 8091) shortcut.
# Usage: powershell -ExecutionPolicy Bypass -File tools\ops\install_dev.ps1
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$python = python -c "import sys; print(sys.executable)"
if ($LASTEXITCODE -ne 0) { Write-Host 'Python was not found on PATH'; exit 1 }
$pythonw = Join-Path (Split-Path -Parent $python) 'pythonw.exe'
if (-not (Test-Path $pythonw)) { Write-Host "Not found: $pythonw"; exit 1 }

$shell = New-Object -ComObject WScript.Shell
$desktop = [Environment]::GetFolderPath('Desktop')
$path = Join-Path $desktop 'EdgeDeck (Dev).lnk'
$shortcut = $shell.CreateShortcut($path)
$shortcut.TargetPath = $pythonw
$shortcut.Arguments = "`"$here\launch.pyw`" --port 8093"
$shortcut.WorkingDirectory = $here
$shortcut.IconLocation = "$here\jetson-ops.ico"
$shortcut.Save()
Write-Host "Created: $path (port 8093)"

$old = Join-Path $desktop 'Jetson Ops (Dev).lnk'
if ((Test-Path $old) -and $shell.CreateShortcut($old).Arguments -like '*launch.pyw*') {
  Remove-Item $old
  Write-Host "Removed old dev shortcut: $old"
}
