#!/usr/bin/env python3
"""speedtest.py - Mide la velocidad REAL de tu conexion a Internet.

Metodologia (la misma idea que usan Ookla Speedtest y Netflix fast.com):
  * Se abren VARIAS conexiones HTTP en paralelo para saturar el enlace.
    Una sola conexion casi nunca alcanza la velocidad real por el "slow
    start" de TCP y el limite de la ventana de congestion por flujo.
  * Se descarta el periodo de calentamiento (warmup) y se promedia solo
    la ventana estable de medicion.
  * Se mide a nivel de aplicacion (goodput) contra un CDN cercano.

Proveedores (elige con --provider, por defecto 'cachefly'):
  * cachefly       CDN global, fiable y rapido.  <-- recomendado
  * cloudflare     speed.cloudflare.com. OJO: limita por IP (HTTP 429/403)
                   y puede MOLDEAR (shaping) la velocidad muy por debajo de
                   la real. Util para comparar, no como medida principal.
  * ovh / thinkbroadband   servidores unicos en EU/UK (suelen ir mas lentos
                   por distancia: limitan ellos, no tu enlace).
  * --url <URL>    cualquier archivo grande accesible por HTTP (usa Range).

Solo usa la biblioteca estandar de Python 3 -> sin dependencias, sin pip.

Uso rapido:
    python speedtest.py                      # latencia + descarga (CacheFly)
    python speedtest.py -p cloudflare        # comparar contra Cloudflare
    python speedtest.py --threads 16         # mas conexiones (enlaces rapidos)
    python speedtest.py --upload             # ademas mide subida (via Cloudflare)
    python speedtest.py --json               # salida JSON para scripts
    python speedtest.py -h                   # todas las opciones
"""

from __future__ import annotations

import argparse
import json
import os
import re
import ssl
import statistics
import sys
import threading
import time
import urllib.error
import urllib.request

# --- Proveedores de medicion -----------------------------------------------
# mode 'cfdown'    : Cloudflare /__down?bytes=N  (+ /meta y /__up para subida)
# mode 'rangefile' : archivo estatico grande; se descarga con peticiones Range
PROVIDERS = {
    "cachefly": {
        "name": "CacheFly (CDN)",
        "mode": "rangefile",
        "url": "https://cachefly.cachefly.net/100mb.test",
        "size": 104_857_600,
    },
    "cloudflare": {
        "name": "Cloudflare",
        "mode": "cfdown",
        "url": "https://speed.cloudflare.com/__down",
        "size": 0,
    },
    # Servidores con archivos GRANDES (verificados 2026-06-17, soportan Range).
    # size=0 -> cada hilo mantiene UNA conexion persistente toda la ventana
    # (mejor medicion a alta velocidad; no hace falta repartir offsets).
    "ovh": {
        "name": "OVH (FR)",
        "mode": "rangefile",
        "url": "https://proof.ovh.net/files/10Gb.dat",
        "size": 0,
    },
    "tele2": {
        "name": "Tele2 (SE)",
        "mode": "rangefile",
        "url": "http://speedtest.tele2.net/10GB.zip",
        "size": 0,
    },
    "online": {
        "name": "Online/Scaleway (FR)",
        "mode": "rangefile",
        "url": "http://ping.online.net/10000Mo.dat",
        "size": 0,
    },
    "vultr": {
        "name": "Vultr (Frankfurt)",
        "mode": "rangefile",
        "url": "https://fra-de-ping.vultr.com/vultr.com.1000MB.bin",
        "size": 0,
    },
    "thinkbroadband": {
        "name": "ThinkBroadband (UK)",
        "mode": "rangefile",
        "url": "http://ipv4.download.thinkbroadband.com/1GB.zip",
        "size": 0,
    },
}

CF_META = "https://speed.cloudflare.com/meta"
CF_UP = "https://speed.cloudflare.com/__up"

UA = "speedtest-dno/1.1"
CHUNK = 1 << 16  # 64 KiB por lectura

# Contexto TLS: usa el almacen de certificados del sistema operativo.
_SSL_CTX = ssl.create_default_context()


# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------
def _request(url: str, data: bytes | None = None, rng: str | None = None) -> urllib.request.Request:
    headers = {"User-Agent": UA, "Cache-Control": "no-cache", "Pragma": "no-cache"}
    if rng is not None:
        headers["Range"] = f"bytes={rng}"
    return urllib.request.Request(url, data=data, headers=headers)


def _mbps(bytes_count: float, seconds: float) -> float:
    """bytes/segundo -> Megabits/segundo (base 10, como venden los ISP).

    Mbps = bytes * 8 / segundos / 1e6   (NO 2^20).
    """
    if seconds <= 0:
        return 0.0
    return bytes_count * 8.0 / seconds / 1_000_000.0


def _fmt_speed(mbps: float) -> str:
    return f"{mbps:,.2f} Mbps  ({mbps / 8:,.2f} MB/s)"


def _server_timing_ms(headers) -> float:
    """Extrae cfRequestDuration (ms de proceso del servidor) si esta presente."""
    st = headers.get("Server-Timing", "") or ""
    m = re.search(r"cfRequestDuration;dur=([\d.]+)", st)
    return float(m.group(1)) if m else 0.0


# ---------------------------------------------------------------------------
# Metadatos de conexion (IP, ISP, POP, ubicacion) - via Cloudflare /meta
# ---------------------------------------------------------------------------
def get_meta() -> dict:
    try:
        with urllib.request.urlopen(_request(CF_META), timeout=10, context=_SSL_CTX) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except Exception:
        return {}


# ---------------------------------------------------------------------------
# Latencia (RTT a nivel HTTP de una peticion minima al proveedor)
# ---------------------------------------------------------------------------
def measure_latency(prov: dict, count: int = 20) -> dict:
    samples: list[float] = []
    for i in range(count):
        try:
            if prov["mode"] == "cfdown":
                req = _request(f"{prov['url']}?bytes=0&l={i}")
            else:
                req = _request(prov["url"], rng="0-0")  # 1 byte
            t0 = time.perf_counter()
            with urllib.request.urlopen(req, timeout=10, context=_SSL_CTX) as r:
                r.read()
                server_ms = _server_timing_ms(r.headers)
            rtt = (time.perf_counter() - t0) * 1000.0 - server_ms
            if rtt > 0:
                samples.append(rtt)
        except Exception:
            continue
    if not samples:
        return {"samples": 0}
    return {
        "samples": len(samples),
        "min_ms": min(samples),
        "avg_ms": statistics.mean(samples),
        "max_ms": max(samples),
        "jitter_ms": statistics.pstdev(samples) if len(samples) > 1 else 0.0,
    }


