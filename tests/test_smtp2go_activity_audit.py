import csv
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from scripts import smtp2go_activity_audit as audit


class ActivityAuditTests(unittest.TestCase):
    def test_fetch_events_follows_continue_token(self):
        pages = [
            {"data": {"events": [{"event": "deferred"}], "total_events": 2, "continue_token": "next"}},
            {"data": {"events": [{"event": "delivered"}], "total_events": 2}},
        ]
        with patch.object(audit, "request_page", side_effect=pages) as request:
            events, total = audit.fetch_events(
                "not-a-real-key",
                datetime(2026, 12, 10, tzinfo=timezone.utc),
                datetime(2026, 12, 11, tzinfo=timezone.utc),
            )
        self.assertEqual(total, 2)
        self.assertEqual([event["event"] for event in events], ["deferred", "delivered"])
        self.assertEqual(request.call_count, 2)
        self.assertEqual(request.call_args_list[1].args[1]["continue_token"], "next")

    def test_public_reports_redact_personal_and_message_data(self):
        events = [{
            "date": "2026-12-11T10:00:00Z", "event": "rejected",
            "from": "comercial@grupocomunicarte.com.ar",
            "recipient": "client@example.net", "recipients": "client@example.net",
            "to": "client@example.net", "cc": "copy@example.org",
            "subject": "Confidential customer subject", "email_id": "smtp-message-123",
            "smtp_response": "550 client@example.net mailbox unavailable",
            "host": "mx.example.net", "outbound_ip": "192.0.2.10",
        }]
        start = datetime(2026, 12, 10, tzinfo=timezone.utc)
        end = datetime(2026, 12, 11, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            audit.write_reports(events, output, start, end)
            json_text = (output / "activity.json").read_text()
            csv_text = (output / "activity.csv").read_text(encoding="utf-8-sig")
            summary = (output / "summary.md").read_text()
            with (output / "activity.csv").open(encoding="utf-8-sig") as handle:
                rows = list(csv.DictReader(handle))
        for content in (json_text, csv_text, summary):
            for secret in ("client@example.net", "copy@example.org",
                           "comercial@grupocomunicarte.com.ar",
                           "Confidential customer subject", "smtp-message-123"):
                self.assertNotIn(secret, content)
        report = json.loads(json_text)
        self.assertEqual(set(report[0]), {
            "date", "event", "host", "smtp_response", "outbound_ip", "message_ref"
        })
        self.assertIn("[redacted-email]", report[0]["smtp_response"])
        self.assertEqual(len(report[0]["message_ref"]), 12)
        self.assertEqual(rows[0]["smtp_response"], "550 [redacted-email] mailbox unavailable")
        self.assertIn("| rejected | 1 |", summary)
        self.assertIn("mx.example.net", summary)

    def test_message_ref_is_stable_and_does_not_expose_source_id(self):
        event = {"email_id": "smtp-message-123"}
        first = audit.sanitize_event(event)
        second = audit.sanitize_event(event)
        self.assertEqual(first["message_ref"], second["message_ref"])
        self.assertNotEqual(first["message_ref"], event["email_id"])

    def test_api_error_is_sanitized(self):
        response = {"data": {"error": "secret-bearing detail", "error_code": "PERMISSION_DENIED"}}
        with patch.object(audit, "urlopen") as mocked_urlopen:
            mocked_urlopen.return_value.__enter__.return_value.read.return_value = json.dumps(response).encode("utf-8")
            with self.assertRaises(audit.AuditError) as context:
                audit.request_page("key", {})
        self.assertIn("PERMISSION_DENIED", str(context.exception))
        self.assertNotIn("secret-bearing", str(context.exception))


    def test_client_report_metrics_and_pdf_are_aggregate_only(self):
        from scripts import generate_client_report as client_report

        events = [
            {"event": "processed", "from": "private@example.com"},
            {"event": "delivered", "recipient": "private@example.com"},
            {"event": "delivered", "recipient": "other@example.net"},
            {"event": "rejected", "subject": "private subject"},
        ]
        metrics = client_report.summarize_events(events)
        self.assertEqual(metrics["processed"], 1)
        self.assertEqual(metrics["delivered"], 2)
        self.assertEqual(metrics["rejected"], 1)
        self.assertEqual(metrics["status"], "REQUIERE REVISIÓN")
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "client-report.pdf"
            client_report.generate_pdf(
                output,
                {"start_utc": "2026-12-22T11:40:37+00:00",
                 "end_utc": "2026-12-23T11:40:37+00:00", "events_returned": 4},
                metrics,
            )
            pdf = output.read_bytes()
        self.assertTrue(pdf.startswith(b"%PDF-"))
        self.assertGreater(len(pdf), 1000)
        self.assertNotIn(b"private@example.com", pdf)
        self.assertNotIn(b"private subject", pdf)

    def test_processed_without_delivery_is_not_reported_as_clean(self):
        from scripts import generate_client_report as client_report

        metrics = client_report.summarize_events([{"event": "processed"}])
        self.assertEqual(metrics["status"], "SIN ENTREGAS ACEPTADAS REGISTRADAS")
        self.assertEqual(metrics["processed"], 1)
        self.assertEqual(metrics["delivered"], 0)

    def test_empty_activity_is_not_reported_as_operational_or_clean(self):
        from scripts import generate_client_report as client_report

        metrics = client_report.summarize_events([])
        self.assertEqual(metrics["status"], "SIN ACTIVIDAD REGISTRADA")
        self.assertEqual(metrics["delivered"], 0)


if __name__ == "__main__":
    unittest.main()
