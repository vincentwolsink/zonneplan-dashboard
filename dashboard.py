#!/usr/bin/env python3
"""Zonneplan monthly energy dashboard.

  python3 dashboard.py login you@example.com   # emails you a code
  python3 dashboard.py otp 123456               # finish login
  python3 dashboard.py build                    # fetch data + write dashboard.html
  python3 dashboard.py probe                    # dump raw API responses (debug)
"""

from __future__ import annotations

import json
import os
import sys
import time
import webbrowser
from datetime import date, datetime
from pathlib import Path

import settlement
import zonneplan_api as zp

HERE = Path(__file__).resolve().parent
CMD = os.environ.get("DASHBOARD_CMD", "python3 dashboard.py")
OUTPUT = Path(os.environ.get("DASHBOARD_OUTPUT", HERE / "dashboard.html"))

# Fixed costs in € per year incl. VAT (used when your own annual settlement is not available or for future years)
TAX_REDUCTION = {2025: 635.19, 2026: 628.96, 2027: 628.69}   # 2027: proposal in Belastingplan 2027
ZONNEPLAN_SUPPLY = 75.00                                         # per product (€ 6,25 per month)
TYPICAL_GRID = {2026: {"e": 478.04, "g": 266.62}}                # Liander, 3x25A and G4/G6 500-4000 m3; national average is similar
# known grid tariff changes per operator: year -> (electricity factor, gas factor) vs the previous year
GRID_CHANGES = {"Liander": {2027: (582.448 / 478.04, 296.35 / 266.62)}}


def fixed_costs(c: zp.Client, today: date) -> dict:
    """Fixed costs per year (€/year incl. VAT) with a source note per value."""
    try:
        own = settlement.latest(c)
    except Exception as e:  # the estimate still works with typical values
        print(f"Could not read annual settlement: {e}")
        own = None
    years = {}
    if own and own.get("daily"):
        base_year = int((own.get("period_start") or str(today.year))[:4])
        d = own["daily"]
        src = f"{own.get('invoice', 'jaarafrekening')}"
        base = {
            "e_supply": d.get("e_supply", ZONNEPLAN_SUPPLY / 365) * 365,
            "e_grid": d.get("e_grid", 0) * 365,
            "e_taxred": d.get("e_taxred", 0) * 365,
            "g_supply": d.get("g_supply", ZONNEPLAN_SUPPLY / 365) * 365 if "g_grid" in d else 0,
            "g_grid": d.get("g_grid", 0) * 365,
        }
        operator = own.get("operator")
    else:
        base_year = min(TYPICAL_GRID)
        src = "gemiddeld tarief"
        base = {"e_supply": ZONNEPLAN_SUPPLY, "e_grid": TYPICAL_GRID[base_year]["e"], "e_taxred": TAX_REDUCTION[base_year],
                "g_supply": ZONNEPLAN_SUPPLY, "g_grid": TYPICAL_GRID[base_year]["g"]}
        operator = None
    for y in range(base_year, today.year + 2):
        v = dict(base)
        notes = {k: (src if y == base_year else f"{src}, nog niet bekend voor {y}") for k in v}
        if y > base_year:
            ef = gf = 1.0
            changes = GRID_CHANGES.get(operator or "", {})
            for yy in range(base_year + 1, y + 1):
                if yy in changes:
                    ef *= changes[yy][0]
                    gf *= changes[yy][1]
            if (operator or "") in GRID_CHANGES and y in GRID_CHANGES[operator]:
                notes["e_grid"] = notes["g_grid"] = f"{src}, met tariefwijziging {operator} {y}"
            v["e_grid"] *= ef
            v["g_grid"] *= gf
            if y in TAX_REDUCTION:
                v["e_taxred"] = TAX_REDUCTION[y]
                notes["e_taxred"] = "Rijksoverheid" + (" (voorstel)" if y == 2027 else "")
        years[str(y)] = {"values": {k: round(x, 2) for k, x in v.items()}, "notes": notes}
    return {"operator": operator, "source": src, "years": years}
CACHE = zp.STATE_DIR / "cache"
MONEY = 1e-7  # API amounts are in units of 1e-7 euro
SOURCES = {"electricity": "/electricity-delivered", "gas": "/gas"}


def _months(start: date, end: date):
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        yield date(y, m, 1)
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def _month_meta(c: zp.Client, conn: str, kind: str, month: date) -> dict | None:
    """Summary block of the month: usage, costs and average prices."""
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / f"{kind}-{month:%Y-%m}.json"
    if f.exists():
        return json.loads(f.read_text())
    data = c.get(f"connections/{conn}{SOURCES[kind]}/charts/days?date={month}")
    time.sleep(0.3)  # be gentle with the rate limit
    groups = data.get("measurement_groups") or []
    if not groups:
        return None
    meta = groups[0].get("meta") or {}
    if not groups[0].get("mutable", True):  # month is final: cache it
        f.write_text(json.dumps(meta))
    return meta


NL_MONTHS = {m: i + 1 for i, m in enumerate(
    "januari februari maart april mei juni juli augustus september oktober november december".split())}


