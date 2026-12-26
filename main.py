"""Washout Barbell -- a causal, deterministic paper-trading bot for solana-bars-1h.

Design (built for the unseen 72h forward window, not fitted to the dev window):

* Beta core, staged: at the first tradable bar buy the four highest-beta names
  in the universe (FARTCOIN and WIF at the 25% weight cap, POPCAT and RAY
  staged in two tranches to half cap by bar 4). That is 75% invested within
  the first hours, so a straight rally is not missed, while 25% stays in
  reserve.
* Washout rider: the reserve is deployed into the deepest short-term washout
  (6h/12h drop of at least ~2.5%) once the last bar stabilises, topping that
  name up toward the weight cap. Hourly crypto returns mean-revert at the
  6-24h horizon far more often than they trend, and turnover is expensive
  (fee + slippage + pool impact is roughly 35-65 bps a round trip here), so
  the bot trades rarely and only into dislocation.
* Deadline deployment: if no washout appears by bar 18, the reserve goes into
  the two relative losers of the trailing 24h (again the reversal side), so
  the book is fully invested for most of the window.
* Checkpoint rebalance at bars 18/36/54: trim any position that has grown
  more than 15% above a 25%-of-equity target back to target; the freed cash
  is recycled by the washout/deadline rules into underweight names. This is
  systematic sell-the-rip / buy-the-dip without churn.
* Equity brake: if equity falls 15% from its peak, exit everything (protects
  the 25% max-drawdown guardrail in a crash) and only re-enter the beta core
  when 6h breadth turns decisively positive (median symbol +1.5% over 6h).

No lookahead: every decision uses only bars already received. No clock, no
randomness, no network -- two runs produce byte-identical action logs.
"""

import os
import statistics
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

MEMES = ["FARTCOIN", "POPCAT", "WIF", "RAY"]
# Tranche 1 at bar 0 (62.5% invested); tranche 2 tops POPCAT/RAY up at bar 4,
# averaging their entry over the first hours instead of one print.
INITIAL = [("FARTCOIN", 2500), ("WIF", 2500), ("POPCAT", 625), ("RAY", 625)]  # bps of equity
TRANCHE2_AT = 4
TRANCHE2 = [("POPCAT", 625), ("RAY", 625)]  # bps of equity
WASHOUT_DEPTH = -0.025
STABILISE_1H = -0.002
ADD_COOLDOWN = 8
DEPLOY_BY = 18
REBALANCE_AT = (18, 36, 54)
BRAKE_DRAWDOWN = 0.15
REENTER_BREADTH_6H = 0.015
MIN_TRADE_BPS = 400  # of equity; below this, impact/fees eat the edge

closes = {}          # symbol -> [latest close per batch, or None]
batch_index = -1     # batches seen so far (0-based)
entry_index = None   # batch_index of the first tradable bar
last_buy = {}        # symbol -> batch_index of last buy decision
peak_equity = 0
braked = False


def ret(symbol, lookback):
    hist = closes.get(symbol) or []
    if len(hist) <= lookback:
        return None
    now, then = hist[-1], hist[-1 - lookback]
    if now is None or then is None or then == 0:
        return None
    return now / then - 1.0


def buy(symbol, amount, max_slippage_bps):
    return {
        "side": "buy",
        "symbol": symbol,
        "notional_quote_units": int(amount),
        "max_slippage_bps": max_slippage_bps,
    }


def sell(symbol, qty, max_slippage_bps):
    return {
        "side": "sell",
        "symbol": symbol,
        "qty": int(qty),
        "max_slippage_bps": max_slippage_bps,
    }


