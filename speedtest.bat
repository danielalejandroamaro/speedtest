@echo off
REM Lanzador .bat de speedtest.ps1 (necesita PowerShell 7+ por -Parallel).
REM Pasa todos los argumentos tal cual al .ps1, p.ej.:
REM   speedtest.bat
REM   speedtest.bat -Provider cloudflare
REM   speedtest.bat -Threads 16 -Duration 15
REM ponytail: wrapper, no reimplementacion. Batch no hace descargas en paralelo.
where pwsh >nul 2>nul || (echo Necesita PowerShell 7+:  winget install Microsoft.PowerShell & exit /b 1)
pwsh -NoProfile -ExecutionPolicy Bypass -File "%~dp0speedtest.ps1" %*
