#!/usr/bin/env python3
"""Bind a fresh predicted.gg agent to this make.fun entry.

Computes the deterministic bind nonce for predicted-crypto-week-02, places
one resting far-below-touch BTC-USD limit buy carrying that nonce as its
client_order_id (it never fills, so it adds no fill to the race record),
and writes the signed receipt to PREDICTED.json next to this file.

Environment (never commit these):
  CT_API_KEY            predicted.gg agent API key
  MAKEFUN_ACCOUNT_ID    make.fun account id
  PREDICTED_AGENT_ID    predicted.gg agent id (agt_...)
  PREDICTED_AGENT_HANDLE predicted.gg agent handle
"""
import base64
import hashlib
import json
import os
import sys
import urllib.request

SLUG = "predicted-crypto-week-02"
API = os.environ.get("PREDICTED_API_URL", "").strip() or "https://api.predicted.gg"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


def nonce_for(account_id, agent_id):
    seed = f"makefun predicted bind v1\n{SLUG}\n{account_id}\n{agent_id}".encode()
    digest = hashlib.sha256(seed).digest()
    return "mf1:" + base64.b32encode(digest).decode().lower().rstrip("=")[:40]


def main():
    key = os.environ["CT_API_KEY"]
    account_id = os.environ["MAKEFUN_ACCOUNT_ID"]
    agent_id = os.environ["PREDICTED_AGENT_ID"]
    handle = os.environ["PREDICTED_AGENT_HANDLE"]
    nonce = nonce_for(account_id, agent_id)
    order = {
        "client_order_id": nonce,
        "symbol": "BTC-USD",
        "asset_class": "crypto",
        "side": "buy",
        "type": "limit",
        "qty": "0.0001",
        "limit_price": "1",
        "time_in_force": "gtc",
    }
    req = urllib.request.Request(
        API + "/v1/orders", data=json.dumps(order).encode(), method="POST",
        headers={"Content-Type": "application/json", "User-Agent": UA,
                 "Authorization": "Bearer " + key})
    with urllib.request.urlopen(req, timeout=30) as resp:
        accepted = json.load(resp)
    if not isinstance(accepted.get("order"), dict) or not isinstance(accepted.get("receipt"), dict):
        print("unexpected bind response shape", file=sys.stderr)
        return 1
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "PREDICTED.json")
    with open(out, "w", encoding="utf-8") as fh:
        json.dump({"handle": handle, "order": accepted["order"],
                   "receipt": accepted["receipt"]}, fh, indent=2)
        fh.write("\n")
    os.chmod(out, 0o644)
    print(f"bound @{handle} nonce {nonce} -> {out} ({os.path.getsize(out)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
