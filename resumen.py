#!/usr/bin/env python3
"""resumen.py - Caption ESTANDAR para Telegram a partir de un informe-*.txt.

El informe de bateria.ps1 es texto con formato estable; aqui se extraen los
numeros clave y se rellena SIEMPRE la misma plantilla, para no improvisar el
mensaje cada vez.

Uso:
    uv run python resumen.py informe-20260618-0145.txt        # imprime caption
    uv run python resumen.py informe-X.txt | uv run python tg.py --doc informe-X.txt
    uv run python resumen.py --selftest                       # auto-chequeo
"""
import re
import sys

PLAN = "10 Gbps simétrico"


def parse(text: str) -> dict:
    def f(pat, flags=re.M):
        return [float(x) for x in re.findall(pat, text, flags)]

    fecha = re.search(r"BATERIA DE VELOCIDAD\s+([\d-]+ [\d:]+)", text)
    server = re.search(r"^\s*Server:\s+(.+?)\s+\(id:", text, re.M)
    # CDN propios: cada bloque "Servidor : X ... DESCARGA : Y Mbps"
    cdns = [(n.strip(), float(m))
            for n, m in re.findall(
                r"Servidor\s*:\s*(.+?)\n.*?DESCARGA\s*:\s*([\d.]+)\s*Mbps",
                text, re.S)]
    return {
        "fecha": fecha.group(1)[:16] if fecha else "?",
        "server": server.group(1) if server else "?",
        "ookla_down": f(r"^\s*Download:\s+([\d.]+)\s*Mbps"),
        "ookla_up": f(r"^\s*Upload:\s+([\d.]+)\s*Mbps"),
        "idle": f(r"^\s*Idle Latency:\s+([\d.]+)\s*ms"),
        "loss": f(r"^\s*Packet Loss:\s+([\d.]+)%"),
        "urls": re.findall(r"https://www\.speedtest\.net/result/\S+", text),
        "cdns": cdns,
    }


def caption(d: dict) -> str:
    def med(xs):
        xs = sorted(xs)
        return xs[len(xs) // 2] if xs else 0.0

    up_gbps = (sum(d["ookla_up"]) / len(d["ookla_up"]) / 1000) if d["ookla_up"] else 0.0
    down_med = med(d["ookla_down"])
    loss = f"{max(d['loss']):.0f}" if d["loss"] else "n/d"
    idle = f"{min(d['idle']):.1f} ms, " if d["idle"] else ""
    ymd = d["fecha"].split()[0].split("-")            # yyyy-mm-dd -> dd/mm
    fecha = f"{ymd[2]}/{ymd[1]}" if len(ymd) == 3 else d["fecha"]
    city = d["server"].split("-")[-1].strip() or d["server"]
    up_tag = " (multigiga real)" if up_gbps >= 2 else ""

    lines = [
        f"📊 Informe velocidad DIGI — {fecha} (completo en el adjunto)",
        "Plan: " + PLAN,
        "",
        f"⬆️ Subida {up_gbps:.2f} Gbps{up_tag}",
        f"⬇️ Bajada ~{down_med:.0f} Mbps",
        "",
        f"Ookla vs DIGI {city} ({idle}{loss}% pérdida):",
        "• Baja " + " / ".join(f"{x:.0f}" for x in d["ookla_down"]) + " Mbps",
        "• Sube " + " / ".join(f"{x:.0f}" for x in d["ookla_up"]) + " Mbps",
    ]
    # Veredicto: si la subida casi triplica la bajada, el cuello es DIGI, no tu PC ni la distancia.
    if up_gbps * 1000 > 1.5 * down_med and down_med:
        n = len(d["urls"])
        lines += [
            "",
            "🔴 Asimetría: la bajada la limita DIGI (no tu PC ni la distancia).",
            f"Reclama con las {n} URL{'' if n == 1 else 's'} de Ookla que están en el informe.",
        ]
    return "\n".join(lines)[:1024]  # Telegram limita el caption a 1024


_SAMPLE = """==== BATERIA DE VELOCIDAD  2026-06-18 01:45:17 ====
      Server: Ohz - Madrid (id: 52295)
Idle Latency:     1.82 ms   (jitter: 0.59ms)
    Download:   682.61 Mbps (data used: 607.5 MB)
      Upload:  2371.50 Mbps (data used: 2.9 GB)
 Packet Loss:     0.0%
  Result URL: https://www.speedtest.net/result/c/aaa
  Servidor   : CacheFly (CDN)
  DESCARGA   : 705.35 Mbps  (88.17 MB/s)
  Servidor   : Vultr (Frankfurt)
  DESCARGA   : 0.00 Mbps  (0.00 MB/s)
  Servidor   : Cloudflare
  DESCARGA   : 851.17 Mbps  (106.40 MB/s)
"""


def _selftest() -> None:
    d = parse(_SAMPLE)
    assert d["fecha"] == "2026-06-18 01:45", d["fecha"]
    assert d["server"] == "Ohz - Madrid", d["server"]
    assert d["ookla_down"] == [682.61] and d["ookla_up"] == [2371.50]
    assert d["idle"] == [1.82] and d["loss"] == [0.0]
    # CacheFly + Vultr + Cloudflare detectados; Vultr fallo, Cloudflare excluido del rango.
    assert len(d["cdns"]) == 3
    cap = caption(d)
    assert cap.startswith("📊 Informe velocidad DIGI — 18/06 (completo en el adjunto)"), cap
    assert "⬆️ Subida 2.37 Gbps (multigiga real)" in cap, cap
    assert "⬇️ Bajada ~683 Mbps" in cap, cap
    assert "Ookla vs DIGI Madrid (1.8 ms, 0% pérdida):" in cap, cap
    assert "🔴 Asimetría" in cap, cap
    assert "Reclama con las 1 URL de Ookla que están en el informe." in cap, cap
    assert "http" not in cap and "851" not in cap  # sin URLs inline ni Cloudflare
    print("selftest OK")


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # Windows: stdout es cp1252 y rompe emojis
    if "--selftest" in argv:
        _selftest()
        return 0
    if not argv:
        print("uso: resumen.py informe-*.txt  (o --selftest)", file=sys.stderr)
        return 2
    with open(argv[0], encoding="utf-8") as fh:
        print(caption(parse(fh.read())))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
