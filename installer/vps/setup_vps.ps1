# Everything AAI needs, on an empty Windows server. Started by SETUP_VPS.cmd; safe to run again.
# Only Ollama and the AI model are downloaded. All other parts are in this package.
param(
    [string]$InstallDir = (Join-Path $env:USERPROFILE "AAI_Software_Factory"),
    [string]$Model = "",        # empty: chosen by the memory of this server
    [switch]$NoModel,           # AAI and the tools only
    [string]$AdminUser = ""     # unattended: the password is read from AAI_ADMIN_PASSWORD
)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"   # the progress bar makes downloads many times slower
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Parts = Join-Path $Here "parts"
$Log = Join-Path $env:TEMP "AAI_vps_setup.log"
$Open = @()    # what a person still has to do
function Step($n, $text) { Write-Host ""; Write-Host "[$n/7] $text" -ForegroundColor Cyan; Add-Content $Log "STEP $n $text" }
function Ok($text) { Write-Host "  OK  $text" -ForegroundColor Green; Add-Content $Log "OK $text" }
function Warn($text) { Write-Host "  !   $text" -ForegroundColor Yellow; Add-Content $Log "WARN $text"; $script:Open += $text }
function Fail($text) { Write-Host "  X   $text" -ForegroundColor Red; Add-Content $Log "FAIL $text"; Write-Host "Log: $Log"; exit 1 }
# Programs write progress to the error stream; Windows PowerShell would take that for a failure.
function Run([string]$Exe, [string[]]$Arguments) {
    $ErrorActionPreference = "Continue"
    & $Exe @Arguments 2>&1 | ForEach-Object { $line = "$_"; Add-Content $Log $line; Write-Host "      $line" }
    $script:Code = $LASTEXITCODE
}
function Unpack([string]$Zip, [string]$To) {
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::ExtractToDirectory($Zip, $To)
}
function Answers { try { Invoke-RestMethod "http://127.0.0.1:11434/api/version" -TimeoutSec 5 | Out-Null; return $true } catch { return $false } }

