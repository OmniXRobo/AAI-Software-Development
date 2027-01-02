# AAI Software Development - offline installer for Windows (no administrator rights required).
# Run through INSTALL_AAI.cmd. Every step reports a clear status; nothing is downloaded.
param(
    [string]$InstallDir = (Join-Path $env:USERPROFILE "AAI_Software_Factory"),
    [switch]$NoLaunch,
    # Unattended install: first administrator name; the password is read from the AAI_ADMIN_PASSWORD variable.
    [string]$AdminUser = ""
)
$ErrorActionPreference = "Stop"
$Package = Split-Path -Parent $MyInvocation.MyCommand.Path
$Log = Join-Path $env:TEMP "AAI_install.log"
$script:CurrentStep = 0
Add-Content -LiteralPath $Log ("--- Installation attempt " + (Get-Date).ToString("o") + " ---")
$InstallDir = [IO.Path]::GetFullPath($InstallDir)
function Step($n, $text) { $script:CurrentStep = $n; Write-Host ("[{0,2}/16] {1}" -f $n, $text) -ForegroundColor Cyan; Add-Content $Log "STEP $n $text" }
function Ok($text) { Write-Host "        OK  $text" -ForegroundColor Green; Add-Content $Log "OK $text" }
function Warn($text) { Write-Host "        !   $text" -ForegroundColor Yellow; Add-Content $Log "WARN $text" }
function Fail($text) { Write-Host "        X   $text" -ForegroundColor Red; Add-Content $Log "FAIL $text"; Write-Host "Log: $Log"; exit 1 }

