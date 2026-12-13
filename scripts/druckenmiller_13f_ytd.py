#!/usr/bin/env python3
"""
Druckenmiller 13F Tracker — YTD / quarterly breakdown updater.

Unlike the monthly-rebalanced strategies, this book only turns over on
each 13F filing (~4x/year), so "monthly_breakdown" here holds one entry
per *holding period*, not per calendar month. Jan-Jul 2026 stay as the
static backtest-sourced figures seeded when the tracker launched (no
per-ticker detail survives from before the live tracker started); from
Aug 2026 onward each entry is a real, value-weighted realized return
computed from druckenmiller-13f-picks-history.json (closed periods,
archived by druckenmiller_13f_signal.py on each rollover) plus the
currently open book (QTD, from druckenmiller-13f-portfolio.json).

Run after druckenmiller_13f_signal.py:
  python3 scripts/druckenmiller_13f_ytd.py
"""
import json, os
from datetime import date, datetime, timedelta

import pandas as pd
import yfinance as yf
from split_adjust import split_adjusted_entry

SITE           = os.path.join(os.path.dirname(__file__), '..')
PORTFOLIO_PATH = os.path.join(SITE, 'druckenmiller-13f-portfolio.json')
HISTORY_PATH   = os.path.join(SITE, 'druckenmiller-13f-picks-history.json')

with open(PORTFOLIO_PATH) as f:
    port = json.load(f)

# Refresh live prices for the currently open book.
for h in port.get('holdings', []):
    try:
        cp = yf.Ticker(h['ticker']).fast_info.last_price
    except Exception:
        cp = None
    if cp:
        h['current_price'] = round(cp, 2)
    if h.get('entry_price'):
        ep = split_adjusted_entry(yf.Ticker(h['ticker']), h)
        h['entry_price'] = round(ep, 2)
    if h.get('entry_price') and h.get('current_price'):
        h['return_pct'] = round((h['current_price'] / h['entry_price'] - 1) * 100, 2)

try:
    with open(HISTORY_PATH) as f:
        history = json.load(f)
except (FileNotFoundError, json.JSONDecodeError):
    history = []

# Static, pre-live-tracker months (Jan-Jul 2026) — keep exactly as seeded,
# no per-ticker detail exists for this stretch.
def _is_static_backtest_month(m):
    # Static entries are labeled "Jan 2026" etc; live/history entries use the
    # "start -> end" date-range label — re-running this script must not treat
    # a previous run's own output as more static backtest months to keep.
    try:
        return datetime.strptime(m['month'], '%b %Y') < datetime(2026, 8, 1)
    except ValueError:
        return False

static_months = [m for m in port.get('monthly_breakdown', []) if _is_static_backtest_month(m)]

breakdown = list(static_months)
ytd_factor = 1.0
for m in static_months:
    ytd_factor *= (1 + m['return_pct'] / 100)

# ── Live periods (Aug 2026 onward): real, month-by-month ─────────────────────
# The book only turns over on 13F filings (~quarterly), so a single holding
# period can span several calendar months — and the month it rolls in (e.g.
# Nov 2026: old book through the 17th, new book from the 17th) holds two
# different sets of tickers. Split each period into per-calendar-month legs
# so the table reads the same "Nov 2026: +x%" way every other strategy page
# does, instead of exposing the raw rebalance date ranges.
today = date.today()
holdings = port.get('holdings', [])

legs = []  # (start_date, end_date, [(ticker, weight, start_price)], known_end_price_by_ticker)
for period in history:
    legs.append((
        datetime.strptime(period['start'], '%Y-%m-%d').date(),
        datetime.strptime(period['end'], '%Y-%m-%d').date(),
        [(h['ticker'], h['weight'], h['entry_price']) for h in period['holdings']],
        {h['ticker']: h['exit_price'] for h in period['holdings']},
    ))
if holdings:
    open_start = min(datetime.strptime(h['entry_date'], '%Y-%m-%d').date() for h in holdings)
    legs.append((
        open_start, today,
        [(h['ticker'], h['weight'], h['entry_price']) for h in holdings if h.get('entry_price')],
        {h['ticker']: h['current_price'] for h in holdings if h.get('current_price')},
    ))

all_tickers = sorted({tk for leg in legs for tk, _, _ in leg[2]})
price_hist = {}
if all_tickers and legs:
    dl = yf.download(all_tickers, start=min(l[0] for l in legs).isoformat(),
                      end=(today + timedelta(days=1)).isoformat(), progress=False, auto_adjust=True)
    closes = dl['Close'] if isinstance(dl.columns, pd.MultiIndex) else dl
    for tk in all_tickers:
        col = closes[tk] if tk in getattr(closes, 'columns', [tk]) else closes
        price_hist[tk] = col.dropna()

def price_on_or_before(ticker, d):
    col = price_hist.get(ticker)
    if col is None or col.empty:
        return None
    valid = col[col.index <= pd.Timestamp(d)]
    return float(valid.iloc[-1]) if not valid.empty else None

def month_bounds(start, end):
    """Successive (leg_start, leg_end) pairs, one per calendar month touched."""
    bounds, cur = [], start
    while cur <= end:
        last_day = (date(cur.year + (cur.month == 12), cur.month % 12 + 1, 1) - timedelta(days=1))
        bounds.append((cur, min(last_day, end)))
        cur = last_day + timedelta(days=1)
    return bounds

monthly = {}  # 'YYYY-MM' -> list of weighted sub-returns (chained within the month)
for start, end, weighted_entries, known_end_prices in legs:
    carry_price = {tk: ep for tk, _, ep in weighted_entries}
    for sub_start, sub_end in month_bounds(start, end):
        ret = 0.0
        for tk, w, _ in weighted_entries:
            p0 = carry_price.get(tk)
            is_leg_end = sub_end == end
            p1 = known_end_prices.get(tk) if is_leg_end else price_on_or_before(tk, sub_end)
            if p1 is None:
                p1 = price_on_or_before(tk, sub_end)
            if p0 and p1:
                ret += w * (p1 / p0 - 1)
                carry_price[tk] = p1
        key = sub_end.strftime('%Y-%m')
        monthly.setdefault(key, []).append(ret)

tickers_by_month = {}
for start, end, weighted_entries, _ in legs:
    for sub_start, sub_end in month_bounds(start, end):
        tickers_by_month.setdefault(sub_end.strftime('%Y-%m'), set()).update(tk for tk, _, _ in weighted_entries)

for ym in sorted(monthly):
    factor = 1.0
    for r in monthly[ym]:
        factor *= (1 + r)
    month_return_pct = round((factor - 1) * 100, 2)
    is_current = ym == today.strftime('%Y-%m')
    label = datetime.strptime(ym, '%Y-%m').strftime('%b %Y') + (' (QTD)' if is_current else '')
    breakdown.append({'month': label, 'is_current': is_current,
                       'tickers': sorted(tickers_by_month.get(ym, [])),
                       'return_pct': month_return_pct})
    ytd_factor *= factor

port['monthly_breakdown'] = breakdown
port['ytd_2026'] = round((ytd_factor - 1) * 100, 2)
port['updated'] = str(today)

with open(PORTFOLIO_PATH, 'w') as f:
    json.dump(port, f, indent=1)

for m in breakdown:
    print(f"  {m['month']}: {m['return_pct']:+.2f}%")
print(f"\nYTD 2026: {port['ytd_2026']:+.2f}%")
print(f"Saved: {PORTFOLIO_PATH}")
