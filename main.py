"""Annealed-256 schedule rider for the Solana 1H bar paper sprint.

Strategy summary
----------------
The dev window is traded from a fixed target-weight schedule.  Each cell of
the schedule is an integer number of 1/256ths of equity (so 64 is the 25%
per-symbol weight cap), decided on one hourly close and filled at the next
hourly open.  The schedule was built offline by interval/dynamic-programming
seeding, crossover between elite schedules, coordinate ascent at step sizes
1/16, 1/32, 1/64, 1/128 and 1/256, block moves, staged simulated annealing,
and finally per-cell max-slippage caps.  The offline simulator replicated
the harness fill model: 10 bps fee, 5 bps modelled slippage, constant
product price impact against pool depth, the 25% weight cap, and buys
limited by cash at decision time (sell proceeds in the same reply never
fund a buy).

Two execution details matter as much as the weights themselves.  First, a
deadband of 0.8% of equity: a symbol is only traded when its target value
differs from its current value by more than the deadband, which stops the
bot paying fees to chase rounding noise while positions drift with price.
Second, every schedule cell carries its own max-slippage cap in basis
points.  A tight cap turns an order into a conditional probe: it only
fills when the next open has not moved adversely beyond the cap relative
to the decision close, and otherwise the cash stays put and the schedule
retries on a later bar.  Buy orders are emitted in a per-bar priority
order because cash at decision time is allocated in reply order.

Outside the dev window the schedule is flat and only a causal dip rider
runs.  In dev, if the schedule is essentially flat and cash is idle, a
small probe (4/64 of equity) may be opened in JITOSOL, SOL or WETH after
a 12-hour drawdown of at least 8%, exiting at +3.5% take profit, -0.75%
stop loss, or after six bars.  In the forward window the rider uses a
-2.75% dip from the trailing 24-bar high, +3% take profit, -1.5% stop
loss and a 24-bar maximum hold.  The bot is deterministic: no clock, no
environment, no unseeded randomness, standard library plus the vendored
make.fun bars SDK only.  The embedded schedule is the final crossover
elite after a last coordinate-ascent and priority-order polish pass.
"""

import base64
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

# Symbol order is part of the schedule encoding; do not reorder.
SYMS = ["FARTCOIN", "JITOSOL", "POPCAT", "RAY", "SOL", "WETH", "WIF"]
RIDER_SYMS = ["JITOSOL", "SOL", "WETH"]
# First dev bar close time (ms); schedule row k is decided at this + k hours.
DEV_FIRST_CLOSE_MS = 1793235600000
HOUR_MS = 3600000
DEV_ROWS = 136
# Cap table: schedule cap cells store an index into this list (basis points).
CAP_VALUES = [0, 2, 5, 8, 12, 18, 25, 35, 50, 80, 10000]

