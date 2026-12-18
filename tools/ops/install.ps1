# Adds EdgeDeck to the desktop and the Start menu. Run once.
# Usage: powershell -ExecutionPolicy Bypass -File tools\ops\install.ps1
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
# Use the pythonw.exe that belongs to the python on PATH, and make sure it can open a window
$python = python -c "import sys, tkinter; print(sys.executable)"
if ($LASTEXITCODE -ne 0) { Write-Host 'Python with tkinter was not found'; exit 1 }
$pythonw = Join-Path (Split-Path -Parent $python) 'pythonw.exe'
if (-not (Test-Path $pythonw)) { Write-Host "Not found: $pythonw"; exit 1 }

$shell = New-Object -ComObject WScript.Shell
$desktop = [Environment]::GetFolderPath('Desktop')
foreach ($folder in $desktop, [Environment]::GetFolderPath('Programs')) {
  $path = Join-Path $folder 'EdgeDeck.lnk'
  $shortcut = $shell.CreateShortcut($path)
  $shortcut.TargetPath = $pythonw
  $shortcut.Arguments = "`"$here\launch.pyw`""
  $shortcut.WorkingDirectory = $here
  $shortcut.IconLocation = "$here\jetson-ops.ico"
  $shortcut.Save()
  Write-Host "Created: $path"

  $legacy = Join-Path $folder 'Jetson Ops.lnk'
  if ((Test-Path $legacy) -and $shell.CreateShortcut($legacy).Arguments -like '*launch.pyw*') {
    Remove-Item $legacy
    Write-Host "Removed old shortcut: $legacy"
  }
}

# Jetson Lab now opens from inside EdgeDeck. Remove its shortcut only if it is the one we made.
$old = Join-Path $desktop 'Jetson Lab.lnk'
if ((Test-Path $old) -and $shell.CreateShortcut($old).Arguments -like '*\bench_app\app.py*') {
  Remove-Item $old
  Write-Host "Removed: $old"
}
