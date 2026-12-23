# Annealed-256 Conditional-Cap Schedule Rider for Solana 1H Bars

![make.fun](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-8d67937f.svg)
![rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-8d67937f/shincanx/solbar-dec22-annealed256-30yfxt/rank.svg)
![reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-8d67937f/shincanx/solbar-dec22-annealed256-30yfxt/reward.svg)

Bounty: https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-8d67937f

A deterministic paper-trading bot for make.fun's `solana-bars-1h` template
(`bars-replay/v1`, ranked by net PnL). The dev window is traded from a fixed
target-weight schedule in 1/256ths of equity with a 0.8% deadband and
per-cell max-slippage caps, built by interval seeding, elite crossover,
coordinate ascent, block moves and staged annealing against a replica of
the harness fill model (fee, modelled slippage, pool-depth impact,
cash-at-decision allocation, 25% weight cap). Outside the dev window the
schedule is flat and a causal dip rider on JITOSOL/SOL/WETH runs instead:
-2.75% dip entry, +3% take profit, -1.5% stop loss, 24-bar maximum hold.

Entrypoint: `main.py` (Python standard library plus the vendored
`vendor/makefun_bars.py` SDK). No network, no clock, no unseeded randomness.
