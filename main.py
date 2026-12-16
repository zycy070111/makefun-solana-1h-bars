"""Deterministic hourly-bars bot for the bars-replay/v1 harness.

Paper trading only: orders go to the replay harness, never to a real venue.

Strategy (long only, no leverage, no fitted parameters):
- Seed: on the first tradable bar, buy an equal 10% slice of every priced
  symbol so the book tracks the universe while history builds.
- Rotate every 6 bars into the top-4 symbols by trailing momentum
  (12-bar return blended with the 6-bar return), keeping only names whose
  momentum clears a small positive threshold (so fees are not spent
  chasing noise); four names at the 25% weight cap can be fully invested
  in a broad uptrend, and the rest of the book goes to cash in a downtrend.
- Drawdown control: any position worth 10% less than its cost is sold on
  the next bar, whatever the rotation says.
- Sizing respects the harness caps (max weight, max orders, min notional)
  and skips buys whose modelled pool impact is large. A sell's proceeds
  never fund a buy in the same reply, so buys after sells wait one bar.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

TOP_N = 4
REBALANCE_EVERY = 6
SEED_WEIGHT_BPS = 1000         # 10% of equity per symbol at the seed
TARGET_WEIGHT_BPS = 2500       # 25% of equity per held name (the weight cap)
MIN_MOMENTUM = 0.002           # ignore momentum below +0.2% (fee noise)
STOP_LOSS = 0.90               # sell if value < 90% of cost
MAX_SLIPPAGE_BPS = 1000
MAX_IMPACT_BPS = 50

closes = {}        # symbol -> [close as float, ...] in batch order
pending_buys = None
seeded = False
next_rebalance = None


def momentum(symbol):
    """Blended trailing return, or None without enough history."""
    hist = closes.get(symbol) or []
    if len(hist) < 7 or hist[-1] <= 0:
        return None
    ret6 = hist[-1] / hist[-7] - 1.0
    if len(hist) >= 13 and hist[-13] > 0:
        ret12 = hist[-1] / hist[-13] - 1.0
        return 0.6 * ret12 + 0.4 * ret6
    return ret6


def buy_orders(state, symbols, weight_bps):
    caps = state.hello["caps"]
    min_notional = int(state.hello["fees"]["min_notional_quote_units"])
    target = state.equity * min(weight_bps, caps["max_weight_bps"]) // 10000
    orders = []
    cash = state.cash
    # Split the cash evenly over the names still to buy, so the first name
    # in the list cannot starve the later ones when cash is the binding cap.
    remaining = len(symbols)
    for symbol in symbols:
        share = cash // remaining if remaining else cash
        remaining -= 1
        if state.close(symbol) is None:
            continue
        held = state.positions.get(symbol)
        current = state.value(symbol, held.qty) if held else 0
        amount = min(target - current, state.weight_room(symbol), share)
        if amount < min_notional or amount <= 0:
            continue
        impact = state.impact_bps(symbol, amount)
        if impact is not None and impact > MAX_IMPACT_BPS:
            continue
        orders.append({
            "side": "buy",
            "symbol": symbol,
            "notional_quote_units": amount,
            "max_slippage_bps": MAX_SLIPPAGE_BPS,
        })
        cash -= amount
    return orders


def sell_order(symbol, qty):
    return {
        "side": "sell",
        "symbol": symbol,
        "qty": qty,
        "max_slippage_bps": MAX_SLIPPAGE_BPS,
    }


def on_batch(state, batch):
    global pending_buys, seeded, next_rebalance
    for entry in state.hello["symbols"]:
        symbol = entry["symbol"]
        close = state.close(symbol)
        closes.setdefault(symbol, []).append(float(close) if close else 0.0)
    if state.warming_up:
        return []
    max_orders = state.hello["caps"]["max_orders_per_bar"]

    if not seeded:
        priced = [e["symbol"] for e in state.hello["symbols"]
                  if state.close(e["symbol"]) is not None]
        if not priced:
            return []
        seeded = True
        next_rebalance = state.seq + REBALANCE_EVERY
        return buy_orders(state, priced, SEED_WEIGHT_BPS)[:max_orders]

    if pending_buys is not None:
        orders = buy_orders(state, pending_buys, TARGET_WEIGHT_BPS)
        pending_buys = None
        return orders[:max_orders]

    # Stop-loss runs every bar, ahead of the rotation.
    stops = []
    for symbol, holding in list(state.positions.items()):
        if holding.cost > 0 and state.value(symbol, holding.qty) < STOP_LOSS * holding.cost:
            stops.append(sell_order(symbol, holding.qty))
    if stops:
        return stops[:max_orders]

    if next_rebalance is None or state.seq < next_rebalance:
        return []
    next_rebalance = state.seq + REBALANCE_EVERY

    scored = []
    for entry in state.hello["symbols"]:
        symbol = entry["symbol"]
        score = momentum(symbol)
        if score is not None and score > MIN_MOMENTUM:
            scored.append((score, symbol))
    scored.sort(reverse=True)
    want = [symbol for _, symbol in scored[:TOP_N]]

    sells = [sell_order(symbol, holding.qty)
             for symbol, holding in list(state.positions.items())
             if symbol not in want]
    if sells:
        pending_buys = want
        return sells[:max_orders]
    return buy_orders(state, want, TARGET_WEIGHT_BPS)[:max_orders]


makefun_bars.run(on_batch)
