#!/usr/bin/env python3
"""Ember Momentum Crypto — live race bot for predicted-crypto-week-02.

Runs on the entrant's own machine against predicted.gg paper markets.
The score is annualized MPPM at gamma=10 over eight UTC day splits, which
punishes variance hard: a steady small book beats a heroic one. So this
bot keeps gross exposure near 30% of equity at most, caps every name at
8%, and lets three slow signals share the steering:

  * momentum — 24h and 72h log returns, each divided by the move the
    coin's own hourly volatility would normally produce over that span,
    squashed through tanh so one wild day cannot dominate the book;
  * carry — perpetual funding is paid hourly, so a name whose longs pay
    rich funding gets a short tilt and vice versa;
  * beta — weights are sized inversely to daily volatility, then the BTC
    leg is nudged so the book's net BTC-beta exposure only leans
    directional when momentum broadly agrees across the basket.

Risk rails: half size for the first six hours of the race, a drawdown
brake that halves the book after a 1.2% peak-to-trough slide and flattens
plus halts after 2.5%, no new risk in the final hours, and a full flatten
well before the 2027-01-04T21:54Z deadline. Every race order is tagged
mf1.<commit8>.<n> with a persisted counter.

Prices and funding come from Hyperliquid's public info endpoint (the
venue these perpetuals mirror); predicted.gg itself serves account and
positions only. Standard library only.
"""
import json
import math
import os
import sys
import time
import urllib.request
from datetime import datetime, timezone

API = os.environ.get("PREDICTED_API_URL", "").strip() or "https://api.predicted.gg"
HL = "https://api.hyperliquid.xyz/info"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"

COINS = ["BTC", "ETH", "SOL", "HYPE", "NEAR", "XRP", "ZEC"]
# Venue quantity precision per coin (Hyperliquid szDecimals); sending more
# decimals than this is refused with 422.
QTY_DECIMALS = {"BTC": 5, "ETH": 4, "SOL": 2, "HYPE": 2, "NEAR": 1, "XRP": 0, "ZEC": 2}
GROSS_CAP = 0.30          # max sum |weight| as a fraction of equity
NAME_CAP = 0.08           # max |weight| for one coin
DRIFT_USD = 600.0         # ignore rebalances smaller than this
POLL_SEC = 1800           # 30-minute cycle
RACE_OPEN = datetime(2026, 12, 28, 21, 54, tzinfo=timezone.utc)
NO_NEW_RISK = datetime(2027, 1, 4, 18, 0, tzinfo=timezone.utc)
FLATTEN_AT = datetime(2027, 1, 4, 20, 0, tzinfo=timezone.utc)


def log(msg):
    print(f"[{datetime.now(timezone.utc).isoformat()}] {msg}", flush=True)


def http_json(url, payload=None, key=None):
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {"User-Agent": UA}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if key:
        headers["Authorization"] = "Bearer " + key
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method="POST" if data is not None else "GET")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


