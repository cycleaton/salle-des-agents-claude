@echo off
rem Salle des agents Claude : arrête le serveur lancé par lancer.cmd.
powershell -NoProfile -Command "$s = Join-Path '%~dp0' 'serveur.py'; $p = Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -and $_.CommandLine.Contains($s) }; if ($p) { $p | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }; 'Salle des agents arretee.' } else { 'La salle ne tournait pas.' }"
timeout /t 3 >nul
