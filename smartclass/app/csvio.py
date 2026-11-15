import csv
import io


def parse_students(text: str):
    """Rows of 'student_number,name' (a header row is optional). Returns [(number, name)].
    Any bad row rejects the whole file and names the row."""
    text = text.lstrip("﻿")
    rows = list(csv.reader(io.StringIO(text)))
    out, seen = [], set()
    for i, row in enumerate(rows, start=1):
        if not any(c.strip() for c in row):
            continue
        if i == 1 and row and row[0].strip().lower() in ("student_number", "student id", "id", "student_id"):
            continue
        if len(row) < 2 or not row[0].strip() or not row[1].strip():
            raise ValueError(f"row {i}: need a student number and a name")
        number, name = row[0].strip(), row[1].strip()
        if number in seen:
            raise ValueError(f"row {i}: student number {number} appears twice")
        seen.add(number)
        out.append((number, name))
    if not out:
        raise ValueError("the file has no students")
    return out


def to_csv_bytes(header, rows) -> bytes:
    """utf-8-sig so Excel shows Hebrew names correctly."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue().encode("utf-8-sig")