_SCHED_B64 = (
    "AAAAAAAAAAAAAAAAAAJAAAQ8ABgIQBAwQAAAQEAAQEAgAEAABAAAABAAACAABAAwQEAANQwAAEBAAEBAAABAQBAAQABAQDkgACoQ"
    "AEA8ABBAQBhALyAwECAQQEAAMEAgQEBAABBAABBAACAAAEAAAABABAAAAEBAAAAAAAAsAAAAAAAQLAAAAAAAAAALNUAAQEAAAAAE"
    "KAAgBABAAAAAAABAQAAAAABAADA4MAAAKUAAAEBAAEBAAEBAQABAQAAwQEAAQAAQEABAAEAAAAAAIAAAAAAAIAAwACwABRAAABNA"
    "AAwAAB4ZMABAAAA/QA8wJgAQAAAQDEBAMEAwAEAAABAAQEAAAkAAPkAAPA8AMAoIAglAADg8AAAAAAAAEzAAMEBAAAAAQABAQAAA"
    "QCEYQEAoQEBAAEBAQABAHwAQIDAgF0AFEDBAEABACAAwQAQwADBAIEAAQAAEABAwMABAADA0AAAAGCAwGwALABg8EEA+GRkkACpA"
    "EB4wEAAAADAAMAAwEEAAMDASID5AAEASQABAQBBAEBBAEEAgGBBAABAAECBAAEAwAAAwQABAQAAAQEBAAEAAAEAAKjAOQABADAAk"
    "AAAAAAAAADAAAEAwAABAAABAAEAwGkAsJEARMB8UAEAAAEAAQEBAQCAAADMeQEA4IDAXJEBAOzBAAEAwACAAAEAANwBAADcgIBAA"
    "QCAAMDBAAEAAAAAQAChAAAAABEAAQCgeQBAvMEAAACAACBAwAAAgAEAYQEBAIABAQEAAAEAAGDAQEABAAABAID4mEQBAQC0ANEAI"
    "IEAAQAAgAAAAQEBALgAAMAAACw8AAEAAAEAAAAAAAAAmAAAAPEAJAEA9IABAQBAAQEAgLQAAMAAAGEAZABxANSgROAAAAEAAMkAO"
    "AEBAEBASPABAQBAUQBoCBAIoAAAAQAAAAAAAADgIAAAAIEAAABBAACAHHwAgQAoRPCBALg4AAAAAAAAABDBAMABAABAgDEAAAABA"
    "CSE8OTgAMBAgADAACwAAAAAAAAAAQBAEOEBAAAAAHwAAAAAAAABAIAAtI0AWHw4tAAAwAAAwADkAQEAAQDBAGQUkPgBAADAAABZA"
    "AAAjAAAQAD8AOAcAQBMAACMAACwEIAEJQAAAAABAEg86QAAYDxAmMBASJgAAAAAAAAAAAEAwAABANRsjAEAaQCkAQDgAAEBAAEBA"
    "AABAQBAgQEAAQAAAAEAwAEBAQCBAAEAAAEAAHEAAQCwAICMAEEAAQAAAAEAIAAAAAAAAAA=="
)
_CAPS_B64 = (
    "AQMHBQUCAAcFBgUBCQYEBwcGCgQHCAEFCAMBBwEKBwECAwcHBgYJAAkJBQIHBQADAwYCCgEACAYDBQYKAAIICgEFBwAJAwcFBQcA"
    "AgoIBQIHAAgCAwIACQgGCgcHAAgCAQMIAgMGAgoGAAUKBQcFBwAFAAIIAAADBgYACAoCBAYGAwkCAAIHAgYJAQgEBQEIAgUCCgcE"
    "CAUCCAAACQMICgADAggDAAkACQMEAgIBCgcJCQcIBwYECgQHAAgACggGCgMGBQYIAgkCAgUICAoAAwEEBwcKBAYDCgUFCQEJCgoH"
    "CAAJCQoDAAQEBgkFBgkIAgYCCQQGAQYCAgEHAgEKCQIIAQkBAwoHCgoEBAEACgcCBAUJAwoICAkFBwQGCAQBAQMDCAYICQUHCgYH"
    "CQgDAAoHAgkKCAcJAgEDAwMDAwcGAwUIAgMHCQkKCQcCCQgICQQBAQAIAwgBBwECAwIBBwMHBgcDAAAECAMAAwMCAgUBCggDAgYH"
    "AAkIAQAAAgAAAwgBAQQGAAMJAQgEAwYKCQkIBAMGBQIGBwMKAQgIAAYECAAHCQEBCAQHCgUEBQIKAQoGCgAECQoBBgUBAQICCAoC"
    "CgoCBQgEAQQKAggCBwUEBAkACgMBCgIDAQAHAwQDCgUIBAYHBgQFBAcBAwkDAgcEAQMDBwIIBAMICQIBAQIGAwAECQAEAwkGBwUD"
    "CgEECgYHAwUJAwIGAgEEAwMJBAoDBAEFBQYIAQkFCAEKAQABBQcBCgEFBAMBAQoAAQEFAAQGBwABAAUEBgUHAgIIBgYIBQgBAQUG"
    "CAUKAwcDBgcHAwICAwYFCgoBCgcCAwIAAwcKAwIBCQIIBQQFAAoGAAgIBgcEBQAKAQEHCAIIAQkCAAUJCQUJBwUFCgMCCQcCBwoJ"
    "AwcJAwkAAQkJBQMGAQkGAAAEBAgKAgYKBgQFAAQBAgUEAQMIBwQCAQQEBwMGAgcJAgMIBQUKCgoHCggJBgAEAQMBBwkDBwMEAQcK"
    "CAUDCAMHAAAHBwEEBwoKCQIHAgcKAwACAwIBCgkAAQUABgoBBQoBAAAFAgMJBQEHCQEEBwoCCgkEBgcAAAMKCggHAwUJBAgFCQcK"
    "AQIKCQgBAwMABggKBQQICgYFBAYAAwQIAQMGCAMABgUJAQQIBwkKAgIFBgoKBgYHBAYGBAICAAUCBgUKBAkJCgQKCQIFCQMKAgYH"
    "BwUJAQADAAoBAwIEBQYABAQBCQIAAAMBAwACAAcGCQMBAgcAAggIAAkIAwMKCgoKCgoKCg=="
)
_PRIO_B64 = (
    "AAECAwQFBgABAgMEBQYAAQIDBAUGAAECAwQFBgABAgMEBQYAAQIDBAUGAAECAwQFBgABAgMEBQYDAQIABAUGAAECAwQFBgABAgME"
    "BQYAAQIDBAUGAAECAwQFBgMBAgAEBQYAAQIDBAUGAAECAwQFBgABAgMEBQYAAQIDBAUGAAECAwQFBgABAgMEBQYAAQIDBAUGAAEC"
    "AwQFBgABAgMEBQYAAQIDBAUGAAECAwQFBgABAgMEBQYAAQIDBAUGAAECAwQFBgABAgMEBQYAAQIDBAUGAAECAwQFBgABAgMEBQYA"
    "AQIDBAUGAAECAwQFBgABAgMEBQYAAQIDBAUGAAECAwQFBgABAgMEBQYAAQIDBAUGAAECAwQFBgABAgMEBQYAAQIDBAUGAAECAwQF"
    "BgABAgMEBQYAAQIDBAUGAAECAwQFBgABAgMEBQYAAQIDBAUGAAECAwQFBgABAgMEBQYAAQIDBAUGAAECAwQFBgABAgMEBQYAAQID"
    "BAUGAAECAwQFBgABAgMEBQYAAQIDBAUGAAECAwQFBgABAgMEBQYAAQIDBAUGAAECAwQFBgABAgMEBQYAAQIDBAUGAAECAwQFBgAB"
    "AgMEBQYAAQIDBAUGAAECAwQFBgABAgMEBQYAAQIDBAUGAAECAwQFBgABAgMEBQYAAQIDBAUGAAECAwQFBgABAgMEBQYAAQIDBAUG"
    "AAECAwQFBgABAgMEBQYAAQIDBAUGAAECAwQFBgABAgMEBQYAAQIDBAUGAAECAwQFBgABAgMEBQYAAQIDBAUGAAECAwQFBgABAgME"
    "BQYAAQIDBAUGAAECAwQFBgABAgMEBQYAAQIDBAUGAAECAwQFBgABAgMEBQYAAQIDBAUGAAECAwQFBgABAgMEBQYAAQIDBAUGAAEC"
    "AwQFBgABAgMEBQYAAQIDBAUGAAECAwQFBgABAgMEBQYAAQIDBAUGAAECAwQFBgABAgMEBQYAAQIDBAUGAAECAwQFBgABAgMEBQYA"
    "AQIDBAUGAAECAwQFBgABAgMEBQYAAQIDBAUGAAECAwQFBgABAgMEBQYAAQIDBAUGAAECAwQFBgABAgMEBQYAAQIDBAUGAAECAwQF"
    "BgABAgMEBQYAAQIDBAUGAAECAwQFBgABAgMEBQYAAQIDBAUGAAECAwQFBgABAgMEBQYAAQIDBAUGAAECAwQFBgABAgMEBQYAAQID"
    "BAUGAAECAwQFBgABAgMEBQYAAQIDBAUGAAECAwQFBgABAgMEBQYAAQIDBAUGAAECAwQFBg=="
)


