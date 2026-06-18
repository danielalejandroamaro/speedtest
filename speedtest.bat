@echo off
setlocal enabledelayedexpansion
REM speedtest.bat - test de descarga MONO-HILO con curl.exe (nativo en Windows 10/11).
REM Una sola conexion: NO satura enlaces rapidos. Para multi-hilo usa speedtest.ps1.
REM Uso:  speedtest.bat [URL]    (sin args -> CacheFly 100MB)
REM ponytail: int de set /a desborda > ~17 Gbps; mono-hilo nunca llega, no es problema.

set "URL=%~1"
if "%URL%"=="" set "URL=https://cachefly.cachefly.net/100mb.test"

where curl >nul 2>nul || (echo Necesita curl.exe ^(incluido en Windows 10/11^). & exit /b 1)

echo Midiendo DESCARGA mono-hilo contra:
echo   %URL%
echo (una conexion; puede tardar unos segundos)...

for /f "tokens=1,2 delims= " %%A in ('curl -s -o NUL -w "%%{speed_download} %%{time_connect}" "%URL%"') do (
    set "BPS=%%A"
    set "CONN=%%B"
)
if "%BPS%"=="" (echo [!] curl no devolvio datos. Revisa la URL o la conexion. & exit /b 1)

REM bytes/seg -> quita decimales por si los hubiera
for /f "delims=." %%I in ("%BPS%") do set "BPSI=%%I"

REM Mbps (1 Mbps = 125000 B/s) y MB/s (1 MiB = 1048576 B), ambos con 1 decimal
set /a TENTHS=%BPSI%/12500, MBPS=TENTHS/10, MBPSDEC=TENTHS%%10
set /a MBTENTHS=%BPSI%/104857, MBS=MBTENTHS/10, MBSDEC=MBTENTHS%%10

REM Latencia: time_connect (seg, formato fijo 0.######) -> ms. El truco 1%%CMS3%%-1000 evita el octal de los ceros a la izquierda.
for /f "tokens=1,2 delims=." %%a in ("%CONN%") do (set "CS=%%a" & set "CMS=%%b")
set "CMS3=%CMS:~0,3%"
if "%CMS3%"=="" set "CMS3=000"
set /a LATMS=CS*1000 + 1%CMS3% - 1000

echo ========================================================
echo   TEST DE VELOCIDAD ^(mono-hilo, curl^)
echo ========================================================
echo   Latencia : %LATMS% ms  ^(TCP connect^)
echo   DESCARGA : %MBPS%.%MBPSDEC% Mbps  ^(%MBS%.%MBSDEC% MB/s^)
echo ========================================================
endlocal
