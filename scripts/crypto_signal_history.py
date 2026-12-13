#!/usr/bin/env python3
"""
BTC / ETH live-signal pages — yearly + current-year-monthly return history.

Replicates each page's exact client-side rule day by day over full price
history (CoinMetrics, 2016-present) to produce real, no-lookahead
strategy returns:
  BTC (btc.html):  RSI(14) > 54  &  price > MA(155)  &  20d ann. vol < 100%
  ETH (eth.html):  RSI(14) > 52  &  price > MA(30)

Signal on day t (using data through day t's close) governs the t -> t+1
return. Output: crypto-signal-history.json, consumed by both pages.
"""
import json, os, urllib.request, ssl
from datetime import datetime, timezone

ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE

SITE = os.path.join(os.path.dirname(__file__), '..')
OUT_PATH = os.path.join(SITE, 'crypto-signal-history.json')


def fetch_coinmetrics(asset):
    url = (f'https://community-api.coinmetrics.io/v4/timeseries/asset-metrics'
           f'?assets={asset}&metrics=PriceUSD&frequency=1d&start_time=2016-01-01&page_size=10000')
    data = json.loads(urllib.request.urlopen(url, context=ctx, timeout=30).read())
    rows = [(d['time'][:10], float(d['PriceUSD'])) for d in data['data'] if d.get('PriceUSD')]
    return rows


def fetch_coingecko(coin_id):
    url = f'https://api.coingecko.com/api/v3/coins/{coin_id}/market_chart?vs_currency=usd&days=max&interval=daily'
    data = json.loads(urllib.request.urlopen(url, context=ctx, timeout=30).read())
    rows = [(datetime.fromtimestamp(p[0]/1000, tz=timezone.utc).strftime('%Y-%m-%d'), p[1]) for p in data['prices']]
    return rows


def load_prices(asset, coingecko_id):
    try:
        rows = fetch_coinmetrics(asset)
        if len(rows) > 365 * 2:
            return rows
    except Exception as e:
        print(f'  CoinMetrics failed for {asset}: {e}')
    return fetch_coingecko(coingecko_id)


def rsi14(closes, i):
    gains = losses = 0.0
    for k in range(i - 13, i + 1):
        diff = closes[k] - closes[k - 1]
        if diff > 0: gains += diff
        else: losses -= diff
    avg_gain, avg_loss = gains / 14, losses / 14
    rs = 100 if avg_loss == 0 else avg_gain / avg_loss
    return 100 - 100 / (1 + rs)


def daily_returns_btc(dates, closes):
    n = len(closes)
    out = []
    for i in range(155, n - 1):
        ma155 = sum(closes[i-154:i+1]) / 155
        rsi = rsi14(closes, i)
        rets20 = [closes[k]/closes[k-1] - 1 for k in range(i-19, i+1)]
        mean = sum(rets20) / 20
        var = sum((r - mean)**2 for r in rets20) / 19
        vol = (var ** 0.5) * (365 ** 0.5) * 100
        invested = rsi > 54 and closes[i] > ma155 and vol < 100
        bh_ret = closes[i+1] / closes[i] - 1
        day_ret = bh_ret if invested else 0.0
        out.append((dates[i+1], day_ret, bh_ret))
    return out


def daily_returns_eth(dates, closes):
    n = len(closes)
    out = []
    for i in range(30, n - 1):
        ma30 = sum(closes[i-29:i+1]) / 30
        rsi = rsi14(closes, i)
        invested = rsi > 52 and closes[i] > ma30
        bh_ret = closes[i+1] / closes[i] - 1
        day_ret = bh_ret if invested else 0.0
        out.append((dates[i+1], day_ret, bh_ret))
    return out


def _chain(rows):
    factor = 1.0
    for r in rows:
        factor *= (1 + r)
    return factor


def summarize(daily):
    """[(date_str, strat_ret, bh_ret), ...] -> {yearly, monthly_current_year, ytd, ytd_bh}"""
    this_year = datetime.now(timezone.utc).year
    by_year = {}
    for d, r, bh in daily:
        y = int(d[:4])
        by_year.setdefault(y, []).append((d, r, bh))

    yearly = []
    for y in sorted(by_year):
        if y == this_year:
            continue
        rows = by_year[y]
        strat_pct = round((_chain(r for _, r, _ in rows) - 1) * 100, 2)
        bh_pct = round((_chain(bh for _, _, bh in rows) - 1) * 100, 2)
        yearly.append({'year': y, 'return_pct': strat_pct, 'bh_pct': bh_pct})

    monthly_current = []
    ytd_factor = ytd_bh_factor = 1.0
    cur_rows = by_year.get(this_year, [])
    by_month = {}
    for d, r, bh in cur_rows:
        by_month.setdefault(d[:7], []).append((r, bh))
    for ym in sorted(by_month):
        rows = by_month[ym]
        strat_factor = _chain(r for r, _ in rows)
        bh_factor = _chain(bh for _, bh in rows)
        ytd_factor *= strat_factor
        ytd_bh_factor *= bh_factor
        label = datetime.strptime(ym, '%Y-%m').strftime('%b %Y')
        monthly_current.append({'month': label, 'return_pct': round((strat_factor - 1) * 100, 2),
                                 'bh_pct': round((bh_factor - 1) * 100, 2)})

    return {'yearly': yearly, 'monthly_current_year': monthly_current,
            'ytd_2026': round((ytd_factor - 1) * 100, 2),
            'ytd_2026_bh': round((ytd_bh_factor - 1) * 100, 2)}


def main():
    out = {'updated': datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}
    for key, asset, coingecko_id, fn in [
        ('btc', 'btc', 'bitcoin', daily_returns_btc),
        ('eth', 'eth', 'ethereum', daily_returns_eth),
    ]:
        print(f'Fetching {key}...')
        rows = load_prices(asset, coingecko_id)
        rows.sort(key=lambda x: x[0])
        dates = [r[0] for r in rows]
        closes = [r[1] for r in rows]
        daily = fn(dates, closes)
        summary = summarize(daily)
        out[key] = summary
        print(f'  {key}: {len(summary["yearly"])} full years, '
              f'{len(summary["monthly_current_year"])} months this year, '
              f'YTD {summary["ytd_2026"]:+.2f}%')

    with open(OUT_PATH, 'w') as f:
        json.dump(out, f, indent=1)
    print(f'Saved: {OUT_PATH}')


if __name__ == '__main__':
    main()