$Work = $null
try {
Add-Content $Log ("--- " + (Get-Date).ToString("o") + " ---")
Write-Host "AAI Software Development - complete setup for an empty Windows server" -ForegroundColor White

Step 1 "Checking this server and the package"
if (-not [Environment]::Is64BitOperatingSystem -or [Environment]::OSVersion.Version.Major -lt 10) { Fail "Windows Server 2016 or later (or Windows 10 or 11), 64-bit, is needed." }
if (-not (Test-Path (Join-Path $Parts "SHA256SUMS"))) { Fail "The folder 'parts' is missing. Right-click the ZIP, choose 'Extract All', and start SETUP_VPS.cmd in the unpacked folder." }
$ram = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB)
$vram = 0
if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
    try { $vram = [math]::Round([double](@(& nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits)[0]) / 1024) } catch { }
}
$idle = [math]::Round((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1MB, 1)
if (-not $Model -and -not $NoModel) {
    # The size of the server decides, and what its other programs leave free: a model that does not fit slows all of them down.
    if ($vram -ge 15 -or ($ram -ge 22 -and $idle -ge 15)) { $Model = "gpt-oss:20b" }
    elseif ($ram -ge 12 -and $idle -ge 8) { $Model = "qwen2.5-coder:7b" }
    elseif ($ram -ge 7 -and $idle -ge 4) { $Model = "qwen2.5-coder:3b" }
    else { $NoModel = $true; Warn "No AI model was installed: this server has $ram GB of memory and only $idle GB of it are free. The agents need a model to work. Close other programs or take a larger server (32 GB is recommended), then start SETUP_VPS.cmd again." }
}
$free = [math]::Round((Get-PSDrive -Name (Split-Path -Qualifier $InstallDir).TrimEnd(':')).Free / 1GB)
$need = if ($NoModel) { 12 } elseif ($Model -eq "gpt-oss:20b") { 35 } else { 25 }
if ($free -lt $need) { Fail "$need GB of free disk space are needed; $free GB are free." }
Ok "$ram GB memory ($idle GB free), $free GB free disk, graphics card memory: $vram GB"
foreach ($line in Get-Content (Join-Path $Parts "SHA256SUMS")) {
    $sum, $name = $line -split "  ", 2
    $file = Join-Path $Parts $name
    if (-not (Test-Path -LiteralPath $file) -or (Get-FileHash -Algorithm SHA256 -LiteralPath $file).Hash -ne $sum) { Fail "$name is missing or damaged. Copy the ZIP again and unpack it again." }
}
Ok "All parts of the package are complete"
$Work = Join-Path $env:SystemDrive ("\AAI_setup_" + [Guid]::NewGuid().ToString("N").Substring(0, 6))   # short: Windows limits path lengths
New-Item -ItemType Directory $Work | Out-Null

Step 2 "Installing AAI in $InstallDir"
$py = Join-Path $InstallDir "runtime\venv\Scripts\python.exe"
$aaiHome = Join-Path $InstallDir "home"
if (Test-Path (Join-Path $InstallDir "INSTALLED.json")) { Ok "AAI is installed already; kept as it is" }
else {
    Unpack (Join-Path $Parts "aai.zip") (Join-Path $Work "aai")
    $more = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", (Join-Path $Work "aai\AAI_Software_Factory\install.ps1"), "-InstallDir", $InstallDir, "-NoLaunch")
    if ($AdminUser) { $more += @("-AdminUser", $AdminUser) } else { Write-Host "  In step 12 you choose the name and the password of the administrator of AAI." }
    & powershell @more     # not through Run: it asks the person for the administrator
    if ($LASTEXITCODE) { Fail "AAI was not installed. The reason is above and in $env:TEMP\AAI_install.log." }
    Ok "AAI installed"
}

Step 3 "Installing the build tools: Java, Maven, Node.js, .NET, Git (a few minutes)"
$tools = Join-Path $InstallDir "development_tools"
foreach ($name in "java_node", "dotnet", "app_packages") {
    Unpack (Join-Path $Parts "$name.zip") (Join-Path $Work $name)
    $bundle = (Get-ChildItem -Directory (Join-Path $Work $name))[0].FullName
    Run $py @("-m", "aai.harness.runtime_bundle", "install-bundle", $bundle)
    if ($Code) { Warn "The tools in $name.zip were not installed. The reason is above." }
    Remove-Item -Recurse -Force (Join-Path $Work $name)
}
if (-not (Test-Path (Join-Path $tools "git"))) {
    $git = (Get-ChildItem (Join-Path $Parts "MinGit-*.zip"))[0].FullName
    Run $py @("-m", "aai.harness.portable_runtime", "import", "git", $git, (Get-FileHash -Algorithm SHA256 $git).Hash.ToLower())
    if ($Code) { Warn "Git was not installed. The reason is above." }
}
# Git also for the person and for AAI's own look at this server (only this Windows account).
$gitBin = Join-Path $tools "git\cmd"
$userPath = [string][Environment]::GetEnvironmentVariable("Path", "User")
if ((Test-Path $gitBin) -and ($userPath -split ";") -notcontains $gitBin) { [Environment]::SetEnvironmentVariable("Path", ($userPath.TrimEnd(";") + ";" + $gitBin).TrimStart(";"), "User") }
if (Test-Path $gitBin) { $env:Path += ";$gitBin" }
New-Item -ItemType Directory -Force (Join-Path $tools "debuggers") | Out-Null
Copy-Item (Join-Path $Parts "debuggers\*") (Join-Path $tools "debuggers") -Force
Ok "Build tools are in $tools"

Step 4 "Installing the AI engine (Ollama)"
$ollama = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe"
if ($NoModel) { Ok "Left out" }
else {
    $there = Get-Command ollama -ErrorAction SilentlyContinue
    if ($there) { $ollama = $there.Source }
    if (-not (Test-Path $ollama)) {
        $setup = Join-Path $Work "OllamaSetup.exe"
        Write-Host "  Downloading from ollama.com (more than 1 GB)..."
        try { (New-Object Net.WebClient).DownloadFile("https://ollama.com/download/OllamaSetup.exe", $setup) } catch { Fail "Ollama could not be downloaded: $($_.Exception.Message). Check the internet connection and start SETUP_VPS.cmd again." }
        $sign = Get-AuthenticodeSignature $setup
        if ($sign.Status -ne "Valid" -or $sign.SignerCertificate.Subject -notmatch "Ollama") { Fail "The downloaded Ollama is not signed by its publisher ($($sign.Status)). It was not started." }
        $p = Start-Process $setup -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART" -PassThru
        if (-not $p.WaitForExit(900000)) { Fail "The Ollama setup did not end in 15 minutes." }
        if (-not (Test-Path $ollama)) { Fail "Ollama was not installed (exit code $($p.ExitCode))." }
    }
    for ($i = 0; $i -lt 20 -and -not (Answers); $i++) { Start-Sleep 1 }
    if (-not (Answers)) { Start-Process $ollama -ArgumentList "serve" -WindowStyle Hidden }
    for ($i = 0; $i -lt 60 -and -not (Answers); $i++) { Start-Sleep 1 }
    if (-not (Answers)) { Fail "Ollama is installed but does not answer. Restart the server and start SETUP_VPS.cmd again." }
    Ok "Ollama runs, only for this server (127.0.0.1)"
}

Step 5 "Downloading the AI model"
if ($NoModel) { Ok "Left out" }
else {
    Write-Host "  $Model. This can take long; it goes on where it stopped when you start the setup again."
    $ErrorActionPreference = "Continue"
    foreach ($m in $Model, "nomic-embed-text") {
        for ($try = 1; $try -le 3; $try++) { & $ollama pull $m; if ($LASTEXITCODE -eq 0) { break }; Start-Sleep 5 }
        if ($LASTEXITCODE -and $m -eq $Model) { $ErrorActionPreference = "Stop"; Fail "The model $m was not downloaded. Start SETUP_VPS.cmd again to go on." }
        if ($LASTEXITCODE) { Warn "The small search model $m was not downloaded. AAI works without it." }
    }
    $ErrorActionPreference = "Stop"
    Run $py @((Join-Path $Here "use_model.py"), $aaiHome, $Model, "$ram", "$vram")
    if ($Code) { Fail "AAI was not told about the model. The reason is above." }
    Ok "AAI uses $Model"
}

Step 6 "Starting AAI, now and whenever you sign in to Windows"
$pyw = Join-Path $InstallDir "runtime\venv\Scripts\pythonw.exe"
$link = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath("Startup")) "AAI Software Development.lnk"))
$link.TargetPath = $pyw
$link.Arguments = "-m aai --home `"$aaiHome`" launch --no-browser"
$link.WorkingDirectory = $InstallDir
$link.Save()
Run $py @("-m", "aai", "--home", $aaiHome, "stop")      # so it reads the new settings
# Not through Run: the service inherits the output of its starter, and reading it would never end.
$p = Start-Process $py -ArgumentList "-m", "aai", "--home", "`"$aaiHome`"", "launch", "--no-browser" -WorkingDirectory $InstallDir -WindowStyle Hidden -PassThru
$null = $p.Handle
if (-not $p.WaitForExit(240000) -or $p.ExitCode) { Fail "AAI did not start. See $aaiHome\logs\service.log" }
$port = (Get-Content (Join-Path $aaiHome "config\aai.json") -Raw | ConvertFrom-Json).server.port
if (-not $port) { $port = 8790 }
$health = Invoke-RestMethod "http://127.0.0.1:$port/api/health" -TimeoutSec 30
Ok "AAI $($health.version) runs at http://127.0.0.1:$port"

