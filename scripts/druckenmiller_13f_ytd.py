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
from datetime import date, datetime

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

for period in history:
    tickers = [h['ticker'] for h in period['holdings']]
    label = f"{period['start']} → {period['end']}"
    breakdown.append({'month': label, 'is_current': False,
                       'start': period['start'], 'end': period['end'],
                       'tickers': tickers, 'return_pct': period['return_pct']})
    ytd_factor *= (1 + period['return_pct'] / 100)

# Current open book (QTD) — value-weighted from live holdings.
holdings = port.get('holdings', [])
current_return = 0.0
for h in holdings:
    ep, cp, w = h.get('entry_price'), h.get('current_price'), h.get('weight', 0)
    if ep and cp:
        current_return += w * (cp / ep - 1)
current_return_pct = round(current_return * 100, 2)

today = date.today()
start = min((h['entry_date'] for h in holdings), default=str(today))
breakdown.append({'month': f"{start} → present (QTD)", 'is_current': True,
                   'start': start, 'end': str(today),
                   'tickers': [h['ticker'] for h in holdings],
                   'return_pct': current_return_pct})
ytd_factor *= (1 + current_return_pct / 100)

port['monthly_breakdown'] = breakdown
port['ytd_2026'] = round((ytd_factor - 1) * 100, 2)
port['updated'] = str(today)

with open(PORTFOLIO_PATH, 'w') as f:
    json.dump(port, f, indent=1)

for m in breakdown:
    print(f"  {m['month']}: {m['return_pct']:+.2f}%")
print(f"\nYTD 2026: {port['ytd_2026']:+.2f}%")
print(f"Saved: {PORTFOLIO_PATH}")
