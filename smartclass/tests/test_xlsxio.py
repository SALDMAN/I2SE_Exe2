import io
import xml.etree.ElementTree as ET
import zipfile

from app.csvio import _xlsx_rows
from app.xlsxio import write_xlsx

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def parts(data):
    z = zipfile.ZipFile(io.BytesIO(data))
    return z, {n: z.read(n) for n in z.namelist()}


def test_workbook_round_trip_with_hebrew_numbers_and_empty():
    data = write_xlsx([("Attendance", [["Email", "שם", "Rate"], ["a@b.com", "דנה לוי", 90], ["x", None, 12.5]]),
                       ("Overrides", [["Lecture"], ["a & <b>"]])])
    z, p = parts(data)
    assert {"[Content_Types].xml", "_rels/.rels", "xl/workbook.xml", "xl/_rels/workbook.xml.rels",
            "xl/styles.xml"} <= set(p)
    sheets = [s.get("name") for s in ET.fromstring(p["xl/workbook.xml"]).iter(NS + "sheet")]
    assert sheets == ["Attendance", "Overrides"]
    assert _xlsx_rows(data) == [["Email", "שם", "Rate"], ["a@b.com", "דנה לוי", "90"], ["x", "", "12.5"]]
    s1 = ET.fromstring(p["xl/worksheets/sheet1.xml"])
    pane = next(s1.iter(NS + "pane"))
    assert pane.get("topLeftCell") == "C2" and pane.get("xSplit") == "2" and pane.get("ySplit") == "1"
    assert pane.get("state") == "frozen"
    header = next(s1.iter(NS + "row")).findall(NS + "c")
    assert all(c.get("s") == "1" and c.get("t") == "inlineStr" for c in header)
    num = [c for c in s1.iter(NS + "c") if c.get("r") == "C2"][0]
    assert num.get("t") is None and num.find(NS + "v").text == "90"
    assert len(ET.fromstring(p["xl/styles.xml"]).findall(f"{NS}fonts/{NS}font")) == 2   # normal + one bold
    s2 = ET.fromstring(p["xl/worksheets/sheet2.xml"])
    assert not list(s2.iter(NS + "pane"))
    assert b"a &amp; &lt;b&gt;" in p["xl/worksheets/sheet2.xml"]
    assert "a & <b>" in "".join(t.text for t in s2.iter(NS + "t"))


def test_column_widths_follow_longest_text_capped_at_60():
    data = write_xlsx([("S", [["a", "b"], ["x" * 100, "yy"]])])
    _, p = parts(data)
    cols = list(ET.fromstring(p["xl/worksheets/sheet1.xml"]).iter(NS + "col"))
    w = [float(c.get("width")) for c in cols]
    assert w[0] == 60 and 2 <= w[1] < 10


def test_empty_sheet_and_many_columns():
    data = write_xlsx([("S", [])])
    assert zipfile.ZipFile(io.BytesIO(data)).testzip() is None
    row = [str(i) for i in range(30)]
    assert _xlsx_rows(write_xlsx([("S", [row])])) == [row]


def test_characters_illegal_in_xml_are_dropped():
    data = write_xlsx([("S", [["Name"], ["a\x00b\x0bc￾d￿e\ud800f"]])])
    rows = _xlsx_rows(data)
    assert rows[1][0] == "abcdef"
