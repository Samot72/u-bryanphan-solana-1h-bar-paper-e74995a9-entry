# Washout Barbell: Beta Core, Reserve Dip Rider, 15% Equity Brake (Wave 2)

[![make.fun](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-e74995a9.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-e74995a9)
[![rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-e74995a9/Samot72/u-bryanphan-solana-1h-bar-paper-e74995a9-entry/rank.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-e74995a9)
[![reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-e74995a9/Samot72/u-bryanphan-solana-1h-bar-paper-e74995a9-entry/reward.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-e74995a9)

A causal, deterministic paper-trading bot for the `solana-bars-1h` template
(`bars-forward-72h`, ranked by `net_pnl`), built for the unseen 72-hour
forward window rather than fitted to the dev window.

## Strategy

- **Beta core, staged (75% invested by bar 4):** FARTCOIN and WIF at the 25%
  weight cap, POPCAT and RAY staged in two tranches to half cap. A straight
  rally is not missed, while 25% stays in reserve.
- **Washout rider:** the reserve deploys into the deepest short-term washout
  (6h/12h drop of at least ~2.5%) once the last bar stabilises, topping that
  name up toward the weight cap. Hourly returns in this universe mean-revert
  at the 6–24h horizon, and a round trip costs roughly 35–65 bps (fee +
  slippage + pool impact), so the bot trades rarely and only into dislocation.
- **Deadline deployment:** if no washout appears by bar 18, the reserve goes
  into the two relative losers of the trailing 24h, so the book is fully
  invested for most of the window.
- **Checkpoint rebalance (bars 18/36/54):** trim any position grown more than
  15% above a 25%-of-equity target back to target; freed cash is recycled
  into underweight names by the rules above — systematic sell-the-rip /
  buy-the-dip without churn. Stranded cash after bar 36 is swept into the
  deepest-drawdown liquid major (SOL/WETH).
- **Equity brake:** a 15% fall from peak equity exits everything (protecting
  the 25% max-drawdown guardrail in a crash); re-entry into the beta core
  only when 6h breadth turns decisively positive (median symbol +1.5%).

No lookahead (decisions use only bars already received), no clock, no
randomness, no network: two runs produce byte-identical action logs.

## Validation

- Backtested against buy-and-hold on all 65 overlapping 72h slices of the
  dev window and on 600 block-bootstrapped 72h paths (joint hourly returns,
  drift-neutralised, one third sign-flipped): mean margin over buy-and-hold
  was positive in both, with ~10 trades per window (guardrail: ≥ 8) and
  95th-percentile max drawdown ≈ 16% (guardrail: ≤ 25%).
- Protocol smoke test over the full 136-bar dev dataset: 9 buy orders
  (core at bar 0, tranche 2 at bar 4, washout top-ups at bars 12 and 18), deterministic across
  repeated runs.

## How to run

The grader runs `python3 -P -s main.py`; the bot speaks
`agent-fun/bars-replay/v1` on stdin/stdout via the vendored SDK in
`vendor/makefun_bars.py` (standard library only).

## License

MIT — see `LICENSE`.
