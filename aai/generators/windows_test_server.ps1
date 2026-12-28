<#
Installs TITLE as TEST on a Windows server, beside what already runs there. Windows PowerShell 5.1, as administrator.

  install-test-server.ps1 -Check                         only looks at the server and changes nothing
  install-test-server.ps1 -Download                      on a computer with internet: gets SQL Server Express beside this script, for one without it
  install-test-server.ps1 -AcceptSqlServerLicence        installs; it needs no internet when SQLEXPR_x64_ENU.exe lies beside this script
  install-test-server.ps1 -Backup                        saves the database and the files; a task does it every night at 2
  install-test-server.ps1 -Remove                        removes the service and the program; the database stays

It makes: a folder, an own instance of SQL Server Express with the name of -Name, one database and one Windows service with an own account.
It never changes another service, another database, a port that is in use, or the firewall. The application answers only on this computer
(http://127.0.0.1:PORT) until a person puts a web server with a certificate in front of it. The service reaches the database without a password.
-AcceptSqlServerLicence means that you accept the licence of Microsoft SQL Server 2022 Express: https://aka.ms/useterms
#>
param(
    [switch]$Check, [switch]$Remove, [switch]$Backup, [switch]$Download, [switch]$AcceptSqlServerLicence,
    [string]$Name = 'NAME', [string]$Folder = 'C:\NAME', [int]$Port = 8085,
    [ValidateRange(1024, 65536)][int]$SqlMemoryMB = 2048,             # the most that SQL Server keeps; 1024 on a small server, which then needs 2 GB of free memory instead of 3
    [string]$Program = (Join-Path $PSScriptRoot '..\backend\out'),   # a build for Windows: dotnet publish -r win-x64 --self-contained true
    [string]$SampleData = '',                                         # a .bak file with invented records; without it the database starts empty
    [string]$SqlServerSetup = ''                                      # SQLEXPR_x64_ENU.exe, when it lies in another place
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
# Started from PowerShell 7, this one would look for its own parts among those of the other version.
if ($PSVersionTable.PSVersion.Major -lt 6) { $env:PSModulePath = [Environment]::GetEnvironmentVariable('PSModulePath', 'Machine') }
$Database = 'SLUG'
$Collation = 'COLLATION'
$Service = $Name
$Engine = "MSSQL`$$Name"
$Media = 'https://download.microsoft.com/download/3/8/d/38de7036-2433-4207-8eae-06e247e17b25/SQLEXPR_x64_ENU.exe'
$Free = @{ memory = 1 + $SqlMemoryMB / 1024; disk = 8 }   # GB

function Say($text) { Write-Output "$(Get-Date -Format 'HH:mm:ss')  $text" }
function Ask-Sql($query, $at = 'master') {
    $c = New-Object System.Data.SqlClient.SqlConnection "Server=.\$Name;Database=$at;Integrated Security=true;Encrypt=true;TrustServerCertificate=true;Connect Timeout=30"
    $c.Open()
    try {
        $q = $c.CreateCommand(); $q.CommandText = $query; $q.CommandTimeout = 600
        $rows = New-Object System.Data.DataTable; $rows.Load($q.ExecuteReader()); , $rows
    } finally { $c.Dispose() }
}
function Get-Setup($to) {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    if (-not (Test-Path $to)) { Say 'SQL Server 2022 Express is downloaded from Microsoft (about 270 MB).'; Invoke-WebRequest $Media -OutFile "$to.part" -UseBasicParsing; Move-Item "$to.part" $to }
}
function Confirm-Setup($setup) {
    $signed = Get-AuthenticodeSignature $setup
    if ($signed.Status -ne 'Valid' -or $signed.SignerCertificate.Subject -notmatch 'O=Microsoft Corporation') { throw "$setup is not signed by Microsoft." }
}
function Server-Facts {
    $os = Get-CimInstance Win32_OperatingSystem
    $disk = Get-CimInstance Win32_LogicalDisk -Filter "DeviceID='$($Folder.Substring(0, 2))'"
    $sql = @(Get-Service -Name 'MSSQL$*', 'MSSQLSERVER' -ErrorAction SilentlyContinue | ForEach-Object { "$($_.Name) ($($_.Status))" })
    $sectors = @(& fsutil.exe fsinfo sectorinfo $Folder.Substring(0, 2) 2>$null | Select-String 'PhysicalBytesPerSectorFor\w+\s*:\s*(\d+)' | ForEach-Object { [int]$_.Matches[0].Groups[1].Value })
    [ordered]@{
        windows = "$($os.Caption) build $($os.BuildNumber)"; build = [int]$os.BuildNumber
        processors = [int](Get-CimInstance Win32_ComputerSystem).NumberOfLogicalProcessors
        memory_total = [math]::Round($os.TotalVisibleMemorySize / 1MB, 1); memory_free = [math]::Round($os.FreePhysicalMemory / 1MB, 1)
        disk_free = [math]::Round($disk.FreeSpace / 1GB, 1); disk_sector = [int]($sectors | Measure-Object -Maximum).Maximum; time_zone = (Get-TimeZone).Id
        administrator = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
        restart_pending = (Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending') -or (Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired')
        sql_server = $sql; port_in_use = [bool](Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue)
        service_exists = [bool](Get-Service -Name $Service -ErrorAction SilentlyContinue); engine_exists = [bool](Get-Service -Name $Engine -ErrorAction SilentlyContinue)
    }
}
function Problems($f) {
    if ($f.build -lt 14393) { 'Windows 10, Windows Server 2016 or newer is needed.' }
    if (-not $f.administrator) { 'Start PowerShell as administrator.' }
    if (-not $f.engine_exists -and $f.memory_free -lt $Free.memory) { "At least $($Free.memory) GB of free memory are needed, and $($f.memory_free) GB are free. On a small server, -SqlMemoryMB 1024 needs 1 GB less." }
    if (-not $f.engine_exists -and $f.disk_free -lt $Free.disk) { "At least $($Free.disk) GB of free disk are needed, and $($f.disk_free) GB are free." }
    if (-not $f.engine_exists -and $f.disk_sector -gt 4096) { "This disk works with sectors of $($f.disk_sector) bytes, and SQL Server does not start on it without a setting of Windows and a restart: https://learn.microsoft.com/troubleshoot/sql/database-engine/database-file-operations/troubleshoot-os-4kb-disk-sector-size" }
    if ($f.port_in_use -and -not $f.service_exists) { "Another program uses port $Port. Choose another one with -Port." }
    if ($f.restart_pending -and -not $f.engine_exists) { 'Windows waits for a restart, and the setup of SQL Server refuses to run before it. Restart when it suits the other programs.' }
    if (-not (Test-Path (Join-Path $Program 'Application.exe'))) { "There is no Application.exe in $Program." }
}

$Beside = Join-Path $PSScriptRoot 'SQLEXPR_x64_ENU.exe'
if ($Download) {
    Get-Setup $Beside
    Confirm-Setup $Beside
    Say "$Beside is there and signed by Microsoft. Copy this whole folder to the computer without internet."
    exit 0
}
if ($Backup) {
    $to = "$Folder\backup\$(Get-Date -Format 'yyyyMMdd-HHmmss')"
    New-Item -ItemType Directory -Force $to | Out-Null
    $bak = Join-Path (Ask-Sql "SELECT CAST(SERVERPROPERTY('InstanceDefaultBackupPath') AS nvarchar(400)) AS b").Rows[0].b "$Database.bak"   # SQL Server writes only into its own folder
    Ask-Sql "BACKUP DATABASE [$Database] TO DISK = N'$bak' WITH CHECKSUM, INIT; RESTORE VERIFYONLY FROM DISK = N'$bak' WITH CHECKSUM" | Out-Null
    Move-Item $bak "$to\database.bak"
    if (Test-Path "$Folder\storage\*") { Compress-Archive "$Folder\storage\*" "$to\files.zip" }
    $sums = Get-ChildItem $to -File | Get-FileHash -Algorithm SHA256 | ForEach-Object { "$($_.Hash.ToLower())  $(Split-Path $_.Path -Leaf)" }
    Set-Content "$to\SHA256SUMS" $sums
    Get-ChildItem "$Folder\backup" -Directory | Sort-Object Name -Descending | Select-Object -Skip 14 | Remove-Item -Recurse -Force
    Say "Saved in $to. The newest 14 are kept."
    exit 0
}

$facts = Server-Facts
if (-not $Remove) {
    $facts.GetEnumerator() | ForEach-Object { Say "$($_.Key): $($_.Value -join ', ')" }
    $problems = @(Problems $facts)
    $problems | ForEach-Object { Say "PROBLEM: $_" }
    if ($Check) { Say $(if ($problems) { 'The server is not ready. Nothing was changed.' } else { 'The server is ready. Nothing was changed.' }); exit [int][bool]$problems }
    if ($problems) { throw 'Nothing was changed. Solve the problems above first.' }
}
if ($Remove) {
    if (-not $facts.administrator) { throw 'Start PowerShell as administrator.' }
    if ($facts.service_exists) { Stop-Service $Service -Force; & sc.exe delete $Service | Out-Null; Say "The service $Service is removed." }
    Unregister-ScheduledTask "$Name backup" -Confirm:$false -ErrorAction SilentlyContinue
    if (Test-Path "$Folder\app") { Start-Sleep 2; Remove-Item "$Folder\app" -Recurse -Force; Say 'The program is removed.' }
    Say "The database $Database in .\$Name and the files in $Folder\storage and $Folder\backup are still there."
    exit 0
}

New-Item -ItemType Directory -Force $Folder, "$Folder\storage", "$Folder\logs" | Out-Null
if (-not $facts.engine_exists) {
    if (-not $AcceptSqlServerLicence) { throw 'SQL Server Express will be installed. Read https://aka.ms/useterms and start again with -AcceptSqlServerLicence.' }
    $setup = if ($SqlServerSetup) { $SqlServerSetup } elseif (Test-Path $Beside) { $Beside } else { "$Folder\setup\SQLEXPR_x64_ENU.exe" }
    New-Item -ItemType Directory -Force "$Folder\setup" | Out-Null
    if (-not $SqlServerSetup) { Get-Setup $setup }
    Confirm-Setup $setup
    Say "The instance $Name of SQL Server Express is installed. This takes some minutes."
    $unpacked = "$Folder\setup\media"
    Start-Process $setup -ArgumentList '/q', "/x:$unpacked" -Wait
    $me = [Security.Principal.WindowsIdentity]::GetCurrent().Name
    $done = Start-Process "$unpacked\setup.exe" -Wait -PassThru -ArgumentList '/Q', '/ACTION=Install', '/FEATURES=SQLEngine', "/INSTANCENAME=$Name", "/SQLSYSADMINACCOUNTS=`"BUILTIN\Administrators`" `"$me`"",
        '/SQLSVCSTARTUPTYPE=Automatic', '/BROWSERSVCSTARTUPTYPE=Disabled', '/TCPENABLED=0', '/NPENABLED=0', '/UPDATEENABLED=0', '/SQLTELSVCSTARTUPTYPE=Disabled', '/IACCEPTSQLSERVERLICENSETERMS', '/SUPPRESSPRIVACYSTATEMENTNOTICE'
    if ($done.ExitCode -notin 0, 3010) { throw "The setup of SQL Server ended with $($done.ExitCode). Its log is in C:\Program Files\Microsoft SQL Server\160\Setup Bootstrap\Log\Summary.txt" }
    if ($done.ExitCode -eq 3010) { Say 'SQL Server wants a restart of Windows some time. Nothing restarts by itself.' }
    Remove-Item $unpacked -Recurse -Force
}
if ((Get-Service $Engine).Status -ne 'Running') { Start-Service $Engine }
Ask-Sql "EXEC sp_configure 'show advanced options', 1; RECONFIGURE; EXEC sp_configure 'max server memory (MB)', $SqlMemoryMB; RECONFIGURE" | Out-Null   # the other programs keep their memory

if ((Ask-Sql "SELECT DB_ID('$Database') AS id").Rows[0].id -is [DBNull]) {
    if ($SampleData) {
        $at = (Ask-Sql "SELECT CAST(SERVERPROPERTY('InstanceDefaultBackupPath') AS nvarchar(400)) AS b, CAST(SERVERPROPERTY('InstanceDefaultDataPath') AS nvarchar(400)) AS d").Rows[0]
        $bak = Join-Path $at.b "$Database-sample.bak"
        Copy-Item $SampleData $bak -Force
        $moves = (Ask-Sql "RESTORE FILELISTONLY FROM DISK = N'$bak'").Rows | ForEach-Object { "MOVE N'$($_.LogicalName)' TO N'$(Join-Path $at.d ($Database + $(if ($_.Type -eq 'L') { '_log.ldf' } else { '.mdf' })))'" }
        Ask-Sql "RESTORE DATABASE [$Database] FROM DISK = N'$bak' WITH $($moves -join ', ')" | Out-Null
        Remove-Item $bak
        Say 'The database with invented records is there.'
    } else {
        Ask-Sql "CREATE DATABASE [$Database] COLLATE $Collation" | Out-Null
        Say 'The empty database is there.'
    }
    Ask-Sql "ALTER DATABASE [$Database] SET READ_COMMITTED_SNAPSHOT ON WITH ROLLBACK IMMEDIATE; ALTER DATABASE [$Database] SET RECOVERY SIMPLE" | Out-Null
}

if ($facts.service_exists) {
    Stop-Service $Service -Force; Start-Sleep 2
    if (Test-Path "$Folder\app") { $old = "$Folder\app-before-$(Get-Date -Format 'yyyyMMdd-HHmmss')"; Rename-Item "$Folder\app" $old; Say "The program before is kept in $old." }
}
Copy-Item $Program "$Folder\app" -Recurse -Force
$first = (Ask-Sql "SELECT CASE WHEN OBJECT_ID('sys_users') IS NULL THEN 0 ELSE 1 END AS made" $Database).Rows[0].made -eq 0
$values = [ordered]@{ DB_CONNECTION = 'sqlsrv'; DB_HOST = ".\$Name"; DB_PORT = ''; DB_DATABASE = $Database; DB_USERNAME = ''; DB_SSLMODE = 'require'; APP_STORAGE = "$Folder\storage"; HOST = '127.0.0.1'; PORT = "$Port"; ASPNETCORE_ENVIRONMENT = 'Production' }
if ($first) {
    $bytes = New-Object byte[] 18; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $values.APP_ADMIN_PASSWORD = 'Aa1-' + [Convert]::ToBase64String($bytes).Replace('+', 'x').Replace('/', 'y')
}
if (-not $facts.service_exists) {
    New-Service -Name $Service -BinaryPathName "`"$Folder\app\Application.exe`"" -DisplayName "TITLE (TEST)" -StartupType Automatic -DependsOn $Engine | Out-Null
    & sc.exe config $Service obj= "NT SERVICE\$Service" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'The service did not get its own account.' }
    & sc.exe failure $Service reset= 86400 actions= restart/60000/restart/60000/restart/300000 | Out-Null
}
$key = "HKLM:\SYSTEM\CurrentControlSet\Services\$Service"
function Set-Values { New-ItemProperty $key -Name Environment -PropertyType MultiString -Force -Value @($values.GetEnumerator() | ForEach-Object { "$($_.Key)=$($_.Value)" }) | Out-Null }
Set-Values
# Other people of this computer can neither change the program nor read the files.
& icacls.exe $Folder /inheritance:r /grant '*S-1-5-32-544:(OI)(CI)F' '*S-1-5-18:(OI)(CI)F' "NT SERVICE\${Service}:(OI)(CI)RX" | Out-Null
& icacls.exe "$Folder\storage" /grant "NT SERVICE\${Service}:(OI)(CI)M" | Out-Null
Ask-Sql "IF SUSER_ID(N'NT SERVICE\$Service') IS NULL CREATE LOGIN [NT SERVICE\$Service] FROM WINDOWS" | Out-Null
Ask-Sql "IF USER_ID(N'NT SERVICE\$Service') IS NOT NULL DROP USER [NT SERVICE\$Service]; CREATE USER [NT SERVICE\$Service] FOR LOGIN [NT SERVICE\$Service]; ALTER ROLE db_owner ADD MEMBER [NT SERVICE\$Service]" $Database | Out-Null
Start-Service $Service
$answer = $null
for ($i = 0; $i -lt 60 -and -not $answer; $i++) { Start-Sleep 2; try { $answer = Invoke-RestMethod "http://127.0.0.1:$Port/api/health" -TimeoutSec 5 } catch { $answer = $null } }
if (-not $answer -or $answer.status -ne 'ok') { throw "The service does not answer on port $Port. Look into the Windows event log, Application, for the reason." }
if ($first) {
    $note = "$Folder\first-password.txt"
    "First account: admin`r`nPassword: $($values.APP_ADMIN_PASSWORD)`r`nThe application asks for another password at the first sign-in. Delete this file then." | Set-Content $note
    & icacls.exe $note /inheritance:r /grant '*S-1-5-32-544:F' | Out-Null
    $values.Remove('APP_ADMIN_PASSWORD'); Set-Values   # it is needed only once
    Say "The first password is in $note, which only administrators can read."
}
# Every night a backup, by the account of Windows itself, which may only save this database.
if ("$PSCommandPath" -ne "$Folder\install-test-server.ps1") { Copy-Item $PSCommandPath "$Folder\install-test-server.ps1" -Force }
New-Item -ItemType Directory -Force "$Folder\backup" | Out-Null
& icacls.exe "$Folder\backup" /inheritance:r /grant '*S-1-5-32-544:(OI)(CI)F' '*S-1-5-18:(OI)(CI)F' | Out-Null
Ask-Sql "IF SUSER_ID(N'NT AUTHORITY\SYSTEM') IS NULL CREATE LOGIN [NT AUTHORITY\SYSTEM] FROM WINDOWS; GRANT CREATE ANY DATABASE TO [NT AUTHORITY\SYSTEM]" | Out-Null   # the second right is for the check of the file
Ask-Sql "IF USER_ID(N'NT AUTHORITY\SYSTEM') IS NULL CREATE USER [NT AUTHORITY\SYSTEM] FOR LOGIN [NT AUTHORITY\SYSTEM]; ALTER ROLE db_backupoperator ADD MEMBER [NT AUTHORITY\SYSTEM]" $Database | Out-Null
$task = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$Folder\install-test-server.ps1`" -Backup -Name $Name -Folder `"$Folder`""
Register-ScheduledTask "$Name backup" -Action $task -Trigger (New-ScheduledTaskTrigger -Daily -At '02:00') -User 'NT AUTHORITY\SYSTEM' -RunLevel Highest -Force | Out-Null
Say "TEST is installed and answers: http://127.0.0.1:$Port  (only on this computer)"
