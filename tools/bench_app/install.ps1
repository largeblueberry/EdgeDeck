# Puts a shortcut to the app on the desktop. Run once.
# Usage: powershell -ExecutionPolicy Bypass -File tools\bench_app\install.ps1
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
# Use the pythonw.exe that belongs to the python on PATH, and make sure it can open a window
$python = python -c "import sys, tkinter; print(sys.executable)"
if ($LASTEXITCODE -ne 0) { Write-Host 'Python with tkinter was not found'; exit 1 }
$pythonw = Join-Path (Split-Path -Parent $python) 'pythonw.exe'
if (-not (Test-Path $pythonw)) { Write-Host "Not found: $pythonw"; exit 1 }
$path = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Jetson Lab.lnk'
$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($path)
$shortcut.TargetPath = $pythonw
$shortcut.Arguments = "`"$here\app.py`""
$shortcut.WorkingDirectory = $here
$shortcut.Save()
Write-Host "Created: $path"
