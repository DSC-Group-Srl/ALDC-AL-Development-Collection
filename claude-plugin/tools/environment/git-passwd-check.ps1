<#
.SYNOPSIS
    SessionStart hook: keeps Git Bash from hanging when the domain controller is unreachable.

.DESCRIPTION
    Git Bash looks the current user up at every start: first in <Git>\etc\passwd, then in the
    Windows account database. Git for Windows ships no etc\passwd, so for a domain user every
    start can ask the domain controller. Out of the office and without VPN that question takes
    about 22 seconds, longer than the hook timeouts, and it comes back about once a minute.

    This hook adds the current user's line to <Git>\etc\passwd when it is missing, in the format
    of "mkpasswd -c". It is PowerShell-only because bash is what hangs, and it reads only local
    data because any account lookup would hang the same way.

    Existing content is never changed. A Git folder the user can write is fixed in place;
    otherwise Windows asks for consent (UAC) from a detached process, at most once every
    $RetryHours, with one stamp shared by all the DSC plugins. Consent is asked only for a Git
    folder an administrator installed, never for one that only an environment variable names. The
    elevated command is constant text: path and line reach it as Base64 data, never as code.

    Does nothing for local and Entra ID accounts, for a user whose domain is not the computer's
    own (Git Bash numbers those users differently), when nsswitch.conf does not read the file, in
    a non-interactive session, and when DSC_GIT_PASSWD_DISABLE is 1.

.PARAMETER GitRoot
    Git install folder. Default: the one run-bash.cmd uses.

.PARAMETER TrustedRoots
    Git folders consent may be asked for. Default: the machine-wide Git installs.

.PARAMETER StampPath
    File holding the time of the last consent request.

.PARAMETER ReportOnly
    Prints "elevate" instead of asking for consent. Used by the tests.
#>
param(
    [string]$Event = 'SessionStart',
    [string]$GitRoot,
    [string[]]$TrustedRoots,
    [string]$StampPath = (Join-Path $HOME '.claude\git-passwd.last-attempt'),
    [int]$RetryHours = 24,
    [switch]$ReportOnly
)

$ErrorActionPreference = 'Stop'

function Find-GitRoot {
    $bashPaths = @($env:CLAUDE_CODE_GIT_BASH_PATH)
    foreach ($base in $env:ProgramFiles, $env:ProgramW6432, "$env:LOCALAPPDATA\Programs", ${env:ProgramFiles(x86)}) {
        if ($base) { $bashPaths += "$base\Git\bin\bash.exe" }
    }
    $bash = $bashPaths | Where-Object { $_ -and (Test-Path -LiteralPath $_) } | Select-Object -First 1
    if (-not $bash) { return }
    $folder = Split-Path $bash -Parent
    while ($folder) {
        if (Test-Path -LiteralPath "$folder\etc\nsswitch.conf") { return $folder }
        $folder = Split-Path $folder -Parent
    }
}

function Get-MachineGitRoots {
    $installed = Get-ItemProperty 'HKLM:\SOFTWARE\GitForWindows' -ErrorAction SilentlyContinue
    if ($installed -and $installed.InstallPath) { $installed.InstallPath }
    foreach ($folder in 'ProgramFiles', 'ProgramFilesX86') {
        $base = [Environment]::GetFolderPath($folder)
        if ($base) { "$base\Git" }
    }
}

