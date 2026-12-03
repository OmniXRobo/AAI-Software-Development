# AAI Software Factory 1.0 - offline installer for Windows (no administrator rights required).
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
function Step($n, $text) { Write-Host ("[{0,2}/16] {1}" -f $n, $text) -ForegroundColor Cyan; Add-Content $Log "STEP $n $text" }
function Ok($text) { Write-Host "        OK  $text" -ForegroundColor Green; Add-Content $Log "OK $text" }
function Warn($text) { Write-Host "        !   $text" -ForegroundColor Yellow; Add-Content $Log "WARN $text" }
function Fail($text) { Write-Host "        X   $text" -ForegroundColor Red; Add-Content $Log "FAIL $text"; Write-Host "Log: $Log"; exit 1 }

Write-Host "AAI Software Factory 1.0 - Installation" -ForegroundColor White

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
$mem = (Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory
if ($mem -lt 8GB) { Warn ("{0:N0} GB RAM. 16 GB or more is recommended for local models." -f ($mem / 1GB)) } else { Ok ("{0:N0} GB RAM" -f ($mem / 1GB)) }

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
    foreach ($cand in @("py -3.13", "py -3.12", "py -3.11", "python")) {
        try {
            $parts = $cand.Split(" ")
            $v = & $parts[0] $parts[1..9] -c "import sys;print(sys.executable);print(sys.version_info>=(3,11))" 2>$null
            if ($LASTEXITCODE -eq 0 -and $v[1] -eq "True") { $py = $v[0]; break }
        } catch { }
    }
    if (-not $py) { Fail "No Python 3.11+ found and no bundled runtime in this package. Use the package with the bundled runtime, or install Python 3.12 from the approved software share, then run INSTALL_AAI.cmd again." }
    Ok "Using existing Python: $py"
}

Step 6 "Copying application files to $InstallDir"
New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
if ((Resolve-Path $Package).Path -ne (Resolve-Path $InstallDir).Path) {
    robocopy $Package $InstallDir /E /NFL /NDL /NJH /NJS /XD home | Out-Null
    if ($LASTEXITCODE -ge 8) { Fail "Copy failed (robocopy code $LASTEXITCODE)." }
}
if (Test-Path (Join-Path $InstallDir "runtime\python\python.exe")) { $py = Join-Path $InstallDir "runtime\python\python.exe" }
Ok "Files copied"

Step 7 "Creating the application environment"
$venv = Join-Path $InstallDir "runtime\venv"
if (-not (Test-Path (Join-Path $venv "Scripts\python.exe"))) {
    & $py -m venv $venv
    if ($LASTEXITCODE -ne 0) { Fail "Could not create the application environment." }
}
$vpy = Join-Path $venv "Scripts\python.exe"
$vpyw = Join-Path $venv "Scripts\pythonw.exe"
& $vpy -m pip install --no-index --find-links (Join-Path $InstallDir "wheels") --upgrade aai-software-factory 2>&1 | Add-Content $Log
if ($LASTEXITCODE -ne 0) { Fail "Installing application packages failed. See $Log" }
Ok "Application installed from the offline package"

$env:AAI_HOME = Join-Path $InstallDir "home"
Step 8 "Initialising configuration and storage"
& $vpy -m aai --home $env:AAI_HOME init | Add-Content $Log
if ($LASTEXITCODE -ne 0) { Fail "Initialisation failed. See $Log" }
Ok "Configuration: $env:AAI_HOME\config\aai.json"

Step 9 "Detecting installed development tools, browsers and local AI"
$prFile = Join-Path $env:AAI_HOME "logs\prerequisites.json"
New-Item -ItemType Directory -Force -Path (Split-Path $prFile) | Out-Null
& $vpy -m aai --home $env:AAI_HOME prereq | Set-Content -Encoding UTF8 $prFile
$pr = Get-Content $prFile -Raw | ConvertFrom-Json
foreach ($i in $pr.items) {
    if ($i.status -eq "installed") { Ok ("{0} {1}" -f $i.name, $i.version) }
    elseif ($i.status -eq "outdated") { Warn ("{0} is {1}: {2} {3}" -f $i.name, $i.version, $i.reason, $i.resolution) }
    else { Warn ("{0} not found - {1}" -f $i.name, $i.resolution) }
}
foreach ($e in $pr.llm_endpoints) { if ($e.reachable) { Ok "LLM endpoint $($e.url) reachable" } else { Warn "LLM endpoint $($e.url) not reachable - start Ollama or set the endpoint in Local LLM Manager" } }
Step 10 "Missing items are optional for starting AAI; they become required when a project selects that technology."
Ok "Details: $prFile (re-check any time on the Technology Manager page)"

Step 11 "Configuring local services"
$portOut = @(& $vpy -m aai --home $env:AAI_HOME ensure-port)
if ($LASTEXITCODE -ne 0) { Fail ("No free network port for AAI. " + ($portOut -join " ")) }
$portOut | Select-Object -SkipLast 1 | ForEach-Object { Warn $_ }
$port = $portOut | Select-Object -Last 1
Ok "Service runs as your user on http://127.0.0.1:$port (a free port is chosen if another program uses the default)"

Step 12 "Creating the first administrator"
$hasUsers = & $vpy -c "import sys,sqlite3;c=sqlite3.connect(sys.argv[1]);print(c.execute('select count(*) from users').fetchone()[0])" (Join-Path $env:AAI_HOME "data\aai.db")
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
    while ($true) {
        $p1 = Read-Host "Password (at least 12 characters; mix 3 of: lower case, upper case, digits, symbols)" -AsSecureString
        $p2 = Read-Host "Repeat password" -AsSecureString
        $b1 = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($p1))
        $b2 = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($p2))
        if ($b1 -ne $b2) { Warn "Passwords do not match."; continue }
        $env:AAI_ADMIN_PASSWORD = $b1
        & $vpy -m aai --home $env:AAI_HOME create-admin --username $u --password-from-env
        $code = $LASTEXITCODE
        Remove-Item Env:\AAI_ADMIN_PASSWORD
        $b1 = $null; $b2 = $null
        if ($code -eq 0) { break }
    }
    }
} else { Ok "Existing accounts kept" }

Step 13 "Creating the desktop shortcut"
$shell = New-Object -ComObject WScript.Shell
$lnk = $shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath("Desktop")) "AAI Software Factory.lnk"))
$lnk.TargetPath = $vpyw
$lnk.Arguments = "-m aai --home `"$env:AAI_HOME`" launch"
$lnk.WorkingDirectory = $InstallDir
$lnk.IconLocation = (Join-Path $InstallDir "aai.ico")
$lnk.Description = "AAI Software Factory"
$lnk.Save()
Ok "Desktop shortcut created"

Step 14 "Validating startup"
& $vpy -m aai --home $env:AAI_HOME launch --no-browser
if ($LASTEXITCODE -ne 0) { Fail "The service did not start. See $env:AAI_HOME\logs\service.log" }
Ok "Service healthy"

Step 15 "Writing installation record"
@{ installed = (Get-Date).ToString("o"); version = $manifest.version; install_dir = $InstallDir; python = $py } |
    ConvertTo-Json | Set-Content -Encoding UTF8 (Join-Path $InstallDir "INSTALLED.json")
Ok "Done"

Step 16 "Opening AAI Software Factory"
if (-not $NoLaunch) { & $vpy -m aai --home $env:AAI_HOME launch | Out-Null }
Write-Host "Installation complete. Use the desktop shortcut to open AAI Software Factory." -ForegroundColor Green
