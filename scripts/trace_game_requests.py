"""Watch what the running game itself sends: attach to UmamusumePrettyDerby.exe with MQA's Frida hook,
decrypt each outgoing request and print its endpoint + viewer_id. support_card_deck/* payloads (the
in-game deck saves) are printed in full. Read-only: it sends nothing and never kills the game.
Run it with the game open (MQA not running), edit a deck in-game, and watch the output. Ctrl+C stops it.

    python scripts/trace_game_requests.py
"""
import base64
import json
import os
import struct
import sys
import time

import frida

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from uma_api.client import unpack  # noqa: E402

SECRET = ("auth", "ticket", "token", "device_id", "ip_address", "steam_id", "udid", "password")
OUT = os.path.join(ROOT, "uma_runtime", "game_trace.jsonl")


def decode_request(body, udid):
    """A request is <u32 header len><header><AES body><32-byte key>; unpack() reads the part after the header."""
    raw = base64.b64decode(body)
    return unpack(base64.b64encode(raw[4 + struct.unpack("<I", raw[:4])[0]:]), udid)


def redact(obj):
    if isinstance(obj, dict):
        return {k: ("<redacted>" if any(s in k.lower() for s in SECRET) else redact(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact(v) for v in obj]
    return obj


def on_message(message, _data):
    if message.get("type") == "error":
        print("frida:", message.get("description"), flush=True)
        return
    p = message.get("payload") or {}
    if p.get("type") != "creds":
        return
    try:
        wire = redact(decode_request(p.get("body") or "", p.get("udid") or ""))
    except Exception as exc:
        wire = {"undecoded": str(exc)}
    ep = p.get("endpoint")
    print(time.strftime("%H:%M:%S"), ep, "viewer", p.get("viewer_id"), flush=True)
    if "support_card_deck" in str(ep):
        print(json.dumps(wire, ensure_ascii=False, indent=1, default=str), flush=True)
    with open(OUT, "a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": time.time(), "endpoint": ep, "viewer_id": p.get("viewer_id"),
                            "payload": wire}, ensure_ascii=False, default=str) + "\n")


def main():
    js = open(os.path.join(ROOT, "frida_hook.js"), encoding="utf-8").read()
    print("waiting for the game (open Umamusume from Steam)...", flush=True)
    while True:
        try:
            session = frida.attach("UmamusumePrettyDerby.exe")
            break
        except frida.ProcessNotFoundError:
            time.sleep(2)
    script = session.create_script(js)
    script.on("message", on_message)
    script.load()
    print(f"tracing the game's requests (also in {OUT}); Ctrl+C to stop", flush=True)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        session.detach()


if __name__ == "__main__":
    main()
