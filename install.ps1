# Installs or updates the ai-dev-team plugin for the current Windows user, and the ai-dev-team launcher.
#
#   irm https://raw.githubusercontent.com/mvanvu/ai-dev-team/master/install.ps1 | iex
#   & ([scriptblock]::Create((irm https://raw.githubusercontent.com/mvanvu/ai-dev-team/master/install.ps1))) -Uninstall [-Purge]
#
# User level only, safe to run again: a second run updates the marketplace and the plugin and changes nothing else.
# 1. Claude Code: installed with its official installer when `claude` is missing.
# 2. The `mvanvu` marketplace and the `ai-dev-team` plugin (user scope): added and installed, or updated.
# 3. %USERPROFILE%\.local\bin\ai-dev-team.cmd: runs the launcher in the marketplace copy, so plugin updates update it.
# 4. %USERPROFILE%\.local\bin on the user PATH when it is not.
# -Uninstall removes 3, 4 (only when this installer added it: Claude Code's own install lives there too) and the
# plugin; the accounts' logins stay unless -Purge.
param([switch]$Uninstall, [switch]$Purge)
$ErrorActionPreference = 'Stop'

$Market = 'mvanvu'
$Source = 'mvanvu/ai-dev-team'
$Plugin = 'ai-dev-team@mvanvu'
# Claude Code on Windows keeps its folder under USERPROFILE (a HOME set by Git Bash or MSYS is not its home)
$Home0 = if ($env:USERPROFILE) { $env:USERPROFILE } else { $env:HOME }
$BinDir = Join-Path $Home0 '.local\bin'
$Shim = Join-Path $BinDir 'ai-dev-team.cmd'
$Config = if ($env:CLAUDE_CONFIG_DIR) { $env:CLAUDE_CONFIG_DIR } else { Join-Path $Home0 '.claude' }
$Launcher = Join-Path $Config "plugins\marketplaces\$Market\scripts\ai-dev-team.ps1"
$Accounts = Join-Path $Home0 '.local\state\ai-dev-team\accounts'
$Claude = if ($env:TEAM_INSTALL_CLAUDE) { $env:TEAM_INSTALL_CLAUDE } else { 'claude' }
$ShimMark = 'rem ai-dev-team launcher'
# written when step 4 adds the folder to the user PATH, so -Uninstall takes away only what this installer put there
$PathMark = Join-Path $Home0 '.local\state\ai-dev-team\path-added'

function Say([string]$Text) { Write-Host "ai-dev-team: $Text" }
function Fail([string]$Text) { Write-Host "ai-dev-team: $Text" -ForegroundColor Red; throw "ai-dev-team install stopped: $Text" }
function Has-Command([string]$Name) { return [bool](Get-Command $Name -ErrorAction SilentlyContinue) }

function Get-UserPath { $p = [Environment]::GetEnvironmentVariable('Path', 'User'); if ($p) { return $p } else { return '' } }
# a native command run with its stderr dropped: Windows PowerShell 5.1 turns stderr lines into errors, which the Stop
# preference above makes fatal
function Invoke-Quiet([string]$Exe, [string[]]$Arguments) {
  $ErrorActionPreference = 'Continue'
  try { return (& $Exe @Arguments 2>$null) } catch { return $null }
}

# only a start tells a Python from the Microsoft Store's stub, and one of Cygwin or MSYS reads Windows paths wrongly; no
# double quote in the probe, since Windows PowerShell 5.1 passes one on unescaped
function Has-Python {
  $probe = "import sys; sys.version_info >= (3, 9) and sys.platform not in ('cygwin', 'msys') and sys.stdout.write('ok')"
  foreach ($words in @('python3'), @('python'), @('py', '-3')) {
    $options = @($words | Select-Object -Skip 1) + @('-I', '-S', '-c', $probe)
    if ((Invoke-Quiet $words[0] $options) -eq 'ok') { return $true }
  }
  return $false
}

if ($Uninstall) {
  if ((Test-Path -LiteralPath $Shim) -and ((Get-Content -Raw -LiteralPath $Shim) -match [regex]::Escape($ShimMark))) {
    Remove-Item -Force -LiteralPath $Shim
    Say "removed $Shim"
  }
  if (Test-Path -LiteralPath $PathMark) {
    $parts = (Get-UserPath).Split(';') | Where-Object { $_ -and $_ -ne $BinDir }
    [Environment]::SetEnvironmentVariable('Path', ($parts -join ';'), 'User')
    Remove-Item -Force -LiteralPath $PathMark
    Say "removed $BinDir from the user PATH"
  } elseif ((Get-UserPath).Split(';') -contains $BinDir) {
    Say "left $BinDir on the user PATH: this installer did not add it (Claude Code's own install may need it)"
  }
  if (Has-Command $Claude) { Invoke-Quiet $Claude @('plugin', 'uninstall', $Plugin) | Out-Null; if ($LASTEXITCODE -eq 0) { Say "uninstalled $Plugin" } }
  if ($Purge) {
    # links first, without following them, so nothing of the shared Claude folder is deleted
    Get-ChildItem -Force -Recurse -Depth 1 -LiteralPath $Accounts -ErrorAction SilentlyContinue |
      Where-Object { $_.LinkType } | ForEach-Object { $_.Delete() }
    Remove-Item -Recurse -Force -LiteralPath $Accounts -ErrorAction SilentlyContinue
    Say "deleted the accounts' logins ($Accounts)"
  } elseif (Test-Path -LiteralPath $Accounts) {
    Say "kept the accounts' logins in $Accounts (-Purge deletes them)"
  }
  return
}

