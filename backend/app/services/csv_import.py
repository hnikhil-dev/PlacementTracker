"""Shared CSV parsing for marks and assessment uploads."""
import csv
import io

from fastapi import HTTPException

MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS = 5000


async def read_import_csv(file, required_columns):
    content = await file.read(MAX_BYTES + 1)
    if not content:
        raise HTTPException(400, "Uploaded CSV file is empty.")
    if len(content) > MAX_BYTES:
        raise HTTPException(400, "CSV file exceeds the 2 MB limit.")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("latin-1")
    reader = csv.DictReader(io.StringIO(text), strict=True)
    rows, errors = [], []
    try:
        headers = [name.strip().lower() for name in (reader.fieldnames or [])]
        if not required_columns.issubset(headers):
            missing = ", ".join(sorted(required_columns - set(headers)))
            raise HTTPException(400, f"Required CSV columns are missing: {missing}.")
        if len(headers) != len(set(headers)):
            raise HTTPException(400, "The CSV contains duplicate column headings.")
        for index, raw in enumerate(reader, start=2):
            if index > MAX_ROWS + 1:
                raise HTTPException(400, "Only 5,000 rows can be imported at a time.")
            if None in raw:
                errors.append({"row_number": index, "email": "", "error_message": "Too many columns. Check the commas in this row."})
                continue
            rows.append((index, {key.strip().lower(): (value or "").strip() for key, value in raw.items()}))
    except csv.Error as exc:
        raise HTTPException(400, f"Invalid CSV formatting near line {reader.line_num}. Check for an unclosed quote.") from exc
    if not rows and not errors:
        raise HTTPException(400, "CSV file contains no data rows.")
    return rows, errors