# ---------------------------------------------------------------------------
# Descarga en paralelo
# ---------------------------------------------------------------------------
def _download_worker(prov: dict, stop: threading.Event, counters: list[int],
                     errors: list[int], idx: int, threads: int, req_bytes: int) -> None:
    """Descarga en bucle hasta `stop`, sumando bytes a counters[idx].

    Cada hilo escribe SOLO su indice -> sin lock (el GIL hace segura la
    lectura/suma de enteros para el muestreo del hilo principal).
    """
    size = prov.get("size", 0)
    # Offset inicial repartido para que los hilos no lean lo mismo al arrancar.
    start_off = (idx * (size // threads)) if (size and prov["mode"] == "rangefile") else 0
    backoff = 0.05
    n = 0
    while not stop.is_set():
        try:
            if prov["mode"] == "cfdown":
                req = _request(f"{prov['url']}?bytes={req_bytes}&t={idx}-{n}")
            else:
                # Primera vuelta desde el offset repartido; luego archivo completo.
                req = _request(prov["url"], rng=(f"{start_off}-" if n == 0 and start_off else None))
            with urllib.request.urlopen(req, timeout=30, context=_SSL_CTX) as resp:
                while not stop.is_set():
                    data = resp.read(CHUNK)
                    if not data:
                        break
                    counters[idx] += len(data)
            backoff = 0.05  # conexion buena -> reinicia backoff
            n += 1
        except Exception:
            if stop.is_set():
                break
            errors[idx] += 1
            # backoff exponencial: si el servidor nos limita, no lo machacamos.
            time.sleep(min(backoff, 2.0))
            backoff = min(backoff * 2, 2.0)


def measure_download(prov: dict, threads: int, duration: float, warmup: float, req_bytes: int) -> dict:
    counters = [0] * threads
    errors = [0] * threads
    stop = threading.Event()
    workers = [
        threading.Thread(target=_download_worker,
                         args=(prov, stop, counters, errors, i, threads, req_bytes),
                         daemon=True)
        for i in range(threads)
    ]
    for w in workers:
        w.start()

    samples: list[tuple[float, int]] = []  # (segundos, bytes_totales)
    t0 = time.perf_counter()
    end = t0 + duration
    while True:
        now = time.perf_counter()
        elapsed = now - t0
        samples.append((elapsed, sum(counters)))
        _progress_bar(elapsed, duration, samples)
        if now >= end:
            break
        time.sleep(0.20)
    stop.set()
    for w in workers:
        w.join(timeout=3)
    sys.stdout.write("\r" + " " * 70 + "\r")
    sys.stdout.flush()

    res = _summarize(samples, warmup)
    res["errors"] = sum(errors)
    res["bytes"] = samples[-1][1]
    return res


def _summarize(samples: list[tuple[float, int]], warmup: float) -> dict:
    stable = [s for s in samples if s[0] >= warmup]
    if len(stable) < 2:
        stable = samples  # medicion muy corta: usa todo
    (t_ini, b_ini) = stable[0]
    (t_fin, b_fin) = stable[-1]
    avg = _mbps(b_fin - b_ini, t_fin - t_ini)
    peak = 0.0
    for (ta, ba), (tb, bb) in zip(stable, stable[1:]):
        peak = max(peak, _mbps(bb - ba, tb - ta))
    return {
        "avg_mbps": avg,
        "peak_mbps": peak,
        "total_mb": samples[-1][1] / 1_000_000.0,
        "elapsed_s": samples[-1][0],
        "window_s": t_fin - t_ini,
    }


# ---------------------------------------------------------------------------
# Subida en paralelo (siempre via Cloudflare /__up; opcional)
# ---------------------------------------------------------------------------
def _upload_worker(stop: threading.Event, counters: list[int], idx: int, payload: bytes) -> None:
    # urllib no transmite el cuerpo en streaming de forma portable: contamos
    # los bytes al COMPLETAR cada POST. Por eso usamos cargas chicas (varias
    # por ventana) -> muestreo mas granular. La subida es APROXIMADA.
    while not stop.is_set():
        try:
            req = _request(CF_UP, data=payload)
            req.add_header("Content-Type", "application/octet-stream")
            with urllib.request.urlopen(req, timeout=30, context=_SSL_CTX) as resp:
                resp.read()
            counters[idx] += len(payload)
        except Exception:
            if stop.is_set():
                break
            time.sleep(0.05)


def measure_upload(threads: int, duration: float, warmup: float, payload_bytes: int) -> dict:
    payload = os.urandom(payload_bytes)
    counters = [0] * threads
    stop = threading.Event()
    workers = [
        threading.Thread(target=_upload_worker, args=(stop, counters, i, payload), daemon=True)
        for i in range(threads)
    ]
    for w in workers:
        w.start()
    samples: list[tuple[float, int]] = []
    t0 = time.perf_counter()
    end = t0 + duration
    while True:
        now = time.perf_counter()
        elapsed = now - t0
        samples.append((elapsed, sum(counters)))
        _progress_bar(elapsed, duration, samples)
        if now >= end:
            break
        time.sleep(0.20)
    stop.set()
    for w in workers:
        w.join(timeout=3)
    sys.stdout.write("\r" + " " * 70 + "\r")
    sys.stdout.flush()
    return _summarize(samples, warmup)


# ---------------------------------------------------------------------------
# Presentacion
# ---------------------------------------------------------------------------
def _progress_bar(elapsed: float, duration: float, samples: list[tuple[float, int]]) -> None:
    frac = min(1.0, elapsed / duration) if duration else 1.0
    width = 28
    filled = int(frac * width)
    bar = "#" * filled + "-" * (width - filled)
    inst = 0.0
    if len(samples) >= 2:
        (ta, ba), (tb, bb) = samples[-2], samples[-1]
        inst = _mbps(bb - ba, tb - ta)
    sys.stdout.write(f"\r  [{bar}] {frac * 100:3.0f}%  {inst:8,.1f} Mbps")
    sys.stdout.flush()


def _print_human(prov: dict, meta: dict, lat: dict, down: dict, up: dict | None) -> None:
    line = "=" * 56
    print(line)
    print("  TEST DE VELOCIDAD DE INTERNET")
    print(line)
    print(f"  Servidor   : {prov['name']}")
    if meta:
        isp = meta.get("asOrganization") or f"AS{meta.get('asn', '?')}"
        loc = ", ".join(x for x in (meta.get("city"), meta.get("country")) if x)
        print(f"  IP publica : {meta.get('clientIp', '?')}")
        print(f"  ISP        : {isp}")
        print(f"  Ubicacion  : {loc or '?'}")
    print(line)
    if lat.get("samples"):
        print(f"  Latencia   : {lat['min_ms']:.1f} ms  (min)   "
              f"jitter {lat['jitter_ms']:.1f} ms")
    print(f"  DESCARGA   : {_fmt_speed(down['avg_mbps'])}")
    print(f"               pico {down['peak_mbps']:,.2f} Mbps   "
          f"| {down['total_mb']:,.0f} MB en {down['window_s']:.0f}s utiles")
    if up:
        print(f"  SUBIDA*    : {_fmt_speed(up['avg_mbps'])}   (*aprox., via Cloudflare)")
    print(line)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description="Mide la velocidad real de descarga (y opcionalmente subida) de tu conexion.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    p.add_argument("-p", "--provider", choices=list(PROVIDERS), default="cachefly",
                   help="servidor de medicion")
    p.add_argument("--url", help="archivo grande propio por HTTP (modo Range); ignora --provider")
    p.add_argument("-n", "--threads", type=int, default=8, help="conexiones HTTP en paralelo")
    p.add_argument("-t", "--duration", type=float, default=12.0, help="duracion de cada medicion (s)")
    p.add_argument("-w", "--warmup", type=float, default=3.0,
                   help="segundos iniciales descartados (slow start de TCP)")
    p.add_argument("-b", "--bytes", type=int, default=50_000_000,
                   help="bytes por peticion en modo Cloudflare (acepta hasta ~50 MB)")
    p.add_argument("-u", "--upload", action="store_true",
                   help="medir tambien la subida (via Cloudflare, aprox.)")
    p.add_argument("--latency-count", type=int, default=20, help="numero de pings HTTP")
    p.add_argument("--no-latency", action="store_true", help="omitir la latencia")
    p.add_argument("--json", action="store_true", help="salida en formato JSON")
    args = p.parse_args(argv)

    if args.url:
        prov = {"name": f"custom ({args.url})", "mode": "rangefile", "url": args.url, "size": 0}
    else:
        prov = PROVIDERS[args.provider]

    quiet = args.json
    if not quiet:
        print("Obteniendo datos de conexion...", flush=True)
    meta = get_meta()

    lat: dict = {"samples": 0}
    if not args.no_latency:
        if not quiet:
            print("Midiendo latencia...", flush=True)
        lat = measure_latency(prov, args.latency_count)

    if not quiet:
        print(f"Midiendo DESCARGA contra {prov['name']} "
              f"({args.threads} conexiones, {args.duration:.0f}s)...")
    down = measure_download(prov, args.threads, args.duration, args.warmup, args.bytes)
    if down.get("bytes", 0) < 1_000_000 and not quiet:
        print("\n  [!] Apenas se descargaron datos: el servidor pudo limitarte\n"
              "      (Cloudflare devuelve 429/403 con muchas conexiones por IP).\n"
              "      Prueba otro proveedor (-p cachefly) o menos hilos (-n 4).\n"
              f"      errores={down.get('errors', 0)}", file=sys.stderr)

    up = None
    if args.upload:
        if not quiet:
            print(f"Midiendo SUBIDA via Cloudflare ({args.threads} conexiones, {args.duration:.0f}s)...")
        up = measure_upload(args.threads, args.duration, args.warmup, 10_000_000)

    if args.json:
        print(json.dumps({"provider": prov["name"], "meta": meta,
                          "latency": lat, "download": down, "upload": up},
                         ensure_ascii=False, indent=2))
    else:
        _print_human(prov, meta, lat, down, up)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nInterrumpido.", file=sys.stderr)
        sys.exit(130)
