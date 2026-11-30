import copy
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from circus_newsletter.bot_read import (issue_attachment, issue_state, issue_week,
                                        schedule_summary, status_summary,
                                        submission_contents, submission_list)
from circus_newsletter.run_state import record_run
from circus_newsletter.settings import DEFAULTS, data_directory, load_settings


PROJECT = Path(__file__).resolve().parents[1]


class BotReadTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / "config").mkdir()
        settings = copy.deepcopy(DEFAULTS)
        settings["email"]["login_address"] = "newsletter@example.com"
        settings["newsletter"]["sender_address"] = "newsletter@example.com"
        settings["storage"]["data_directory"] = "private-data"
        (self.root / "config/settings.json").write_text(json.dumps(settings), encoding="utf-8")
        (self.root / "config/schedule.json").write_bytes((PROJECT / "config/schedule.json").read_bytes())
        (self.root / "config/delivery.json").write_text('{"auto_send_fallback": true, "issue_holds": {}}')
        self.issue = self.root / "private-data/issues/2026-W47"
        (self.issue / "submissions").mkdir(parents=True)
        (self.issue / "attachments").mkdir()

    def _submission(self):
        record = {"issue_week": "2026-W47", "submission_id": "alice-001",
                  "member_id": "alice", "display_name": "Alice", "subject": "An update",
                  "received_at": "2026-11-18T10:00:00+00:00", "flags": [],
                  "attachments": [{"original_filename": "photo.jpg"}],
                  "parsed_markdown": "submissions/alice-001.md",
                  "sender_email": "private@example.com"}
        (self.issue / "submissions/alice-001.json").write_text(json.dumps(record), encoding="utf-8")
        (self.issue / "submissions/alice-001.md").write_text(
            '---\nsender_email: "private@example.com"\n---\n\nA short update.\n', encoding="utf-8")

    def test_nondefault_storage_and_submission_privacy(self):
        self._submission()
        self.assertEqual(data_directory(self.root), self.root / "private-data")
        self.assertIn("Alice", submission_list(self.root, "2026-W47"))
        body = submission_contents(self.root, "2026-W47", "alice")
        self.assertIn("A short update", body)
        self.assertNotIn("private@example.com", body)
        self.assertNotIn("photo.jpg", body)
        self.assertEqual(load_settings(self.root)["discord_bot"]["enabled"], False)

    def test_submission_view_trims_archived_spanish_reply(self):
        self._submission()
        path = self.issue / "submissions/alice-001.md"
        archived = path.read_text(encoding="utf-8").rstrip() + (
            "\n\n> El 30 nov 2026, a las 8:00, sleepless.circus.news@gmail.com escribió:\n"
            "> \n> Hello Circus,\n> Submissions are open for Circus Newsletter №11.\n"
        )
        path.write_text(archived, encoding="utf-8")
        view = submission_contents(self.root, "2026-W47", "alice")
        self.assertIn("A short update.", view)
        self.assertNotIn("Hello Circus", view)
        self.assertNotIn("escribió", view)
        self.assertEqual(path.read_text(encoding="utf-8"), archived)

    def test_week_parsing_and_schedule(self):
        schedule = json.loads((self.root / "config/schedule.json").read_text())
        now = datetime(2026, 11, 19, tzinfo=timezone.utc)
        self.assertEqual(issue_week("2026-47", schedule, now), "2026-W47")
        with self.assertRaises(ValueError):
            issue_week("2026-W54", schedule, now)
        self.assertIn("Current newsletter week", schedule_summary(self.root, now))

    def test_issue_publication_uses_journal_not_preview_existence(self):
        (self.issue / "issue-preview.html").write_text("<h1>Preview</h1>", encoding="utf-8")
        (self.issue / "editor-result.json").write_text(json.dumps({"issue_week": "2026-W47"}))
        self.assertEqual(issue_state(self.root, "2026-W47")[0], "generated but not delivered")
        journal = self.issue / "outbound/issue/delivery.json"
        journal.parent.mkdir(parents=True)
        journal.write_text(json.dumps({"status": {"alice": "sent", "bob": "pending"}}))
        self.assertEqual(issue_state(self.root, "2026-W47")[0], "delivery incomplete")
        journal.write_text(json.dumps({"status": {"alice": "sent", "bob": "sent"}}))
        self.assertTrue(issue_state(self.root, "2026-W47")[0].startswith("delivered"))

    def test_html_package_includes_only_referenced_image(self):
        (self.issue / "attachments/picture.png").write_bytes(b"picture")
        (self.issue / "attachments/other.txt").write_bytes(b"other")
        path = self.issue / "issue-preview.html"
        path.write_text('<img src="attachments/picture.png">', encoding="utf-8")
        name, package = issue_attachment(self.root, "2026-W47", path)
        self.assertEqual(name, "2026-W47-preview.zip")
        self.assertIn(b"picture", package)
        self.assertNotIn(b"other", package)

    def test_run_state_is_redacted_and_status_reads_it(self):
        record_run(self.root, "intake", success=True)
        record_run(self.root, "intake", success=False)
        run = json.loads((self.root / "private-data/state/runs/intake.json").read_text())
        self.assertIn("latest_success_at", run)
        self.assertIn("latest_failure_at", run)
        self.assertNotIn("private@example.com", json.dumps(run))
        self.assertIn("Intake last success", status_summary(self.root, datetime.now(timezone.utc)))


if __name__ == "__main__":
    unittest.main()
