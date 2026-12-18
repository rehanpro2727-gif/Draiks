# Start Coco hidden in the background (single-instance enforced in coco.py)
$base = Join-Path $env:LOCALAPPDATA 'Coco'
$pyw = Join-Path $base '.venv\Scripts\pythonw.exe'
if (-not (Test-Path $pyw)) { $pyw = Join-Path $base '.venv\Scripts\python.exe' }
Start-Process -FilePath $pyw -ArgumentList "`"$(Join-Path $base 'coco.py')`"" -WorkingDirectory $base -WindowStyle Hidden
Write-Output "Coco start requested."