def on_batch(state, batch):
    global batch_index, entry_index, peak_equity, braked
    batch_index += 1
    for info in state.hello["symbols"]:
        symbol = info["symbol"]
        closes.setdefault(symbol, []).append(state.close(symbol))

    if state.warming_up:
        return []

    equity = state.equity
    peak_equity = max(peak_equity, equity)
    min_trade = equity * MIN_TRADE_BPS // 10_000

    # --- equity brake -------------------------------------------------------
    if braked:
        breadth = [ret(s, 6) for s in closes]
        if (
            all(r is not None for r in breadth)
            and statistics.median(breadth) > REENTER_BREADTH_6H
            and state.cash > equity * 4 // 5
        ):
            braked = False
            peak_equity = equity
            orders = []
            for symbol in MEMES:
                amount = min(state.cash // 4, equity * 24 // 100, state.weight_room(symbol))
                if amount >= min_trade:
                    orders.append(buy(symbol, amount, 500))
                    last_buy[symbol] = batch_index
            return orders
        return []

    if state.positions and peak_equity > 0 and equity < peak_equity * (1.0 - BRAKE_DRAWDOWN):
        braked = True
        return [sell(s, p.qty, 10_000) for s, p in sorted(state.positions.items())]

    # --- staged beta core ---------------------------------------------------
    if entry_index is None:
        entry_index = batch_index
        orders = []
        for symbol, bps in INITIAL:
            if state.close(symbol) is None:
                continue
            amount = min(equity * bps // 10_000, state.weight_room(symbol))
            if amount >= min_trade:
                orders.append(buy(symbol, amount, 500))
                last_buy[symbol] = batch_index
        return orders

    age = batch_index - entry_index

    # --- tranche 2: average POPCAT/RAY up to half cap ------------------------
    if age == TRANCHE2_AT:
        orders = []
        cash_left = state.cash
        for symbol, bps in TRANCHE2:
            amount = min(cash_left, equity * bps // 10_000, state.weight_room(symbol))
            if amount >= min_trade:
                orders.append(buy(symbol, amount, 1000))
                cash_left -= amount
                last_buy[symbol] = batch_index
        if orders:
            return orders

    # --- checkpoint rebalance: trim overweight winners ----------------------
    if age in REBALANCE_AT and state.positions:
        target = equity // 4
        orders = []
        for symbol, pos in sorted(state.positions.items()):
            value = state.value(symbol, pos.qty)
            if value > target * 115 // 100 and value > 0:
                qty = pos.qty * (value - target) // value
                if qty > 0:
                    orders.append(sell(symbol, qty, 500))
        if orders:
            return orders

    # --- washout rider: deploy reserve into the deepest dislocation ---------
    if state.cash >= min_trade and age >= 6:
        candidates = []
        for symbol in MEMES + ["SOL"]:
            r6, r12, r1 = ret(symbol, 6), ret(symbol, 12), ret(symbol, 1)
            if r6 is None or r1 is None:
                continue
            depth = min(r6 * 1.4, r12 if r12 is not None else 0.0)
            room = state.weight_room(symbol)
            if room < min_trade:
                continue
            if batch_index - last_buy.get(symbol, -10**9) < ADD_COOLDOWN:
                continue
            if depth <= WASHOUT_DEPTH and r1 >= STABILISE_1H:
                candidates.append((depth, symbol, room))
        if candidates:
            # Split the reserve across the two deepest washouts (or one, if
            # only one name dislocated): diversification over a single print.
            candidates.sort()
            orders = []
            cash_left = state.cash
            picks = candidates[:2]
            for _, symbol, room in picks:
                # A lone washout gets half the reserve now; the rest stays
                # for a second dislocation or the deadline deployment.
                share = cash_left // 2 if cash_left >= 2 * min_trade else cash_left
                amount = min(share, room, equity // 4)
                if amount >= min_trade:
                    orders.append(buy(symbol, amount, 500))
                    cash_left -= amount
                    last_buy[symbol] = batch_index
            if orders:
                return orders

    # --- deadline deployment into relative losers ---------------------------
    if state.cash >= min_trade and age >= DEPLOY_BY:
        lookback = min(24, age)
        ranked = sorted(
            MEMES,
            key=lambda s: ret(s, lookback) if ret(s, lookback) is not None else 0.0,
        )
        orders = []
        cash_left = state.cash
        for symbol in ranked[:2]:
            amount = min(cash_left, state.weight_room(symbol))
            if amount >= min_trade:
                orders.append(buy(symbol, amount, 250))
                cash_left -= amount
                last_buy[symbol] = batch_index
        if orders:
            return orders

    # --- idle-cash sweep ------------------------------------------------------
    # If the weight cap leaves reserve cash stranded (every meme at cap, or a
    # checkpoint trim freed cash late), park it in the deepest-drawdown liquid
    # major instead of letting it sit out the rest of the window.
    if state.cash >= min_trade and age >= 36:
        majors = [s for s in ("SOL", "WETH") if state.close(s) is not None]
        majors.sort(key=lambda s: ret(s, min(24, age)) or 0.0)
        for symbol in majors:
            amount = min(state.cash, state.weight_room(symbol), equity // 4)
            if amount >= min_trade:
                last_buy[symbol] = batch_index
                return [buy(symbol, amount, 250)]

    return []


if __name__ == "__main__":
    makefun_bars.run(on_batch)
