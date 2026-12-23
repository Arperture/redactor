"""The kinds of files bookkeepers handle: ledgers, payroll, checks, exports."""

import io

import docx
import openpyxl
import pymupdf
import pytest
from openpyxl.comments import Comment

from redactor.config import RedactionConfig
from redactor.ocr import ocr_available
from redactor.pipeline import redact_file
from redactor.text_redactor import redact_text

HEADER = ["Employee", "SSN", "Account Number", "Routing Number", "Net Pay"]
MARIA = ["Maria Lopez", "123-45-6789", "000123456789", "021000021", "1850.00"]
JOHN = ["John Smith", "234-56-7890", "555000111222", "011000015", "2210.50"]
SECRETS = ["Maria", "Lopez", "John", "Smith", "123-45", "234-56", "00012345", "55500011",
           "021000021", "011000015"]
CONFIG = RedactionConfig(use_nlp=False)


def run(path, config=CONFIG):
    out = path.with_name("out" + path.suffix)
    report = redact_file(path, out, config)
    assert not report.error, report.error
    return report, report.output


def assert_clean(text):
    assert [s for s in SECRETS if s in text] == []
    for kept in ("6789", "7890", "1222", "1850.00", "2210.50", "Account Number"):
        assert kept in text


def redact(text):
    return redact_text(text, CONFIG)[0]


# -- columns ----------------------------------------------------------------

@pytest.mark.parametrize("name,sep", [("p.csv", ","), ("p.csv", ";"), ("p.tsv", "\t"), ("p.txt", "\t")])
def test_delimited_columns(tmp_path, name, sep):
    path = tmp_path / name
    path.write_text("\n".join(sep.join(r) for r in [HEADER, MARIA, JOHN]))
    report, out = run(path)
    assert_clean(out.read_text())
    assert report.counts_by_category["ssn"] == 2  # not double counted
    assert report.counts_by_category["bank_account"] == 2


def test_csv_quoted_cells_and_title_row(tmp_path):
    path = tmp_path / "p.csv"
    path.write_text('Payroll Register\n\n"Employee Name","Bank Account #",Notes\n'
                    '"Lopez, Maria","0001-2345-6789","said ""hi"", ok"\n')
    text = run(path)[1].read_text()
    assert "Lopez" not in text and "0001-2345" not in text
    assert text.endswith('"said ""hi"", ok"\n')


def test_fixed_width_text_report(tmp_path):
    path = tmp_path / "p.txt"
    path.write_text("\n".join("".join(c.ljust(18) for c in r) for r in [HEADER, MARIA, JOHN]))
    assert_clean(run(path)[1].read_text())


def test_word_table(tmp_path):
    doc = docx.Document()
    table = doc.add_table(3, 5)
    for r, row in enumerate([HEADER, MARIA, JOHN]):
        for c, value in enumerate(row):
            table.cell(r, c).text = value
    doc.save(tmp_path / "p.docx")
    out = docx.Document(run(tmp_path / "p.docx")[1])
    assert_clean("\n".join(c.text for row in out.tables[0].rows for c in row.cells))


def make_pdf(path, pages, size=11):
    doc = pymupdf.open()
    for rows in pages:
        page = doc.new_page()
        for r, row in enumerate(rows):
            for c, value in enumerate(row):
                page.insert_text((40 + c * 105, 80 + r * 20), value, fontsize=size)
    doc.save(path)


def pdf_text(path):
    return "\n".join(p.get_text() for p in pymupdf.open(path))


def test_pdf_table(tmp_path):
    make_pdf(tmp_path / "p.pdf", [[HEADER, MARIA, JOHN]])
    assert_clean(pdf_text(run(tmp_path / "p.pdf")[1]))


def test_pdf_table_continues_on_next_page_without_header(tmp_path):
    make_pdf(tmp_path / "p.pdf", [[HEADER, MARIA], [JOHN]])
    assert_clean(pdf_text(run(tmp_path / "p.pdf")[1]))


@pytest.mark.skipif(not ocr_available(), reason="needs Tesseract")
def test_scanned_pdf_table(tmp_path):
    make_pdf(tmp_path / "t.pdf", [[HEADER, MARIA, JOHN]])
    png = pymupdf.open(tmp_path / "t.pdf")[0].get_pixmap(dpi=200).tobytes("png")
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_image(page.rect, stream=png)
    doc.save(tmp_path / "p.pdf")
    out = run(tmp_path / "p.pdf")[1]
    from PIL import Image
    import pytesseract
    img = Image.open(io.BytesIO(pymupdf.open(out)[0].get_pixmap(dpi=200).tobytes("png")))
    text = pytesseract.image_to_string(img)
    assert [s for s in SECRETS if s in text] == []
    assert "1850.00" in text


def test_label_beside_value(tmp_path):
    path = tmp_path / "p.csv"
    path.write_text("Employee Name,Maria Lopez\nAccount Number,000123456789\nDepartment,Front Office\n")
    text = run(path)[1].read_text()
    assert "Maria" not in text and "00012345" not in text
    assert "Department,Front Office" in text


