# Run Draiks voice enrollment (Mohammed reads 10 sentences; auto prompts, no Enter presses)
$base = Join-Path $env:LOCALAPPDATA 'Draiks'
$py = Join-Path $base '.venv\Scripts\python.exe'
& $py (Join-Path $base 'draiks.py') --enroll-auto
