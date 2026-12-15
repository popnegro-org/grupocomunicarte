#!/usr/bin/env python3
"""Fetch SMTP2GO activity events and produce a private diagnostic report."""
from __future__ import annotations
import argparse
import csv
import json
import os
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

API_URL = "https://api.smtp2go.com/v3/activity/search"
EVENT_TYPES = ["processed", "soft-bounced", "hard-bounced", "rejected", "spam", "delivered", "unsubscribed", "resubscribed"]
CSV_FIELDS = ["date", "event", "from", "recipients", "to", "subject", "host", "smtp_response", "outbound_ip", "email_id"]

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
        code = data.get("error_code", "API_ERROR")
        raise AuditError(f"SMTP2GO API rejected the request ({code}).")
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

def write_reports(events: list[dict[str, Any]], output_dir: Path, start: datetime, end: datetime) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    normalized = []
    for event in events:
        row = {field: event.get(field, "") for field in CSV_FIELDS}
        if not row["recipients"]:
            row["recipients"] = event.get("recipient", "")
        normalized.append(row)
    (output_dir / "activity.json").write_text(json.dumps(events, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with (output_dir / "activity.csv").open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(normalized)
    counts = Counter(str(event.get("event", "unknown")) for event in events)
    lines = [
        "# SMTP2GO — auditoría de entregas", "",
        f"- Período UTC: {start.isoformat()} → {end.isoformat()}",
        f"- Eventos recibidos: {len(events)}", "",
        "## Resumen por evento", "", "| Evento | Cantidad |", "|---|---:|",
    ]
    lines.extend(f"| {name} | {count} |" for name, count in sorted(counts.items()))
    if not counts:
        lines.append("| Sin eventos | 0 |")
    issues = [event for event in events if event.get("event") in {"soft-bounced", "hard-bounced", "rejected", "spam"}]
    lines.extend(["", "## Eventos que requieren revisión", ""])
    if issues:
        lines.extend(["| Fecha | Evento | Destinatario | Host | Respuesta SMTP |", "|---|---|---|---|---|"])
        for event in issues:
            recipient = event.get("recipients") or event.get("recipient") or event.get("to") or ""
            response = str(event.get("smtp_response", "")).replace("|", "\\|").replace("\n", " ")
            host = str(event.get("host", "")).replace("|", "\\|")
            lines.append(f"| {event.get('date', '')} | {event.get('event', '')} | {recipient} | {host} | {response} |")
    else:
        lines.append("No se registraron eventos de rebote, rechazo o spam en el período.")
    lines.extend([
        "", "El evento delivered significa que el servidor destinatario aceptó el mensaje; no confirma Inbox ni lectura.",
        "Los archivos CSV/JSON pueden contener direcciones y asuntos. Mantener el artefacto con acceso restringido.", "",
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
    print(f"Reports written to: {args.output}/ (JSON, CSV, Markdown).")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
