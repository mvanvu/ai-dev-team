# team-claude for Windows (PowerShell 5.1 or 7): the same launcher as scripts/team-claude.
# Runs Claude Code on one of the user's accounts and, when the ai-dev-team plugin asks (/ai-dev-team:account <name>, or a
# usage limit), starts it again on another account with the same conversation resumed. Each account keeps its own
# login in its own folder; every other entry of the Claude folder is linked to the shared one (folders by junction,
# files by symbolic link, or a hard link where Windows allows no symbolic link), so a switch touches no other session.
$ErrorActionPreference = 'Stop'

$Home0 = if ($env:HOME) { $env:HOME } else { $env:USERPROFILE }
$State = if ($env:TEAM_CLAUDE_STATE) { $env:TEAM_CLAUDE_STATE } else { Join-Path $Home0 '.local\state\ai-dev-team\accounts' }
$Shared = if ($env:CLAUDE_CONFIG_DIR) { $env:CLAUDE_CONFIG_DIR } else { Join-Path $Home0 '.claude' }
$Global = if ($env:CLAUDE_CONFIG_DIR) { Join-Path $env:CLAUDE_CONFIG_DIR '.claude.json' } else { Join-Path $Home0 '.claude.json' }
$OrigConfig = $env:CLAUDE_CONFIG_DIR
# a Claude folder inside a project's team folder is a test's copy (qa-artifacts): its login is not the user's, and the
# team's clean-up deletes it, so no account runs on it
if ($OrigConfig -and (($OrigConfig -replace '\\', '/') + '/') -match '/\.ai-dev-team/') {
  [Console]::Error.WriteLine("team-claude: CLAUDE_CONFIG_DIR is $OrigConfig, a folder inside a project's .ai-dev-team\: start from a shell without it (Remove-Item Env:CLAUDE_CONFIG_DIR)")
  exit 64
}
$Bin = if ($env:TEAM_CLAUDE_BIN) { $env:TEAM_CLAUDE_BIN } else { 'claude' }
$NameRe = '^[A-Za-z0-9][A-Za-z0-9_.-]{0,31}$'
$SessionRe = '^[A-Za-z0-9][A-Za-z0-9-]{7,63}$'
$Mark = '.team-signed-in'
$Helper = Join-Path $PSScriptRoot 'team-accounts.py'
$Py = @('python3', 'python', 'py') | Where-Object { Get-Command $_ -ErrorAction SilentlyContinue } | Select-Object -First 1
if (-not $Py) { [Console]::Error.WriteLine('team-claude: Python 3 is needed (winget install Python.Python.3.12)'); exit 1 }
# options whose value is the next argument; kept on a restart with their value
$ValueOpts = @('--model', '--permission-mode', '--plugin-dir', '--add-dir', '--settings', '--setting-sources',
  '--mcp-config', '--agent', '--agents', '--effort', '--fallback-model', '--append-system-prompt', '--system-prompt',
  '--allowedTools', '--allowed-tools', '--disallowedTools', '--disallowed-tools', '--tools', '--name', '-n', '--betas',
  '--debug-file')

function Fail([string]$Message, [int]$Code = 64) {
  [Console]::Error.WriteLine("team-claude: $Message")
  exit $Code
}

function Test-Name([string]$Name) { return ($Name -match $NameRe) -and ($Name -ne 'default') }

# the plugin update: `team-claude update`, and before a session starts at most once an hour (--no-update, or `off` in
# the plugin-update file, skips that one); this launcher is a file of the marketplace copy, so it is updated too
$UpdateState = Join-Path $Home0 '.local\state\ai-dev-team'
$UpdateEvery = 3600
function Get-Market {
  $top = Split-Path -Parent $PSScriptRoot
  if ((Split-Path -Leaf $PSScriptRoot) -eq 'scripts' -and (Split-Path -Leaf (Split-Path -Parent $top)) -eq 'marketplaces') {
    return (Split-Path -Leaf $top)
  }
  return ''
}
function Get-PluginVersion([string]$Market) {
  try {
    $data = Get-Content -Raw -LiteralPath (Join-Path $Shared 'plugins\installed_plugins.json') | ConvertFrom-Json
    return [string]@($data.plugins."ai-dev-team@$Market")[0].version
  } catch { return '' }
}
# Update-Plugin <seconds, 0 for no limit>: "<old> -> <new>", "<version> is the newest" or why nothing ran
function Update-Plugin([int]$Seconds) {
  $m = Get-Market
  if (-not $m) { return 'n-a (running from a checkout)' }
  $old = Get-PluginVersion $m
  $out = [IO.Path]::GetTempFileName()
  $err = [IO.Path]::GetTempFileName()
  try {
    foreach ($step in @(, @('plugin', 'marketplace', 'update', $m)) + @(, @('plugin', 'update', "ai-dev-team@$m", '-y'))) {
      $proc = Start-Process -FilePath $Bin -ArgumentList $step -NoNewWindow -PassThru -RedirectStandardOutput $out -RedirectStandardError $err
      $done = if ($Seconds -gt 0) { $proc.WaitForExit($Seconds * 1000) } else { $proc.WaitForExit(); $true }
      if (-not $done) { $proc.Kill() }
      if (-not $done -or $proc.ExitCode -ne 0) {
        return "failed (run: claude plugin marketplace update $m; claude plugin update ai-dev-team@$m)"
      }
    }
  } finally {
    Remove-Item -Force -LiteralPath $out, $err -ErrorAction SilentlyContinue
  }
  $new = Get-PluginVersion $m
  if ($new -and $new -ne $old) { return "$(if ($old) { $old } else { '?' }) -> $new" }
  return "$(if ($new) { $new } else { $old }) is the newest"
}

