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
            events, total = audit.fetch_events("not-a-real-key",
                datetime(2026, 12, 10, tzinfo=timezone.utc),
                datetime(2026, 12, 11, tzinfo=timezone.utc))
        self.assertEqual(total, 2)
        self.assertEqual([event["event"] for event in events], ["deferred", "delivered"])
        self.assertEqual(request.call_count, 2)
        self.assertEqual(request.call_args_list[1].args[1]["continue_token"], "next")

    def test_write_reports_creates_csv_json_and_summary(self):
        events = [{"date": "2026-12-11T10:00:00Z", "event": "rejected",
            "from": "comercial@grupocomunicarte.com.ar", "recipients": "client@example.net",
            "smtp_response": "550 mailbox unavailable", "host": "mx.example.net"}]
        start = datetime(2026, 12, 10, tzinfo=timezone.utc)
        end = datetime(2026, 12, 11, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            audit.write_reports(events, output, start, end)
            self.assertEqual(json.loads((output / "activity.json").read_text()), events)
            with (output / "activity.csv").open(encoding="utf-8-sig") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(rows[0]["smtp_response"], "550 mailbox unavailable")
            summary = (output / "summary.md").read_text()
            self.assertIn("| rejected | 1 |", summary)
            self.assertIn("550 mailbox unavailable", summary)

    def test_api_error_is_sanitized(self):
        response = {
            "data": {"error": "secret-bearing detail", "error_code": "PERMISSION_DENIED"}}
        with patch.object(audit, "urlopen") as mocked_urlopen:
            mocked_urlopen.return_value.__enter__.return_value.read.return_value = (
                json.dumps(response).encode("utf-8"))
            with self.assertRaises(audit.AuditError) as context:
                audit.request_page("key", {})
        self.assertIn("PERMISSION_DENIED", str(context.exception))
        self.assertNotIn("secret-bearing", str(context.exception))

if __name__ == "__main__":
    unittest.main()
