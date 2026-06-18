#!/usr/bin/env python3
"""router_check.py - Inspeccion SOLO LECTURA del router ZTE ZXHN F8748 (DIGI).

Inicia sesion (login = SHA256(password + nonce), como hace la propia web del
router), y vuelca informacion de configuracion/estado relevante para detectar
algo que cape la velocidad (WAN, QoS/limites de tasa, estado de puertos, PON).

NO CAMBIA NADA: el unico POST es el de login (autenticacion) y, al final, el de
logout (cierra la sesion). Todo lo demas son peticiones GET de lectura.

La contrasena se pide localmente (getpass): NO se escribe en pantalla ni viaja
a ningun sitio salvo a tu propio router en la red local.

Uso:
    python router_check.py
    python router_check.py --host 192.168.1.1 --user user
    uv run router_check.py
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import http.cookiejar
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

KEYWORDS = [
    "rate", "limit", "mbps", "gbps", "bandwidth", "qos", "shap", "throttle",
    "speed", "duplex", "1000", "2500", "5000", "10000", "wan", "ethernet",
    "ethport", "linkspeed", "negoti", "optical", "pon", "profile", "dsflow",
    "downstream", "upstream", "policer", "egress", "ingress",
]


def make_opener(host: str) -> urllib.request.OpenerDirector:
    jar = http.cookiejar.CookieJar()
    # Algunos firmwares comprueban esta cookie de "soporte de cookies".
    jar.set_cookie(http.cookiejar.Cookie(
        0, "_TESTCOOKIESUPPORT", "1", None, False, host, False, False,
        "/", True, False, None, True, None, None, {}))
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


def get(opener, url: str, timeout: int = 10) -> tuple[int, str]:
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 router_check (read-only)",
        "X-Requested-With": "XMLHttpRequest",
    })
    try:
        with opener.open(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace") if e.fp else ""
    except Exception as e:
        return 0, f"__ERR__ {type(e).__name__}: {e}"


def post(opener, url: str, data: dict, timeout: int = 10) -> tuple[int, str]:
    body = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(url, data=body, headers={
        "User-Agent": "Mozilla/5.0 router_check (read-only)",
        "Content-Type": "application/x-www-form-urlencoded",
        "X-Requested-With": "XMLHttpRequest",
    })
    try:
        with opener.open(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace") if e.fp else ""
    except Exception as e:
        return 0, f"__ERR__ {type(e).__name__}: {e}"


def login(opener, base: str, user: str, password: str) -> bool:
    # 1) token de sesion (_sessionTOKEN)
    st, body = get(opener, f"{base}/?_type=loginData&_tag=login_entry")
    sess = ""
    try:
        sess = json.loads(body).get("sess_token", "")
    except Exception:
        pass
    print(f"  [1] login_entry GET -> HTTP {st}, sess_token={'OK' if sess else 'vacio'}")

    # 2) nonce (login_token), XML cuyo texto raiz es el nonce
    st, xml = get(opener, f"{base}/?_type=loginData&_tag=login_token")
    m = re.search(r">\s*([0-9A-Za-z]+)\s*<", xml) or re.search(r"([0-9A-Za-z]{8,})", xml)
    nonce = m.group(1) if m else ""
    print(f"  [2] login_token GET  -> HTTP {st}, nonce={'OK' if nonce else 'vacio'}")
    if not nonce:
        print("      No se obtuvo nonce; no puedo continuar.")
        return False

    # 3) login: Password = SHA256(password + nonce)  (UN solo intento; sin reintentos)
    sha = hashlib.sha256((password + nonce).encode()).hexdigest()
    st, body = post(opener, f"{base}/?_type=loginData&_tag=login_entry", {
        "action": "login", "Username": user, "Password": sha,
        "_sessionTOKEN": sess,
    })
    print(f"  [3] login POST       -> HTTP {st}")
    try:
        j = json.loads(body)
    except Exception:
        j = {}
    # Verificacion REAL: una peticion de datos no debe devolver SessionTimeout.
    # (No basta con sess_token: ese campo viene siempre, incluso si el login falla.)
    _, probe = get(opener, f"{base}/?_type=menuData&_tag=devInfo")
    authed = ("SessionTimeout" not in probe) and bool(probe.strip()) and not probe.startswith("__ERR__")
    if j.get("login_need_refresh") or authed:
        print("      Sesion iniciada y VERIFICADA (datos accesibles).")
        return True
    err = (j.get("loginErrMsg") or "").strip()
    lock = j.get("lockingTime")
    print(f"      LOGIN FALLIDO (la sesion no autentica; devInfo -> SessionTimeout).")
    print(f"      loginErrMsg='{err or '(vacio)'}'  lockingTime={lock}")
    print("      (No reintento para no bloquear la cuenta. Revisa usuario/clave.)")
    return False


def logout(opener, base: str) -> None:
    post(opener, f"{base}/?_type=loginData&_tag=logout_entry", {"IF_LogOff": 1})


def discover_urls(base: str, html: str) -> set[str]:
    urls: set[str] = set()
    # endpoints de datos referenciados como literales: /?_type=...&_tag=...
    for m in re.finditer(r'/\?_type=\w+&_tag=[\w.]+', html):
        tag = m.group(0)
        if "login" in tag or "logout" in tag:
            continue
        urls.add(base + tag)
    # paginas internas .gch/.ghtml/.html y js
    for m in re.finditer(r'(?:href|src)\s*=\s*["\']([^"\']+\.(?:gch|ghtml|html|asp))["\']', html, re.I):
        u = m.group(1)
        if u.startswith("http") and base not in u:
            continue
        urls.add(urllib.parse.urljoin(base + "/", u))
    return urls


def main() -> int:
    p = argparse.ArgumentParser(description="Inspeccion SOLO LECTURA del router ZTE F8748.")
    p.add_argument("--host", default="192.168.1.1")
    p.add_argument("--user", default=None, help="usuario (si se omite, se pregunta)")
    p.add_argument("--max-pages", type=int, default=60)
    p.add_argument("--outdir", default="router_dump")
    args = p.parse_args()

    base = f"http://{args.host}"
    # Credenciales: por argumento/variable de entorno (para ejecucion no interactiva)
    # o, en su defecto, preguntando localmente.
    user = args.user or os.environ.get("ROUTER_USER") or input("Usuario del router: ").strip()
    password = os.environ.get("ROUTER_PASS") or getpass.getpass("Contrasena del router (no se mostrara): ")

    opener = make_opener(args.host)
    print("\n== LOGIN (solo lectura) ==")
    if not login(opener, base, user, password):
        return 1

    os.makedirs(args.outdir, exist_ok=True)
    print("\n== EXPLORANDO (GET de lectura) ==")
    st, landing = get(opener, f"{base}/")
    seen: set[str] = set()
    queue = list(discover_urls(base, landing))
    # Candidatos habituales por si no aparecen como enlaces
    for tag in ("ethWan", "wan", "eponInfo", "gponInfo", "ponInfo", "opticalInfo",
                "ethPortInfo", "lanPortInfo", "portStatus", "qos", "speedLimit",
                "devInfo", "statusInfo", "internetStatus"):
        queue.append(f"{base}/?_type=menuData&_tag={tag}")

    hits = []
    count = 0
    for url in queue:
        if url in seen or count >= args.max_pages:
            continue
        seen.add(url)
        st, body = get(opener, url)
        count += 1
        if st == 0 or body.startswith("__ERR__") or not body.strip():
            continue
        if "SessionTimeout" in body or "404 Not Found" in body:
            continue  # no autenticado o pagina inexistente
        # guarda
        safe = re.sub(r"[^\w.-]", "_", url.replace(base, ""))[:80] or "root"
        with open(os.path.join(args.outdir, f"{safe}.txt"), "w", encoding="utf-8") as f:
            f.write(body)
        # busca palabras clave
        low = body.lower()
        found = sorted({k for k in KEYWORDS if k in low})
        if found:
            hits.append((url, found, body))
        # nuevos enlaces desde paginas html
        if "<" in body:
            for u in discover_urls(base, body):
                if u not in seen:
                    queue.append(u)
        time.sleep(0.05)

    print(f"\nPaginas leidas: {count}. Guardadas en ./{args.outdir}/")
    print("\n== COINCIDENCIAS RELEVANTES (velocidad/limite/puertos) ==")
    for url, found, body in hits:
        print(f"\n--- {url}")
        print(f"    keywords: {', '.join(found)}")
        # imprime lineas con cifras de velocidad o limites
        for line in re.findall(r'[^\n\r]{0,80}(?:[Ll]imit|[Rr]ate|[Ss]peed|Mbps|[Dd]uplex|[Qq]o[Ss]|1000|2500|10000|[Bb]andwidth)[^\n\r]{0,80}', body):
            s = re.sub(r"\s+", " ", line).strip()
            if s:
                print(f"      {s[:160]}")
    if not hits:
        print("  (Ninguna pagina accesible con esas palabras. Quiza la cuenta")
        print("   tiene permisos limitados; comparte ./router_dump/ para revisar.)")

    print("\n== LOGOUT (cierro sesion) ==")
    logout(opener, base)
    print("Listo. Revisa la salida de arriba y/o los .txt en ./router_dump/.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nInterrumpido.")
        sys.exit(130)