# Quote each argument for the Windows process command line (including paths containing spaces).
function QuoteNativeArg([string]$Value) {
    $escaped = [regex]::Replace($Value, '(\\*)"', '$1$1\"')
    $escaped = [regex]::Replace($escaped, '(\\+)$', '$1$1')
    return '"' + $escaped + '"'
}
# Read the actual process exit code, not PowerShell's scoped automatic variable.
function RunNative {
    param([string]$Exe, [string[]]$Arguments)
    $process = New-Object System.Diagnostics.Process
    $info = New-Object System.Diagnostics.ProcessStartInfo
    $info.FileName = $Exe
    $info.Arguments = (($Arguments | ForEach-Object { QuoteNativeArg $_ }) -join ' ')
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    $info.StandardOutputEncoding = [System.Text.Encoding]::UTF8
    $info.StandardErrorEncoding = [System.Text.Encoding]::UTF8
    $process.StartInfo = $info
    $code = -1
    Add-Content -LiteralPath $Log ("RUN: " + $Exe + " " + $info.Arguments)
    try {
        if (-not $process.Start()) { throw "Process did not start." }
        $stdout = $process.StandardOutput.ReadToEndAsync()
        $stderr = $process.StandardError.ReadToEndAsync()
        $process.WaitForExit()
        $code = $process.ExitCode
        $outText = $stdout.GetAwaiter().GetResult()
        $errText = $stderr.GetAwaiter().GetResult()
        if ($outText) { Add-Content -LiteralPath $Log $outText }
        if ($errText) { Add-Content -LiteralPath $Log $errText }
        Add-Content -LiteralPath $Log "EXIT: $code"
        if ($code -ne 0) {
            Write-Host "        Command exit code: $code" -ForegroundColor Yellow
            $detail = if ($errText) { $errText } else { $outText }
            if ($detail) { ($detail.Trim() -split "\r?\n" | Select-Object -Last 8) | ForEach-Object { Write-Host "        $_" -ForegroundColor Yellow } }
        }
    } catch {
        Add-Content -LiteralPath $Log "PROCESS FAILURE: $($_.Exception.Message)"
        Write-Host "        Process failure: $($_.Exception.Message)" -ForegroundColor Yellow
        $code = -1
    } finally {
        $process.Dispose()
    }
    return [int]$code
}
$Version = "1.0"
try { $Version = (Get-Content (Join-Path $Package "MANIFEST.json") -Raw | ConvertFrom-Json).version } catch { }
try {
Write-Host ("AAI Software Development " + $Version + " - Installation") -ForegroundColor White

Step 1 "Checking the operating system"
$os = [Environment]::OSVersion.Version
if (-not [Environment]::Is64BitOperatingSystem) { Fail "A 64-bit Windows is required." }
if ($os.Major -lt 10) { Fail "Windows 10 or later is required (found $os)." }
Ok "Windows $os, 64-bit"

Step 2 "Checking disk space"
$drive = (Split-Path -Qualifier $InstallDir)
$free = (Get-PSDrive -Name $drive.TrimEnd(':')).Free
if ($free -lt 2GB) { Fail ("At least 2 GB free space is needed on {0} (free: {1:N1} GB)." -f $drive, ($free / 1GB)) }
Ok ("{0:N1} GB free on {1}" -f ($free / 1GB), $drive)

Step 3 "Checking memory"
$mem = $null
try { $mem = (Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory } catch { Warn "RAM detection unavailable: $($_.Exception.Message)" }
if ($null -eq $mem) { Warn "Continuing without a RAM measurement." } elseif ($mem -lt 8GB) { Warn ("{0:N0} GB RAM. 16 GB or more is recommended for local models." -f ($mem / 1GB)) } else { Ok ("{0:N0} GB RAM" -f ($mem / 1GB)) }

Step 4 "Verifying package integrity"
$manifest = Get-Content (Join-Path $Package "MANIFEST.json") -Raw | ConvertFrom-Json
$bad = @()
foreach ($p in $manifest.files.PSObject.Properties) {
    if ($p.Name -eq "MANIFEST.json") { continue }
    $f = Join-Path $Package $p.Name
    if (-not (Test-Path $f)) { $bad += "missing $($p.Name)"; continue }
    $h = (Get-FileHash -Algorithm SHA256 $f).Hash.ToLower()
    if ($h -ne $p.Value) { $bad += "changed $($p.Name)" }
}
if ($bad.Count -gt 0) { Fail ("Package integrity check failed: " + ($bad | Select-Object -First 5) -join "; ") }
Ok "$($manifest.files.PSObject.Properties.Name.Count) files verified (SHA-256)"

Step 5 "Locating the Python runtime"
$py = $null
$bundled = Join-Path $Package "runtime\python\python.exe"
if (Test-Path $bundled) { $py = $bundled; Ok "Using the bundled application runtime" }
else {
    foreach ($cand in @("py -3.12", "python")) {
        try {
            $parts = $cand.Split(" ")
            $v = & $parts[0] @($parts | Select-Object -Skip 1) -c "import sys;print(sys.executable);print(sys.version_info[:2]==(3,12) and sys.maxsize>2**32)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $v[1] -eq "True") { $py = $v[0]; break }
        } catch { }
    }
    if (-not $py) { Fail "No 64-bit Python 3.12 found and no bundled runtime in this package. Use the package with the bundled runtime, or install Python 3.12 from the approved software share, then run INSTALL_AAI.cmd again." }
    Ok "Using existing Python: $py"
}

Step 6 "Copying application files to $InstallDir"
# Do not overwrite a live installation; preserve its home (projects, accounts, configuration).
$existingPidFile = Join-Path $InstallDir "home\data\aai.pid"
if (Test-Path -LiteralPath $existingPidFile) {
    $oldPid = (Get-Content -LiteralPath $existingPidFile -Raw).Trim()
    $proc = $null
    if ($oldPid -match '^\d+$') { $proc = Get-Process -Id ([int]$oldPid) -ErrorAction SilentlyContinue }
    $procPath = if ($proc) { $proc.Path } else { $null }
    $sep = [IO.Path]::DirectorySeparatorChar
    $installRoot = [IO.Path]::GetFullPath($InstallDir).TrimEnd($sep) + $sep
    if ($proc -and $procPath -and $procPath.StartsWith($installRoot, [StringComparison]::OrdinalIgnoreCase)) {
        # It really is this installation's AAI (its own Python): stop it for the upgrade. Running tasks resume
        # from their checkpoints at the next start. The process belongs to this user, so no administrator is needed.
        Warn "AAI is running (PID $oldPid). Stopping it for the upgrade; running tasks resume from their checkpoints."
        $oldVpy = Join-Path $InstallDir "runtime\venv\Scripts\python.exe"
        if (Test-Path -LiteralPath $oldVpy) {
            RunNative -Exe $oldVpy -Arguments @("-m","aai","--home",(Join-Path $InstallDir "home"),"stop") | Out-Null
        }
        if (-not $proc.WaitForExit(30000)) {
            Stop-Process -Id ([int]$oldPid) -Force -ErrorAction SilentlyContinue
            if (-not $proc.WaitForExit(10000)) {
                Fail "AAI (PID $oldPid) did not stop. Close it with STOP_AAI.cmd or Task Manager, then retry. No files have been replaced."
            }
        }
        Remove-Item -LiteralPath $existingPidFile -Force -ErrorAction SilentlyContinue
        Ok "Previous AAI stopped"
    } elseif ($proc) {
        # Windows reuses process ids: after a crash, a forced stop or a restart, the old pid file can name an
        # unrelated program. That program is left alone; only the stale file is removed.
        Warn "Process $oldPid is not AAI ($(if ($procPath) { $procPath } else { 'another program' })). Removing the stale pid file and continuing."
        Remove-Item -LiteralPath $existingPidFile -Force -ErrorAction SilentlyContinue
    } else {
        Remove-Item -LiteralPath $existingPidFile -Force -ErrorAction SilentlyContinue
    }
}
New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
if ((Resolve-Path $Package).Path -ne (Resolve-Path $InstallDir).Path) {
    # Full paths: the bare name "venv" also left out Python's own Lib\venv, and step 7 failed.
    robocopy $Package $InstallDir /E /NFL /NDL /NJH /NJS /XJ /XD (Join-Path $Package "home") (Join-Path $Package "runtime\venv") | Out-Null
    if ($LASTEXITCODE -ge 8) { Fail "Copy failed (robocopy code $LASTEXITCODE)." }
    # The wheels folder belongs to the installer, never to the user: mirror it so wheels left by an earlier
    # version (for example an older aai_software_factory wheel) are removed. Projects and data live in home\.
    $pkgWheels = Join-Path $Package "wheels"
    if (Test-Path -LiteralPath $pkgWheels) {
        robocopy $pkgWheels (Join-Path $InstallDir "wheels") /MIR /NFL /NDL /NJH /NJS /XJ | Out-Null
        if ($LASTEXITCODE -ge 8) { Fail "Copy of the wheels folder failed (robocopy code $LASTEXITCODE)." }
    }
}
if (Test-Path (Join-Path $InstallDir "runtime\python\python.exe")) { $py = Join-Path $InstallDir "runtime\python\python.exe" }
Ok "Files copied"

Step 7 "Creating the application environment"
$venv = Join-Path $InstallDir "runtime\venv"
$vpy = Join-Path $venv "Scripts\python.exe"
$vpyw = Join-Path $venv "Scripts\pythonw.exe"
$env:PIP_NO_INDEX = "1"
$env:PIP_DISABLE_PIP_VERSION_CHECK = "1"
$env:PIP_CONFIG_FILE = "NUL"
$env:PYTHONUTF8 = "1"
$wheelDir = Join-Path $InstallDir "wheels"
# Pick the application wheel of this package's version (MANIFEST.json). Older versions' wheels never block.
$allAppWheels = @(Get-ChildItem -LiteralPath $wheelDir -Filter "aai_software_factory-*.whl")
$appWheel = @($allAppWheels | Where-Object { $_.Name -like ("aai_software_factory-" + $Version + "-*.whl") })
if ($appWheel.Count -ne 1 -and $allAppWheels.Count -eq 1) { $appWheel = $allAppWheels }
if ($appWheel.Count -ne 1) {
    $found = if ($allAppWheels.Count) { ($allAppWheels | ForEach-Object { $_.Name }) -join ", " } else { "none" }
    Fail "Expected one AAI application wheel for version $Version in $wheelDir (found: $found)."
}
foreach ($stale in $allAppWheels) {
    if ($stale.FullName -ne $appWheel[0].FullName) {
        Warn "Ignoring and removing an older application wheel: $($stale.Name)"
        Remove-Item -LiteralPath $stale.FullName -Force -ErrorAction SilentlyContinue
    }
}
# Validate existing environments before reuse. Never delete an old environment or project data.
function PrepareVenv {
    if (Test-Path -LiteralPath $vpy) {
        $check = RunNative -Exe $vpy -Arguments @("-c","import sys; assert sys.version_info[:2] == (3,12) and sys.maxsize > 2**32")
        if ($check -eq 0) {
            $check = RunNative -Exe $vpy -Arguments @("-m","pip","--version")
            if ($check -eq 0) { return 0 }
        }
        Warn "Existing Python environment cannot start correctly. Retaining a backup and rebuilding."
    }
    if (Test-Path -LiteralPath $venv) {
        $backup = $venv + ".previous-" + [Guid]::NewGuid().ToString("N")
        Move-Item -LiteralPath $venv -Destination $backup
        Warn "Old environment retained at $backup"
    }
    return (RunNative -Exe $py -Arguments @("-m","venv",$venv))
}
$code = PrepareVenv
if ($code -ne 0) { Fail "Could not create the application environment (exit $code). See $Log" }
Write-Host "        Installing offline dependencies; this may take several minutes..."
# Explicitly install all pinned features, including LDAP, Excel, DB2 and optional speech dependencies.
$requirements = Join-Path $InstallDir "requirements.txt"
$code = RunNative -Exe $vpy -Arguments @("-m","pip","install","--no-index","--no-cache-dir","--no-input","--disable-pip-version-check","--only-binary=:all:","--find-links",$wheelDir,"-r",$requirements,$appWheel[0].FullName)
if ($code -ne 0) {
    Warn "Package installation failed (exit $code). Rebuilding the Python environment once and retrying offline."
    $backup = $venv + ".previous-" + [Guid]::NewGuid().ToString("N")
    Move-Item -LiteralPath $venv -Destination $backup
    $code = PrepareVenv
    if ($code -ne 0) { Fail "Could not rebuild the environment (exit $code). See $Log." }
    $code = RunNative -Exe $vpy -Arguments @("-m","pip","install","--no-index","--no-cache-dir","--no-input","--disable-pip-version-check","--only-binary=:all:","--find-links",$wheelDir,"-r",$requirements,$appWheel[0].FullName)
    if ($code -ne 0) { Fail "Installing application packages failed (exit $code). See $Log" }
}
# A corrected build keeps its original package version; replace stale code on retry.
$code = RunNative -Exe $vpy -Arguments @("-m","pip","install","--no-index","--no-cache-dir","--no-input","--no-deps","--force-reinstall",$appWheel[0].FullName)
if ($code -ne 0) { Fail "Installing corrected application wheel failed (exit $code). See $Log" }
$code = RunNative -Exe $vpy -Arguments @("-m","pip","check")
if ($code -ne 0) { Fail "Application dependency check failed (exit $code). See $Log" }
Ok "Application installed from the offline package"

$env:AAI_HOME = Join-Path $InstallDir "home"
Step 8 "Initialising configuration and storage"
$code = RunNative -Exe $vpy -Arguments @("-m","aai","--home",$env:AAI_HOME,"init")
if ($code -ne 0) { Fail "Initialisation failed. See $Log" }
Ok "Configuration: $env:AAI_HOME\config\aai.json"

Step 9 "Detecting installed development tools, browsers and local AI"
$prFile = Join-Path $env:AAI_HOME "logs\prerequisites.json"
New-Item -ItemType Directory -Force -Path (Split-Path $prFile) | Out-Null
# Never read a missing or stale report. A failed OPTIONAL inventory must not prevent startup.
$pendingReport = Join-Path $env:AAI_HOME "logs\prerequisites.pending.json"
Remove-Item -LiteralPath $pendingReport -Force -ErrorAction SilentlyContinue
$code = RunNative -Exe $vpy -Arguments @("-X","faulthandler","-m","aai","--home",$env:AAI_HOME,"prereq","--output",$pendingReport)
$pr = $null
$probeError = ""
if ($code -ne 0) { $probeError = "Prerequisite process exited with code $code." }
elseif (-not (Test-Path -LiteralPath $pendingReport -PathType Leaf)) { $probeError = "Prerequisite process returned no report." }
else {
    try {
        $pr = Get-Content -LiteralPath $pendingReport -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($null -eq $pr -or $null -eq $pr.items -or $pr.items.Count -eq 0 -or $pr.core_ok -ne $true) {
            throw "Report is incomplete or the core runtime check failed."
        }
        Copy-Item -LiteralPath $pendingReport -Destination $prFile -Force
    } catch { $probeError = "Invalid prerequisite report: $($_.Exception.Message)"; $pr = $null }
}
if ($probeError) {
    Warn "$probeError Core startup will still be tested; optional tools are NOT verified. See $Log."
    $pr = [PSCustomObject]@{ detection_status = "failed"; error = $probeError; core_ok = $null; items = @(); llm_endpoints = @(); voice = @() }
    $pr | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $prFile -Encoding UTF8
}
Remove-Item -LiteralPath $pendingReport -Force -ErrorAction SilentlyContinue
foreach ($i in $pr.items) {
    if ($i.status -eq "installed") { Ok ("{0} {1}" -f $i.name, $i.version) }
    elseif ($i.status -eq "outdated") { Warn ("{0} is {1}: {2} {3}" -f $i.name, $i.version, $i.reason, $i.resolution) }
    else { Warn ("{0}: {1} - {2} {3}" -f $i.name, $i.status, $i.reason, $i.resolution) }
}
foreach ($e in $pr.llm_endpoints) { if ($e.reachable) { Ok "LLM endpoint $($e.url) reachable" } else { Warn "LLM endpoint $($e.url) not reachable - start Ollama or set the endpoint in Local LLM Manager" } }
Step 10 "Missing items are optional for starting AAI; they become required when a project selects that technology."
if ($probeError) { Warn "Inventory failed; diagnostics: $prFile" } else { Ok "Details: $prFile (re-check any time on the Technology Manager page)" }

Step 11 "Configuring local services"
$portOut = @(& $vpy -m aai --home $env:AAI_HOME ensure-port)
if ($LASTEXITCODE -ne 0) { Fail ("No free network port for AAI. " + ($portOut -join " ")) }
$portOut | Select-Object -SkipLast 1 | ForEach-Object { Warn $_ }
$port = $portOut | Select-Object -Last 1
Ok "Service runs as your user on http://127.0.0.1:$port (a free port is chosen if another program uses the default)"

Step 12 "Creating the first administrator"
$hasUsers = & $vpy -c "import sys,sqlite3;c=sqlite3.connect(sys.argv[1]);print(c.execute('select count(*) from users').fetchone()[0])" (Join-Path $env:AAI_HOME "data\aai.db")
if ($LASTEXITCODE -ne 0 -or "$hasUsers" -notmatch '^\d+$') { Fail "Could not verify existing accounts. See $Log." }
if ([int]$hasUsers -eq 0) {
    $interactive = [Environment]::UserInteractive -and -not [Console]::IsInputRedirected
    if ($AdminUser -ne "") {
        if (-not $env:AAI_ADMIN_PASSWORD) { Fail "-AdminUser needs the password in the AAI_ADMIN_PASSWORD environment variable." }
        & $vpy -m aai --home $env:AAI_HOME create-admin --username $AdminUser --password-from-env
        $code = $LASTEXITCODE
        Remove-Item Env:\AAI_ADMIN_PASSWORD -ErrorAction SilentlyContinue
        if ($code -ne 0) { Fail "Creating the administrator failed (password rules: 12+ characters, letters, digits and a symbol)." }
        Ok "Administrator '$AdminUser' created"
    } elseif (-not $interactive) {
        Fail "No one is at the console to create the first administrator. Run again with -AdminUser <name> and the password in AAI_ADMIN_PASSWORD."
    } else {
    $u = Read-Host "Administrator user name"
    if ([string]::IsNullOrWhiteSpace($u)) { Fail "Administrator user name is required. Retry installation." }
    $created = $false
    for ($attempt = 1; $attempt -le 5; $attempt++) {
        $p1 = Read-Host "Password (at least 12 characters; mix 3 of: lower case, upper case, digits, symbols)" -AsSecureString
        $p2 = Read-Host "Repeat password" -AsSecureString
        $ptr1 = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($p1)
        $ptr2 = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($p2)
        try {
            $b1 = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr1)
            $b2 = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr2)
        } finally {
            [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr1)
            [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr2)
        }
        if ($b1 -ne $b2) { Warn "Passwords do not match."; continue }
        $env:AAI_ADMIN_PASSWORD = $b1
        & $vpy -m aai --home $env:AAI_HOME create-admin --username $u --password-from-env
        $code = $LASTEXITCODE
        Remove-Item Env:\AAI_ADMIN_PASSWORD
        $b1 = $null; $b2 = $null
        if ($code -eq 0) { $created = $true; break }
        Warn "Account creation failed. Check the password requirements."
    }
    if (-not $created) { Fail "Administrator creation did not succeed after five attempts. Retry installation." }
    }
} else { Ok "Existing accounts kept" }