class Bot:
    def __init__(self):
        self.key = os.environ["CT_API_KEY"]
        self.commit8 = os.environ.get("COMMIT8", "").strip()
        if len(self.commit8) != 8:
            raise SystemExit("COMMIT8 env (submitted commit, first 8 hex) is required")
        self.state_dir = os.environ.get("STATE_DIR", ".")
        os.makedirs(self.state_dir, exist_ok=True)
        self.state_path = os.path.join(self.state_dir, "bot-state.json")
        self.state = {"seq": 0, "peak_equity": 0.0, "halted": False,
                      "orders_accepted": 0, "orders_tagged": 0}
        if os.path.isfile(self.state_path):
            with open(self.state_path) as fh:
                self.state.update(json.load(fh))

    def save(self):
        tmp = self.state_path + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(self.state, fh, indent=2)
        os.replace(tmp, self.state_path)

    # ---- market data -------------------------------------------------
    def marks_and_funding(self):
        universe, ctxs = http_json(HL, {"type": "metaAndAssetCtxs"})
        out = {}
        for asset, ctx in zip(universe["universe"], ctxs):
            name = asset["name"]
            if name in COINS:
                out[name] = (float(ctx["markPx"]), float(ctx.get("funding") or 0.0))
        return out

    def hourly_closes(self, coin):
        end = int(time.time() * 1000)
        start = end - 8 * 24 * 3600 * 1000
        rows = http_json(HL, {"type": "candleSnapshot", "req": {
            "coin": coin, "interval": "1h", "startTime": start, "endTime": end}})
        return [float(r["c"]) for r in rows if float(r["c"]) > 0]

    # ---- signal ------------------------------------------------------
    def target_weights(self, marks):
        """Return {coin: signed weight fraction of equity}."""
        series, stats = {}, {}
        for coin in COINS:
            closes = self.hourly_closes(coin)
            if len(closes) < 80:
                continue
            rets = [math.log(b / a) for a, b in zip(closes, closes[1:])]
            mean = sum(rets) / len(rets)
            var = sum((r - mean) ** 2 for r in rets) / max(len(rets) - 1, 1)
            vol_h = max(math.sqrt(var), 1e-4)
            series[coin] = rets
            mom = {}
            for hours in (24, 72):
                move = math.log(closes[-1] / closes[-1 - hours])
                mom[hours] = move / (vol_h * math.sqrt(hours))
            stats[coin] = {"vol_d": vol_h * math.sqrt(24), "mom": mom}
        if "BTC" not in stats or len(stats) < 4:
            raise RuntimeError("not enough candle history")

        btc = series["BTC"]
        btc_mean = sum(btc) / len(btc)
        btc_var = sum((r - btc_mean) ** 2 for r in btc)

        scores, betas = {}, {}
        for coin, st in stats.items():
            z = 0.45 * st["mom"][24] + 0.55 * st["mom"][72]
            score = math.tanh(z / 1.6)
            funding_apr = marks[coin][1] * 24 * 365
            score -= 0.18 * math.tanh(funding_apr / 0.25)  # fade rich funding
            scores[coin] = max(-1.0, min(1.0, score))
            rets = series[coin][-len(btc):]
            r_mean = sum(rets) / len(rets)
            cov = sum((a - r_mean) * (b - btc_mean) for a, b in zip(rets, btc))
            betas[coin] = cov / btc_var if btc_var > 0 else 1.0
        betas["BTC"] = 1.0

        # Inverse-volatility sizing: a quiet coin may carry more notional
        # than a jumpy one for the same score.
        weights = {}
        for coin, score in scores.items():
            raw = score * 0.0024 / max(stats[coin]["vol_d"], 0.008)
            weights[coin] = max(-NAME_CAP, min(NAME_CAP, raw))

        # Beta steering: only lean net-long/short BTC beta when the whole
        # basket's momentum agrees; otherwise stay near beta-neutral and
        # let relative strength plus carry do the work.
        agree = sum(scores.values()) / len(scores)
        want_beta = max(-0.14, min(0.14, 0.22 * agree))
        have_beta = sum(weights[c] * betas[c] for c in weights)
        weights["BTC"] = max(-NAME_CAP, min(NAME_CAP,
                                            weights["BTC"] + (want_beta - have_beta)))

        gross = sum(abs(w) for w in weights.values())
        if gross > GROSS_CAP:
            weights = {c: w * GROSS_CAP / gross for c, w in weights.items()}
            gross = GROSS_CAP
        # Keep enough book on to matter (and to clear the fill minimum)
        # when at least one signal is real, without forcing trades on noise.
        if 0.0 < gross < 0.12 and max(abs(s) for s in scores.values()) > 0.2:
            weights = {c: max(-NAME_CAP, min(NAME_CAP, w * 0.12 / gross))
                       for c, w in weights.items()}
        log("scores " + " ".join(f"{c}:{scores[c]:+.2f}" for c in sorted(scores)))
        log("targets " + " ".join(f"{c}:{weights[c]*100:+.1f}%" for c in sorted(weights))
            + f" gross {sum(abs(w) for w in weights.values())*100:.1f}% beta {want_beta:+.2f}")
        return weights

    # ---- trading -----------------------------------------------------
    def place(self, coin, delta_usd, mark):
        dec = QTY_DECIMALS[coin]
        qty = math.floor(abs(delta_usd) / mark * 10 ** dec) / 10 ** dec
        if qty <= 0:
            return False
        self.state["seq"] += 1
        tag = f"mf1.{self.commit8}.{self.state['seq']}"
        order = {
            "client_order_id": tag,
            "symbol": f"{coin}-PERP.HYPERLIQUID",
            "asset_class": "crypto",
            "side": "buy" if delta_usd > 0 else "sell",
            "type": "market",
            "qty": f"{qty:.{dec}f}",
            "time_in_force": "gtc",
        }
        try:
            accepted = http_json(API + "/v1/orders", order, key=self.key)
        except Exception as exc:  # refused orders are not fills; retry next cycle
            detail = ""
            if hasattr(exc, "read"):
                try:
                    detail = exc.read()[:200].decode(errors="replace")
                except Exception:
                    pass
            log(f"{coin} order refused ({tag}): {exc} {detail}")
            self.save()
            return False
        self.state["orders_accepted"] += 1
        self.state["orders_tagged"] += 1
        status = (accepted.get("order") or {}).get("status", "accepted")
        log(f"{order['side']} {qty:.{dec}f} {order['symbol']} ~${abs(delta_usd):,.0f} "
            f"id={tag} status={status}")
        self.save()
        return True

    def cycle(self):
        now = datetime.now(timezone.utc)
        account = http_json(API + "/v1/account", key=self.key)
        equity = float(account.get("equity") or 0.0)
        if equity <= 0:
            raise RuntimeError("equity unavailable")
        self.state["peak_equity"] = max(self.state["peak_equity"], equity)
        drawdown = 1.0 - equity / self.state["peak_equity"]
        positions = {}
        for item in http_json(API + "/v1/positions", key=self.key).get("items", []):
            positions[str(item["symbol"])] = float(item.get("qty") or 0.0)
        marks = self.marks_and_funding()
        current = {c: positions.get(f"{c}-PERP.HYPERLIQUID", 0.0) * marks[c][0]
                   for c in COINS if c in marks}
        gross_now = sum(abs(v) for v in current.values())
        log(f"equity ${equity:,.2f} peak ${self.state['peak_equity']:,.2f} "
            f"dd {drawdown*100:.2f}% gross ${gross_now:,.0f} "
            f"accepted {self.state['orders_accepted']} tagged {self.state['orders_tagged']}")

        if now >= FLATTEN_AT or drawdown > 0.025 or equity < 97800:
            if now >= FLATTEN_AT:
                log("flatten window: closing everything")
            else:
                self.state["halted"] = True
                log("drawdown brake: flattening and halting new risk")
            for coin, notional in current.items():
                if abs(notional) > 50:
                    self.place(coin, -notional, marks[coin][0])
            self.save()
            return
        if self.state["halted"]:
            log("halted by brake; staying flat")
            return

        weights = self.target_weights(marks)
        scale = 1.0
        if (now - RACE_OPEN).total_seconds() < 6 * 3600:
            scale *= 0.5  # ease in while the first day split is partial
        if drawdown > 0.012:
            scale *= 0.5
            log("drawdown brake: half size")
        for coin, weight in weights.items():
            target = weight * equity * scale
            held = current.get(coin, 0.0)
            if now >= NO_NEW_RISK and abs(target) > abs(held):
                target = math.copysign(abs(held), target)  # reductions only
            delta = target - held
            if abs(delta) >= max(DRIFT_USD, 0.3 * abs(target)):
                self.place(coin, delta, marks[coin][0])
        self.save()

    def run(self):
        log(f"ember bot up commit8={self.commit8} coins={','.join(COINS)} "
            f"gross_cap={GROSS_CAP} flatten={FLATTEN_AT.isoformat()}")
        while True:
            try:
                self.cycle()
            except Exception as exc:
                log(f"cycle failed: {exc}")
            time.sleep(POLL_SEC)


if __name__ == "__main__":
    Bot().run()
