#requires -version 7
<#
  bateria.ps1 - Test de velocidad ABARCADOR multi-servidor + arbitro oficial.
  Corre todo de una y guarda un informe con sello de tiempo (informe-AAAAMMDD-HHmm.txt).

  Idea: el techo fisico no cambia por usar mas servidores; lo que demuestra esta
  bateria es que TODOS topan en el mismo numero -> el limite es del ACCESO/plan,
  no de "un servidor malo". Ookla (oficial) elige servidor en Espana/DIGI, asi que
  nadie puede decir que se uso un servidor que "no sirve para estos tests".

  Uso:  pwsh ./bateria.ps1
  Antes: cierra descargas/streaming/actualizaciones y mide por CABLE.
#>
param([switch]$NoSend)   # por defecto manda el resumen a Telegram; -NoSend lo evita
$ErrorActionPreference = 'Continue'
$stamp  = Get-Date -Format 'yyyyMMdd-HHmm'
$report = Join-Path $PSScriptRoot "informe-$stamp.txt"
$ookla  = "$env:LOCALAPPDATA\Microsoft\WinGet\Links\speedtest.exe"  # CLI oficial Ookla
$ooklaFijos = @(21378)   # servidores Ookla fijos extra (21378 = Grupo MasMovil, Madrid)

Start-Transcript -Path $report -Force | Out-Null
Write-Host "==== BATERIA DE VELOCIDAD  $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') ===="
Write-Host "NIC / enlace (el PC no debe ser el cuello):"
Get-NetAdapter | Where-Object Status -eq 'Up' | Select-Object Name, InterfaceDescription, LinkSpeed | Format-Table -AutoSize | Out-Host

# 1) ARBITRO OFICIAL: Ookla CLI. Auto-elige el servidor de menor latencia (normalmente DIGI/Espana).
Write-Host "######## OOKLA OFICIAL (speedtest.net) - el arbitro ########"
if (Test-Path $ookla) {
  Write-Host "`n--- Servidores Ookla cercanos ---"
  & $ookla --servers --accept-license --accept-gdpr 2>&1 | Out-Host
  for ($i = 1; $i -le 3; $i++) {
    Write-Host "`n--- Ookla intento $i (servidor optimo) ---"
    & $ookla --accept-license --accept-gdpr 2>&1 | Out-Host
  }
  foreach ($sid in $ooklaFijos) {
    Write-Host "`n--- Ookla servidor fijo id $sid ---"
    & $ookla --server-id=$sid --accept-license --accept-gdpr 2>&1 | Out-Host
  }
} else {
  Write-Host "[!] No encuentro Ookla CLI en $ookla . Instala: winget install Ookla.Speedtest.CLI"
}

# 2) MULTI-CDN con la herramienta propia (16 hilos). Mismo techo en todos = cap real de acceso.
$provs = 'cachefly', 'tele2', 'ovh', 'online', 'vultr', 'thinkbroadband'
foreach ($p in $provs) {
  Write-Host "`n######## $p  (uv run speedtest -p $p -n 16 -t 15) ########"
  uv run speedtest -p $p --threads 16 --duration 15 2>&1 | Out-Host
}

# 3) CONTRASTE: Cloudflare moldea ESTA IP (saldra ~3x bajo; es esperado, no es tu enlace).
Write-Host "`n######## cloudflare (CONTRASTE - moldea esta IP, NO fiable) ########"
uv run speedtest -p cloudflare --threads 16 --duration 15 2>&1 | Out-Host

Stop-Transcript | Out-Null
Write-Host "`n==> Informe guardado en: $report"

# Caption ESTANDAR (mismo formato siempre) y envio a Telegram salvo -NoSend.
$caption = uv run python (Join-Path $PSScriptRoot 'resumen.py') $report | Out-String
Write-Host "`n--- Mensaje Telegram ---`n$caption"
if (-not $NoSend) {
  $caption | uv run python (Join-Path $PSScriptRoot 'tg.py') --doc $report
}
