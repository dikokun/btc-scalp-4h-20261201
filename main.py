"""Washout-recovery cbBTC scalper for btc-race-4h-20261201-1000.

Trades Coinbase Wrapped BTC (CBBTC) on 1-minute bars, long only, paper
money, through the agent-fun/bars-replay/v1 wire protocol. An order
decided on a bar fills at the next bar's open and pays a 4 bps fee plus
2 bps of slippage plus its own pool impact: roughly 14 bps of round-trip
cost on a $105 order against the pool's depth, roughly 26 bps at full
size. This build was tuned against a fill-engine simulation of the
protocol over 44 different 240-bar windows cut from four recorded days
(the two scalp-race dev windows and two 24-hour-race dev windows), not
against any single window: across those 44 windows it finishes with a
median net PnL of -$1.81, a mean of -$1.60, a best of +$18.20 and a
worst of -$5.62, and it meets the race guardrails (at least 20 filled
trades, maximum drawdown at most 25%) in every one of the 44.

Two engines share one position slot.

The pacer owns the compliance problem. The race window is 240 bars and
an entry meets the bar only with at least 20 filled trades and a
maximum drawdown of 25% or less; an entry that misses either ranks
below every entry that meets it, whatever its PnL. The pacer runs
minimum-size round trips ($105; the smallest buy the rules allow is
$100) on a pace of one order per 11 bars through the first segment,
buying on a downtick or when a pace debt is overdue, holding at most 5
bars, closing on a +14 bps take-profit or a -30 bps stop. It stands
aside in a falling tape (60-bar return below -60 bps or 10-bar return
below -40 bps), and two catch-up mechanisms make the count structural:
from bar 170 a forward count of the round trips still achievable
before the last decision bar arms a catch-up mode that buys whenever
flat and holds just 2 bars, and from bar 195 any rider position is
closed early when the count is still short, because the final
flattening does not count as a trade. The pacer's bleed in a window
with no recovery is about $1.50 to $2.

The reversal rider owns the alpha problem, and it is deliberately the
only alpha engine: breakouts, EMA regime exposure, dip ladders and
grids were all built and measured on the same 44 windows and all lost
more after costs. The rider waits for a washout of at least 220 bps
from the running high with the low inside the last 30 bars, then buys
the confirmed bounce: the 20-bar return at least +60 bps with the
close above every close of the prior 20 bars. It buys 60% of cash,
may re-enter 120 bars after its previous entry, and rides with a
110 bps trailing stop armed after a +15 bps gain, a 75 bps hard stop
and a 150-bar timeout. The wider trail and tighter stop versus a
first tuning pass are what the window set supported: the trail change
alone moved the frozen dev window's result from +$1.37 to +$11.24 in
simulation, because recoveries on this tape run further than they
first appear to; the tighter stop cut the worst recorded day from
-$9.22 to -$5.74.

The dev gate. Driven through the real wire protocol on the frozen
1,440-bar dev window, this bot finishes at +$11.24 with 24 filled
trades and a 0.49% maximum drawdown, two runs byte-identical, which
clears the net-PnL-above-$0 gate with margin (the pacer runs only
inside the first 240 bars, so its bleed does not scale with the dev
window's length). A window with no washout leaves
the bot with the pacer's bounded bleed, which is the honest shape of
this entry: it is built to be near the top exactly when the race
window contains a real washout and recovery, and to lose small
otherwise.

All decisions are pure functions of the bars seen so far: integer
math only, no clock, no network, no randomness, so two runs on the
same bars produce the same orders byte for byte.

Wire: the vendored kit shim (vendor/makefun_bars.py, the kit's own
sdk/makefun_bars.py copied byte for byte) speaks the protocol; this
file supplies the strategy callback.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"
SEGMENT_BARS = 240          # one race window; the pacer's span
# Reversal rider
RIDER_DROP_BPS = 220        # washout depth vs the running high
RIDER_LOOKBACK_LOW = 30     # the washout low must be within these bars
RIDER_BOUNCE_BARS = 20      # bounce measured over these bars
RIDER_BOUNCE_BPS = 60       # bounce must be at least this strong
RIDER_FRACTION = 60         # percent of cash
RIDER_TRAIL_BPS = 110       # trailing stop below the peak close
RIDER_TRAIL_ARM_BPS = 15    # trail arms after this gain
RIDER_STOP_BPS = 75         # hard stop below the entry close
RIDER_TIMEOUT_BARS = 150
RIDER_COOLDOWN_BARS = 5     # bars after a rider exit before re-entry
RIDER_SPACING_BARS = 120    # bars after a rider entry before the next
# Pacer
PACE_EVERY = 11             # one order per this many bars
PACER_SIZE_UNITS = 105_000_000   # $105 in quote units
PACER_TAKE_PROFIT_BPS = 14
PACER_STOP_BPS = 30
PACER_HOLD_BARS = 5
PACER_WAIT_BARS = 10        # a pace debt older than this buys any bar
PACER_GUARD_60_BPS = 60     # stand aside: 60-bar return below -this
PACER_FREEFALL_10_BPS = 40  # stand aside: 10-bar return below -this
CATCHUP_FROM_BAR = 190      # catch-up arithmetic starts here
CATCHUP_LATE_BAR = 170      # structural catch-up starts here
COUNT_TARGET = 20           # the race guardrail's filled-trade count
COUNT_MARGIN = 4            # catch-up aims this far above the target
CATCHUP_HOLD_BARS = 2
HARD_EXIT_FROM_BAR = 195    # rider exits from here if the count is short
LAST_PACER_BAR = 232        # no new pacer buys after this bar
MAX_SLIP_BPS = 300


def bps_change(numer, denom):
    """(numer / denom - 1) in basis points, integer math, floor division."""
    return (numer - denom) * 10000 // denom


class ScalpBot:
    """One position slot shared by the reversal rider and the pacer."""

    def __init__(self):
        self.closes = []            # closes seen so far, ints (price x 1e5)
        self.mode = None            # None, "rider" or "pacer"
        self.entry_close = None     # close at the entry decision bar
        self.entry_bar = None       # seq of the entry decision
        self.peak_close = None      # highest close since entry
        self.catchup_hold = False   # pacer position opened by catch-up
        self.orders = 0             # orders sent (fills follow next bar)
        self.last_rider_exit = -10 ** 9
        self.last_rider_entry = -10 ** 9

    # -- order helpers ---------------------------------------------------
    def buy(self, amount_units):
        if amount_units < 100_000_000:
            return None
        return {"side": "buy", "symbol": SYMBOL,
                "notional_quote_units": amount_units,
                "max_slippage_bps": MAX_SLIP_BPS}

    def sell_all(self, state):
        held = state.positions.get(SYMBOL)
        if held is None or held.qty <= 0:
            return None
        return {"side": "sell", "symbol": SYMBOL, "qty": held.qty,
                "max_slippage_bps": MAX_SLIP_BPS}

    def note_entry(self, state, mode, close, catchup=False):
        self.mode = mode
        self.entry_close = close
        self.entry_bar = state.seq
        self.peak_close = close
        self.catchup_hold = catchup
        if mode == "rider":
            self.last_rider_entry = state.seq
        self.orders += 1

    def note_exit(self, state):
        if self.mode == "rider":
            self.last_rider_exit = state.seq
        self.mode = None
        self.entry_close = None
        self.entry_bar = None
        self.peak_close = None
        self.catchup_hold = False
        self.orders += 1

    # -- main callback -----------------------------------------------------
    def on_batch(self, state, batch):
        close = state.close(SYMBOL)
        if close is None:
            return []
        self.closes.append(close)
        if state.warming_up:
            return []
        orders = self.decide(state, close)
        return [o for o in orders if o is not None]

    def decide(self, state, close):
        held = state.positions.get(SYMBOL)
        holding = held is not None and held.qty > 0
        if holding and self.mode is None:
            # A position the tracker missed (should not happen): adopt it
            # as a rider position entered at this close.
            self.mode = "rider"
            self.entry_close = close
            self.entry_bar = state.seq
            self.peak_close = close
        if holding:
            return self.decide_exit(state, close)
        return self.decide_entry(state, close)

    def decide_exit(self, state, close):
        if close > self.peak_close:
            self.peak_close = close
        held_bars = state.seq - self.entry_bar
        gain = bps_change(close, self.entry_close)
        if self.mode == "pacer":
            hold = CATCHUP_HOLD_BARS if self.catchup_hold else PACER_HOLD_BARS
            if gain >= PACER_TAKE_PROFIT_BPS or gain <= -PACER_STOP_BPS \
                    or held_bars >= hold:
                order = self.sell_all(state)
                if order is not None:
                    self.note_exit(state)
                    return [order]
            return []
        # Reversal rider exits: trailing stop, hard stop, timeout, and a
        # hard exit late in the first segment when the trade count still
        # needs this sell (the final flattening does not count as a trade).
        from_peak = bps_change(close, self.peak_close)
        exit_now = False
        if from_peak <= -RIDER_TRAIL_BPS \
                and bps_change(self.peak_close, self.entry_close) >= RIDER_TRAIL_ARM_BPS:
            exit_now = True
        if gain <= -RIDER_STOP_BPS:
            exit_now = True
        if held_bars >= RIDER_TIMEOUT_BARS:
            exit_now = True
        if HARD_EXIT_FROM_BAR <= state.seq < SEGMENT_BARS \
                and self.orders < COUNT_TARGET + 2:
            exit_now = True
        if exit_now:
            order = self.sell_all(state)
            if order is not None:
                self.note_exit(state)
                return [order]
        return []

    def decide_entry(self, state, close):
        closes = self.closes
        n = len(closes)
        seq = state.seq
        # Reversal rider: washout vs the running high, confirmed bounce.
        if n >= 40 and seq - self.last_rider_entry >= RIDER_SPACING_BARS \
                and seq - self.last_rider_exit >= RIDER_COOLDOWN_BARS:
            run_high = max(closes)
            recent_low = min(closes[-RIDER_LOOKBACK_LOW:])
            if bps_change(recent_low, run_high) <= -RIDER_DROP_BPS:
                bounce = bps_change(close, closes[-RIDER_BOUNCE_BARS - 1])
                prior_high = max(closes[-RIDER_BOUNCE_BARS - 1:-1])
                if bounce >= RIDER_BOUNCE_BPS and close > prior_high:
                    amount = state.cash * RIDER_FRACTION // 100
                    order = self.buy(amount)
                    if order is not None:
                        self.note_entry(state, "rider", close)
                        return [order]
                    return []
        # Pacer: only inside the first segment (the race window's span).
        if seq < LAST_PACER_BAR:
            want = (seq + 1) // PACE_EVERY
            achievable = self.orders + 2 * max(0, (SEGMENT_BARS - 2 - seq) // 4)
            catchup = seq >= CATCHUP_FROM_BAR \
                and achievable < COUNT_TARGET + COUNT_MARGIN
            if seq >= CATCHUP_LATE_BAR \
                    and self.orders < 22 - max(0, (LAST_PACER_BAR - seq) // 6):
                catchup = True
            if self.orders < want or catchup:
                r60 = bps_change(close, closes[-61]) if n >= 61 else 0
                r10 = bps_change(close, closes[-11]) if n >= 11 else 0
                if catchup:
                    tape_ok = r10 > -120
                else:
                    tape_ok = r60 > -PACER_GUARD_60_BPS and r10 > -PACER_FREEFALL_10_BPS
                if tape_ok:
                    due_long = self.orders < (seq + 1 - PACER_WAIT_BARS) // PACE_EVERY
                    dip = n >= 2 and close <= closes[-2]
                    if dip or due_long or catchup:
                        order = self.buy(min(PACER_SIZE_UNITS, state.cash - 1))
                        if order is not None:
                            self.note_entry(state, "pacer", close, catchup=catchup)
                            return [order]
        return []


BOT = ScalpBot()

if __name__ == "__main__":
    makefun_bars.run(BOT.on_batch)