if (-not (Has-Command 'git')) { Fail 'git is needed: install Git for Windows first (winget install Git.Git)' }
if (-not (Has-Python)) { Fail 'Python 3.9 or later is needed: install it first (winget install Python.Python.3.13)' }

# 1. Claude Code
if (-not (Has-Command $Claude)) {
  if ($env:TEAM_INSTALL_NO_CLAUDE_INSTALL -eq '1') { Fail 'claude is not installed' }
  Say 'installing Claude Code with its official installer'
  & ([scriptblock]::Create((Invoke-RestMethod 'https://claude.ai/install.ps1')))
  $env:Path = "$BinDir;$env:Path"
  if (-not (Has-Command $Claude)) { Fail 'Claude Code did not install; see https://code.claude.com/docs' }
}

# 2. marketplace and plugin
if ((Invoke-Quiet $Claude @('plugin', 'marketplace', 'list')) -match "\b$Market\b") {
  & $Claude plugin marketplace update $Market | Out-Null
  if ($LASTEXITCODE -ne 0) { Fail "could not update the $Market marketplace" }
  Say "updated the $Market marketplace"
} else {
  & $Claude plugin marketplace add $Source | Out-Null
  if ($LASTEXITCODE -ne 0) { Fail "could not add the $Market marketplace ($Source)" }
  Say "added the $Market marketplace"
}
if ((Invoke-Quiet $Claude @('plugin', 'list')) -match [regex]::Escape($Plugin)) {
  & $Claude plugin update $Plugin | Out-Null
  if ($LASTEXITCODE -ne 0) { Fail "could not update $Plugin" }
  Say "updated $Plugin"
} else {
  & $Claude plugin install $Plugin --scope user | Out-Null
  if ($LASTEXITCODE -ne 0) { Fail "could not install $Plugin" }
  Say "installed $Plugin"
}

# 3. the launcher
# a folder marketplace stays where it is, not copied: take the launcher from its install location
try {
  $loc = (Get-Content -Raw -LiteralPath (Join-Path $Config 'plugins\known_marketplaces.json') | ConvertFrom-Json).$Market.installLocation
  if ($loc -and (Test-Path -LiteralPath (Join-Path $loc 'scripts\ai-dev-team.ps1'))) { $Launcher = Join-Path $loc 'scripts\ai-dev-team.ps1' }
} catch {}
if (-not (Test-Path -LiteralPath $Launcher)) { Fail "the launcher is missing from the marketplace copy: $Launcher" }
New-Item -ItemType Directory -Force -Path $BinDir | Out-Null
if ((Test-Path -LiteralPath $Shim) -and -not ((Get-Content -Raw -LiteralPath $Shim) -match [regex]::Escape($ShimMark))) {
  Fail "$Shim exists and was not made by this installer; move it away and run again"
}
$shell = if (Has-Command 'pwsh') { 'pwsh' } else { 'powershell' }
$body = "@echo off`r`n$ShimMark`r`n$shell -NoProfile -ExecutionPolicy Bypass -File `"$Launcher`" %*`r`nexit /b %ERRORLEVEL%`r`n"
[IO.File]::WriteAllText($Shim, $body)
# a `team-claude.cmd` shim this installer made runs no launcher: removed
$OldShim = Join-Path $BinDir 'team-claude.cmd'
if ((Test-Path -LiteralPath $OldShim) -and ((Get-Content -Raw -LiteralPath $OldShim) -match 'rem ai-dev-team team-claude')) {
  Remove-Item -Force -LiteralPath $OldShim
}
Say "ai-dev-team -> $Launcher"

# 4. PATH
$userPath = Get-UserPath
if (-not ($userPath.Split(';') -contains $BinDir)) {
  [Environment]::SetEnvironmentVariable('Path', (@($BinDir) + @($userPath.Split(';') | Where-Object { $_ })) -join ';', 'User')
  $env:Path = "$BinDir;$env:Path"
  New-Item -ItemType Directory -Force -Path (Split-Path -Parent $PathMark) | Out-Null
  [IO.File]::WriteAllText($PathMark, "$BinDir`r`n")
  Say "added $BinDir to the user PATH (open a new terminal)"
}

Write-Host @"

Done. Start Claude Code with:   ai-dev-team            (or: ai-dev-team --account <name>)
Add another Claude account:     ai-dev-team login [<name>]   (named by its Claude e-mail when no name is given)
In a session:                   /ai-dev-team:account list | <name> | auto on|off
Running sessions: type /reload-plugins when no agent runs.
"@
