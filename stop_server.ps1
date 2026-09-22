# Finds and stops anything still listening on the Bridge Engine dev server's
# port (see backend/app/config.py). Useful whenever a previous run didn't
# shut down cleanly -- e.g. a background job whose launcher PID isn't the
# actual worker process, or (historically, before run_noreload.py replaced
# it) uvicorn's --reload spawning a separate child worker on Windows that
# killing the launcher's own PID wouldn't touch -- leaving something bound
# to the port, silently serving stale code, until it's found and killed
# directly like this.
#
# Run: .venv\Scripts\powershell.exe -File stop_server.ps1
# (or just powershell -File stop_server.ps1)
#
# The reliable way to avoid needing this at all: stop the server with
# Ctrl+C in the same terminal window you ran it in.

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
