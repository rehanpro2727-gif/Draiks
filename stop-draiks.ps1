# Stop the running Draiks process (does not delete anything; autostart stays)
$base = Join-Path $env:LOCALAPPDATA 'Draiks'
$pidFile = Join-Path $base 'data\draiks.pid'
if (Test-Path $pidFile) {
  $draiksPid = Get-Content $pidFile
  Stop-Process -Id $draiksPid -ErrorAction SilentlyContinue
  Write-Output "Draiks stop requested for PID $draiksPid."
} else {
  Write-Output "No Draiks PID file found."
}
