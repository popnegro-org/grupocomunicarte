#!/usr/bin/env python3
"""Fetch SMTP2GO activity events and produce a sanitized diagnostic report."""
from __future__ import annotations
import argparse
import csv
import hashlib
import json
import os
import re
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

API_URL = "https://api.smtp2go.com/v3/activity/search"
EVENT_TYPES = ["processed", "soft-bounced", "hard-bounced", "rejected", "spam", "delivered", "unsubscribed", "resubscribed"]
REPORT_FIELDS = ["date", "event", "host", "smtp_response", "outbound_ip", "message_ref"]
EMAIL_ADDRESS_RE = re.compile(r"\b[A-Z0-9.!#$%&'*+/=?^_{|}~-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)

class AuditError(RuntimeError):
    pass

def request_page(api_key: str, payload: dict[str, Any]) -> dict[str, Any]:
    request = Request(API_URL, data=json.dumps(payload).encode("utf-8"), headers={
        "Content-Type": "application/json", "Accept": "application/json",
        "X-Smtp2go-Api-Key": api_key,
    }, method="POST")
    try:
        with urlopen(request, timeout=30) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        raise AuditError(f"SMTP2GO API returned HTTP {exc.code}.") from None
    except (URLError, TimeoutError) as exc:
        raise AuditError(f"Could not reach SMTP2GO API ({type(exc).__name__}).") from None
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise AuditError("SMTP2GO API returned an invalid JSON response.") from None
    if not isinstance(result, dict):
        raise AuditError("SMTP2GO API response has an unexpected format.")
    data = result.get("data", {})
    if isinstance(data, dict) and data.get("error"):
        raise AuditError(f"SMTP2GO API rejected the request ({data.get('error_code', 'API_ERROR')}).")
    return result

def fetch_events(api_key: str, start: datetime, end: datetime) -> tuple[list[dict[str, Any]], int]:
    payload: dict[str, Any] = {
        "start_date": start.astimezone(timezone.utc).isoformat(timespec="seconds"),
        "end_date": end.astimezone(timezone.utc).isoformat(timespec="seconds"),
        "event_types": EVENT_TYPES, "limit": 1000, "include_headers": False,
    }
    events: list[dict[str, Any]] = []
    reported_total = 0
    pages = 0
    while True:
        result = request_page(api_key, payload)
        data = result.get("data", {})
        if not isinstance(data, dict):
            raise AuditError("SMTP2GO API response is missing its data object.")
        page_events = data.get("events", [])
        if not isinstance(page_events, list):
            raise AuditError("SMTP2GO API returned an invalid events list.")
        events.extend(event for event in page_events if isinstance(event, dict))
        reported_total = int(data.get("total_events", len(events)) or 0)
        token = data.get("continue_token")
        if not token:
            break
        pages += 1
        if pages >= 100:
            raise AuditError("Pagination safety limit reached (100 pages).")
        payload["continue_token"] = token
    return events, reported_total

def sanitize_event(event: dict[str, Any]) -> dict[str, Any]:
    """Whitelist diagnostics and exclude all direct message/customer identifiers."""
    email_id = str(event.get("email_id", ""))
    message_ref = hashlib.sha256(email_id.encode("utf-8")).hexdigest()[:12] if email_id else ""
    response = str(event.get("smtp_response", "") or "")
    response = EMAIL_ADDRESS_RE.sub("[redacted-email]", response).replace("\r", " ").replace("\n", " ")
    return {
        "date": str(event.get("date", "")),
        "event": str(event.get("event", "unknown")),
        "host": str(event.get("host", "")),
        "smtp_response": response,
        "outbound_ip": str(event.get("outbound_ip", "")),
        "message_ref": message_ref,
    }

def write_reports(events: list[dict[str, Any]], output_dir: Path, start: datetime, end: datetime) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    normalized = [sanitize_event(event) for event in events]
    (output_dir / "audit-window.json").write_text(json.dumps({
        "start_utc": start.astimezone(timezone.utc).isoformat(timespec="seconds"),
        "end_utc": end.astimezone(timezone.utc).isoformat(timespec="seconds"),
        "events_returned": len(normalized),
    }, indent=2) + "\n", encoding="utf-8")
    (output_dir / "activity.json").write_text(json.dumps(normalized, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with (output_dir / "activity.csv").open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=REPORT_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(normalized)
    counts = Counter(row["event"] for row in normalized)
    lines = [
        "# SMTP2GO — auditoría de entregas", "",
        f"- Período UTC: {start.isoformat()} → {end.isoformat()}",
        f"- Eventos recibidos: {len(normalized)}", "",
        "## Resumen por evento", "", "| Evento | Cantidad |", "|---|---:|",
    ]
    lines.extend(f"| {name} | {count} |" for name, count in sorted(counts.items()))
    if not counts:
        lines.append("| Sin eventos | 0 |")
    issues = [row for row in normalized if row["event"] in {"soft-bounced", "hard-bounced", "rejected", "spam"}]
    lines.extend(["", "## Eventos que requieren revisión", ""])
    if issues:
        lines.extend(["| Fecha | Evento | Host | Referencia | Respuesta SMTP |", "|---|---|---|---|---|"])
        for row in issues:
            response = row['smtp_response'].replace('|', '\\|')
            lines.append(f"| {row['date']} | {row['event']} | {row['host']} | {row['message_ref']} | {response} |")
    else:
        lines.append("No se registraron eventos de rebote, rechazo o spam en el período.")
    lines.extend([
        "", "El evento delivered significa que el servidor destinatario aceptó el mensaje; no confirma Inbox ni lectura.",
        "El artefacto contiene solo campos operativos permitidos; excluye direcciones, destinatarios, asuntos e identificadores originales.",
        "",
    ])
    (output_dir / "summary.md").write_text("\n".join(lines), encoding="utf-8")

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=1, help="UTC lookback window (1–5 days on SMTP2GO Free).")
    parser.add_argument("--output", default="smtp2go-report", help="Output directory.")
    args = parser.parse_args()
    if not 1 <= args.days <= 5:
        parser.error("--days must be between 1 and 5 (Free-plan activity retention is 5 days).")
    api_key = os.environ.get("SMTP2GO_API_KEY", "").strip()
    if not api_key:
        print("Missing required environment variable: SMTP2GO_API_KEY", file=sys.stderr)
        return 2
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=args.days)
    try:
        events, reported_total = fetch_events(api_key, start, end)
        write_reports(events, Path(args.output), start, end)
    except AuditError as exc:
        print(f"SMTP2GO audit failed: {exc}", file=sys.stderr)
        return 1
    counts = Counter(str(event.get("event", "unknown")) for event in events)
    print(f"SMTP2GO audit completed: {len(events)} events (API total: {reported_total}).")
    print("Events: " + (", ".join(f"{key}={value}" for key, value in sorted(counts.items())) or "none"))
    print(f"Sanitized reports written to: {args.output}/ (JSON, CSV, Markdown).")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
