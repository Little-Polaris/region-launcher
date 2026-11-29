@echo off
setlocal
cd /d "%~dp0"
set /p "target="<target.txt
if not exist results mkdir results
set "log=results\udp-%RANDOM%-%RANDOM%.txt"
echo Sending UDP to %target% for 6 seconds...
"bin\iperf.exe" -c "%target%" -p 50178 -u -b 1200M -l 1400 -t 6 -f m >"%log%" 2>&1
type "%log%"
findstr /C:"Server Report:" "%log%" >nul || echo WARNING: No receiver report. This run cannot confirm throughput.
findstr /C:"local 127." "%log%" >nul && echo WARNING: Loopback source. Run outside any proxy launcher for a LAN baseline.
echo Saved to %log%
pause
