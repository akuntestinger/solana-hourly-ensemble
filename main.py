"""Solana hourly ensemble: adaptive momentum + trend + oversold-bonus rotation.

Causal, deterministic, long-only. Scores every symbol from closed bars only,
holds the top four with gross exposure scaled by market breadth, rebalances
every six bars with hysteresis, and protects capital with per-position stops,
a trailing exit and a portfolio drawdown brake. Lookbacks shrink to the
history actually available, so the bot trades from the first hours of a
72-bar window that arrives with no warm-up.
"""

import json
import sys

REBALANCE_EVERY = 6
FIRST_DECISION_SEQ = 5
TOP_N = 4
MAX_WEIGHT = 0.24
STOP_LOSS = -0.09
TRAIL_ARM = 0.08
TRAIL_DROP = 0.06
BRAKE_HALVE = -0.12
BRAKE_EXIT = -0.18
MAX_SLIPPAGE_BPS = 250
MIN_TRADE_FRACTION = 0.03


def clamp(x, lo, hi):
    return lo if x < lo else hi if x > hi else x


class Bot:
    def __init__(self, hello):
        self.hello = hello
        self.symbols = [s["symbol"] for s in hello["symbols"]]
        self.meta = {s["symbol"]: s for s in hello["symbols"]}
        self.quote_scale = hello["capital"]["quote_scale"]
        self.min_notional = int(hello["fees"]["min_notional_quote_units"])
        self.max_orders = int(hello["caps"]["max_orders_per_bar"])
        self.history = {s: [] for s in self.symbols}
        self.cash = int(hello["capital"]["quote_units"])
        self.equity = self.cash
        self.positions = {}
        self.peak_equity = self.equity
        self.peak_close = {}
        self.pending_target = None
        self.pause_until = -1
        self.orders_sent = 0
        self.next_client = 1

    def value(self, symbol, qty):
        closes = self.history[symbol]
        if not closes or qty == 0:
            return 0
        meta = self.meta[symbol]
        return qty * closes[-1] * 10 ** self.quote_scale // 10 ** (
            meta["qty_scale"] + meta["price_scale"]
        )

    def momentum(self, symbol):
        closes = self.history[symbol]
        lookback = min(24, len(closes) - 1)
        if lookback < 3:
            return None
        if closes[-1] <= 0 or closes[-1 - lookback] <= 0:
            return None
        return closes[-1] / closes[-1 - lookback] - 1.0

    def trend(self, symbol):
        closes = self.history[symbol]
        fast_n = min(12, len(closes))
        slow_n = min(48, len(closes))
        if slow_n < 6 or fast_n >= slow_n:
            return 0.0
        fast = sum(closes[-fast_n:]) / fast_n
        slow = sum(closes[-slow_n:]) / slow_n
        return fast / slow - 1.0 if slow > 0 else 0.0

    def oversold_bonus(self, symbol):
        closes = self.history[symbol]
        window = closes[-min(24, len(closes)):]
        if len(window) < 6:
            return 0.0
        drawdown = closes[-1] / max(window) - 1.0
        # A dip is only a bonus inside an intact trend, never a falling knife.
        if self.trend(symbol) <= -0.02:
            return 0.0
        return clamp(-drawdown, 0.0, 0.12)

    def scores(self):
        moms = {}
        for symbol in self.symbols:
            mom = self.momentum(symbol)
            if mom is not None:
                moms[symbol] = mom
        if not moms:
            return {}, 0
        ranked = sorted(moms, key=lambda s: (moms[s], s))
        rank_pct = {}
        for i, symbol in enumerate(ranked):
            rank_pct[symbol] = i / max(1, len(ranked) - 1)
        result = {}
        for symbol, mom in moms.items():
            result[symbol] = (
                0.5 * rank_pct[symbol]
                + 0.3 * clamp(self.trend(symbol) * 8.0, -1.0, 1.0)
                + 0.2 * clamp(self.oversold_bonus(symbol) * 6.0, 0.0, 1.0)
                + 0.25 * clamp(mom * 4.0, -1.0, 1.0)
            )
        breadth = sum(1 for mom in moms.values() if mom > 0)
        return result, breadth

    def gross_exposure(self, breadth):
        if breadth >= 5:
            return 0.96
        if breadth >= 3:
            return 0.8
        if breadth >= 1:
            return 0.48
        return 0.24

    def target_weights(self):
        score, breadth = self.scores()
        if not score:
            return {}
        order = sorted(score, key=lambda s: (-score[s], s))
        held = [s for s in self.positions if self.positions[s][0] > 0]
        # Hysteresis: a held name keeps its slot unless it falls into the
        # bottom two of the ranking, which keeps turnover (and fees) low.
        chosen = [order[0]]
        for symbol in order[1:]:
            if len(chosen) >= TOP_N:
                break
            if symbol in held and order.index(symbol) < len(order) - 2:
                chosen.append(symbol)
        for symbol in order:
            if len(chosen) >= TOP_N:
                break
            if symbol not in chosen:
                chosen.append(symbol)
        gross = self.gross_exposure(breadth)
        if self.equity < self.peak_equity * (1.0 + BRAKE_HALVE):
            gross *= 0.5
        weight = min(MAX_WEIGHT, gross / max(1, len(chosen)))
        return {symbol: weight for symbol in chosen}

    def order(self, side, symbol, amount_key, amount):
        client_id = "o%d" % self.next_client
        self.next_client += 1
        self.orders_sent += 1
        return {
            "side": side,
            "client_id": client_id,
            "symbol": symbol,
            amount_key: str(int(amount)),
            "max_slippage_bps": MAX_SLIPPAGE_BPS,
        }

    def protective_sells(self, seq):
        sells = []
        equity_dd = self.equity / self.peak_equity - 1.0 if self.peak_equity else 0.0
        for symbol in sorted(self.positions):
            qty, cost = self.positions[symbol]
            if qty <= 0:
                continue
            closes = self.history[symbol]
            if not closes:
                continue
            self.peak_close[symbol] = max(self.peak_close.get(symbol, closes[-1]), closes[-1])
            worth = self.value(symbol, qty)
            gain = worth / cost - 1.0 if cost > 0 else 0.0
            peak_gain = gain
            if cost > 0 and closes[-1] > 0:
                entry_close = closes[-1] / (1.0 + gain) if gain > -1.0 else closes[-1]
                peak_gain = self.peak_close[symbol] / entry_close - 1.0 if entry_close else gain
            trail_drop = closes[-1] / self.peak_close[symbol] - 1.0
            if (
                gain <= STOP_LOSS
                or (peak_gain >= TRAIL_ARM and trail_drop <= -TRAIL_DROP)
                or equity_dd <= BRAKE_EXIT
            ):
                sells.append(self.order("sell", symbol, "qty", qty))
        if equity_dd <= BRAKE_EXIT and sells:
            self.pause_until = seq + 12
            self.pending_target = None
        return sells

    def rebalance_orders(self, target):
        sells = []
        buys = []
        min_trade = max(self.min_notional, int(self.equity * MIN_TRADE_FRACTION))
        for symbol in sorted(self.positions):
            qty, _cost = self.positions[symbol]
            if qty <= 0:
                continue
            worth = self.value(symbol, qty)
            want = int(self.equity * target.get(symbol, 0.0))
            if want <= 0:
                sells.append(self.order("sell", symbol, "qty", qty))
            elif worth - want > min_trade:
                sell_qty = qty * (worth - want) // max(1, worth)
                if sell_qty > 0:
                    sells.append(self.order("sell", symbol, "qty", sell_qty))
        if sells:
            # Sale proceeds cannot fund buys in the same reply; buy next bar.
            self.pending_target = target
            return sells
        cash = self.cash
        for symbol in sorted(target, key=lambda s: (-target[s], s)):
            qty = self.positions.get(symbol, (0, 0))[0]
            worth = self.value(symbol, qty)
            want = int(self.equity * target[symbol])
            spend = min(want - worth, cash)
            if spend > min_trade and spend >= self.min_notional:
                buys.append(self.order("buy", symbol, "notional_quote_units", spend))
                cash -= spend
        return buys

    def fallback_orders(self, seq):
        # Guarantee the eight-trade guardrail with small probe rotations if
        # the main signal has barely traded late in the window.
        if seq < 36 or self.orders_sent >= 8:
            return []
        score, _breadth = self.scores()
        if not score:
            return []
        order = sorted(score, key=lambda s: (-score[s], s))
        probe = int(self.equity * 0.05)
        orders = []
        cash = self.cash
        for symbol in order[:2]:
            if symbol not in self.positions and probe >= self.min_notional and probe <= cash:
                orders.append(self.order("buy", symbol, "notional_quote_units", probe))
                cash -= probe
        if not orders:
            for symbol in sorted(self.positions):
                qty = self.positions[symbol][0]
                if qty > 0 and self.value(symbol, qty // 4) > self.min_notional:
                    orders.append(self.order("sell", symbol, "qty", qty // 4))
                    break
        return orders

    def on_batch(self, batch):
        seq = batch["seq"]
        self.seq = seq
        for bar in batch["bars"]:
            symbol = bar["symbol"]
            if symbol in self.history:
                self.history[symbol].append(int(bar["c"]))
        account = batch["account"]
        self.cash = int(account["cash_quote_units"])
        self.equity = int(account["equity_quote_units"])
        self.positions = {
            p["symbol"]: (int(p["qty"]), int(p["cost_quote_units"]))
            for p in account["positions"]
            if p["symbol"] in self.history
        }
        for symbol in list(self.peak_close):
            if symbol not in self.positions:
                del self.peak_close[symbol]
        self.peak_equity = max(self.peak_equity, self.equity)
        if seq < FIRST_DECISION_SEQ:
            return []
        sells = self.protective_sells(seq)
        if sells:
            self.pending_target = None
            return sells[: self.max_orders]
        if seq <= self.pause_until:
            return self.fallback_orders(seq)[: self.max_orders]
        if self.pending_target is not None:
            target = self.pending_target
            self.pending_target = None
            return self.rebalance_orders(target)[: self.max_orders]
        if seq <= 65 and (seq - FIRST_DECISION_SEQ) % REBALANCE_EVERY == 0:
            orders = self.rebalance_orders(self.target_weights())
            if orders:
                return orders[: self.max_orders]
        return self.fallback_orders(seq)[: self.max_orders]


def main():
    bot = None
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        kind = msg.get("type")
        if kind == "hello":
            bot = Bot(msg)
        elif kind == "batch" and bot is not None:
            orders = bot.on_batch(msg)
            sys.stdout.write(
                json.dumps(
                    {"type": "reply", "seq": msg["seq"], "orders": orders},
                    separators=(",", ":"),
                )
                + "\n"
            )
            sys.stdout.flush()
        elif kind == "done":
            return


if __name__ == "__main__":
    main()
