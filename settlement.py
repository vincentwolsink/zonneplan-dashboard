"""Read the fixed daily rates (grid costs, delivery costs, energy tax reduction) from the latest annual settlement PDF.

The API only reports usage costs. The annual settlement ("jaarafrekening") lists the fixed costs per day,
which is what the advance-payment estimate needs. Text is extracted with `pdftotext` (poppler-utils,
installed in the Docker image) or, on macOS, with PDFKit via `swift`.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import urllib.request
from pathlib import Path

import zonneplan_api as zp

CACHE_FILE = zp.STATE_DIR / "fixed_costs.json"

_SWIFT = """
import PDFKit
let doc = PDFDocument(url: URL(fileURLWithPath: CommandLine.arguments[1]))!
print(doc.string ?? "")
"""

RATE_RE = re.compile(
    r"(Netbeheerkosten|Vaste leveringskosten|Vermindering energiebelasting)\s+(\d+)\s+dagen\s+€\s*(-?[\d.]*,\d+)")
PERIOD_RE = re.compile(r"Periode\s+\d+\s+van\s+(\d{2})-(\d{2})-(\d{4})\s+tot\s+(\d{2})-(\d{2})-(\d{4})")
OPERATOR_RE = re.compile(r"Netbeheerder:\s*([A-Za-z][\w\- ]*?)(?:\s+NWN)?\s*:")
KEYS = {"Netbeheerkosten": "grid", "Vaste leveringskosten": "supply", "Vermindering energiebelasting": "taxred"}


def pdf_to_text(path: Path) -> str | None:
    if shutil.which("pdftotext"):
        return subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True, text=True, check=True).stdout
    if shutil.which("swift"):
        with tempfile.NamedTemporaryFile("w", suffix=".swift", delete=False) as f:
            f.write(_SWIFT)
        try:
            return subprocess.run(["swift", f.name, str(path)], capture_output=True, text=True, check=True).stdout
        finally:
            Path(f.name).unlink(missing_ok=True)
    return None


def _num(s: str) -> float:
    return float(s.replace(".", "").replace(",", "."))


def parse(text: str) -> dict:
    """Daily rates of the most recent period per product, plus the grid operator."""
    # one chunk per page: form feeds from pdftotext, else split on the page footer
    chunks = text.split("\f") if "\f" in text else re.split(r"Zonneplan Energie B\.V\.[^\n]*\n[^\n]*KVK[^\n]*\n", text)
    best: dict[str, tuple[str, dict]] = {}
    operator = None
    for chunk in chunks:
        if "Leveradres" not in chunk or "dagen" not in chunk:
            continue
        product = "g" if "Gasregio" in chunk or re.search(r"Afname gas\b", chunk) else "e"
        m = PERIOD_RE.search(chunk)
        start = f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else ""
        rates = {}
        for name, _days, rate in RATE_RE.findall(chunk):
            rates[KEYS[name]] = abs(_num(rate))
        if not rates:
            continue
        if product not in best or start >= best[product][0]:
            best[product] = (start, rates)
        op = OPERATOR_RE.search(chunk)
        if op and not operator:
            operator = op.group(1).strip()
    daily = {}
    for product, (start, rates) in best.items():
        for k, v in rates.items():
            daily[f"{product}_{k}"] = v
    starts = [s for s, _ in best.values() if s]
    return {"operator": operator, "period_start": max(starts) if starts else None, "daily": daily}


def latest(c: zp.Client) -> dict | None:
    """Parsed rates from the most recent annual settlement, cached per invoice."""
    settlements = [i for i in c.invoices() if "jaarafrekening" in (i.get("description") or "").lower()]
    if not settlements:
        return None
    inv = max(settlements, key=lambda i: i.get("invoiced_at") or "")
    if CACHE_FILE.exists():
        cached = json.loads(CACHE_FILE.read_text())
        if cached.get("invoice_uuid") == inv["uuid"]:
            return cached
    org = next(g["organization_uuid"] for g in c.accounts()["address_groups"] if g.get("organization_uuid"))
    detail = c.get(f"api/organizations/{org}/invoices/{inv['uuid']}")
    url = ((detail or {}).get("document") or {}).get("url")
    if not url:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        pdf = Path(tmp) / "settlement.pdf"
        urllib.request.urlretrieve(url, pdf)
        text = pdf_to_text(pdf)
    if not text:
        print("Install pdftotext (poppler) to read fixed costs from your annual settlement.")
        return None
    result = parse(text)
    if not result["daily"]:
        return None
    result.update(invoice_uuid=inv["uuid"], invoice=inv.get("description"), invoice_date=inv.get("invoiced_at"))
    CACHE_FILE.write_text(json.dumps(result))
    return result
