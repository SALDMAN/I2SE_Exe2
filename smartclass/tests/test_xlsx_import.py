import io
import zipfile
from xml.sax.saxutils import escape

import pytest

from app import csvio


def make_xlsx(rows, shared=True):
    """Build a minimal .xlsx in memory. Cells that are str are text, numbers stay numbers, None is empty."""
    strings = []

    def cell(ref, v):
        if v is None:
            return ""
        if isinstance(v, str):
            if shared:
                strings.append(v)
                return f'<c r="{ref}" t="s"><v>{len(strings) - 1}</v></c>'
            return f'<c r="{ref}" t="inlineStr"><is><t>{escape(v)}</t></is></c>'
        return f'<c r="{ref}"><v>{v}</v></c>'

    body = ""
    for i, row in enumerate(rows, start=1):
        cells = "".join(cell(f"{'ABCDEFGH'[j]}{i}", v) for j, v in enumerate(row))
        body += f'<row r="{i}">{cells}</row>'
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    sheet = f'<worksheet xmlns="{ns}"><sheetData>{body}</sheetData></worksheet>'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("xl/workbook.xml",
                   f'<workbook xmlns="{ns}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                   '<sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels",
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr("xl/worksheets/sheet1.xml", sheet)
        if shared:
            sst = "".join(f"<si><t>{escape(s)}</t></si>" for s in strings)
            z.writestr("xl/sharedStrings.xml", f'<sst xmlns="{ns}">{sst}</sst>')
    return buf.getvalue()


def test_participants_layout_uses_email_as_login_and_joins_the_name():
    data = make_xlsx([("שם פרטי", "שם משפחה", "כתובת דואר אלקטרוני", "קבוצה"),
                      ("גיא", "אביב", "Guy@Gmail.com", 3.0),
                      ("ליאל", "אבידור", " avidor@gmail.com ", 3.0)])
    assert csvio.parse_students_xlsx(data) == [("guy@gmail.com", "גיא אביב"), ("avidor@gmail.com", "ליאל אבידור")]


def test_inline_strings_and_blank_rows():
    data = make_xlsx([("Ann", "Lee", "ann@x.com"), (None, None, None), ("Bob", "Ray", "bob@x.com")], shared=False)
    assert csvio.parse_students_xlsx(data) == [("ann@x.com", "Ann Lee"), ("bob@x.com", "Bob Ray")]


def test_without_emails_it_reads_number_and_name_columns():
    data = make_xlsx([("student_number", "name"), (301234567, "Dana Levi"), ("302345678", "Omer Katz")])
    assert csvio.parse_students_xlsx(data) == [("301234567", "Dana Levi"), ("302345678", "Omer Katz")]


@pytest.mark.parametrize("rows, text", [
    ([("A", "B", "a@x.com"), ("C", "D", "a@x.com")], "appears twice"),
    ([("A", "B", "a@x.com"), ("C", "D", "not an email")], "row 2"),
    ([("A", "B", "a@x.com"), (None, None, "b@x.com")], "name"),
    ([("student_number", "name")], "no students"),
    ([], "no students"),
])
def test_bad_sheets_are_rejected_with_the_row(rows, text):
    with pytest.raises(ValueError, match=text):
        csvio.parse_students_xlsx(make_xlsx(rows))


def test_not_an_excel_file_is_rejected():
    with pytest.raises(ValueError, match="Excel"):
        csvio.parse_students_xlsx(b"this is not a zip")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("hello.txt", "hi")
    with pytest.raises(ValueError, match="Excel"):
        csvio.parse_students_xlsx(buf.getvalue())