def _invoices(c: zp.Client) -> list[dict]:
    """Invoices reduced to what the dashboard needs (no ids, no document links)."""
    out = []
    for inv in c.invoices():
        desc = inv.get("description") or ""
        words = desc.lower().split()
        kind, period = "other", None
        if words[:1] == ["voorschot"] and len(words) >= 3 and words[1] in NL_MONTHS:
            kind, period = "advance", f"{int(words[2]):04d}-{NL_MONTHS[words[1]]:02d}"
        elif "jaarafrekening" in words:
            kind = "settlement"
        out.append({
            "description": desc,
            "kind": kind,
            "period": period,
            "amount": _num((inv.get("amount") or {}).get("amount")) * MONEY,
            "date": inv.get("invoiced_at"),
            "status": inv.get("status"),
        })
    return sorted(out, key=lambda i: i["date"] or "")


def _num(v) -> float:
    return float(v) if v not in (None, "") else 0.0


def collect() -> dict:
    c = zp.Client()
    conn, contracts = c.p1_connection()
    meta = contracts["p1_installation"]["meta"]
    today = date.today()
    out: dict = {"generated": datetime.now().isoformat(timespec="minutes"), "months": []}
    starts = {
        k: datetime.fromisoformat(meta[f"{k}_first_measured_at"][:10]).date()
        for k in ("electricity", "gas")
        if meta.get(f"{k}_first_measured_at")
    }
    if not starts:
        raise SystemExit("No measurements found on the P1 meter yet.")
    out["contracts"] = {}
    for kind, ct in c.supply_contracts().items():
        start = datetime.fromisoformat(ct["start_date"].replace("Z", "+00:00")).astimezone(zp.AMS).date()
        out["contracts"][kind] = {
            "label": ct.get("label"),
            "start": start.isoformat(),
            "deposit": _num(ct["meta"].get("monthly_advanced_deposit_amount")) * MONEY,
            "deposit_type": ct["meta"].get("deposit_type"),
        }
    try:
        out["invoices"] = _invoices(c)
    except zp.ApiError as e:
        print(f"Could not fetch invoices: {e}")
        out["invoices"] = []
    out["fixed"] = fixed_costs(c, today)
    for month in _months(min(starts.values()), today):
        row = {"month": f"{month:%Y-%m}", "partial": month.year == today.year and month.month == today.month}
        if "electricity" in starts and month >= starts["electricity"].replace(day=1):
            e = _month_meta(c, conn, "electricity", month)
            if e:
                row["e_kwh"] = _num(e.get("energy_delivered_sum")) / 1000
                row["e_feedin_kwh"] = abs(_num(e.get("energy_produced_sum"))) / 1000
                row["e_cost"] = _num(e.get("delivery_costs_incl_tax")) * MONEY
                row["e_feedin_value"] = _num(e.get("production_costs_incl_tax")) * MONEY
                row["e_price"] = _num(e.get("delivery_price_per_unit_incl_tax")) * MONEY
                row["e_price_ex"] = _num(e.get("delivery_price_per_unit_excl_tax")) * MONEY
        if "gas" in starts and month >= starts["gas"].replace(day=1):
            g = _month_meta(c, conn, "gas", month)
            if g:
                row["g_m3"] = _num(g.get("energy_delivered_sum")) / 1000
                row["g_cost"] = _num(g.get("delivery_costs_incl_tax")) * MONEY
                row["g_price"] = _num(g.get("delivery_price_per_unit_incl_tax")) * MONEY
                row["g_price_ex"] = _num(g.get("delivery_price_per_unit_excl_tax")) * MONEY
        out["months"].append(row)
        print(f"  {row['month']}", end="\r", flush=True)
    return out


def cmd_build(open_browser: bool = True) -> None:
    data = collect()
    template = (HERE / "template.html").read_text()
    html = template.replace("/*__DATA__*/null", json.dumps(data).replace("</", "<\\/"))
    target = OUTPUT
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.write_text(html)
    tmp.replace(target)
    print(f"Wrote {target} ({len(data['months'])} months)")
    if open_browser:
        webbrowser.open(target.as_uri())


def cmd_probe() -> None:
    c = zp.Client()
    out = HERE / "probe"
    out.mkdir(exist_ok=True)
    conn, contracts = c.p1_connection()
    print("contract types:", sorted(contracts))
    first = date.today().replace(day=1)
    paths = {
        "gas": "/gas",
        "electricity": "/electricity-delivered",
        "e_days": f"/electricity-delivered/charts/days?date={first}",
        "e_months": f"/electricity-delivered/charts/months?date={first}",
        "e_years": f"/electricity-delivered/charts/years?date={first}",
        "g_days": f"/gas/charts/days?date={first}",
        "g_months": f"/gas/charts/months?date={first}",
    }
    for name, p in paths.items():
        try:
            data = c.get(f"connections/{conn}{p}")
            (out / f"{name}.json").write_text(json.dumps(data, indent=1))
            print(f"ok   {name}")
        except zp.ApiError as e:
            print(f"fail {name}: {e.status}")


def main(argv: list[str]) -> None:
    if not argv or argv[0] in ("build", "--no-open"):
        cmd_build(open_browser="--no-open" not in argv)
        return
    cmd, args = argv[0], argv[1:]
    if cmd == "login" and args:
        zp.request_otp(args[0])
        print(f"Check your email for the Zonneplan code, then run: {CMD} otp <code>")
    elif cmd == "otp" and args:
        zp.submit_otp(args[0])
        print(f"Logged in. Token stored in {zp.TOKEN_FILE}")
    elif cmd == "probe":
        cmd_probe()
    else:
        print(__doc__.replace("python3 dashboard.py", CMD))


if __name__ == "__main__":
    main(sys.argv[1:])