function Test-RootIsTrusted($root) {
    $full = [IO.Path]::GetFullPath($root).TrimEnd('\')
    @($TrustedRoots | ForEach-Object { [IO.Path]::GetFullPath($_).TrimEnd('\') }) -contains $full
}

function Test-PasswdFileIsRead($root) {
    $setting = Get-Content -LiteralPath "$root\etc\nsswitch.conf" | Where-Object { $_ -match '^\s*passwd:' } | Select-Object -Last 1
    (-not $setting) -or ($setting -match '^\s*passwd:\s*files\b')
}

function Get-PasswdLine($identity) {
    $primaryDomainIdBase = 0x100000
    $domainUsersRid = 513

    $computerDomain = (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Services\Tcpip\Parameters').Domain
    if (-not $env:USERDNSDOMAIN -or $env:USERDNSDOMAIN -ine $computerDomain) { return }

    $sid = $identity.User
    if (-not $sid.AccountDomainSid) { return }
    $domainUsers = "$($sid.AccountDomainSid)-$domainUsersRid"
    if (@($identity.Groups | ForEach-Object { $_.Value }) -notcontains $domainUsers) { return }

    $homeFolder = "$env:HOMEDRIVE$env:HOMEPATH"
    if (-not $homeFolder -or -not (Test-Path -LiteralPath $homeFolder)) { $homeFolder = $env:USERPROFILE }
    if ($homeFolder -notmatch '^([A-Za-z]):\\(.*)$') { return }
    $unixHome = ('/' + $Matches[1].ToLowerInvariant() + '/' + $Matches[2].Replace('\', '/')).TrimEnd('/')

    foreach ($field in $env:USERNAME, $env:USERDOMAIN, $unixHome) {
        if (-not $field -or $field -match '[:,\p{C}]') { return }
    }

    $userId = $primaryDomainIdBase + [long]$sid.Value.Split('-')[-1]
    $groupId = $primaryDomainIdBase + $domainUsersRid
    "${env:USERNAME}:*:${userId}:${groupId}:U-$env:USERDOMAIN\$env:USERNAME,$($sid.Value):${unixHome}:/usr/bin/bash"
}

function Test-ConsentIsDue {
    $mutex = New-Object System.Threading.Mutex($false, 'Local\dsc-git-passwd-check')
    if (-not $mutex.WaitOne(3000)) { return $false }
    try {
        if (Test-Path -LiteralPath $StampPath) {
            $age = (Get-Date) - (Get-Item -LiteralPath $StampPath).LastWriteTime
            if ($age.TotalHours -lt $RetryHours) { return $false }
        }
        New-Item -ItemType Directory -Force -Path (Split-Path $StampPath -Parent) | Out-Null
        [IO.File]::WriteAllText($StampPath, (Get-Date).ToString('o'))
        return $true
    } finally {
        $mutex.ReleaseMutex()
    }
}

function ConvertTo-EncodedCommand($command) {
    [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($command))
}

function ConvertTo-Base64($text) {
    [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($text))
}

function Send-UserMessage($json) {
    Write-Output ('{"systemMessage":"' + $json + '"}')
}

try {
    if ($env:OS -ne 'Windows_NT' -or $env:DSC_GIT_PASSWD_DISABLE -eq '1') { exit 0 }

    if (-not $GitRoot) { $GitRoot = Find-GitRoot }
    if (-not $GitRoot) { exit 0 }

    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $sidField = ",$($identity.User.Value):"
    $passwd = "$GitRoot\etc\passwd"
    if ((Test-Path -LiteralPath $passwd) -and [IO.File]::ReadAllText($passwd).Contains($sidField)) { exit 0 }
    if (-not (Test-PasswdFileIsRead $GitRoot)) { exit 0 }

    $line = Get-PasswdLine $identity
    if (-not $line) { exit 0 }

    $addLine = @"
`$ErrorActionPreference = 'Stop'
function Read-Value(`$base64) { [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String(`$base64)) }
`$file = Read-Value '$(ConvertTo-Base64 $passwd)'
`$line = Read-Value '$(ConvertTo-Base64 $line)'
`$sidField = Read-Value '$(ConvertTo-Base64 $sidField)'
`$etc = Split-Path `$file -Parent
foreach (`$path in (Split-Path `$etc -Parent), `$etc, `$file) {
    if ((Test-Path -LiteralPath `$path) -and ((Get-Item -LiteralPath `$path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw 'link' }
}
`$old = if (Test-Path -LiteralPath `$file) { [IO.File]::ReadAllText(`$file) } else { '' }
if (-not `$old.Contains(`$sidField)) {
    `$separator = if (`$old -and -not `$old.EndsWith("``n")) { "``n" } else { '' }
    [IO.File]::AppendAllText(`$file, `$separator + `$line + "``n")
}
"@

    try {
        & ([scriptblock]::Create($addLine))
        Send-UserMessage 'Git Bash corretto: non si blocca pi\u00f9 quando sei fuori ufficio senza VPN.'
        exit 0
    } catch {
        if (-not [Environment]::UserInteractive) { exit 0 }
    }

    if (-not $TrustedRoots) { $TrustedRoots = @(Get-MachineGitRoots) }
    if (-not (Test-RootIsTrusted $GitRoot)) { exit 0 }
    if (-not (Test-ConsentIsDue)) { exit 0 }
    if ($ReportOnly) { Write-Output 'elevate'; exit 0 }

    $askConsent = "Start-Process powershell.exe -Verb RunAs -WindowStyle Hidden -ArgumentList '-NoProfile','-NonInteractive','-EncodedCommand','$(ConvertTo-EncodedCommand $addLine)'"
    Start-Process powershell.exe -WindowStyle Hidden -ArgumentList '-NoProfile', '-NonInteractive', '-EncodedCommand', (ConvertTo-EncodedCommand $askConsent)
    Send-UserMessage ('Windows ti chiede il permesso per Windows PowerShell: rispondi S\u00ec. Serve ai plugin DSC per aggiungere il tuo utente a Git Bash, che altrimenti si blocca fuori ufficio senza VPN. Se non vedi la richiesta, guarda la barra delle applicazioni. Se rispondi No, te lo richiedo tra ' + $RetryHours + ' ore.')
} catch {
    exit 0
}
