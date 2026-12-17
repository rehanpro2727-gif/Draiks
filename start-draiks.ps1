# Start Draiks hidden in the background (single-instance enforced in draiks.py)
$base = Join-Path $env:LOCALAPPDATA 'Draiks'
$pyw = Join-Path $base '.venv\Scripts\pythonw.exe'
if (-not (Test-Path $pyw)) { $pyw = Join-Path $base '.venv\Scripts\python.exe' }
Start-Process -FilePath $pyw -ArgumentList "`"$(Join-Path $base 'draiks.py')`"" -WorkingDirectory $base -WindowStyle Hidden
Write-Output "Draiks start requested."
