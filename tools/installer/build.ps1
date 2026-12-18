# Builds the Jetson Ops installer: bundled Python and Git, plus a clone of the GitHub main branch.
# Usage: powershell -ExecutionPolicy Bypass -File tools\installer\build.ps1
#        -Branch dev -From C:\path\to\repo  : build from a local branch to try it out (not for handing out)
#        -WorkingTree                        : with -From a local repo, also copy changes that are not committed yet (trial only)
param(
  [string]$Branch = 'main',
  [string]$From = 'https://github.com/largeblueberry/JetsonNavPrep',
  [switch]$WorkingTree
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'  # Invoke-WebRequest is very slow with the progress bar on
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$cache = Join-Path $here 'cache'
$stage = Join-Path $here 'stage'
$out = Join-Path $here 'out'
$home_url = 'https://github.com/largeblueberry/JetsonNavPrep'

# Pinned downloads. Change the version and the hash together.
# MinGit hash: published on the GitHub release page. Python hash: taken from our first download (python.org does not list one for this zip).
$parts = @(
  @{ Name = 'python'; Url = 'https://www.python.org/ftp/python/3.14.11/python-3.14.11-amd64.zip';
     Sha = '3cc72b5a42e613a1927f9fcf8c595760164fb488ec86db37bda4d6c6f0e75d6e' },
  @{ Name = 'git'; Url = 'https://github.com/git-for-windows/git/releases/download/v2.56.1.windows.2/MinGit-2.56.1.2-64-bit.zip';
     Sha = 'e9a9cad9be796c049d2bf709aadb728d85615011675b8e0c67548bda66f30d28' }
)

$iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw 'Inno Setup 6 is not installed: winget install JRSoftware.InnoSetup' }

New-Item -ItemType Directory -Force $cache, $out | Out-Null
if (Test-Path $stage) { Remove-Item -Recurse -Force $stage }
New-Item -ItemType Directory -Force "$stage\runtime" | Out-Null

foreach ($part in $parts) {
  $file = Join-Path $cache (Split-Path -Leaf $part.Url)
  if (-not (Test-Path $file)) {
    Write-Host "Downloading $($part.Url)"
    Invoke-WebRequest -Uri $part.Url -OutFile $file -UseBasicParsing
  }
  $hash = (Get-FileHash -Algorithm SHA256 $file).Hash.ToLower()
  if ($hash -ne $part.Sha) {
    Remove-Item $file
    throw "Hash mismatch for $file (got $hash). The download was deleted. If the version changed on purpose, update the hash."
  }
  Write-Host "Unpacking $($part.Name)"
  Expand-Archive -Path $file -DestinationPath "$stage\runtime\$($part.Name)"
}

# Without this file the bundled Python also looks at the PC's Python (registry, PYTHONPATH, user site-packages).
# The first trial passed only because it borrowed tkinter from the PC's Python.
[IO.File]::WriteAllText("$stage\runtime\python\python314._pth", "Lib`r`nDLLs`r`n.`r`n")

$git = "$stage\runtime\git\cmd\git.exe"
Write-Host "Cloning $Branch from $From"
& $git clone --quiet --branch $Branch $From "$stage\app"
if ($LASTEXITCODE -ne 0) { throw 'git clone failed' }
if ($WorkingTree) {
  # The installed app will see these as local edits and will not update itself. Never hand this build out.
  $changed = @(& $git -C $From diff --name-only --no-renames HEAD) + @(& $git -C $From ls-files --others --exclude-standard)
  foreach ($name in $changed | Where-Object { $_ -and (Test-Path (Join-Path $From $_)) }) {
    $target = Join-Path "$stage\app" $name
    New-Item -ItemType Directory -Force (Split-Path -Parent $target) | Out-Null
    Copy-Item -Force (Join-Path $From $name) $target
    Write-Host "Trial: copied $name"
  }
  foreach ($name in $changed | Where-Object { $_ -and -not (Test-Path (Join-Path $From $_)) }) {
    Remove-Item -Force -ErrorAction SilentlyContinue (Join-Path "$stage\app" $name)  # deleted or renamed in the working tree
    Write-Host "Trial: removed $name"
  }
}
& $git -C "$stage\app" remote set-url origin $home_url  # updates always come from GitHub, even for a local trial build
# Inno Setup leaves out hidden folders, and git marks .git hidden. Without .git the app cannot update or tell its version.
(Get-Item -Force "$stage\app\.git").Attributes = 'Directory'
$version = (Get-Content "$stage\app\tools\ops\VERSION" -Raw).Trim()
$commit = (& $git -C "$stage\app" rev-parse --short=7 HEAD).Trim()

Write-Host "Building Jetson Ops $version ($commit)"
& $iscc /Q "/DAppVersion=$version" "/DAppCommit=$commit" "/DStage=$stage" "/DOutDir=$out" (Join-Path $here 'jetson-ops.iss')
if ($LASTEXITCODE -ne 0) { throw 'Inno Setup failed' }
$setup = Join-Path $out "JetsonOps-Setup-$version.exe"
Write-Host ("Done: {0} ({1:N0} MB)" -f $setup, ((Get-Item $setup).Length / 1MB))
if (-not $WorkingTree -and $Branch -eq 'main') {
  $latest = Join-Path $out 'JetsonOps-Setup.exe'
  Copy-Item -Force $setup $latest
  Write-Host ("Done: {0} (fixed name for latest download link - upload BOTH files to GitHub Releases)" -f $latest)
}
