<#
.SYNOPSIS
    Test de velocidad de descarga (y latencia). Alternativa sin Python:
    solo necesita PowerShell 7+.

.DESCRIPTION
    Abre varias conexiones en paralelo para saturar el enlace, descarta un
    periodo de calentamiento y promedia la ventana estable.
    Por defecto mide contra CacheFly (CDN cercano y fiable). Cloudflare se
    deja como opcion de comparacion, pero OJO: limita por IP (429/403) y puede
    MOLDEAR la velocidad por debajo de la real. Para subida o JSON usa Python.

.EXAMPLE
    pwsh ./speedtest.ps1
.EXAMPLE
    pwsh ./speedtest.ps1 -Provider cloudflare      # comparar
.EXAMPLE
    pwsh ./speedtest.ps1 -Threads 16 -Duration 15
#>
[CmdletBinding()]
param(
    [ValidateSet('cachefly', 'cloudflare', 'ovh', 'thinkbroadband')]
    [string] $Provider = 'cachefly',
    [string] $Url,
    [int]    $Threads  = 8,
    [double] $Duration = 12,
    [double] $Warmup   = 3,
    [long]   $Bytes    = 50000000
)

$ErrorActionPreference = 'Stop'

$providers = @{
    cachefly       = @{ name = 'CacheFly (CDN)';      mode = 'rangefile'; url = 'https://cachefly.cachefly.net/100mb.test';            size = 104857600 }
    cloudflare     = @{ name = 'Cloudflare';          mode = 'cfdown';    url = 'https://speed.cloudflare.com/__down';                 size = 0 }
    ovh            = @{ name = 'OVH (EU)';             mode = 'rangefile'; url = 'https://proof.ovh.net/files/100Mb.dat';               size = 104857600 }
    thinkbroadband = @{ name = 'ThinkBroadband (UK)'; mode = 'rangefile'; url = 'http://ipv4.download.thinkbroadband.com/100MB.zip';   size = 104857600 }
}
$prov = if ($Url) { @{ name = "custom ($Url)"; mode = 'rangefile'; url = $Url; size = 0 } } else { $providers[$Provider] }

Write-Host "Obteniendo datos de conexion..." -ForegroundColor Cyan
try { $m = Invoke-RestMethod -Uri 'https://speed.cloudflare.com/meta' -TimeoutSec 10 } catch { $m = $null }

# --- Latencia: 10 peticiones minimas, nos quedamos con el minimo -----------
Write-Host "Midiendo latencia..." -ForegroundColor Cyan
$lat = @()
for ($i = 0; $i -lt 10; $i++) {
    try {
        $sw = [System.Diagnostics.Stopwatch]::StartNew()
        if ($prov.mode -eq 'cfdown') {
            Invoke-WebRequest -Uri "$($prov.url)?bytes=0&l=$i" -UseBasicParsing -TimeoutSec 10 | Out-Null
        } else {
            $rq = [System.Net.HttpWebRequest]::Create($prov.url); $rq.AddRange(0, 0)
            $rp = $rq.GetResponse(); $rp.GetResponseStream().ReadByte() | Out-Null; $rp.Close()
        }
        $sw.Stop(); $lat += $sw.Elapsed.TotalMilliseconds
    } catch {}
}

# --- Descarga en paralelo --------------------------------------------------
Write-Host "Midiendo DESCARGA contra $($prov.name) ($Threads conexiones, $($Duration)s)..." -ForegroundColor Cyan
$startMeasure = (Get-Date).AddSeconds($Warmup)
$deadline     = $startMeasure.AddSeconds($Duration)

$results = 1..$Threads | ForEach-Object -ThrottleLimit $Threads -Parallel {
    $sm = $using:startMeasure; $dl = $using:deadline; $p = $using:prov
    $nb = $using:Bytes; $thr = $using:Threads
    $idx = $_
    $buf = New-Object byte[] 65536
    $counted = [long]0
    $n = 0
    while ((Get-Date) -lt $dl) {
        try {
            if ($p.mode -eq 'cfdown') {
                $req = [System.Net.HttpWebRequest]::Create("$($p.url)?bytes=$nb&t=$idx-$n")
            } else {
                $req = [System.Net.HttpWebRequest]::Create($p.url)
                if ($n -eq 0 -and $p.size -gt 0) {
                    $req.AddRange([long](($idx - 1) * [math]::Floor($p.size / $thr)))
                }
            }
            $req.UserAgent = 'speedtest-dno-ps/1.1'
            $resp = $req.GetResponse()
            $stream = $resp.GetResponseStream()
            while ((Get-Date) -lt $dl) {
                $r = $stream.Read($buf, 0, $buf.Length)
                if ($r -le 0) { break }
                if ((Get-Date) -ge $sm) { $counted += $r }
            }
            $stream.Close(); $resp.Close(); $n++
        } catch { Start-Sleep -Milliseconds 100 }
    }
    $counted
}

$totalBytes = ($results | Measure-Object -Sum).Sum
$mbps = if ($Duration -gt 0) { $totalBytes * 8 / $Duration / 1e6 } else { 0 }

# --- Resultados ------------------------------------------------------------
$line = '=' * 56
Write-Host $line
Write-Host "  TEST DE VELOCIDAD DE INTERNET"
Write-Host $line
Write-Host ("  Servidor   : {0}" -f $prov.name)
if ($m) {
    $isp = if ($m.asOrganization) { $m.asOrganization } else { "AS$($m.asn)" }
    Write-Host ("  IP publica : {0}" -f $m.clientIp)
    Write-Host ("  ISP        : {0}" -f $isp)
    Write-Host ("  Ubicacion  : {0}, {1}" -f $m.city, $m.country)
}
Write-Host $line
if ($lat.Count -gt 0) {
    $min = ($lat | Measure-Object -Minimum).Minimum
    Write-Host ("  Latencia   : {0:N1} ms  (min)" -f $min)
}
if ($totalBytes -lt 1000000) {
    Write-Host "  [!] Apenas se descargaron datos: prueba -Provider cachefly o -Threads 4" -ForegroundColor Yellow
}
Write-Host ("  DESCARGA   : {0:N2} Mbps  ({1:N2} MB/s)" -f $mbps, ($mbps / 8)) -ForegroundColor Green
Write-Host ("               {0:N0} MB en {1:N0}s utiles" -f ($totalBytes / 1e6), $Duration)
Write-Host $line
