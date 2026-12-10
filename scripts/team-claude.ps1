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
$Bin = if ($env:TEAM_CLAUDE_BIN) { $env:TEAM_CLAUDE_BIN } else { 'claude' }
$NameRe = '^[A-Za-z0-9][A-Za-z0-9_.-]{0,31}$'
$SessionRe = '^[A-Za-z0-9][A-Za-z0-9-]{7,63}$'
$Mark = '.team-signed-in'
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
    $data = $null
    try { $data = Get-Content -Raw -LiteralPath $Global | ConvertFrom-Json } catch { $data = $null }
    if ($null -eq $data) { $data = New-Object psobject }
    foreach ($key in 'oauthAccount', 'primaryApiKey', 'customApiKeyResponses') { $data.PSObject.Properties.Remove($key) }
    [IO.File]::WriteAllText($config, ($data | ConvertTo-Json -Depth 100))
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
switch ($first) {
  { $_ -in '-h', '--help', 'help' } {
    @'
usage: team-claude [--account <name>] [claude options...]   run Claude Code on <name> (default: the shared login)
       team-claude login <name>    sign <name> in once (the browser opens; finish the sign-in there)
       team-claude list            the accounts and whether each is signed in
       team-claude remove <name>   delete <name>'s folder and its login
In a session: /ai-dev-team:account <name> switches, /ai-dev-team:account list lists, /ai-dev-team:account auto on|off sets the switch on a usage limit.
'@
    exit 0
  }
  'list' {
    'default (the shared login)'
    foreach ($dir in Get-ChildItem -Directory -LiteralPath $State -ErrorAction SilentlyContinue) {
      if (-not (Test-Name $dir.Name)) { continue }
      if (Test-Path -LiteralPath (Join-Path $dir.FullName $Mark)) { $dir.Name } else { "$($dir.Name) (not signed in)" }
    }
    exit 0
  }
  'login' {
    if (-not (Test-Name $second)) { Fail "login needs an account name: letters, digits, . _ - (not 'default')" }
    $dir = Initialize-Account $second
    Remove-Item -Force -LiteralPath (Join-Path $dir $Mark) -ErrorAction SilentlyContinue
    [Console]::Error.WriteLine("team-claude: signing $second in; finish it in the browser.")
    Set-Config $dir
    & $Bin auth login
    $code = $LASTEXITCODE
    Set-Config $OrigConfig
    if ($code -ne 0) { Fail "sign-in of $second failed" 1 }
    if (-not (Test-SignedIn $second)) { Fail "$second is still not signed in" 1 }
    "team-claude: $second is signed in. Start it with: team-claude --account $second"
    exit 0
  }
  'remove' {
    if (-not (Test-Name $second)) { Fail 'remove needs an account name' }
    $dir = Join-Path $State $second
    if (-not (Test-Path -LiteralPath $dir)) { Fail "no account $second" 1 }
    # links first, without following them, so nothing of the shared folder is deleted
    Get-ChildItem -Force -LiteralPath $dir | Where-Object { $_.LinkType } | ForEach-Object { $_.Delete() }
    Remove-Item -Recurse -Force -LiteralPath $dir
    Remove-Item -Force -LiteralPath (Join-Path $State ".quota\$second.json") -ErrorAction SilentlyContinue
    "team-claude: removed $second"
    exit 0
  }
}

$account = 'default'
$rest = New-Object System.Collections.Generic.List[string]
for ($i = 0; $i -lt $argv.Count; $i++) {
  $a = [string]$argv[$i]
  if ($a -eq '--account') { $i++; $account = if ($i -lt $argv.Count) { [string]$argv[$i] } else { '' } }
  elseif ($a -like '--account=*') { $account = $a.Substring(10) }
  else { $rest.Add($a) }
}
if ($account -ne 'default' -and -not (Test-Name $account)) { Fail "bad account name: $account" }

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
  $configDir = $OrigConfig
  if ($account -ne 'default') {
    $configDir = Initialize-Account $account
    if (-not (Test-SignedIn $account)) { Fail "$account is not signed in: team-claude login $account" }
  }
  Set-Config $configDir
  & $Bin @run
  $code = $LASTEXITCODE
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
  [Console]::Error.WriteLine("team-claude: $account -> $target, resuming the conversation")
  $account = $target
  $run = @($keep) + @('--resume', $session)
  if ($prompt) { $run += $prompt }
}
