import csv
import io
import re
import zipfile
import xml.etree.ElementTree as ET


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


_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
_REL_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
_EMAIL = re.compile(r"^\S+@\S+\.\S+$")
_MAX_XML = 20 * 1024 * 1024        # uncompressed size cap for the parts we read (zip bombs)
_HEADERS = ("student_number", "student id", "id", "student_id")


def _col(ref: str) -> int:
    n = 0
    for ch in re.match(r"[A-Z]+", ref).group():
        n = n * 26 + ord(ch) - 64
    return n - 1


def _xlsx_rows(data: bytes):
    """Rows of the first sheet as lists of cell texts ('' for an empty cell). Standard library only."""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))

        def read(name):
            if z.getinfo(name).file_size > _MAX_XML:
                raise ValueError("The Excel file is too large to read.")
            return ET.fromstring(z.read(name))

        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            shared = ["".join(t.text or "" for t in si.iter(_NS + "t")) for si in read("xl/sharedStrings.xml").iter(_NS + "si")]
        target = "worksheets/sheet1.xml"
        try:
            first = next(read("xl/workbook.xml").iter(_NS + "sheet"))
            for rel in read("xl/_rels/workbook.xml.rels").iter(_REL + "Relationship"):
                if rel.get("Id") == first.get(_REL_ID):
                    target = rel.get("Target").lstrip("/")
        except (KeyError, StopIteration):
            pass
        sheet = read(target if target.startswith("xl/") else "xl/" + target)
    except (zipfile.BadZipFile, KeyError, ET.ParseError, AttributeError):
        raise ValueError("This is not a readable Excel (.xlsx) file.") from None
    out = []
    for r in sheet.iter(_NS + "row"):
        cells = {}
        for c in r.findall(_NS + "c"):
            kind, v = c.get("t"), c.find(_NS + "v")
            if kind == "inlineStr":
                text = "".join(t.text or "" for t in c.iter(_NS + "t"))
            elif v is None or v.text is None:
                text = ""
            elif kind == "s":
                text = shared[int(v.text)]
            else:
                text = v.text
                if kind is None:
                    try:
                        f = float(text)
                        text = str(int(f)) if f.is_integer() else text
                    except ValueError:
                        pass
            cells[_col(c.get("r"))] = text.strip()
        if cells:
            out.append([cells.get(i, "") for i in range(max(cells) + 1)])
    return out


def parse_students_xlsx(data: bytes):
    """Students from an Excel sheet. If a column holds email addresses, the email (lower case) is the login
    and the name is the text columns before it (first name, last name). Otherwise the first two columns are
    'student_number, name' like the CSV. Returns [(login, name)]; a bad row rejects the whole file."""
    rows = _xlsx_rows(data)
    numbered = [(i, r) for i, r in enumerate(rows, start=1) if any(r)]
    counts = {}
    for _, r in numbered:
        for j, v in enumerate(r):
            if _EMAIL.match(v):
                counts[j] = counts.get(j, 0) + 1
    out, seen = [], set()

    def add(i, login, name):
        if login in seen:
            raise ValueError(f"row {i}: {login} appears twice")
        seen.add(login)
        out.append((login, name))

    if counts:
        ecol = max(counts, key=counts.get)
        for k, (i, r) in enumerate(numbered):
            mail = r[ecol] if ecol < len(r) else ""
            if k == 0 and not _EMAIL.match(mail):
                continue                                   # header row
            if not _EMAIL.match(mail):
                raise ValueError(f"row {i}: no valid email address")
            name = " ".join(v for v in r[:ecol] if v)
            if not name:
                raise ValueError(f"row {i}: no name before the email column")
            add(i, mail.lower(), name)
    else:
        for k, (i, r) in enumerate(numbered):
            if k == 0 and r[0].lower() in _HEADERS:
                continue
            if len(r) < 2 or not r[0] or not r[1]:
                raise ValueError(f"row {i}: need a student number and a name")
            add(i, r[0], r[1])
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
