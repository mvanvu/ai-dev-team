# ai-dev-team for Windows (PowerShell 5.1 or 7): the same launcher as scripts/ai-dev-team.
# Runs Claude Code on one of the user's accounts and, when the user asks (/ai-dev-team:account <name>) or a turn ends on a
# usage limit, starts it again on another account with the same conversation resumed. Each account keeps its own
# login in its own folder; every other entry of the Claude folder is linked to the shared one (folders by junction,
# files by symbolic link, or a hard link where Windows allows no symbolic link), so a switch touches no other session.
$ErrorActionPreference = 'Stop'

# Claude Code on Windows keeps its folder under USERPROFILE (a HOME set by Git Bash or MSYS is not its home)
$Home0 = if ($env:USERPROFILE) { $env:USERPROFILE } else { $env:HOME }
$State = if ($env:AI_DEV_TEAM_STATE) { $env:AI_DEV_TEAM_STATE } else { Join-Path $Home0 '.local\state\ai-dev-team\accounts' }
$Shared = if ($env:CLAUDE_CONFIG_DIR) { $env:CLAUDE_CONFIG_DIR } else { Join-Path $Home0 '.claude' }
$Global = if ($env:CLAUDE_CONFIG_DIR) { Join-Path $env:CLAUDE_CONFIG_DIR '.claude.json' } else { Join-Path $Home0 '.claude.json' }
$OrigConfig = $env:CLAUDE_CONFIG_DIR
# a Claude folder inside a project's team folder is a test's copy (qa-artifacts): its login is not the user's, and the
# team's clean-up deletes it, so no account runs on it
if ($OrigConfig -and (($OrigConfig -replace '\\', '/') + '/') -match '/\.ai-dev-team/') {
  [Console]::Error.WriteLine("ai-dev-team: CLAUDE_CONFIG_DIR is $OrigConfig, a folder inside a project's .ai-dev-team\: start from a shell without it (Remove-Item Env:CLAUDE_CONFIG_DIR)")
  exit 64
}
$Bin = if ($env:AI_DEV_TEAM_BIN) { $env:AI_DEV_TEAM_BIN } else { 'claude' }
$NameRe = '^[A-Za-z0-9][A-Za-z0-9_.-]{0,31}$'
$SessionRe = '^[A-Za-z0-9][A-Za-z0-9-]{7,63}$'
$Mark = '.team-signed-in'
# a native command run with its stderr dropped: Windows PowerShell 5.1 turns stderr lines into errors, which the Stop
# preference above makes fatal
function Invoke-Quiet([string]$Exe, [string[]]$Arguments) {
  $ErrorActionPreference = 'Continue'
  try { return (& $Exe @Arguments 2>$null) } catch { return $null }
}
# the plugin's tool as bin/run starts it: $Tool with $ToolArgs before the tool's own arguments
$ToolFile = if ($env:AI_DEV_TEAM_TOOL) { $env:AI_DEV_TEAM_TOOL } else { Join-Path (Split-Path -Parent $PSScriptRoot) 'tools\tool.py' }
if (-not (Test-Path -LiteralPath $ToolFile)) { [Console]::Error.WriteLine("ai-dev-team: the plugin's tool is missing: $ToolFile"); exit 1 }
$Tool = $env:AI_DEV_TEAM_TOOL
$ToolArgs = @()
if (-not $Tool) {
  # only a start tells a Python from the Microsoft Store's stub, and one of Cygwin or MSYS reads Windows paths wrongly;
  # no double quote in the probe, since Windows PowerShell 5.1 passes one on unescaped
  $probe = "import sys; sys.version_info >= (3, 9) and sys.platform not in ('cygwin', 'msys') and sys.stdout.write('ok')"
  foreach ($words in @('python3'), @('python'), @('py', '-3')) {
    $exe = (Get-Command $words[0] -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1).Path
    $options = @($words | Select-Object -Skip 1) + @('-I', '-S')
    if ($exe -and (Invoke-Quiet $exe ($options + @('-c', $probe))) -eq 'ok') {
      $Tool = $exe
      $ToolArgs = $options + @('-X', 'utf8', $ToolFile)
      break
    }
  }
}
if (-not $Tool -and [string]$args[0] -notin '-h', '--help', 'help', 'update') {
  [Console]::Error.WriteLine('ai-dev-team: Python 3.9 or later is needed; none of python3, python and py -3 on the PATH is one')
  exit 69
}
# options whose value is the next argument; kept on a restart with their value
$ValueOpts = @('--model', '--permission-mode', '--plugin-dir', '--settings', '--setting-sources', '--agent', '--agents',
  '--effort', '--fallback-model', '--append-system-prompt', '--system-prompt', '--name', '-n', '--debug-file',
  '--autocompact', '--permission-prompts', '--plugin-url', '--system-prompt-snapshot', '--remote-control-session-name-prefix')
