# Speedtest — velocidad real de Internet

Mide la velocidad **real** de descarga (y opcionalmente subida + latencia) de tu
conexión, con la misma metodología que usan Ookla Speedtest y Netflix fast.com:
**varias conexiones HTTP en paralelo** para saturar el enlace y descarte del
periodo de calentamiento.

- **Python** (`speedtest.py`): solo biblioteca estándar — **sin dependencias**.
  Entorno gestionado con [`uv`](https://docs.astral.sh/uv/).
- **PowerShell** (`speedtest.ps1`): alternativa sin Python (PowerShell 7+).
- **Batch/cmd** (`speedtest.bat`): mono-hilo con `curl` nativo; no instala nada,
  pero al ser una sola conexión **no satura** enlaces rápidos.

> ⚠️ **Importante — no uses Cloudflare como medida principal.**
> En las pruebas, `speed.cloudflare.com` **limitaba la IP** (HTTP 429/403 al abrir
> varias conexiones) y además **moldeaba** la velocidad: reportó ~260 Mbps cuando
> la conexión real daba ~550–715 Mbps contra otros servidores. Por eso el
> proveedor por defecto es **CacheFly** (CDN cercano, sin rate-limiting, latencia
> ~12 ms). Cloudflare queda solo para comparar.

---

## Uso rápido

### Python con uv (recomendado)

La primera vez, crea el entorno (solo una vez):

```powershell
uv sync          # crea .venv e instala el proyecto (no hay dependencias externas)
```

Luego ejecuta con `uv run` (uv activa el entorno automáticamente):

```powershell
uv run speedtest                 # latencia + descarga (CacheFly)
uv run speedtest --threads 16    # más conexiones (enlaces rápidos)
uv run speedtest -p cloudflare   # comparar contra Cloudflare
uv run speedtest --url https://mi-servidor/archivo-grande.bin
uv run speedtest --upload        # además mide subida (vía Cloudflare, aprox.)
uv run speedtest --json          # salida JSON (para scripts)
uv run speedtest -h              # todas las opciones
```

> También puedes correrlo sin instalar nada, ya que es solo biblioteca estándar:
> `python speedtest.py` (o `uv run speedtest.py`).

### PowerShell (sin Python)

```powershell
pwsh ./speedtest.ps1
pwsh ./speedtest.ps1 -Threads 16 -Duration 15
pwsh ./speedtest.ps1 -Provider cloudflare
```

### cmd.exe / `.bat` (mono-hilo, sin instalar nada)

```bat
speedtest.bat
speedtest.bat https://proof.ovh.net/files/100Mb.dat
```

Usa `curl` (incluido en Windows 10/11). Una sola conexión: más simple, pero
**no satura** enlaces rápidos; para la medida real usa Python o PowerShell.

---

## Opciones (Python)

| Flag | Por defecto | Qué hace |
|------|-------------|----------|
| `-p`, `--provider` | `cachefly` | Servidor: `cachefly`, `cloudflare`, `ovh`, `thinkbroadband`. |
| `--url URL` | — | Archivo grande propio por HTTP (modo Range). Ignora `--provider`. |
| `-n`, `--threads` | `8` | Conexiones en paralelo. Súbelo en enlaces muy rápidos (gigabit+). |
| `-t`, `--duration` | `12` | Segundos de cada medición. |
| `-w`, `--warmup` | `3` | Segundos iniciales descartados (slow start de TCP). |
| `-b`, `--bytes` | `50000000` | Bytes por petición (solo modo Cloudflare; acepta hasta ~50 MB). |
| `-u`, `--upload` | — | Mide también la subida (vía Cloudflare, **aproximada**). |
| `--latency-count` | `20` | Nº de pings HTTP para la latencia. |
| `--no-latency` | — | Omite la latencia. |
| `--json` | — | Salida en JSON. |

---

## Proveedores

| Proveedor | Tipo | Notas |
|-----------|------|-------|
| **cachefly** | CDN global | Recomendado. Rápido, fiable, latencia baja, sin rate-limiting. |
| cloudflare | endpoint dedicado | Limita por IP (429/403) y puede moldear la velocidad. Solo comparar. |
| ovh | datacenter EU | Servidor único; suele ir algo más lento por distancia. |
| thinkbroadband | servidor UK | Servidor único en Reino Unido; **limita él**, no tu enlace. |

Si un servidor da menos que otro, casi siempre es **ese servidor** (distancia,
carga), no tu conexión. La cifra fiable es la del CDN más cercano (CacheFly).

---

## Cómo funciona (metodología)

1. **Varias conexiones en paralelo.** Un solo flujo TCP casi nunca alcanza la
   velocidad contratada: arranca lento (*slow start*) y su ventana de congestión
   está limitada por la latencia. Con 8+ conexiones se satura el enlace, que es
   lo que reportan Ookla y fast.com.
2. **Descarte del calentamiento** (`--warmup`) para no contar la rampa de TCP.
3. **Promedio de la ventana estable** + **pico instantáneo** entre muestras.
4. **Conversión correcta a Mbps** (base 10, como venden los ISP):
   `Mbps = bytes × 8 / segundos / 1 000 000`. (Se usa `1e6`, **no** `2^20`.)
5. **Latencia**: RTT de una petición HTTP mínima (no es `ping` ICMP).
6. **Modo Range**: para archivos estáticos, cada hilo pide un rango de bytes
   distinto del archivo y lee hasta que termina la ventana.

## Interpretar el resultado

- **DESCARGA (avg)**: tu velocidad sostenida real. Compárala con tu plan.
- **pico**: el máximo instantáneo; suele acercarse al tope de línea.
- **Latencia / jitter**: calidad para juegos y videollamadas (menos es mejor).
- Es normal que varíe entre corridas (hora, congestión); mide 2–3 veces.

## Limitaciones y consejos

- Mide por **cable Ethernet** si puedes; el Wi‑Fi suele ser el cuello de botella.
- Cierra descargas, streaming y actualizaciones antes de medir.
- En enlaces **muy rápidos** (≈1 Gbps+), la CPU/TLS puede limitar; prueba
  `--threads 16`.
- Es *goodput* a nivel de aplicación (lo que ven tus apps), algo por debajo de la
  tasa de línea bruta por las cabeceras de TCP/IP/TLS.

## Requisitos

- **uv** (gestor de entornos/paquetes de Python). Instalación en Windows:
  `powershell -c "irm https://astral.sh/uv/install.ps1 | iex"`.
  uv se encarga de Python por ti (proyecto fijado a 3.14 en `.python-version`).
- Alternativa sin uv: **Python** 3.9+ (probado en 3.14), nada que instalar.
- **PowerShell** 7+ para la versión `.ps1`.
- Conexión saliente HTTPS (443) hacia los servidores de medición.

## Estructura del proyecto

```
speedtest/
├── pyproject.toml      # metadatos + entry point `speedtest` (build con hatchling)
├── .python-version     # Python 3.14 (lo usa uv)
├── uv.lock             # lockfile reproducible
├── speedtest.py        # herramienta principal (stdlib)
├── speedtest.ps1       # versión PowerShell (multi-hilo)
├── speedtest.bat       # versión cmd/curl (mono-hilo)
└── README.md
```
