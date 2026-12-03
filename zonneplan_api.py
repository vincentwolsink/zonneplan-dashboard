"""Minimal client for the (unofficial) Zonneplan app API.

Auth flow and endpoints follow https://github.com/fsaris/home-assistant-zonneplan-one
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

BASE = "https://app-api.zonneplan.nl/"
AMS = ZoneInfo("Europe/Amsterdam")
APP_VERSION = os.environ.get("ZONNEPLAN_APP_VERSION", "5.10.1")
STATE_DIR = Path(os.environ.get("ZONNEPLAN_HOME", Path.home() / ".config" / "zonneplan-dashboard"))
TOKEN_FILE = STATE_DIR / "token.json"
PENDING_FILE = STATE_DIR / "pending_login.json"

HEADERS = {
    "content-type": "application/json;charset=utf-8",
    "accept": "application/json",
    "x-app-version": APP_VERSION,
    "x-app-environment": "production",
}


class ApiError(Exception):
    def __init__(self, status: int, body: str, url: str):
        super().__init__(f"HTTP {status} for {url}: {body[:300]}")
        self.status = status
        self.body = body


def _write_private(path: Path, data: dict) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
    tmp.replace(path)


def _request(method: str, path: str, body: dict | None = None, token: str | None = None, ok=(200,)) -> tuple[int, dict]:
    url = path if path.startswith("http") else BASE + path
    headers = dict(HEADERS)
    if token:
        headers["authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as e:
        text = e.read().decode(errors="replace")
        if e.code in ok:
            return e.code, json.loads(text or "{}")
        raise ApiError(e.code, text, url) from None


# ---------------------------------------------------------------- login

def request_otp(email: str) -> None:
    verifier = secrets.token_urlsafe(96)[:128]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    # 403 with otp_required is the expected answer here
    _, resp = _request(
        "POST",
        "oauth/authorize-challenge",
        {
            "response_type": "code",
            "email": email,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "source_name": "Zonneplan dashboard",
        },
        ok=(200, 403),
    )
    if not resp.get("otp_required") or "auth_session" not in resp:
        raise RuntimeError(f"Unexpected response: {resp}")
    _write_private(PENDING_FILE, {"auth_session": resp["auth_session"], "verifier": verifier})


def submit_otp(otp: str) -> None:
    pending = json.loads(PENDING_FILE.read_text())
    _, resp = _request("POST", "oauth/authorize-challenge", {"auth_session": pending["auth_session"], "otp": otp.strip()})
    code = resp.get("authorization_code")
    if not code:
        raise RuntimeError(f"Unexpected response: {resp}")
    _store_token(_grant({"grant_type": "authorization_code", "code": code, "code_verifier": pending["verifier"]}))
    PENDING_FILE.unlink(missing_ok=True)


def _grant(params: dict) -> dict:
    _, resp = _request("POST", "oauth/token", params)
    return resp


def _store_token(tok: dict) -> None:
    tok["expires_at"] = time.time() + float(tok.get("expires_in", 3600)) - 60
    _write_private(TOKEN_FILE, tok)


def access_token() -> str:
    if not TOKEN_FILE.exists():
        raise SystemExit(f"Not logged in. Run: {os.environ.get('DASHBOARD_CMD', 'python3 dashboard.py')} login <email>")
    tok = json.loads(TOKEN_FILE.read_text())
    if time.time() >= tok.get("expires_at", 0):
        tok = _grant({"grant_type": "refresh_token", "refresh_token": tok["refresh_token"]})
        _store_token(tok)
    return tok["access_token"]


# ---------------------------------------------------------------- data

class Client:
    def __init__(self) -> None:
        self.token = access_token()

    def get(self, path: str) -> dict:
        for attempt in range(4):
            try:
                _, resp = _request("GET", path, token=self.token)
                return resp.get("data", resp)
            except ApiError as e:
                if e.status == 429 and attempt < 3:
                    time.sleep(5 * (attempt + 1))
                    continue
                raise
        raise RuntimeError("unreachable")

    def accounts(self) -> dict:
        return self.get("user-accounts/me")

    def supply_contracts(self) -> dict:
        """Electricity and gas supply contracts (any connection), keyed by type."""
        out = {}
        for group in self.accounts()["address_groups"]:
            for conn in group["connections"]:
                for ct in conn.get("contracts", []):
                    if ct["type"] in ("electricity", "gas") and not ct.get("end_date"):
                        out[ct["type"]] = ct
        return out

    def invoices(self) -> list[dict]:
        """All invoices of the account's organization (advances, annual settlements, other)."""
        orgs = {g.get("organization_uuid") for g in self.accounts()["address_groups"]} - {None}
        out: list[dict] = []
        for org in orgs:
            page = 1
            while True:
                _, resp = _request("GET", f"api/organizations/{org}/invoices?page={page}&per_page=50", token=self.token)
                out += resp.get("data") or []
                meta = resp.get("meta") or {}
                if page >= (meta.get("last_page") or 1):
                    break
                page += 1
        return out

    def p1_connection(self) -> tuple[str, dict]:
        """Return (connection_uuid, contracts_by_type) for the connection with the P1 meter."""
        for group in self.accounts()["address_groups"]:
            for conn in group["connections"]:
                contracts = {c["type"]: c for c in conn.get("contracts", [])}
                if "p1_installation" in contracts:
                    return conn["uuid"], contracts
        raise SystemExit("No connection with a P1 meter (Zonneplan Connect) found on this account.")
