"""Minimal .xlsx writer: zipfile plus hand-built XML, inline strings, no packages."""
import io
import re
import zipfile
from xml.sax.saxutils import escape

MAX_WIDTH = 60
_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
_CT = (_HEAD + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
       '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
       '<Default Extension="xml" ContentType="application/xml"/>'
       '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
       '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
       '{sheets}</Types>')
_STYLES = (_HEAD + f'<styleSheet xmlns="{_NS}">'
           '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
           '<font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
           '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
           '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
           '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
           '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
           '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/></cellXfs>'
           '</styleSheet>')
_BAD_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff￾￿]")


def _col_name(i):
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def _col_index(letters):
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n - 1


def _text(v):
    return _BAD_XML.sub("", str(v))


def _sheet_xml(rows, freeze):
    widths = {}
    body = []
    for r, row in enumerate(rows, start=1):
        cells = []
        for c, v in enumerate(row):
            if v is None or v == "":
                continue
            ref = f"{_col_name(c)}{r}"
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                cells.append(f'<c r="{ref}"><v>{v}</v></c>')
                text = str(v)
            else:
                text = _text(v)
                style = ' s="1"' if r == 1 else ""
                cells.append(f'<c r="{ref}" t="inlineStr"{style}><is><t xml:space="preserve">{escape(text)}</t></is></c>')
            widths[c] = max(widths.get(c, 0), max(len(x) for x in text.split("\n")))
        body.append(f'<row r="{r}">{"".join(cells)}</row>')
    out = [_HEAD + f'<worksheet xmlns="{_NS}">']
    m = re.fullmatch(r"([A-Z]+)(\d+)", freeze) if freeze else None
    if m:
        x, y = _col_index(m.group(1)), int(m.group(2)) - 1
        attrs = (f' xSplit="{x}"' if x else "") + (f' ySplit="{y}"' if y else "")
        pane = "bottomRight" if x and y else ("topRight" if x else "bottomLeft")
        out.append(f'<sheetViews><sheetView workbookViewId="0"><pane{attrs} topLeftCell="{freeze}" '
                   f'activePane="{pane}" state="frozen"/></sheetView></sheetViews>')
    if widths:
        out.append("<cols>" + "".join(
            f'<col min="{c + 1}" max="{c + 1}" width="{min(MAX_WIDTH, w + 2)}" customWidth="1"/>'
            for c, w in sorted(widths.items())) + "</cols>")
    out.append(f'<sheetData>{"".join(body)}</sheetData></worksheet>')
    return "".join(out)


def write_xlsx(sheets, freeze="C2") -> bytes:
    """sheets: [(title, rows)]; rows are lists of str/int/float/None. Row 1 is bold. `freeze` applies to sheet 1."""
    buf = io.BytesIO()
    n = len(sheets)
    rel = "http://schemas.openxmlformats.org/package/2006/relationships"
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _CT.format(sheets="".join(
            f'<Override PartName="/xl/worksheets/sheet{i}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            for i in range(1, n + 1))))
        z.writestr("_rels/.rels", _HEAD + f'<Relationships xmlns="{rel}">'
                   f'<Relationship Id="rId1" Type="{_REL}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        names = "".join(
            f'<sheet name="{escape(_text(t), {chr(34): "&quot;"})}" sheetId="{i}" r:id="rId{i}"/>'
            for i, (t, _) in enumerate(sheets, start=1))
        z.writestr("xl/workbook.xml", _HEAD + f'<workbook xmlns="{_NS}" xmlns:r="{_REL}"><sheets>{names}</sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", _HEAD + f'<Relationships xmlns="{rel}">' + "".join(
            f'<Relationship Id="rId{i}" Type="{_REL}/worksheet" Target="worksheets/sheet{i}.xml"/>'
            for i in range(1, n + 1)) + f'<Relationship Id="rId{n + 1}" Type="{_REL}/styles" Target="styles.xml"/>'
                   "</Relationships>")
        z.writestr("xl/styles.xml", _STYLES)
        for i, (_, rows) in enumerate(sheets, start=1):
            z.writestr(f"xl/worksheets/sheet{i}.xml", _sheet_xml(rows, freeze if i == 1 else None))
    return buf.getvalue()