def test_ledger_account_names_codes_and_totals_stay(tmp_path):
    path = tmp_path / "gl.csv"
    body = "Date,Account,Memo,Amount\n2026-01-05,Office Supplies,Paper,45.10\n2026-01-06,6100,Rent,120000.00\n"
    path.write_text(body)
    assert run(path)[1].read_text() == body


def test_total_row_is_not_a_name(tmp_path):
    path = tmp_path / "p.csv"
    path.write_text("Employee,Hours\nMaria Lopez,40\nTotal,40\n")
    assert run(path)[1].read_text().endswith("\nTotal,40\n")


def test_unticked_category_is_left_alone(tmp_path):
    path = tmp_path / "p.csv"
    path.write_text("Employee,Account Number\nMaria Lopez,000123456789\n")
    text = run(path, RedactionConfig(categories=["bank_account"], use_nlp=False))[1].read_text()
    assert "Maria Lopez" in text and "00012345" not in text


# -- tax ids, checks, names -------------------------------------------------

@pytest.mark.parametrize("text,gone", [
    ("EIN: 12-3456789", "12-345"),
    ("Federal Tax ID 987654321", "98765"),
    ("ITIN 912-70-1234", "912-70"),
])
def test_tax_ids(text, gone):
    out = redact(text)
    assert gone not in out and out.endswith(text[-4:])


def test_ein_needs_whole_word():
    assert redact("protein lot 123456789") == "protein lot 123456789"


@pytest.mark.parametrize("line", [
    "⑆021000021⑆ 000123456789⑈ 1024",
    "|:021000021|: 000123456789\" 1024",
    "\"001024\" :021000021: 000123456789\"",
])
def test_check_line(line):
    out = redact("Memo: rent\n" + line)
    assert "021000021" not in out and "00012345" not in out


def test_payee_on_check():
    assert redact("Pay to the order of Maria Lopez") == "Pay to the order of ███████████"


def test_name_stops_at_end_of_line():
    assert redact("Bill To: Maria Lopez\nPay by Friday").endswith("\nPay by Friday")


@pytest.mark.parametrize("text", ["Customer Service", "Client Statement", "Employee Number", "Member Since 2019"])
def test_common_phrases_are_not_names(text):
    assert redact(text) == text


# -- Excel ------------------------------------------------------------------

def book(path, rows, edit=None):
    wb = openpyxl.Workbook()
    for row in rows:
        wb.active.append(row)
    if edit:
        edit(wb)
    wb.save(path)


def all_bytes(path):
    import zipfile
    with zipfile.ZipFile(path) as z:
        return "\n".join(z.read(n).decode("utf-8", "replace") for n in z.namelist())


def test_excel_columns(tmp_path):
    path = tmp_path / "p.xlsx"
    # Excel often stores ids as numbers, which drops the leading zeros.
    book(path, [HEADER, MARIA[:4] + [1850.0], ["John Smith", 234567890, 555000111222, 11000015, 2210.5]])
    report, out = run(path)
    ws = openpyxl.load_workbook(out).active
    assert ws["E2"].value == 1850 and ws["E3"].value == 2210.5
    text = "\n".join(str(c.value) for row in ws for c in row)
    for s in SECRETS + ["23456", "11000015"]:
        assert s not in text and s not in all_bytes(out)
    assert ws["B3"].value.endswith("7890")


def test_excel_leaves_no_copies_of_the_data_behind(tmp_path):
    path = tmp_path / "p.xlsx"

    def edit(wb):
        ws = wb.active
        ws["E2"].comment = Comment("SSN 123-45-6789", "Maria Lopez")
        ws["E1"].hyperlink = "mailto:maria@example.com"
        ws.auto_filter.ref = "A1:E2"
        ws.auto_filter.add_filter_column(0, ["Maria Lopez"])
        ws.oddHeader.center.text = "SSN 123-45-6789"
        hidden = wb.create_sheet("Hidden")
        hidden.sheet_state = "hidden"
        hidden.append(["Account Number"])
        hidden.append(["000123456789"])
        wb.properties.creator = "Maria Lopez"

    book(path, [HEADER, MARIA], edit)
    raw = all_bytes(run(path)[1])
    for s in SECRETS + ["maria@example.com"]:
        assert s not in raw


def test_excel_formula_without_saved_value_is_reported(tmp_path):
    path = tmp_path / "p.xlsx"
    book(path, [["Total"], ["=1+1"]])
    assert any("formula" in w for w in run(path)[0].warnings)


def test_macro_workbook_is_saved_as_plain_xlsx(tmp_path):
    path = tmp_path / "p.xlsm"
    book(path, [HEADER, MARIA])
    out = run(path)[1]
    assert out.suffix == ".xlsx" and openpyxl.load_workbook(out)


def test_old_excel_says_what_to_do(tmp_path):
    path = tmp_path / "p.xls"
    path.write_bytes(b"x")
    assert ".xlsx" in redact_file(path, tmp_path / "o.xls", CONFIG).warnings[0]


# -- QuickBooks / bank downloads --------------------------------------------

