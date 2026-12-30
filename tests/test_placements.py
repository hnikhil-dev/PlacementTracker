"""Phase 2 validation and offer-policy tests. No database or file storage required."""
import sys
import unittest
from datetime import date, timedelta
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

from fastapi import HTTPException, UploadFile
from PIL import Image
from pydantic import ValidationError
from reportlab.pdfgen.canvas import Canvas

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.routers import placements


class TestPlacementRecords(unittest.TestCase):
    def setUp(self):
        self.fields = dict(academic_year_id=uuid4(), user_id=uuid4(), company_name="Example",
                           role_title="Engineer", source="On campus", status="Offered",
                           selection_date=date.today() - timedelta(days=7))

    def record(self, **changes):
        return placements.Placement(**(self.fields | changes))

    def test_package_pending_or_positive_with_two_decimals(self):
        self.assertIsNone(self.record().package_lpa)
        self.assertEqual(self.record(package_lpa="8.25").package_lpa, 8.25)
        for n in ("0", "-1", "7.345", "NaN"):
            with self.assertRaises(ValidationError):
                self.record(package_lpa=n)

    def test_dates_and_closure_reason(self):
        self.record(status="Joined", joined_on=date.today()).validate_dates()
        for change in (dict(status="Joined"), dict(joined_on=date.today()),
                       dict(status="Revoked", closure_reason="  "), dict(status="Declined"),
                       dict(expected_joining=date.today() - timedelta(days=8)),
                       dict(selection_date=date.today() + timedelta(days=1))):
            with self.assertRaises(HTTPException):
                self.record(**change).validate_dates()

    def test_linked_offer_does_not_consume_a_second_slot(self):
        cur = Mock()
        cur.fetchone.return_value = None
        old = dict(application_id=str(uuid4()), status="Offered", revision=1)
        with patch.object(placements, "get_student_offers_count") as count:
            placements.check_offer(cur, self.record(revision=1, status="Accepted"), old, "y", "s")
            count.assert_not_called()
        for change in (dict(revision=2), dict(revision=1, source="Off campus")):
            with self.assertRaises(HTTPException):
                placements.check_offer(cur, self.record(**change), old, "y", "s")

    def test_duplicate_and_cap(self):
        cur = Mock()
        cur.fetchone.return_value = {"id": "existing"}
        with self.assertRaises(HTTPException):
            placements.check_offer(cur, self.record(), None, "y", "s")
        cur.fetchone.return_value = None
        with patch.object(placements, "get_year_policy", return_value={"max_offers_per_student": 2}), \
             patch.object(placements, "get_student_offers_count", return_value=2):
            with self.assertRaises(HTTPException):
                placements.check_offer(cur, self.record(), None, "y", "s")

    def test_valid_documents_and_images(self):
        buf = BytesIO()
        canvas = Canvas(buf)
        canvas.drawString(10, 10, "Test letter")
        canvas.save()
        for name, fmt, media in (("letter.pdf", None, "application/pdf"),
                                 ("mail.png", "PNG", "image/png"), ("mail.jpg", "JPEG", "image/jpeg")):
            if fmt:
                buf = BytesIO()
                Image.new("RGB", (10, 10)).save(buf, fmt)
            buf.seek(0)
            self.assertEqual(placements.read_proof(UploadFile(buf, filename=name)), (name, media, buf.getvalue()))

    def test_reject_invalid_files(self):
        for name, data in (("a.pdf", b"unreadable"), ("a.png", b"wrong"),
                           ("a.htm", b"x"), ("a.jpg", bytes(placements.MAX_FILE + 1))):
            with self.assertRaises(HTTPException):
                placements.read_proof(UploadFile(BytesIO(data), filename=name))
