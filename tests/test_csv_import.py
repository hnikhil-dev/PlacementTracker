import unittest
from unittest.mock import AsyncMock

from fastapi import HTTPException

from app.services.csv_import import read_import_csv


class CsvImportTests(unittest.IsolatedAsyncioTestCase):
    async def parse(self, content):
        file = AsyncMock()
        file.read.return_value = content
        return await read_import_csv(file, {"email"})

    async def test_quoted_comma_and_extra_column(self):
        rows, errors = await self.parse(
            b'\xef\xbb\xbf Email , Name\r\nstudent@example.org,"Doe, Jane"\r\nother@example.org,Student,extra\r\n'
        )
        self.assertEqual(rows, [(2, {"email": "student@example.org", "name": "Doe, Jane"})])
        self.assertEqual(errors[0]["row_number"], 3)
        self.assertIn("Too many columns", errors[0]["error_message"])

    async def test_duplicate_normalized_headings(self):
        with self.assertRaises(HTTPException) as error:
            await self.parse(b"email, Email \nfirst@example.org,second@example.org\n")
        self.assertEqual(error.exception.status_code, 400)
        self.assertIn("duplicate", error.exception.detail)

    async def test_unclosed_quote(self):
        with self.assertRaises(HTTPException) as error:
            await self.parse(b'email,name\nstudent@example.org,"Student\n')
        self.assertEqual(error.exception.status_code, 400)
        self.assertIn("Invalid CSV formatting", error.exception.detail)
