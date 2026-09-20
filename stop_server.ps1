# Finds and stops anything still listening on the Bridge Engine dev server's
# port (see backend/app/config.py). Needed because uvicorn's --reload spawns
# a separate child worker process on Windows; killing only run.py's own PID
# (e.g. via Task Manager, or a background job's launcher PID) leaves that
# child running and still bound to the port, silently serving stale code
# and sitting on RAM until it's found and killed directly like this.
#
# Run: .venv\Scripts\powershell.exe -File stop_server.ps1
# (or just powershell -File stop_server.ps1)
#
# The reliable way to avoid needing this at all: stop the server with
# Ctrl+C in the same terminal window you ran run.py in. Uvicorn's reloader
# forwards that signal to its child correctly; killing the process from
# a different terminal or Task Manager does not.

$port = 8420

$pids = (netstat -ano | Select-String ":$port\s.*LISTENING") -replace '.*\s(\d+)$', '$1' | Sort-Object -Unique

if (-not $pids) {
    Write-Output "Nothing is listening on port $port."
    exit 0
}

foreach ($procId in $pids) {
    $proc = Get-Process -Id $procId -ErrorAction SilentlyContinue
    if ($proc) {
        Write-Output "Stopping PID $procId ($($proc.ProcessName))"
        Stop-Process -Id $procId -Force
    }
}

Write-Output "Done. Re-run this script to confirm port $port is clear."