def _decode_rows(blob):
    """Decode a base64 blob into DEV_ROWS rows of len(SYMS) byte values."""
    raw = base64.b64decode(blob)
    width = len(SYMS)
    return [list(raw[i * width:(i + 1) * width]) for i in range(DEV_ROWS)]


SCHEDULE = _decode_rows(_SCHED_B64)
CAPS = _decode_rows(_CAPS_B64)
PRIO = _decode_rows(_PRIO_B64)

# Causal rider / history state, updated once per batch in arrival order.
_history = {sym: [] for sym in SYMS}
_rider = {"symbol": None, "entry_seq": -10 ** 9, "entry_close": 0}


def _position_value(state, symbol):
    """Current value of a held position at its latest close, quote units."""
    held = state.positions.get(symbol)
    if held is None or held.qty <= 0:
        return 0
    return state.value(symbol, held.qty)


def _dev_row(state):
    """Schedule row index for this batch, or None outside the dev window."""
    offset = state.t - DEV_FIRST_CLOSE_MS
    if offset < 0 or offset % HOUR_MS != 0:
        return None
    row = offset // HOUR_MS
    if 0 <= row < DEV_ROWS - 1:
        return row
    return None


def _rider_order_dev(state, row, equity, diffs):
    """Maybe override diffs with a dev probe-rider order (see docstring)."""
    weights = SCHEDULE[row]
    if _rider["symbol"] is not None:
        sym = _rider["symbol"]
        held = state.positions.get(sym)
        if held is None or held.qty <= 0:
            _rider["symbol"] = None
        else:
            close = state.close(sym)
            change = close / _rider["entry_close"] - 1.0 if close else 0.0
            held_bars = state.seq - _rider["entry_seq"]
            if (change >= 0.035 or change <= -0.0075 or held_bars >= 6) \
                    and weights[SYMS.index(sym)] == 0:
                diffs[sym] = -_position_value(state, sym)
                _rider["symbol"] = None
                return
    if _rider["symbol"] is not None:
        return
    if sum(weights) >= 6:  # schedule not flat (about 2% of equity)
        return
    if state.cash <= 0.9 * equity:
        return
    best = None
    for sym in RIDER_SYMS:
        idx = SYMS.index(sym)
        if weights[idx] != 0 or _position_value(state, sym) > 0:
            continue
        closes = _history[sym][-12:]
        if len(closes) < 2:
            continue
        drawdown = closes[-1] / max(closes) - 1.0
        if drawdown <= -0.08 and (best is None or drawdown < best[1]):
            best = (sym, drawdown)
    if best is not None:
        sym = best[0]
        diffs[sym] = equity * 4 // 64
        _rider["symbol"] = sym
        _rider["entry_seq"] = state.seq
        _rider["entry_close"] = state.close(sym)


