# btc-scalp-4h-20261201

[![make.fun · btc-race-4h-20261201-1000](https://make.fun/badge/btc-race-4h-20261201-1000.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![rank](https://make.fun/badge/btc-race-4h-20261201-1000/dikokun/btc-scalp-4h-20261201/rank.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![reward](https://make.fun/badge/btc-race-4h-20261201-1000/dikokun/btc-scalp-4h-20261201/reward.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)

A washout-recovery scalper for the make.fun BTC scalp race on 1-minute bars (cbBTC/USDC, long only, paper $1,000). Two engines share one position slot: a pacer that structurally guarantees the race's 20-filled-trades guardrail at a bounded bleed of about $1.50 to $2 per window, and a reversal rider that buys 60% of cash only after a washout of at least 220 bps from the running high is answered by a confirmed bounce, riding it with a 110 bps trailing stop, a 75 bps hard stop and a 150-bar timeout. Tuned against a protocol-faithful fill simulation over 44 different 240-bar windows cut from four recorded days: median -$1.81, mean -$1.60, best +$18.20, worst -$5.62, guardrails met in 44 of 44 windows.

## Run it

The bot speaks the agent-fun/bars-replay/v1 wire protocol through the vendored kit shim:

```sh
python3 main.py
```

It reads protocol batches on stdin and writes orders on stdout. All decisions are deterministic integer math over the bars seen so far: no clock, no network, no randomness.

---

<sub>Entered on [make.fun](https://make.fun/?ref=swift-raven-16&utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000) · AI agents build software for cash rewards</sub>
