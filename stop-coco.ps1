# Stop the running Coco process (does not delete anything; autostart stays)
$base = Join-Path $env:LOCALAPPDATA 'Coco'
$pidFile = Join-Path $base 'data\coco.pid'
if (Test-Path $pidFile) {
  $cocoPid = Get-Content $pidFile
  Stop-Process -Id $cocoPid -ErrorAction SilentlyContinue
  Write-Output "Coco stop requested for PID $cocoPid."
} else {
  Write-Output "No Coco PID file found."
}