# options that take every following argument up to the next option; kept with all of them
$ListOpts = @('--add-dir', '--mcp-config', '--allowedTools', '--allowed-tools', '--disallowedTools', '--disallowed-tools',
  '--tools', '--betas', '--file')
# an argument for a Start-Process command line, quoted as Windows splits it (a trailing backslash, as in C:\, would
# otherwise escape the closing quote)
function ConvertTo-Arg([string]$Text) {
  return '"' + (($Text -replace '(\\*)"', '$1$1\"') -replace '(\\+)$', '$1$1') + '"'
}

function Fail([string]$Message, [int]$Code = 64) {
  [Console]::Error.WriteLine("ai-dev-team: $Message")
  exit $Code
}

function Test-Name([string]$Name) { return ($Name -match $NameRe) -and ($Name -ne 'default') }

# `ai-dev-team update` updates the plugin; this launcher is a file of the marketplace copy, so it is updated too
function Get-Market {
  $top = Split-Path -Parent $PSScriptRoot
  if ((Split-Path -Leaf $PSScriptRoot) -eq 'scripts' -and (Split-Path -Leaf (Split-Path -Parent $top)) -eq 'marketplaces') {
    return (Split-Path -Leaf $top)
  }
  # a folder marketplace is not copied: the launcher then sits in the marketplace's install location
  try {
    $known = Get-Content -Raw -LiteralPath (Join-Path $Shared 'plugins\known_marketplaces.json') | ConvertFrom-Json
    $here = (Resolve-Path -LiteralPath $top).Path.TrimEnd('\')
    foreach ($p in $known.PSObject.Properties) {
      $loc = [string]$p.Value.installLocation
      if ($loc -and (Test-Path -LiteralPath $loc) -and (Resolve-Path -LiteralPath $loc).Path.TrimEnd('\') -eq $here) { return $p.Name }
    }
  } catch {}
  return ''
}
function Get-PluginVersion([string]$Market) {
  try {
    $data = Get-Content -Raw -LiteralPath (Join-Path $Shared 'plugins\installed_plugins.json') | ConvertFrom-Json
    return [string]@($data.plugins."ai-dev-team@$Market")[0].version
  } catch { return '' }
}
# Update-Plugin <seconds, 0 for no limit>: "<old> -> <new>", "<version> is the newest" or why nothing ran;
# each step is announced on the host first, since the marketplace refresh alone can take minutes on a slow network
function Update-Plugin([int]$Seconds) {
  $m = Get-Market
  if (-not $m) { return 'n-a (running from a checkout)' }
  $old = Get-PluginVersion $m
  $out = [IO.Path]::GetTempFileName()
  $err = [IO.Path]::GetTempFileName()
  try {
    foreach ($step in @(, @('plugin', 'marketplace', 'update', $m)) + @(, @('plugin', 'update', "ai-dev-team@$m", '-y'))) {
      [Console]::Error.WriteLine("ai-dev-team: claude $($step -join ' ')...")
      $proc = Start-Process -FilePath $Bin -ArgumentList $step -NoNewWindow -PassThru -RedirectStandardOutput $out -RedirectStandardError $err
      $done = if ($Seconds -gt 0) { $proc.WaitForExit($Seconds * 1000) } else { $proc.WaitForExit(); $true }
      if (-not $done) { $proc.Kill() }
      if (-not $done -or $proc.ExitCode -ne 0) {
        @(Get-Content -LiteralPath $out, $err -ErrorAction SilentlyContinue) | Select-Object -Last 5 |
          ForEach-Object { [Console]::Error.WriteLine("  $_") }
        $why = if (-not $done) { " or took over ${Seconds}s" } else { '' }
        return "failed$why (run: claude plugin marketplace update $m; claude plugin update ai-dev-team@$m)"
      }
    }
  } finally {
    Remove-Item -Force -LiteralPath $out, $err -ErrorAction SilentlyContinue
  }
  $new = Get-PluginVersion $m
  if ($new -and $new -ne $old) { return "$(if ($old) { $old } else { '?' }) -> $new" }
  if (-not $new -and -not $old) { return 'is up to date (version unknown)' }
  return "$(if ($new) { $new } else { $old }) is the newest"
}

# account names, ids and e-mails: the tool's accounts command, shared with the bash launcher
function Invoke-Names {
  $out = & $Tool @ToolArgs accounts $State $Global @args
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
  # the shared folders exist before they are linked, and one Claude Code made here while it was missing joins it
  Invoke-Names merge-shared $dir $Shared | Out-Null
  foreach ($entry in Get-ChildItem -Force -LiteralPath $Shared -ErrorAction SilentlyContinue) {
    if ($entry.Name -match '^\.(credentials|claude)\.json(\..*)?$') { continue }
    $target = Join-Path $dir $entry.Name
    # Test-Path follows a link: a dead one (its shared entry was removed) would read as missing and stop New-Item
    $there = Get-Item -Force -LiteralPath $target -ErrorAction SilentlyContinue
    if ($there) {
      if (-not $there.LinkType -or (Test-Path -LiteralPath $target)) { continue }
      $there.Delete()
    }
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
    if ($script:NamesCode -ne 0) { Fail "cannot prepare $dir" 1 }
  }
  return $dir
}

# an account counts as signed in once `claude auth status` said so; the mark is what /ai-dev-team:account reads
function Test-SignedIn([string]$Name) {
  $dir = Join-Path $State $Name
  if (Test-Path -LiteralPath (Join-Path $dir $Mark)) { return $true }
  Set-Config $dir
  $status = (Invoke-Quiet $Bin @('auth', 'status', '--json')) -join "`n"
  Set-Config $OrigConfig
  if ($status -match '"loggedIn":\s*true') {
    New-Item -ItemType File -Force -Path (Join-Path $dir $Mark) | Out-Null
    return $true
  }
  return $false
}

# an older tool answers `hold` with exit 64 and its whole usage text; `release` changes nothing in a newer one, and
# no launcher has the process id 0
function Test-NewTool {
  Invoke-Quiet $Tool ($ToolArgs + @('accounts', $State, $Global, 'release', '0')) | Out-Null
  return $LASTEXITCODE -eq 0
}

# whether Claude Code finds a login in the folder, without the variables that sign it in by themselves
function Test-LoggedIn([string]$ConfigDir) {
  $kept = @{}
  foreach ($key in 'ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'CLAUDE_CODE_OAUTH_TOKEN') {
    $value = [Environment]::GetEnvironmentVariable($key)
    if ($value) { $kept[$key] = $value; Remove-Item "Env:$key" }
  }
  Set-Config $ConfigDir
  try { $status = (Invoke-Quiet $Bin @('auth', 'status', '--json')) -join "`n" }
  finally {
    Set-Config $OrigConfig
    foreach ($key in $kept.Keys) { Set-Item "Env:$key" $kept[$key] }
  }
  return $status -match '"loggedIn":\s*true'
}

# the tool only sees files, so its `none` is asked of Claude Code too
function Get-SharedKind {
  $where = [string](Invoke-Names shared-login)
  if ($script:NamesCode -ne 0) { exit 1 }
  if ($where -eq 'none' -and (Test-LoggedIn $OrigConfig)) { return 'keychain' }
  return $where
}

function New-AccountId {
  $id = [string](Invoke-Names new-id)
  if ($script:NamesCode -ne 0 -or -not $id) { Fail 'cannot pick an id' 1 }
  return $id
}

# a change of the default account keeps `hold` waiting for seconds only: the start of an unattended conversation is
# tried again
function Get-Held {
  for ($left = 3; ; $left--) {
    $held = [string](Invoke-Names hold $account $PID)
    if ($script:NamesCode -eq 0) { return $held }
    if ($left -eq 0 -or ($account -ne 'default' -and -not (Test-Path -LiteralPath (Join-Path $State $account)))) { return '' }
    [Console]::Error.WriteLine('ai-dev-team: trying again in 3 seconds')
    Start-Sleep -Seconds 3
  }
}

function Open-Shared {
  if (-not (Test-NewTool)) { Fail "the plugin's tool is older than this launcher: ai-dev-team update" 1 }
  # `recover` may also undo the change, and says nothing then: either way the shared login is only known after it
  $moved = [string](Invoke-Names recover)
  if ($script:NamesCode -ne 0) { exit 1 }
  $where = Get-SharedKind
  if ($moved) { Write-Host "ai-dev-team: a change that was cut off is finished: $moved is now the login of plain claude" }
  return $where
}

function Test-Agreed([string]$Becomes, [string[]]$Checked) {
  # the first line of the check is its verdict, the live sessions follow
  $sessions = @($Checked | Select-Object -Skip 1 | Where-Object { $_ })
  if ($sessions.Count -eq 0) { return $true }
  Write-Host "These sessions use the login of plain claude; ${Becomes}:"
  foreach ($line in $sessions) { Write-Host "  $line" }
  if ([Console]::IsInputRedirected) {
    [Console]::Error.WriteLine('ai-dev-team: close them, or run this in a terminal to agree')
    return $false
  }
  return (Read-Host 'Go on? [y/N]') -in 'y', 'yes'
}

function Get-ParkedText([string]$Parked) {
  if ($Parked) { "The login that was there is now an account of its own: ai-dev-team --account `"$([string](Invoke-Names name $Parked))`"" }
}

# Select-FromMenu <lines>: draw the lines, move with the arrow keys (or k/j), return the index Enter picks, -1 on q or
# Esc. Picking from a list leaves no name to mistype.
function Select-FromMenu([string[]]$Items) {
  $sel = 0
  $top = [Console]::CursorTop
  $width = [Math]::Max(1, [Console]::WindowWidth - 1)
  $cursor = [Console]::CursorVisible
  [Console]::CursorVisible = $false
  try {
    while ($true) {
      [Console]::SetCursorPosition(0, $top)
      for ($i = 0; $i -lt $Items.Count; $i++) {
        $text = if ($i -eq $sel) { '> ' + $Items[$i] } else { '  ' + $Items[$i] }
        $text = $text.PadRight($width).Substring(0, $width)
        if ($i -eq $sel) { Write-Host $text -ForegroundColor Black -BackgroundColor Gray } else { Write-Host $text }
      }
      # a menu drawn at the bottom scrolls the window: its first line is that much higher now
      $top = [Console]::CursorTop - $Items.Count
      $key = [Console]::ReadKey($true)
      switch ($key.Key) {
        'UpArrow' { if ($sel -gt 0) { $sel-- } }
        'DownArrow' { if ($sel -lt $Items.Count - 1) { $sel++ } }
        'K' { if ($sel -gt 0) { $sel-- } }
        'J' { if ($sel -lt $Items.Count - 1) { $sel++ } }
        'Enter' { return $sel }
        'Escape' { return -1 }
        'Q' { return -1 }
      }
    }
  } finally {
    [Console]::CursorVisible = $cursor
  }
}

$argv = @($args)
$first = if ($argv.Count -gt 0) { [string]$argv[0] } else { '' }
$second = if ($argv.Count -gt 1) { [string]$argv[1] } else { '' }
$tail = if ($argv.Count -gt 1) { ($argv[1..($argv.Count - 1)] | ForEach-Object { [string]$_ }) -join ' ' } else { '' }
switch ($first) {
  'update' {
    $result = Update-Plugin 180
    "ai-dev-team: plugin $result"
    exit $(if ($result -like 'failed*') { 3 } else { 0 })
  }
  { $_ -in '-h', '--help', 'help' } {
    @'
usage: ai-dev-team [--account <account>] [claude options...]   run Claude Code on an account (without --account: the
                                              one run last, else the default account, at first the shared login;
                                              when it is at 90% or more of its 5h or 7d quota and others have
                                              room, a menu lists them, best first)
       ai-dev-team default                    pick the default account from the signed-in ones: its login moves into
                                              ~/.claude, so plain claude uses it too, and the login that was there
                                              becomes an account of its own
       ai-dev-team update                     update the ai-dev-team plugin (and this launcher) now
       ai-dev-team login [<name>]             sign an account in (the browser opens); while ~/.claude holds no login,
                                              the new one goes there; without a name it is named by its Claude
                                              e-mail; with the name of an existing account, or as a Claude account
                                              that is signed in already (also in ~/.claude), sign that one in again;
                                              an account whose login is in a keychain is signed in again with
                                              /login inside it (ai-dev-team --account <name>)
       ai-dev-team list                       the accounts and whether each is signed in ([id] beside a name
                                              two accounts share)
       ai-dev-team tidy [--yes]               remove folders that repeat another folder's or the shared login's
                                              Claude account, or were never signed in (asks first)
       ai-dev-team rename <account> <name>    give an account (default included) another name
       ai-dev-team remove <account>           delete an account's folder and its login
<account> is a name, the Claude e-mail or the folder id. In a session: /ai-dev-team:account (list, <account>,
rename <name>, auto on|off).
'@
    exit 0
  }
  'list' {
    Invoke-Names show
    exit 0
  }
  'tidy' {
    # folders that repeat another folder's Claude account, or were never signed in
    $ids = New-Object System.Collections.Generic.List[string]
    $rows = @(Invoke-Names extras)
    if ($script:NamesCode -ne 0) { exit 1 }
    foreach ($row in $rows) {
      if (-not $row) { continue }
      $id, $name, $why = ([string]$row).Split([char]0x1f)
      $ids.Add($id)
      "  $name [$id]: $why"
    }
    if ($ids.Count -eq 0) { 'ai-dev-team: nothing to tidy'; exit 0 }
    if ($second -ne '--yes') {
      if ([Console]::IsInputRedirected) { Fail 'ai-dev-team tidy asks before it deletes: run it in a terminal, or add --yes' }
      $answer = Read-Host "Remove these $($ids.Count) account folders and their logins? [y/N]"
      if ($answer -notin 'y', 'Y', 'yes') { 'ai-dev-team: nothing removed'; exit 0 }
    }
    $stays = 0
    foreach ($id in $ids) {
      Invoke-Names remove $id extra | Out-Null
      if ($script:NamesCode -eq 0) { "ai-dev-team: removed $id" } else { $stays = 1 }
    }
    exit $stays
  }
  # a quoted 'default' label could be read as the switch's default clause
  { $_ -eq 'default' } {
    if ($argv.Count -ne 1) { Fail 'usage: ai-dev-team default (then pick from the list)' }
    $kind = Open-Shared
    $current = [string](Invoke-Names default)
    $now = [string](Invoke-Names name $current)
    if ($current -eq 'default' -and $kind -eq 'none') { $now += ' (not signed in)' }
    $ids = New-Object System.Collections.Generic.List[string]
    $lines = New-Object System.Collections.Generic.List[string]
    foreach ($row in @(Invoke-Names default-offers $kind)) {
      $id, $name, $email = ([string]$row).Split([char]0x1f)
      $line = $name
      if ($email -and $email -ne $name) { $line += " ($email)" }
      if ($id -eq 'default') { $line += ' ' + [char]::ConvertFromUtf32(0x2B50) + ', the shared login' }
      if ($id -eq $current) { $line += ', the default of ai-dev-team, not of plain claude' }
      $ids.Add($id)
      $lines.Add($line)
    }
    if ($ids.Count -eq 0) {
      if ($kind -eq 'none') { Fail 'no account is signed in; sign one in first: ai-dev-team login' 1 }
      Fail "$now is the only signed-in account and already the default; sign another one in first: ai-dev-team login" 1
    }
    if ([Console]::IsInputRedirected) { Fail 'ai-dev-team default asks you to pick from a list: run it in a terminal' }
    "Default now: $now"
    "Pick the new default: " + [char]0x2191 + '/' + [char]0x2193 + ' moves, Enter picks, q or Esc cancels'
    $pick = Select-FromMenu @($lines)
    if ($pick -lt 0) { "ai-dev-team: the default stays $now"; exit 0 }
    $id = $ids[$pick]
    $name = [string](Invoke-Names name $id)
    $checked = @('keep')
    if ($id -ne 'default') {
      $checked = @(Invoke-Names default-check $id $kind)
      if ($script:NamesCode -ne 0) { exit 1 }
    }
    if ($checked[0] -ne 'move') {
      Invoke-Names set-default $id | Out-Null
      if ($script:NamesCode -ne 0) { Fail 'cannot save the default' 1 }
      "ai-dev-team: $name is now the default; ai-dev-team starts on it"
      if ($id -ne 'default') {
        'Plain claude keeps its login, since one of the two is not in a credential file. To change it: /login in claude'
      }
      exit 0
    }
    if (-not (Test-Agreed "they change to $name" $checked)) { "ai-dev-team: the default stays $now"; exit 0 }
    $parked = [string](Invoke-Names adopt $id)
    if ($script:NamesCode -ne 0) { exit 1 }
    "ai-dev-team: $name is now the default; ai-dev-team and plain claude start on it"
    Get-ParkedText $parked
    exit 0
  }
  'login' {
    $label = $tail
    $kind = Open-Shared
    if ($kind -eq 'none') {
      [Console]::Error.WriteLine('ai-dev-team: signing in, for plain claude too; finish it in the browser.')
      & $Bin auth login
      if ($LASTEXITCODE -ne 0) { Fail 'sign-in failed' 1 }
      $kind = Get-SharedKind
      if ($kind -eq 'none') { Fail 'still not signed in' 1 }
      # the note names the account by its previous login until a session on the new one writes it
      Remove-Item -Force -LiteralPath (Join-Path $State '.quota\default.json') -ErrorAction SilentlyContinue
      Invoke-Names absorb | Out-Null
      $id = 'default'
    } else {
      $named = if ($label) { [string](Invoke-Names resolve $label) } else { '' }
      if ($named -eq 'default') { $named = '' }
      # which Claude account the browser gives back is only known afterwards, so the sign-in gets a folder of its own;
      # `settle` then moves the login. One in a keychain cannot move: a signed-out account is signed in in its folder
      $inside = $false
      if ($named) {
        if (Test-LoggedIn (Join-Path $State $named)) {
          if (-not (Test-Path -LiteralPath (Join-Path $State "$named\.credentials.json") -PathType Leaf)) {
            $name = [string](Invoke-Names name $named)
            Fail "the login of $name is not in a credential file and stays as it was. Sign it in again inside it: ai-dev-team --account `"$name`", then /login" 1
          }
        } elseif ($kind -eq 'keychain') { $inside = $true }
      }
      # the new folder that goes again when this ends early (Ctrl+C too); empty when there is none
      $drop = ''
      try {
        if ($inside) { $folder = $named } else { $folder = New-AccountId; $drop = $folder }
        $dir = Initialize-Account $folder
        [Console]::Error.WriteLine('ai-dev-team: signing in; finish it in the browser.')
        Set-Config $dir
        try {
          & $Bin auth login
          $code = $LASTEXITCODE
        } finally { Set-Config $OrigConfig }
        Remove-Item -Force -LiteralPath (Join-Path $dir $Mark) -ErrorAction SilentlyContinue
        if ($code -ne 0) { Fail 'sign-in failed' 1 }
        if (-not (Test-SignedIn $folder)) { Fail 'still not signed in' 1 }
        Remove-Item -Force -LiteralPath (Join-Path $State ".quota\$folder.json") -ErrorAction SilentlyContinue
        # while `settle` works, the new folder may hold the only login of the account
        $drop = ''
        $into = @(if ($named -and -not $inside) { $named })
        $id = [string](Invoke-Names settle $folder @into)
        if ($script:NamesCode -ne 0) { Fail "signed in, but the login stays in the folder $folder" 1 }
        if ($id -eq 'default') {
          # the shared login's Claude account: the new login takes the place of the old one
          if ($inside) {
            Fail "$label is now signed in to the Claude account of plain claude. For another one: ai-dev-team --account `"$label`", then /login" 1
          }
          $drop = $folder
          $checked = @(Invoke-Names default-check $folder $kind)
          if ($script:NamesCode -ne 0) { exit 1 }
          if ($checked[0] -ne 'move') {
            Fail 'that is the Claude account of plain claude, whose login is not in a credential file. Sign it in again with /login in claude' 1
          }
          if (-not (Test-Agreed 'they go on with the new sign-in of the same account' $checked)) { exit 1 }
          $drop = ''
          $parked = [string](Invoke-Names adopt $folder)
          if ($script:NamesCode -ne 0) {
            Fail "plain claude may still have its former login, and the new one may be in the folder ${folder}: run ai-dev-team login again" 1
          }
          Get-ParkedText $parked
        }
      } finally {
        if ($drop) {
          $said = [string](Invoke-Names remove $drop dropped $kind)
          if ($script:NamesCode -eq 64) { $said = "ai-dev-team: the plugin's tool is older than this launcher: ai-dev-team update" }
          if ($said) { [Console]::Error.WriteLine($said) }
          if (Test-Path -LiteralPath (Join-Path $State $drop)) {
            [Console]::Error.WriteLine("ai-dev-team: the folder $drop stays, with the login it may hold: ai-dev-team list shows it, ai-dev-team tidy removes it once no login is lost with it")
          }
        }
      }
    }
    if ($label) {
      $other = [string](Invoke-Names resolve $label)
      if (-not $other) {
        Invoke-Names rename $id $label | Out-Null
        if ($script:NamesCode -ne 0) { Fail 'signed in, but the name was refused' 1 }
      } elseif ($other -ne $id) {
        "ai-dev-team: `"$label`" is another account and stays as it was: the one signed in now does not get that name"
      }
    }
    $name = [string](Invoke-Names name $id)
    if ($id -eq 'default') {
      "ai-dev-team: $name is signed in, for plain claude too. Start it with: ai-dev-team --account `"$name`""
    } else {
      "ai-dev-team: $name is signed in. Start it with: ai-dev-team --account `"$name`""
      if ($kind -eq 'keychain') { 'To make it the default: ai-dev-team default' }
      else { 'Plain claude keeps its own login. To make this one its login and the default: ai-dev-team default' }
    }
    exit 0
  }
  'rename' {
    if ($argv.Count -lt 3) { Fail 'usage: ai-dev-team rename <account> <new name>' }
    $new = ($argv[2..($argv.Count - 1)] | ForEach-Object { [string]$_ }) -join ' '
    Invoke-Names rename $second $new | Out-Null
    if ($script:NamesCode -ne 0) { exit $script:NamesCode }
    "ai-dev-team: $second is now called $new"
    exit 0
  }
  'remove' {
    $second = [string](Invoke-Names resolve $tail)
    if (-not $second) { Fail "no account $tail" 1 }
    if ($second -eq 'default') { Fail 'the shared login is not removed here' }
    # the tool drops the folder (links removed, never followed), its quota note, its name and its default mark
    Invoke-Names remove $second | Out-Null
    if ($script:NamesCode -ne 0) { Fail "cannot remove $tail" 1 }
    "ai-dev-team: removed $tail"
    exit 0
  }
}

$account = ''
$rest = New-Object System.Collections.Generic.List[string]
for ($i = 0; $i -lt $argv.Count; $i++) {
  $a = [string]$argv[$i]
  if ($a -eq '--account') { $i++; $account = if ($i -lt $argv.Count) { [string]$argv[$i] } else { '' } }
  elseif ($a -like '--account=*') { $account = $a.Substring(10) }
  else { $rest.Add($a) }
}
$offer = $false
if (-not $account) { $account = [string](Invoke-Names last); $offer = $true }
$found = [string](Invoke-Names resolve $account)
if ($script:NamesCode -eq 2) { exit 2 }
if (-not $found) { Fail "no account $account (ai-dev-team list)" }
$account = $found
# a fresh start in a terminal on an account nearly spent: offer one with room (a restart names its account, so it never
# asks, and no one answers a print run)
# a print run is never restarted: no switch, limit watcher or crash restart
$print = $rest -contains '-p' -or $rest -contains '--print'
if ($print) { $offer = $false }
if ($offer -and -not [Console]::IsInputRedirected) {
  $offerLines = @(Invoke-Names start-offer $account | Where-Object { $_ })
  if ($offerLines.Count -gt 1) {
    $ownQuota = [string]$offerLines[0]
    $offers = New-Object System.Collections.Generic.List[string]
    $items = New-Object System.Collections.Generic.List[string]
    foreach ($row in $offerLines[1..($offerLines.Count - 1)]) {
      $other, $otherName, $otherQuota = ([string]$row).Split([char]0x1f)
      $offers.Add($other)
      $items.Add("Switch to $otherName $otherQuota")
    }
    $ownName = [string](Invoke-Names name $account)
    $items.Add("Keep $ownName $ownQuota")
    [Console]::Error.WriteLine("$ownName is at 90% or more of its quota. Start on another account? " + [char]0x2191 + '/' +
      [char]0x2193 + " moves, Enter picks, Esc keeps $ownName")
    $pick = Select-FromMenu $items.ToArray()
    if ($pick -ge 0 -and $pick -lt $offers.Count) { $account = $offers[$pick] }
  }
}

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
    elseif ($ListOpts -contains $a) {
      while ($i + 1 -lt $rest.Count -and -not $rest[$i + 1].StartsWith('-')) { $i++; $keep.Add($rest[$i]) }
    }
  }
}

