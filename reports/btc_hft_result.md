# BTC HFT Strategy Result

## Best Candidate
- config: `btc_hft_00034`
- est_apr_pct (stake 30%): `15.21%`
- trades/month: `23.18`
- OOS PF: `1.52`
- OOS DD: `5.12%`
- OOS win_rate: `42.47%`
- OOS expectancy (after roundtrip fee 0.10%): `0.1823%`

## Parameters
- adx_trend_min: `32`
- adx_range_max: `10`
- trend_sl_atr: `1.0`
- trend_rr: `3.0`
- trend_max_hold: `12`
- range_sl_atr: `0.8`
- range_max_hold: `6`
- bb_sigma: `1.8`
- rsi_low: `35`
- rsi_high: `65`
- session_start: `16`
- session_end: `24`
- vol_min: `0.9`
- vol_max: `2.0`

## Notes
- Fee assumption: taker one-way 0.05% (roundtrip 0.10%) included in expectancy.
- Dataset: BTC-USDT 15m on BingX.
