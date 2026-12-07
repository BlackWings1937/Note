param(
    [string]$Mode = "daily",
    [string]$Scope = "",
    [string]$StartDate = "",
    [string]$EndDate = "",
    [string]$Companies = ""
)

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$TrackerRoot = Split-Path -Parent $ScriptDir
$PythonExe = Join-Path $TrackerRoot ".venv\Scripts\python.exe"
$LogDir = Join-Path $TrackerRoot "logs"

if (-not (Test-Path $LogDir)) {
    New-Item -ItemType Directory -Path $LogDir -Force | Out-Null
}

$Today = Get-Date -Format "yyyy-MM-dd"
$LogFile = Join-Path $LogDir "$Today.log"

$ArgsList = @("-m", "src.main", $Mode)
if ($Scope) { $ArgsList += @("--scope", $Scope) }
if ($StartDate) { $ArgsList += @("--start-date", $StartDate) }
if ($EndDate) { $ArgsList += @("--end-date", $EndDate) }
if ($Companies) { $ArgsList += @("--companies", $Companies) }

$Timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
Add-Content -Path $LogFile -Value "[$Timestamp] Starting filing-tracker: $($ArgsList -join ' ')" -Encoding UTF8

Push-Location $TrackerRoot
try {
    $Output = & $PythonExe @ArgsList 2>&1
    $ExitCode = $LASTEXITCODE
    if ($Output) {
        $Output | ForEach-Object { Add-Content -Path $LogFile -Value "$_" -Encoding UTF8 }
        $Output | Write-Output
    }
    $EndTimestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    Add-Content -Path $LogFile -Value "[$EndTimestamp] Finished with exit code $ExitCode" -Encoding UTF8
    exit $ExitCode
}
finally {
    Pop-Location
}
