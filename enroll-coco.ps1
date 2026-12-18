# Run Coco voice enrollment (Mohammed reads 10 sentences; auto prompts, no Enter presses)
$base = Join-Path $env:LOCALAPPDATA 'Coco'
$py = Join-Path $base '.venv\Scripts\python.exe'
& $py (Join-Path $base 'coco.py') --enroll-auto