Step 7 "Trying everything once"
Run $py @("-m", "aai.harness.portable_runtime", "report")
if (-not $NoModel) {
    Write-Host "  Asking the AI model one question (the first answer can take some minutes)..."
    Run $py @((Join-Path $Here "use_model.py"), $aaiHome, "--ask")
    if ($Code) { Warn "The AI model gave no answer through AAI. The reason is above. This server may be too small for $Model." } else { Ok "The AI model answers through AAI" }
}
$browser = @("$env:ProgramFiles\Google\Chrome\Application\chrome.exe", "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe", "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe") | Where-Object { Test-Path $_ }
if (-not $browser) { Warn "No Edge or Chrome was found. Install Microsoft Edge from https://www.microsoft.com/edge" }
if ($ram -lt 30 -and $vram -lt 15 -and -not $NoModel) { Write-Host "  Note: with $ram GB of memory and no large graphics card the AI works slowly and only suits small tasks." -ForegroundColor Yellow }

Write-Host ""
if ($Open.Count) { Write-Host "AAI is installed. Still to do:" -ForegroundColor Yellow; $Open | ForEach-Object { Write-Host "  - $_" -ForegroundColor Yellow } }
else { Write-Host "SUCCESS: AAI is ready. Open http://127.0.0.1:$port in the browser of this server." -ForegroundColor Green }
Write-Host "Log: $Log"
if ($browser -and -not $AdminUser) { Start-Process @($browser)[0] "http://127.0.0.1:$port" }
} catch { Fail ($_ | Out-String) }
finally { if ($Work -and (Test-Path $Work)) { Remove-Item -Recurse -Force $Work -ErrorAction SilentlyContinue } }