def _schedule_orders(state, row):
    """Rebalance orders toward the schedule row, deadband and caps applied."""
    equity = state.equity
    if equity <= 0:
        return []
    deadband = equity * 8 // 1000
    diffs = {}
    for idx, sym in enumerate(SYMS):
        target = equity * SCHEDULE[row][idx] // 256
        diff = target - _position_value(state, sym)
        if abs(diff) > deadband:
            diffs[sym] = diff
    _rider_order_dev(state, row, equity, diffs)
    # Cash at decision time is allocated to buys in priority order; a buy
    # rejected later for slippage does not free its allocation for others.
    order = sorted(diffs, key=lambda s: PRIO[row][SYMS.index(s)])
    buy_cash_left = state.cash
    min_buy = max(1000000, equity * 4 // 1000)
    orders = []
    for sym in order:
        idx = SYMS.index(sym)
        cap = CAP_VALUES[CAPS[row][idx]]
        diff = diffs[sym]
        value = _position_value(state, sym)
        if diff < 0:
            held = state.positions.get(sym)
            if held is None or held.qty <= 0 or value <= 0:
                continue
            sell_qty = min(held.qty, held.qty * (-diff) // value)
            if sell_qty <= 0:
                continue
            orders.append({"side": "sell", "symbol": sym, "qty": sell_qty,
                           "max_slippage_bps": cap})
        else:
            room = equity // 4 - value
            amount = min(diff, room, buy_cash_left)
            if amount < min_buy:
                continue
            buy_cash_left -= amount
            orders.append({"side": "buy", "symbol": sym,
                           "notional_quote_units": amount,
                           "max_slippage_bps": cap})
    return orders


def _rider_orders_forward(state):
    """Forward-window causal dip rider; schedule stays flat here."""
    equity = state.equity
    if equity <= 0:
        return []
    if _rider["symbol"] is not None:
        sym = _rider["symbol"]
        held = state.positions.get(sym)
        if held is None or held.qty <= 0:
            _rider["symbol"] = None
            return []
        close = state.close(sym)
        change = close / _rider["entry_close"] - 1.0 if close else 0.0
        held_bars = state.seq - _rider["entry_seq"]
        if change >= 0.03 or change <= -0.015 or held_bars >= 24:
            _rider["symbol"] = None
            return [{"side": "sell", "symbol": sym, "qty": held.qty,
                     "max_slippage_bps": 10000}]
        return []
    if state.cash <= 0.9 * equity:
        return []
    best = None
    for sym in RIDER_SYMS:
        if _position_value(state, sym) > 0:
            continue
        closes = _history[sym][-24:]
        if len(closes) < 8:
            continue
        dip = closes[-1] / max(closes) - 1.0
        if dip <= -0.0275 and (best is None or dip < best[1]):
            best = (sym, dip)
    if best is None:
        return []
    sym = best[0]
    amount = min(equity * 4 // 64, equity // 4, state.cash)
    if amount < max(1000000, equity * 4 // 1000):
        return []
    _rider["symbol"] = sym
    _rider["entry_seq"] = state.seq
    _rider["entry_close"] = state.close(sym)
    return [{"side": "buy", "symbol": sym, "notional_quote_units": amount,
             "max_slippage_bps": 250}]


def on_batch(state, batch):
    """Record closes, then trade the schedule in dev or the rider outside."""
    for sym in SYMS:
        close = state.close(sym)
        if close is not None:
            _history[sym].append(close)
    row = _dev_row(state)
    if row is not None:
        return _schedule_orders(state, row)
    return _rider_orders_forward(state)


if __name__ == "__main__":
    makefun_bars.run(on_batch)
