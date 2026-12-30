"""Verify the follow-up due date at activity and contact boundaries."""
from datetime import date, datetime, timedelta
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.routers.alumni import add_follow_up_state


class TestAlumniFollowUps(unittest.TestCase):
    def setUp(self):
        self.today = date(2026, 12, 29)
        self.now = datetime(2026, 12, 29, 10)

    def state(self, updated=None, contacted=None, due=None):
        return add_follow_up_state({
            "activity_updated_at": updated,
            "last_contact_on": contacted,
            "next_on": due,
        }, self.today)

    def test_missing_update_and_inclusive_due_date(self):
        self.assertTrue(self.state()["follow_up_due"])
        self.assertIsNone(self.state()["follow_up_due_on"])
        self.assertTrue(self.state(updated=self.now-timedelta(days=180))["follow_up_due"])
        self.assertFalse(self.state(updated=self.now-timedelta(days=179))["follow_up_due"])

    def test_contact_schedule_and_new_status(self):
        next_check = self.today + timedelta(days=10)
        scheduled = self.state(self.now-timedelta(days=30), self.now, next_check)
        self.assertEqual(scheduled["follow_up_due_on"], next_check)
        self.assertFalse(scheduled["follow_up_due"])
        updated = self.state(self.now, self.now-timedelta(days=1), self.today)
        self.assertEqual(updated["follow_up_due_on"], self.today + timedelta(days=180))
        self.assertFalse(updated["follow_up_due"])

    def test_contact_can_schedule_the_first_update(self):
        due = self.today + timedelta(days=14)
        self.assertFalse(self.state(contacted=self.now, due=due)["follow_up_due"])
        self.assertTrue(self.state(contacted=self.now, due=self.today)["follow_up_due"])
