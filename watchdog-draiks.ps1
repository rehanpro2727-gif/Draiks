# DraiksWatchdog: restart Draiks if missing, hung (stale heartbeat/log),
# or paused too long. Run every 20 minutes (hidden, Rehan rule) by scheduled task DraiksWatchdog.
# Rehan's rule: Draiks stays active at all times, never goes silent.
param([switch]$DryRun)

$ErrorActionPreference = 'Continue'
$base = Join-Path $env:LOCALAPPDATA 'Draiks'
$logDir = Join-Path $base 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$wlog = Join-Path $logDir 'watchdog.log'
function WLog($msg) {
    $line = "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $msg"
    Add-Content -Path $wlog -Value $line
    Write-Output $line
}

$now = Get-Date
$reason = $null

$proc = Get-Process pythonw -ErrorAction SilentlyContinue
if (-not $proc) { $reason = 'pythonw process missing' }

$hbPath = Join-Path $base 'data\heartbeat.json'
$hbAgeMin = $null
if (-not $reason) {
    if (Test-Path $hbPath) {
        try {
            $hb = Get-Content $hbPath -Raw | ConvertFrom-Json
            $hbTime = [DateTimeOffset]::FromUnixTimeSeconds([long]$hb.ts).LocalDateTime
            $hbAgeMin = ($now - $hbTime).TotalMinutes
            if ($hbAgeMin -gt 5.17)  # 5 min + 10 s timestamp tolerance { $reason = "heartbeat stale $([math]::Round($hbAgeMin,1)) min" }
            elseif ($hb.paused -and $hb.paused_since) {
                $pausedMin = ($now - [DateTimeOffset]::FromUnixTimeSeconds([long]$hb.paused_since).LocalDateTime).TotalMinutes
                if ($pausedMin -gt 30) { $reason = "paused $([math]::Round($pausedMin,1)) min (>30, auto-clear)" }
            }
        } catch {
            $reason = "heartbeat unreadable: $($_.Exception.Message)"
        }
    } else {
        # No heartbeat yet (old build / just started): fall back to log freshness,
        # but only restart if the log is also stale, to avoid restart loops.
        $logPath = Join-Path $logDir 'draiks.log'
        if (Test-Path $logPath) {
            $logAgeMin = ($now - (Get-Item $logPath).LastWriteTime).TotalMinutes
            if ($logAgeMin -gt 5) { $reason = "no heartbeat and log stale $([math]::Round($logAgeMin,1)) min" }
        } else {
            $reason = 'no heartbeat and no log'
        }
    }
}

if (-not $reason) {
    if ($DryRun) { WLog "DRYRUN healthy (heartbeat age $([math]::Round($hbAgeMin,2)) min); no action." }
    exit 0
}

if ($DryRun) {
    WLog "DRYRUN would restart Draiks: $reason"
    exit 0
}

WLog "RESTART Draiks: $reason"
Get-Process pythonw -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Seconds 3
powershell -ExecutionPolicy Bypass -WindowStyle Hidden -File (Join-Path $base 'start-draiks.ps1') | Out-Null
WLog "Restart requested via start-draiks.ps1"