Step 13 "Creating the desktop shortcut"
try {
$shell = New-Object -ComObject WScript.Shell
$lnk = $shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath("Desktop")) "AAI Software Development.lnk"))
$lnk.TargetPath = $vpyw
$lnk.Arguments = "-m aai --home `"$env:AAI_HOME`" launch"
$lnk.WorkingDirectory = $InstallDir
$lnk.IconLocation = (Join-Path $InstallDir "aai.ico")
$lnk.Description = "AAI Software Development"
$lnk.Save()
Ok "Desktop shortcut created"
} catch { Warn "Desktop shortcut unavailable: $($_.Exception.Message). Use START_AAI.cmd instead." }

Step 14 "Validating startup"
$code = RunNative -Exe $vpy -Arguments @("-m","aai","--home",$env:AAI_HOME,"launch","--no-browser")
if ($code -ne 0) { Fail "The service did not start. See $env:AAI_HOME\logs\service.log" }
Ok "Service healthy"

Step 15 "Writing installation record"
@{ installed = (Get-Date).ToString("o"); version = $manifest.version; repair_revision = $manifest.repair_revision; install_dir = $InstallDir; python = $py } |
    ConvertTo-Json | Set-Content -Encoding UTF8 (Join-Path $InstallDir "INSTALLED.json")
Ok "Done"

Step 16 "Opening AAI Software Development"
if (-not $NoLaunch) {
    $code = RunNative -Exe $vpy -Arguments @("-m","aai","--home",$env:AAI_HOME,"launch")
    if ($code -ne 0) { Warn "Browser did not open. Run START_AAI.cmd or open the local URL shown above." }
}
Write-Host "Installation complete. Use START_AAI.cmd or the desktop shortcut to open AAI Software Development." -ForegroundColor Green

} catch { Fail ("Step $script:CurrentStep failed: " + ($_ | Out-String)) }