@pytest.mark.parametrize("ext", [".qbo", ".ofx", ".qfx"])
def test_bank_download(tmp_path, ext):
    path = tmp_path / ("b" + ext)
    path.write_text("<BANKACCTFROM>\n<BANKID>021000021\n<ACCTID>000123456789\n<ACCTTYPE>CHECKING\n"
                    "</BANKACCTFROM>\n<TRNAMT>-45.10\n<FITID>202601050001\n")
    text = run(path)[1].read_text()
    assert "021000021" not in text and "<ACCTID>████████6789" in text
    assert "<TRNAMT>-45.10\n<FITID>202601050001\n" in text


def test_quickbooks_iif(tmp_path):
    path = tmp_path / "b.iif"
    path.write_text("!EMP\tNAME\tSSNO\tBANKACCT\nEMP\tMaria Lopez\t123-45-6789\t000123456789\n")
    text = run(path)[1].read_text()
    assert "Maria" not in text and "123-45" not in text and "00012345" not in text


def test_heading_words_inside_data_do_not_end_the_columns(tmp_path):
    path = tmp_path / "p.csv"
    path.write_text("Vendor,Tax ID,Type\nCustomer,98-7654321,Payee\nAcme,111223333,Payee\n")
    assert "11122" not in run(path)[1].read_text()


def test_date_after_the_word_account_stays():
    assert redact("Account opened 2026-01-05") == "Account opened 2026-01-05"


def test_landscape_pdf_stored_sideways(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    page.set_rotation(90)
    for r, row in enumerate([HEADER, MARIA, JOHN]):
        for c, value in enumerate(row):
            point = pymupdf.Point(40 + c * 130, 80 + r * 20) * page.derotation_matrix
            page.insert_text(point, value, rotate=90)
    doc.save(tmp_path / "p.pdf")
    assert_clean(pdf_text(run(tmp_path / "p.pdf")[1]))


def test_word_columns_lined_up_with_tabs(tmp_path):
    doc = docx.Document()
    for row in (HEADER, MARIA, JOHN):
        doc.add_paragraph("\t".join(row))
    doc.save(tmp_path / "p.docx")
    out = docx.Document(run(tmp_path / "p.docx")[1])
    assert_clean("\n".join(p.text for p in out.paragraphs))


def test_pdf_prose_below_a_name_column_stays(tmp_path):
    note = "Please call the office with any questions."
    make_pdf(tmp_path / "p.pdf", [[HEADER, MARIA, [note]]])
    assert note in pdf_text(run(tmp_path / "p.pdf")[1])


@pytest.mark.parametrize("name", ["van Dyke, Maria", "Ana de la Cruz", "O'BRIEN, SEAN P.", "José Núñez-Gil"])
def test_pdf_name_column_handles_real_names(tmp_path, name):
    make_pdf(tmp_path / "p.pdf", [[["Employee", "SSN"], [name, "123-45-6789"]]])
    assert name.split()[-1] not in pdf_text(run(tmp_path / "p.pdf")[1])


# -- places Word keeps text outside ordinary paragraphs ----------------------

def word_xml(path):
    import zipfile
    with zipfile.ZipFile(path) as z:
        return "\n".join(z.read(n).decode() for n in z.namelist() if n.endswith((".xml", ".rels")))


def append_xml(paragraph, xml):
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls
    paragraph._p.append(parse_xml(xml.replace("NS", nsdecls("w", "r"), 1)))


def test_word_link_text_and_target(tmp_path):
    doc = docx.Document()
    rid = doc.part.relate_to(
        "mailto:jane@example.com",
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
        is_external=True)
    append_xml(doc.add_paragraph("See "),
               f'<w:hyperlink NS r:id="{rid}"><w:r><w:t>SSN 123-45-6789</w:t></w:r></w:hyperlink>')
    doc.save(tmp_path / "p.docx")
    raw = word_xml(run(tmp_path / "p.docx")[1])
    assert "123-45" not in raw and "jane@example.com" not in raw


def test_word_text_box(tmp_path):
    doc = docx.Document()
    append_xml(doc.add_paragraph("Intro"),
               '<w:r NS><w:pict><w:txbxContent><w:p><w:r><w:t>SSN 123-45-6789</w:t></w:r></w:p>'
               '</w:txbxContent></w:pict></w:r>')
    doc.save(tmp_path / "p.docx")
    raw = word_xml(run(tmp_path / "p.docx")[1])
    assert "123-45" not in raw and "txbxContent" in raw


def test_word_unchecked_parts_are_reported(tmp_path):
    from PIL import Image
    Image.new("RGB", (40, 40)).save(tmp_path / "i.png")
    doc = docx.Document()
    doc.add_picture(str(tmp_path / "i.png"))
    append_xml(doc.add_paragraph(),
               '<w:del NS w:id="1" w:author="a"><w:r><w:delText>SSN 123-45-6789</w:delText></w:r></w:del>')
    doc.save(tmp_path / "p.docx")
    warnings = " ".join(run(tmp_path / "p.docx")[0].warnings)
    assert "picture" in warnings and "tracked changes" in warnings and "NOT checked" in warnings
