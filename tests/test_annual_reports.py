import csv
from decimal import Decimal
from io import BytesIO, StringIO
from pathlib import Path
import sys
import unittest
from zipfile import ZipFile

from pypdf import PdfReader

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.routers.reports import build_report
from app.services.report_exports import render_report


class TestAnnualReports(unittest.TestCase):
    def setUp(self):
        self.students = [
            {"user_id": "a", "full_name": "=Example", "roll_number": "001", "branch": "COMP", "study_year": 4},
            {"user_id": "b", "full_name": "Sample Student", "roll_number": "002", "branch": "CIVIL", "study_year": 4},
        ]
        self.offers = [
            {"user_id": "a", "full_name": "=Example", "status": "Offered", "company_name": "North Labs",
             "role_title": "Engineer", "package_lpa": Decimal("15.25")},
            {"user_id": "a", "full_name": "=Example", "status": "Joined", "company_name": "north labs",
             "role_title": "Analyst", "package_lpa": Decimal("5.00")},
            {"user_id": "b", "full_name": "Sample Student", "status": "Accepted", "company_name": "South Labs",
             "role_title": "Analyst", "package_lpa": None},
        ]
        self.admissions = [
            {"user_id": "b", "full_name": "Sample Student", "institution": "A & B University",
             "course": "MSc", "country": "India", "admission_year": 2027, "status": "Admitted"},
        ]

    def report(self, kind):
        return build_report(kind, "2026-27", self.students, self.offers, self.admissions)

    def test_counts_and_company_groups(self):
        summary = self.report("summary")
        self.assertEqual(dict(summary["tables"][0]["rows"]),
                         {"Final-year students": 2, "Selected students": 2, "Joined students": 1, "Higher studies": 1})
        self.assertEqual(dict(summary["tables"][1]["rows"]),
                         {"Highest": 15.25, "Lowest": 5.0, "Average": 10.13, "Median": 10.13})
        self.assertEqual(self.report("companies")["tables"][0]["rows"][0], ["North Labs", 1, 1, 2])
        self.assertEqual(self.report("selected")["tables"][0]["rows"][0][-2:], [Decimal("5.00"), 2])

    def test_empty_packages_are_missing(self):
        empty = build_report("summary", "2025-26", [], [], [])
        self.assertEqual(empty["package_coverage"], "Packages recorded for 0 of 0 offers.")
        self.assertTrue(all(value is None for _, value in empty["tables"][1]["rows"]))

    def test_downloads_keep_text_and_numeric_values(self):
        report = self.report("selected")
        csv_rows = list(csv.reader(StringIO(render_report(report, "csv").decode("utf-8-sig"))))
        self.assertIn("'=Example", csv_rows[4])
        self.assertIn("001", csv_rows[4])
        with ZipFile(BytesIO(render_report(report, "xlsx"))) as workbook:
            self.assertIn(b"=Example", workbook.read("xl/sharedStrings.xml"))
            sheet = workbook.read("xl/worksheets/sheet1.xml")
            self.assertNotIn(b"<f>", sheet)
            self.assertIn(b"<v>5</v>", sheet)
        pdf = PdfReader(BytesIO(render_report(self.report("higher-studies"), "pdf")))
        self.assertIn("A & B University", pdf.pages[0].extract_text())