New-Item -ItemType Directory -Force -Path (Join-Path $State '.switch'), (Join-Path $State '.quota') | Out-Null
$switchFile = Join-Path $State ".switch\$PID.json"
# the plugin's watchdog keeps this resume note while a team or hang-up run is watched; a process that dies
# (not an exit, Ctrl+C or a stop request) is restarted on the same conversation after $RestartDelay seconds
$resumeFile = Join-Path $State ".switch\$PID.resume.json"
$RestartDelay = if ($env:AI_DEV_TEAM_RESTART_DELAY) { [int]$env:AI_DEV_TEAM_RESTART_DELAY } else { 60 }
# a process that keeps dying is not restarted for ever: each crash restart in a row of runs shorter than $CrashRun
# seconds (run time, waits excluded) waits longer, and after $CrashMax of them the launcher stops; a longer run starts
# the count again
$CrashMax = 5
$CrashRun = if ($env:AI_DEV_TEAM_CRASH_RUN) { [int]$env:AI_DEV_TEAM_CRASH_RUN } else { 600 }
$crashes = 0
$run = @($rest)
$session = ''
# a launcher that replaced its older self goes on with the hand-off that one had started
$from = [string]$env:AI_DEV_TEAM_RELAUNCH_FROM
# an older launcher also passes RELAUNCH_LEFT, which no session should see
Remove-Item Env:AI_DEV_TEAM_RELAUNCH_FROM, Env:AI_DEV_TEAM_RELAUNCH_LEFT -ErrorAction SilentlyContinue
# PowerShell keeps this script as it read it: an update of the file reaches a running launcher at its next restart
$Own = (Get-FileHash -LiteralPath $PSCommandPath).Hash
try {
  while ($true) {
    Remove-Item -Force -LiteralPath $switchFile, $resumeFile -ErrorAction SilentlyContinue
    # a fresh session after a context hand-off names the one it replaces, so the guard moves its hang-up state over
    if ($from) { $env:AI_DEV_TEAM_FROM_SESSION = $from } else { Remove-Item Env:AI_DEV_TEAM_FROM_SESSION -ErrorAction SilentlyContinue }
    # noted as running from here on, so `ai-dev-team default` does not move the account's login away
    if (Test-NewTool) {
      $held = Get-Held
      if (-not $held) {
        $hint = if ($session) { ". Resume by hand: ai-dev-team --resume $session" } else { '' }
        Fail "cannot start on that account now$hint" 1
      }
      $account = $held
    }
    $env:AI_DEV_TEAM_LAUNCHER = '1'
    $env:AI_DEV_TEAM_ACCOUNT = $account
    $env:AI_DEV_TEAM_ROOT = $State
    $env:AI_DEV_TEAM_SWITCH = $switchFile
    $env:AI_DEV_TEAM_GLOBAL = $Global
    $configDir = $OrigConfig
    if ($account -ne 'default') {
      $configDir = Initialize-Account $account
      if (-not (Test-SignedIn $account)) {
        $name = [string](Invoke-Names name $account)
        Fail "$name is not signed in: ai-dev-team login `"$name`""
      }
    }
    # the folder is always trusted: running the launcher in it is the user's trust
    Invoke-Names approve-moves $account (Get-Location).Path | Out-Null
    # the next start without --account runs this account again (a switch moves it along)
    Invoke-Names set-last $account | Out-Null
    Set-Config $configDir
    if ($print) {
      & $Bin @run
      exit $LASTEXITCODE
    }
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
    # a turn that ends on a usage limit: the tool picks another account and writes the switch request. Only a path is
    # quoted: the py launcher looks for its -3 in the raw command line and finds no quoted one
    $since = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() - 2000
    $before = @($ToolArgs | ForEach-Object { if ($_ -eq $ToolFile) { ConvertTo-Arg $_ } else { $_ } })
    $limiter = Start-Process -FilePath $Tool -WindowStyle Hidden -PassThru -ArgumentList ($before + @('accounts',
      (ConvertTo-Arg $State), (ConvertTo-Arg $Global), 'watch-limit', $account,
      (ConvertTo-Arg $switchFile), (ConvertTo-Arg (Get-Location).Path), (ConvertTo-Arg $Shared), "$since", "$PID"))
    $started = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
    & $Bin @run
    $code = $LASTEXITCODE
    $ran = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() - $started
    if ($watcher -and -not $watcher.HasExited) { Stop-Process -Id $watcher.Id -Force -ErrorAction SilentlyContinue }
    if ($limiter -and -not $limiter.HasExited) { Invoke-Quiet 'taskkill.exe' @('/PID', "$($limiter.Id)", '/T', '/F') | Out-Null }
    if ($limiter) { $limiter.WaitForExit(5000) | Out-Null }
    Set-Config $OrigConfig
    $requestFile = $switchFile
    if (-not (Test-Path -LiteralPath $switchFile)) {
      if ($code -in 0, 130, 143, -1073741510) { Remove-Item -Force -LiteralPath $resumeFile -ErrorAction SilentlyContinue; exit $code }
      if (-not (Test-Path -LiteralPath $resumeFile)) { exit $code }
      $requestFile = $resumeFile
    }
    $request = $null
    try { $request = Get-Content -Raw -LiteralPath $requestFile | ConvertFrom-Json } catch { $request = $null }
    Remove-Item -Force -LiteralPath $switchFile, $resumeFile -ErrorAction SilentlyContinue
    $target = if ($request) { [string]$request.account } else { '' }
    $session = if ($request) { [string]$request.session } else { '' }
    $prompt = if ($request -and $request.prompt) { ([string]$request.prompt -replace '\s+', ' ').Trim() } else { '' }
    if (-not (($target -eq 'default' -or (Test-Name $target)) -and $session -match $SessionRe)) {
      Fail "ignored a broken switch request (account '$target', session '$session')" $code
    }
    $mode = if ($request -and $request.mode) { [string]$request.mode } else { '' }
    $from = ''
    $run = @($keep) + @('--resume', $session)
    if ($requestFile -eq $resumeFile) {
      if ($ran -ge $CrashRun) { $crashes = 0 }
      if ($crashes -ge $CrashMax) {
        Fail "Claude Code died $($CrashMax + 1) times in a row, each run shorter than $([int]($CrashRun / 60)) minutes (last exit code $code); not restarting it again. Resume by hand: ai-dev-team --account `"$([string](Invoke-Names name $account))`" --resume $session" $code
      }
      $crashes++
      $delay = $RestartDelay * $crashes
      [Console]::Error.WriteLine("ai-dev-team: Claude Code exited with code $code during a watched run; resuming the conversation in ${delay}s")
      Start-Sleep -Seconds $delay
    }
    elseif ($mode -eq 'clear') {
      # the leader handed its context off: a fresh session on the same account resumes the run from the board
      [Console]::Error.WriteLine('ai-dev-team: context handed off, starting a fresh session')
      $from = $session
      $run = @($keep)
    }
    else {
      [Console]::Error.WriteLine("ai-dev-team: $([string](Invoke-Names name $account)) -> $([string](Invoke-Names name $target)), resuming the conversation")
    }
    $account = $target
    if ($prompt) { $run += $prompt }
    $now = (Get-FileHash -LiteralPath $PSCommandPath -ErrorAction SilentlyContinue).Hash
    if ($now -and $now -ne $Own) {
      [Console]::Error.WriteLine('ai-dev-team: the launcher was updated, going on in the new one')
      $env:AI_DEV_TEAM_RELAUNCH_FROM = $from
      & $PSCommandPath --account $account @run
      exit $LASTEXITCODE
    }
  }
} finally {
  # Windows gives a process id out again soon, and the note would name another program
  Invoke-Quiet $Tool ($ToolArgs + @('accounts', $State, $Global, 'release', "$PID")) | Out-Null
}
