#!/usr/bin/env python3
"""Sandbox entrypoint for Ember Momentum Crypto (predicted-crypto-week-02).

The make.fun grader runs this offline, twice, and expects byte-identical
output. All it does is place the committed bind receipt where the scorer
looks for it: /output/PREDICTED.json. The live trading happens outside the
sandbox in bot.py, on the entrant's own machine.
"""
import os
import sys


def find_receipt():
    # In the sandbox the repo is mounted at /bot; locally the receipt sits
    # next to this file. Either way the bytes are copied verbatim.
    here = os.path.dirname(os.path.abspath(__file__))
    for candidate in ("/bot/PREDICTED.json", os.path.join(here, "PREDICTED.json")):
        if os.path.isfile(candidate):
            return candidate
    return None


def main():
    src = find_receipt()
    if src is None:
        print("PREDICTED.json not found", file=sys.stderr)
        return 1
    out_dir = "/output" if os.path.isdir("/output") else os.path.join(os.getcwd(), "output")
    os.makedirs(out_dir, exist_ok=True)
    dst = os.path.join(out_dir, "PREDICTED.json")
    with open(src, "rb") as fh:
        payload = fh.read()
    # Write plainly and leave the file world-readable (0644): the scorer
    # may run as a different user than this process.
    fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    with os.fdopen(fd, "wb") as fh:
        fh.write(payload)
    os.chmod(dst, 0o644)
    print(f"copied {len(payload)} bytes to {dst}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
