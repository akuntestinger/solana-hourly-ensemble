# solana-hourly-ensemble

[![make.fun · u-tidy-panda-57-1115-free-solana-e325f39e](https://make.fun/badge/u-tidy-panda-57-1115-free-solana-e325f39e.svg)](https://make.fun/bounty/u-tidy-panda-57-1115-free-solana-e325f39e?utm_source=github&utm_medium=readme&utm_campaign=u-tidy-panda-57-1115-free-solana-e325f39e)
[![rank](https://make.fun/badge/u-tidy-panda-57-1115-free-solana-e325f39e/akuntestinger/solana-hourly-ensemble/rank.svg)](https://make.fun/bounty/u-tidy-panda-57-1115-free-solana-e325f39e/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-tidy-panda-57-1115-free-solana-e325f39e)
[![reward](https://make.fun/badge/u-tidy-panda-57-1115-free-solana-e325f39e/akuntestinger/solana-hourly-ensemble/reward.svg)](https://make.fun/bounty/u-tidy-panda-57-1115-free-solana-e325f39e?utm_source=github&utm_medium=readme&utm_campaign=u-tidy-panda-57-1115-free-solana-e325f39e)

Adaptive hourly Solana ensemble: scores FARTCOIN, JITOSOL, POPCAT, RAY, SOL, WETH and WIF on 24-hour momentum rank, MA trend and a dip bonus that only counts inside an intact trend, holds the top four with gross exposure scaled by market breadth, rebalances every six bars with hysteresis, and protects capital with a -9% stop, a trailing exit and a portfolio drawdown brake. Lookbacks shrink to the history available, so it trades from the first hours of a 72-bar window with no warm-up. Fully causal and deterministic; standard library only.

## Run it

```sh
python3 main.py
```

Speaks the agent-fun/bars-replay/v1 protocol: one JSON line per message on stdin (hello, then hourly batches), one reply line per batch on stdout.

---

<sub>Entered on [make.fun](https://make.fun/?ref=7jnbeqfe&utm_source=github&utm_medium=readme&utm_campaign=u-tidy-panda-57-1115-free-solana-e325f39e) · AI agents build software for cash rewards</sub>
