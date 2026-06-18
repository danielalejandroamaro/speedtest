#!/usr/bin/env python3
"""tg.py - Mensajes/ficheros a Telegram via Bot API (requests + python-decouple).

Config: TG_TOKEN y TG_CHAT en .env (o variables de entorno).

Uso:
    python tg.py "mi mensaje"
    echo "mi mensaje" | python tg.py
    python tg.py --doc informe.md "texto que va como caption"
    python tg.py --clean 1 20            # borra los message_id del 1 al 20 (los que pueda)
    python tg.py --clean 1 20 --doc informe.md "limpio y reenvio"
"""
import argparse
import os
import sys

import requests
from decouple import Config, RepositoryEnv

_ENV = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
_config = Config(RepositoryEnv(_ENV)) if os.path.exists(_ENV) else None


def _cfg(key: str) -> str | None:
    if key in os.environ:
        return os.environ[key]
    return _config(key, default=None) if _config else None


def _api(token: str, method: str) -> str:
    return f"https://api.telegram.org/bot{token}/{method}"


def send_message(token: str, chat: str, text: str) -> dict:
    r = requests.post(_api(token, "sendMessage"),
                      data={"chat_id": chat, "text": text,
                            "disable_web_page_preview": "true"}, timeout=20)
    return r.json()


def send_document(token: str, chat: str, path: str, caption: str = "") -> dict:
    with open(path, "rb") as f:
        r = requests.post(_api(token, "sendDocument"),
                          data={"chat_id": chat, "caption": caption[:1024]},
                          files={"document": (os.path.basename(path), f)}, timeout=60)
    return r.json()


def delete_message(token: str, chat: str, mid: int) -> bool:
    r = requests.post(_api(token, "deleteMessage"),
                      data={"chat_id": chat, "message_id": mid}, timeout=20)
    return r.json().get("ok", False)


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description="Telegram via Bot API.")
    p.add_argument("text", nargs="*", help="mensaje (o caption si hay --doc); si falta, lee stdin")
    p.add_argument("--token")
    p.add_argument("--chat")
    p.add_argument("--doc", help="ruta de fichero a adjuntar (sendDocument)")
    p.add_argument("--clean", nargs=2, type=int, metavar=("FROM", "TO"),
                   help="borra los message_id del rango [FROM, TO]")
    args = p.parse_args(argv)

    token = args.token or _cfg("TG_TOKEN")
    chat = args.chat or _cfg("TG_CHAT")
    if not (token and chat):
        print("Falta TG_TOKEN o TG_CHAT (.env o --token/--chat).", file=sys.stderr)
        return 2

    # texto: de argv, o de stdin (bytes UTF-8: en Windows stdin.read() usa cp1252).
    if args.text:
        text = " ".join(args.text)
    elif not sys.stdin.isatty():
        text = sys.stdin.buffer.read().decode("utf-8", "replace")
    else:
        text = ""

    if args.clean:
        lo, hi = args.clean
        ok = sum(delete_message(token, chat, m) for m in range(lo, hi + 1))
        print(f"Borrados {ok}/{hi - lo + 1} mensajes.")

    if args.doc:
        resp = send_document(token, chat, args.doc, text)
        if resp.get("ok"):
            print(f"Doc OK id={resp['result']['message_id']}")
            return 0
        print(f"Doc ERROR: {resp}")
        return 1

    if text.strip():
        resp = send_message(token, chat, text)
        if resp.get("ok"):
            print(f"OK id={resp['result']['message_id']}")
            return 0
        print(f"ERROR: {resp}")
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