# account names, ids and e-mails: scripts/team-accounts.py, shared with the bash launcher
function Invoke-Names {
  $out = & $Py -I $Helper $State $Global @args
  $script:NamesCode = $LASTEXITCODE
  return $out
}

# Claude Code itself is called at script level, never from a function whose result is kept: that would capture its
# output and take the console away from it
function Set-Config([string]$ConfigDir) {
  if ($ConfigDir) { $env:CLAUDE_CONFIG_DIR = $ConfigDir } else { Remove-Item Env:CLAUDE_CONFIG_DIR -ErrorAction SilentlyContinue }
}

function Initialize-Account([string]$Name) {
  $dir = Join-Path $State $Name
  New-Item -ItemType Directory -Force -Path $dir, (Join-Path $State '.switch'), (Join-Path $State '.quota') | Out-Null
  foreach ($entry in Get-ChildItem -Force -LiteralPath $Shared -ErrorAction SilentlyContinue) {
    if ($entry.Name -in @('.credentials.json', '.claude.json') -or $entry.Name -like '.claude.json.*') { continue }
    $target = Join-Path $dir $entry.Name
    if (Test-Path -LiteralPath $target) { continue }
    if ($entry.PSIsContainer) {
      New-Item -ItemType Junction -Path $target -Target $entry.FullName | Out-Null
    } else {
      try { New-Item -ItemType SymbolicLink -Path $target -Target $entry.FullName -ErrorAction Stop | Out-Null }
      catch { New-Item -ItemType HardLink -Path $target -Target $entry.FullName | Out-Null }
    }
  }
  $config = Join-Path $dir '.claude.json'
  if (-not (Test-Path -LiteralPath $config)) {
    # the shared global config without its sign-in, so the account starts signed out of the shared login
    Invoke-Names copy-config $Global $config | Out-Null
  }
  return $dir
}

# an account counts as signed in once `claude auth status` said so; the mark is what /ai-dev-team:account reads
function Test-SignedIn([string]$Name) {
  $dir = Join-Path $State $Name
  if (Test-Path -LiteralPath (Join-Path $dir $Mark)) { return $true }
  Set-Config $dir
  $status = (& $Bin auth status --json 2>$null) -join "`n"
  Set-Config $OrigConfig
  if ($status -match '"loggedIn":\s*true') {
    New-Item -ItemType File -Force -Path (Join-Path $dir $Mark) | Out-Null
    return $true
  }
  return $false
}

