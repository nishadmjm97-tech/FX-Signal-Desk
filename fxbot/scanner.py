
"""Live scanner: analyse each pair in each view, alert only on graded setups, never twice for the same one."""
from __future__ import annotations

import json
import os
import time

import pandas as pd

from . import DEFAULT_SYMBOLS
from .analysis import analyze, format_text
from .config import load as load_config
from .data import load_frames
from .modes import MODES
from .news import fetch_news, upcoming_high
from .notify import send
from .workflow import evaluate

BAR_MIN = {"1m": 1, "5m": 5, "15m": 15, "30m": 30, "1h": 60, "4h": 240, "1d": 1440}
GRADE_RANK = {"A": 3, "B": 2, "C": 1, "D": 0}


def closed_only(df: pd.DataFrame, iv: str, now: pd.Timestamp) -> pd.DataFrame:
    """Drop the still-forming candle."""
    if df.index[-1] + pd.Timedelta(minutes=BAR_MIN[iv]) > now:
        return df.iloc[:-1]
    return df


def deliver_alert(message: str, notify: bool = True) -> None:
    """Send an alert and log how long the notification call takes."""
    started = time.perf_counter()

    if notify:
        send(message)
    else:
        print(message)

    print(
        f"[scan] notification call took {time.perf_counter() - started:.2f}s",
        flush=True,
    )


def scan(symbols=None, modes=None, notify=True, min_grade="B", state_path=".state/seen.json") -> list[dict]:
    scan_started = time.perf_counter()

    symbols = symbols or DEFAULT_SYMBOLS
    modes = modes or list(MODES)

    seen = set(json.load(open(state_path))) if os.path.exists(state_path) else set()
    fresh = []

    cfg = load_config()
    wf = cfg["workflow"]

    # One Yahoo download per timeframe for ALL pairs.
    need = (
        {MODES[m]["interval"] for m in modes}
        | {MODES[m]["htf"] for m in modes if MODES[m]["htf"]}
    )

    if "scalp" in modes:
        need |= (
            {wf["plan"], wf["setup"], wf["execute"]}
            | ({wf["precision"]} if wf["use_precision"] else set())
        )

    data_started = time.perf_counter()
    frames = load_frames(symbols, sorted(need))

    print(
        f"[scan] market data download took {time.perf_counter() - data_started:.2f}s",
        flush=True,
    )

    news_started = time.perf_counter()
    news = fetch_news()
    events = news["events"] if news.get("ok") else []

    print(
        f"[scan] news download took {time.perf_counter() - news_started:.2f}s",
        flush=True,
    )

    # Use the current time AFTER downloads.
    now = pd.Timestamp.now(tz="UTC")

    print(f"[scan] analysing candles at {now.isoformat()}", flush=True)

    for sym in symbols:
        for mode in modes:
            m = MODES[mode]

            if mode == "scalp":
                try:
                    fr = {
                        tf: closed_only(d, tf, now)
                        for tf, d in frames.get(sym, {}).items()
                        if d is not None and not d.empty
                    }

                    r = evaluate(sym, fr, cfg, events, now)

                except Exception as e:
                    print(f"[scan] {sym} workflow: {e}", flush=True)
                    continue

                sg = r["signal"]

                if not sg:
                    continue

                key = f"{sym}|workflow|{sg['strategy_key']}|{sg['direction']}|{sg['entry_zone']}"

                if key in seen:
                    continue

                seen.add(key)
                fresh.append(r)

                deliver_alert(format_workflow(r), notify)
                continue

            try:
                df = frames.get(sym, {}).get(m["interval"])

                if df is None or df.empty:
                    continue

                df = closed_only(df, m["interval"], now)

                htf = None

                if m["htf"]:
                    htf = frames.get(sym, {}).get(m["htf"])
                    htf = (
                        closed_only(htf, m["htf"], now)
                        if htf is not None and not htf.empty
                        else None
                    )

                an = analyze(sym, mode, df, htf, m["htf_name"])

            except Exception as e:
                print(f"[scan] {sym} {mode}: {e}", flush=True)
                continue

            s = an["signal"]

            if not s or GRADE_RANK[s["grade"]] < GRADE_RANK[min_grade]:
                continue

            key = f"{sym}|{mode}|{s['strategy']}|{s['side']}|{s['time']}"

            if key in seen:
                continue

            seen.add(key)
            fresh.append(an)

            message = format_text(an)
            warn = upcoming_high(events, sym, now)

            if warn:
                message += "\n" + warn

            deliver_alert(message, notify)

    os.makedirs(os.path.dirname(state_path) or ".", exist_ok=True)

    with open(state_path, "w") as f:
        json.dump(sorted(seen)[-500:], f)

    total = time.perf_counter() - scan_started

    if not fresh:
        print(
            f"[scan] {now:%Y-%m-%d %H:%M} UTC - checked {len(symbols)} pairs, no new graded setups",
            flush=True,
        )

    print(f"[scan] total execution time: {total:.2f}s", flush=True)

    return fresh


def format_workflow(r: dict) -> str:
    """Telegram card for a final BUY / SELL from the multi-timeframe workflow."""
    from .alerts import from_workflow
    return from_workflow(r)
