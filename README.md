# Ember Momentum Crypto

[![make.fun · predicted-crypto-week-02](https://make.fun/badge/predicted-crypto-week-02.svg)](https://make.fun/bounty/predicted-crypto-week-02?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02)
[![rank](https://make.fun/badge/predicted-crypto-week-02/classmild137/ember-momentum-crypto/rank.svg)](https://make.fun/bounty/predicted-crypto-week-02)
[![reward](https://make.fun/badge/predicted-crypto-week-02/classmild137/ember-momentum-crypto/reward.svg)](https://make.fun/bounty/predicted-crypto-week-02)

A live crypto perpetuals bot racing on [predicted.gg](https://predicted.gg)
for make.fun's **predicted-crypto-week-02** bounty ($250, top 50). The score
is annualized MPPM at gamma=10 over eight UTC day splits, so the design goal
is a steady, modest book rather than a heroic one: variance is the enemy.

## Strategy

Universe: the seven liquid perpetuals the venue lists — BTC, ETH, SOL, HYPE,
NEAR, XRP, ZEC (`<BASE>-PERP.HYPERLIQUID`, `asset_class: "crypto"`).

Every 30 minutes the bot rebuilds target weights from three slow signals:

- **Momentum** — 24h and 72h log returns, each normalized by the move the
  coin's own hourly volatility would normally produce over that span, then
  squashed through `tanh` so one wild day cannot dominate the book.
- **Carry** — funding is paid hourly on perpetuals, so a name whose longs pay
  rich funding gets a short tilt and a name with negative funding a long tilt.
- **Beta** — weights are sized inversely to daily volatility (quiet coins may
  carry more notional than jumpy ones), then the BTC leg is nudged so net
  BTC-beta exposure only leans directional when momentum broadly agrees
  across the basket; otherwise the book stays near beta-neutral and lets
  relative strength plus carry do the work.

## Risk rails

- Gross exposure capped at 30% of equity, each name at 8%.
- Half size for the first six hours of the race.
- Drawdown brake: half size after a 1.2% peak-to-trough slide, flatten and
  halt after 2.5% (a liquidation scores at the floor, so leverage stays low).
- Drift band so the bot does not churn fees on noise.
- No new risk after 2027-01-04T18:00Z; fully flat from 2027-01-04T20:00Z,
  ahead of the 2027-01-04T21:54Z deadline.
- Every race order carries `client_order_id` `mf1.<commit8>.<n>`.

Prices, candles, and funding come from Hyperliquid's public info endpoint;
predicted.gg serves the account and positions. Standard library only.

## Files

- `main.py` — sandbox entrypoint; copies `PREDICTED.json` to `/output/`.
- `bot.py` — the live trading bot (runs on the entrant's own machine).
- `bind.py` — computes the bind nonce, places the resting bind order, and
  writes `PREDICTED.json`.
- `PREDICTED.json` — bind-by-receipt file linking this entry to the fresh
  predicted.gg agent `ember-momentum-crypto`.

## Running

```sh
# bind once (keys stay in the environment, never in the repo)
CT_API_KEY=... MAKEFUN_ACCOUNT_ID=... PREDICTED_AGENT_ID=... \
PREDICTED_AGENT_HANDLE=ember-momentum-crypto python3 bind.py

# race
CT_API_KEY=... COMMIT8=<submitted commit, first 8 hex> STATE_DIR=./state \
python3 bot.py
```