$argv = @($args)
$first = if ($argv.Count -gt 0) { [string]$argv[0] } else { '' }
$second = if ($argv.Count -gt 1) { [string]$argv[1] } else { '' }
$tail = if ($argv.Count -gt 1) { ($argv[1..($argv.Count - 1)] | ForEach-Object { [string]$_ }) -join ' ' } else { '' }
switch ($first) {
  'update' {
    $result = Update-Plugin 0
    "team-claude: plugin $result"
    exit $(if ($result -like 'failed*') { 3 } else { 0 })
  }
  { $_ -in '-h', '--help', 'help' } {
    @'
usage: team-claude [--account <account>] [--no-update] [claude options...]   run Claude Code on an account (default: the
                                              shared login); the plugin is updated first, at most once an hour
       team-claude update                     update the ai-dev-team plugin (and this launcher) now
       team-claude login [<name>]             sign an account in (the browser opens); without a name it is named by
                                              its Claude e-mail; with the name of an existing account, sign it in again
       team-claude list                       the accounts and whether each is signed in
       team-claude rename <account> <name>    give an account (default included) another name
       team-claude remove <account>           delete an account's folder and its login
<account> is a name, the Claude e-mail or the folder id. In a session: /ai-dev-team:account (list, <account>,
rename <name>, auto on|off).
'@
    exit 0
  }
  'list' {
    foreach ($row in @(Invoke-Names list)) {
      $id, $name, $email, $signed = ([string]$row).Split([char]0x1f)
      $line = $name
      if ($email -and $email -ne $name) { $line += " ($email)" }
      if ($id -eq 'default') { $line += ' ' + [char]::ConvertFromUtf32(0x2B50) + ', the shared login' }
      if ($signed -ne 'yes') { $line += ', not signed in' }
      $line
    }
    exit 0
  }
  'login' {
    $label = $tail
    $id = if ($label) { [string](Invoke-Names resolve $label) } else { '' }
    if ($id -eq 'default') { Fail 'the shared login is signed in with claude itself (/login), not here' }
    if (-not $id) { $id = [string](Invoke-Names new-id) }
    $dir = Initialize-Account $id
    Remove-Item -Force -LiteralPath (Join-Path $dir $Mark) -ErrorAction SilentlyContinue
    [Console]::Error.WriteLine('team-claude: signing in; finish it in the browser.')
    Set-Config $dir
    & $Bin auth login
    $code = $LASTEXITCODE
    Set-Config $OrigConfig
    if ($code -ne 0) { Fail 'sign-in failed' 1 }
    if (-not (Test-SignedIn $id)) { Fail 'still not signed in' 1 }
    if ($id -like 'account-*') { $id = [string](Invoke-Names settle $id) }
    if ($label -and [string](Invoke-Names resolve $label) -ne $id) {
      Invoke-Names rename $id $label | Out-Null
      if ($script:NamesCode -ne 0) { Fail 'signed in, but the name was refused' 1 }
    }
    $name = [string](Invoke-Names name $id)
    "team-claude: $name is signed in. Start it with: team-claude --account `"$name`""
    exit 0
  }
  'rename' {
    if ($argv.Count -lt 3) { Fail 'usage: team-claude rename <account> <new name>' }
    $new = ($argv[2..($argv.Count - 1)] | ForEach-Object { [string]$_ }) -join ' '
    Invoke-Names rename $second $new | Out-Null
    if ($script:NamesCode -ne 0) { exit $script:NamesCode }
    "team-claude: $second is now called $new"
    exit 0
  }
  'remove' {
    $second = [string](Invoke-Names resolve $tail)
    if (-not $second) { Fail "no account $tail" 1 }
    if ($second -eq 'default') { Fail 'the shared login is not removed here' }
    $dir = Join-Path $State $second
    # links first, without following them, so nothing of the shared folder is deleted
    Get-ChildItem -Force -LiteralPath $dir | Where-Object { $_.LinkType } | ForEach-Object { $_.Delete() }
    Remove-Item -Recurse -Force -LiteralPath $dir
    Remove-Item -Force -LiteralPath (Join-Path $State ".quota\$second.json") -ErrorAction SilentlyContinue
    "team-claude: removed $second"
    exit 0
  }
}

$rerun = $false
if ($env:TEAM_CLAUDE_UPDATED) {
  Remove-Item Env:TEAM_CLAUDE_UPDATED
} elseif (-not ($argv -contains '--no-update') -and "$(Get-Content -Raw -LiteralPath (Join-Path $UpdateState 'plugin-update') -ErrorAction SilentlyContinue)".Trim() -ne 'off' -and (Get-Market)) {
  $now = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
  $last = 0
  [void][long]::TryParse("$(Get-Content -Raw -LiteralPath (Join-Path $UpdateState 'plugin-update.checked') -ErrorAction SilentlyContinue)".Trim(), [ref]$last)
  if ($now - $last -ge $UpdateEvery) {
    # the time is kept before the attempt, so a machine offline waits the hour too
    New-Item -ItemType Directory -Force -Path $UpdateState | Out-Null
    Set-Content -LiteralPath (Join-Path $UpdateState 'plugin-update.checked') -Value $now
    $before = (Get-FileHash -LiteralPath $PSCommandPath).Hash
    $result = Update-Plugin 15
    if ($result -like 'failed*') { [Console]::Error.WriteLine("team-claude: plugin update $result") }
    elseif ($result -like '* -> *') { "team-claude: plugin $result" }
    # the script was read before the update: a launcher the update rewrote runs again, new
    $rerun = (Get-FileHash -LiteralPath $PSCommandPath).Hash -ne $before
  }
}
if ($rerun) {
  $env:TEAM_CLAUDE_UPDATED = '1'
  & $PSCommandPath @argv
  exit $LASTEXITCODE
}

$account = 'default'
$rest = New-Object System.Collections.Generic.List[string]
for ($i = 0; $i -lt $argv.Count; $i++) {
  $a = [string]$argv[$i]
  if ($a -eq '--no-update') { continue }
  if ($a -eq '--account') { $i++; $account = if ($i -lt $argv.Count) { [string]$argv[$i] } else { '' } }
  elseif ($a -like '--account=*') { $account = $a.Substring(10) }
  else { $rest.Add($a) }
}
$found = [string](Invoke-Names resolve $account)
if ($script:NamesCode -eq 2) { exit 2 }
if (-not $found) { Fail "no account $account (team-claude list)" }
$account = $found

# what a restart keeps of the first command line: options and their values, never a prompt or another session
$keep = New-Object System.Collections.Generic.List[string]
for ($i = 0; $i -lt $rest.Count; $i++) {
  $a = $rest[$i]
  if ($a -in '-r', '--resume', '--from-pr') {
    if ($i + 1 -lt $rest.Count -and -not $rest[$i + 1].StartsWith('-')) { $i++ }
  } elseif ($a -eq '--session-id') { $i++ }
  elseif ($a -in '-c', '--continue', '--fork-session', '-p', '--print' -or $a -like '--resume=*' -or $a -like '--session-id=*') { }
  elseif ($a.StartsWith('-')) {
    $keep.Add($a)
    if ($ValueOpts -contains $a -and $i + 1 -lt $rest.Count) { $i++; $keep.Add($rest[$i]) }
  }
}

New-Item -ItemType Directory -Force -Path (Join-Path $State '.switch'), (Join-Path $State '.quota') | Out-Null
$switchFile = Join-Path $State ".switch\$PID.json"
$run = @($rest)
while ($true) {
  Remove-Item -Force -LiteralPath $switchFile -ErrorAction SilentlyContinue
  $env:TEAM_CLAUDE = '1'
  $env:TEAM_CLAUDE_ACCOUNT = $account
  $env:TEAM_CLAUDE_ROOT = $State
  $env:TEAM_CLAUDE_SWITCH = $switchFile
  $env:TEAM_CLAUDE_GLOBAL = $Global
  $configDir = $OrigConfig
  if ($account -ne 'default') {
    $configDir = Initialize-Account $account
    if (-not (Test-SignedIn $account)) {
      $name = [string](Invoke-Names name $account)
      Fail "$name is not signed in: team-claude login `"$name`""
    }
  }
  Invoke-Names approve-moves $account | Out-Null
  Set-Config $configDir
  # once the session asks for a switch, a hidden watcher stops Claude Code and every process under it (agents,
  # background shells, builds): its own exit asks a person about running tasks, and no one answers while they are away
  $watch = @"
