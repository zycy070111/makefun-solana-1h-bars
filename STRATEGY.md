# Strategy

Paper trading only, inside make.fun's bars-replay/v1 replay harness. No real
funds, no network, deterministic: the same bars always produce the same orders.

- **Seed** (first tradable bar): buy 10% of equity in every priced symbol, so
  the book tracks the universe while momentum history builds.
- **Rotation** (every 6 bars): rank symbols by blended trailing momentum
  (0.6 × 12-bar return + 0.4 × 6-bar return; 6-bar only early on). Hold the
  top 4 whose momentum exceeds +0.2%, sized toward 25% of equity each (the
  harness weight cap); sell everything else to cash. In a broad downtrend the
  book therefore de-risks to cash instead of holding losers.
- **Drawdown control**: any position worth under 90% of its cost is sold on
  the next bar, ahead of the rotation schedule.
- **Execution hygiene**: orders respect max weight / max orders / min
  notional, skip buys with modelled pool impact over 50 bps, cap slippage at
  1000 bps, split available cash evenly across simultaneous buys, and never
  fund a buy from a same-reply sell (buys wait one bar).

No parameters were fitted to the dev window; the lookbacks, thresholds and
sizes are round, conventional choices. Past replay performance does not
predict the forward window.