`$f = '$($switchFile -replace "'", "''")'
while (Get-Process -Id $PID -ErrorAction SilentlyContinue) {
  if (Test-Path -LiteralPath `$f) {
    Start-Sleep -Seconds 1
    Get-CimInstance Win32_Process -Filter "ParentProcessId=$PID" | Where-Object { `$_.ProcessId -ne `$PID } |
      ForEach-Object { & taskkill.exe /PID `$_.ProcessId /T /F | Out-Null }
    exit
  }
  Start-Sleep -Seconds 1
}
"@
  $watcher = Start-Process -FilePath 'powershell.exe' -WindowStyle Hidden -PassThru -ArgumentList @(
    '-NoProfile', '-ExecutionPolicy', 'Bypass', '-EncodedCommand',
    [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($watch)))
  & $Bin @run
  $code = $LASTEXITCODE
  if ($watcher -and -not $watcher.HasExited) { Stop-Process -Id $watcher.Id -Force -ErrorAction SilentlyContinue }
  Set-Config $OrigConfig
  if (-not (Test-Path -LiteralPath $switchFile)) { exit $code }
  $request = $null
  try { $request = Get-Content -Raw -LiteralPath $switchFile | ConvertFrom-Json } catch { $request = $null }
  Remove-Item -Force -LiteralPath $switchFile -ErrorAction SilentlyContinue
  $target = if ($request) { [string]$request.account } else { '' }
  $session = if ($request) { [string]$request.session } else { '' }
  $prompt = if ($request -and $request.prompt) { ([string]$request.prompt -replace '\s+', ' ').Trim() } else { '' }
  if (-not (($target -eq 'default' -or (Test-Name $target)) -and $session -match $SessionRe)) {
    Fail "ignored a broken switch request (account '$target', session '$session')" $code
  }
  [Console]::Error.WriteLine("team-claude: $([string](Invoke-Names name $account)) -> $([string](Invoke-Names name $target)), resuming the conversation")
  $account = $target
  $run = @($keep) + @('--resume', $session)
  if ($prompt) { $run += $prompt }
}
