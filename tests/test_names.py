"""Names without a label: statement address blocks, memos, repeats."""

import docx
import openpyxl
import pymupdf
import pytest

from redactor.config import RedactionConfig
from redactor.ocr import ocr_available
from redactor.pipeline import redact_file
from redactor.text_redactor import redact_text

CONFIG = RedactionConfig(use_nlp=False)
STATEMENT = [
    "FIRST NATIONAL BANK",
    "Statement Period 01/01/2026 to 01/31/2026",
    "",
    "MARIA T LOPEZ",
    "BLUE HERON DESIGN LLC",
    "123 W 5TH AVE APT 4",
    "DALLAS TX 75201-1234",
    "",
    "Date    Description    Amount",
    "01/05 ZELLE PAYMENT TO JOHN SMITH 500.00",
    "01/06 OFFICE DEPOT DALLAS TX 45.10",
    "01/07 Online transfer from Blue Heron Design LLC 90.00",
    "01/08 PAYROLL INDN:MARIA LOPEZ CO ID:XX PPD",
]
GONE = ["MARIA", "LOPEZ", "HERON", "Heron", "JOHN", "SMITH"]
KEPT = ["FIRST NATIONAL BANK", "Statement Period", "DALLAS TX 75201-1234", "OFFICE DEPOT", "500.00"]


def redact(text):
    return redact_text(text, CONFIG)[0]


def run(path, config=CONFIG):
    out = path.with_name("out" + path.suffix)
    report = redact_file(path, out, config)
    assert not report.error, report.error
    return out


def check(text):
    assert [s for s in GONE if s in text] == []
    assert [s for s in KEPT if s not in text] == []


def statement_pdf(path):
    doc = pymupdf.open()
    page = doc.new_page()
    for i, line in enumerate(STATEMENT):
        page.insert_text((60, 80 + i * 16), line, fontsize=11)
    page.insert_text((380, 128), "Page 1 of 3", fontsize=11)
    doc.save(path)


def test_pdf_statement(tmp_path):
    statement_pdf(tmp_path / "s.pdf")
    check("\n".join(p.get_text() for p in pymupdf.open(run(tmp_path / "s.pdf"))))


@pytest.mark.skipif(not ocr_available(), reason="needs Tesseract")
def test_scanned_statement(tmp_path):
    import io
    import pytesseract
    from PIL import Image
    statement_pdf(tmp_path / "s.pdf")
    pymupdf.open(tmp_path / "s.pdf")[0].get_pixmap(dpi=200).save(tmp_path / "s.png")
    text = pytesseract.image_to_string(Image.open(run(tmp_path / "s.png")))
    assert [s for s in GONE if s in text] == []
    assert "FIRST NATIONAL BANK" in text


def test_text_statement(tmp_path):
    (tmp_path / "s.txt").write_text("\n".join(STATEMENT))
    check(run(tmp_path / "s.txt").read_text())


def test_word_statement(tmp_path):
    doc = docx.Document()
    for line in STATEMENT:
        doc.add_paragraph(line)
    doc.save(tmp_path / "s.docx")
    check("\n".join(p.text for p in docx.Document(run(tmp_path / "s.docx")).paragraphs))


def test_excel_statement(tmp_path):
    wb = openpyxl.Workbook()
    for line in STATEMENT:
        wb.active.append([line])
    wb.save(tmp_path / "s.xlsx")
    ws = openpyxl.load_workbook(run(tmp_path / "s.xlsx")).active
    check("\n".join(str(c.value or "") for row in ws for c in row))


def test_csv_memos(tmp_path):
    (tmp_path / "s.csv").write_text(
        "Date,Description,Amount\n01/05/2026,ZELLE TO MARIA LOPEZ CONF 8K2,-500.00\n"
        "01/06/2026,Transfer from John Q. Smith Jr.,20.00\n01/07/2026,SHELL OIL DALLAS TX,30.00\n")
    text = run(tmp_path / "s.csv").read_text()
    assert [s for s in ("MARIA", "LOPEZ", "John", "Smith") if s in text] == []
    assert "SHELL OIL DALLAS TX,30.00" in text and "CONF 8K2" in text


@pytest.mark.parametrize("heading", [
    "Customer Full Name", "Paid To", "Bill To", "Contact", "Name on Account", "Account Holder",
    "Employee Name (Last Suffix, First MI)", "Recipient Name", "Owner"])
def test_more_name_headings(heading):
    assert "Zzyx" not in redact_text(f'"{heading}",Hours\nZzyx Qwerty,40\n', CONFIG, ".csv")[0]


@pytest.mark.parametrize("text", [
    "Check 1024 Maria Lopez", "LOPEZ, MARIA", "Ana de la Cruz", "SEAN O'BRIEN", "Mary-Ann Smith-Jones",
    "José García", "Maria Green", "MARK LOPEZ", "Bill Robinson", "Dana Le",
    "Aadhya Parmar", "XIUYING ZHANG", "Minh Đặng", "Jacobo Carreón", "Oluwaseun Adeyemi", "Account Holder: XANTHIPPE ZZYX", "ZELLE FROM PRIYA ZZYX", "Pay to the order of ZOLA ZZYX"])
def test_names_in_running_text(text):
    out = redact(text)
    last = text.replace(",", "").split()[-1]
    assert last not in out and text.split()[-2] not in out.split() or "of" == text.split()[-2]


@pytest.mark.parametrize("text", [
    "ACH DEBIT CHASE CARD PAYMENT", "ONLINE BILL PAYMENT", "TRANSFER TO SAVINGS ACCOUNT", "ZELLE TRANSFER FEE",
    "Virginia Beach VA", "SAN JOSE CA", "Beginning Balance", "Ending Balance", "Service Charge Summary",
    "WALMART SUPERCENTER", "HOME DEPOT", "Morgan Stanley", "Charles Schwab", "JOHN DEERE", "JACKSON HEWITT",
    "May Statement", "Office Supplies", "Total Deposits", "Page 1 of 3", "Rent Expense", "Will Call",
    "Accounts Payable", "Cost of Goods Sold", "Mark Paid", "Grand Total", "Net Income", "Bank of America",
    "Wells Fargo Bank", "Capital One", "American Express", "Payroll Tax", "Lowe's Home Centers", "Trader Joe's",
    "Dallas TX 75201-1234", "St Paul MN", "Delta Air Lines", "Daily Ledger Balance", "Checks Paid",
    "Direct Deposit", "Interest Earned", "Mobile Deposit", "Purchase Authorized", "Credit Card Payment",
    "BENJAMIN MOORE", "Hilton Garden Inn", "ST LOUIS MO", "Fort Wayne IN", "Olive Garden", "Mark Up",
    "Virginia West", "Bill Payment", "Member FDIC", "Grant Income", "Chase Sapphire",
    "Royal Farm", "Ruby Salon", "Grace Church", "Holly Grill"])
def test_everyday_statement_words_stay(text):
    assert redact(text) == text


def test_ssn_with_one_separator_needs_a_label():
    assert "123" not in redact("SSN 123456789")


def test_always_hide_words(tmp_path):
    config = RedactionConfig(categories=[], words=["Blue Heron", "zzyx"])
    (tmp_path / "s.txt").write_text("BLUE  HERON design, Zzyx and zzyxes\n")
    assert run(tmp_path / "s.txt", config).read_text() == "███████████ design, ████ and zzyxes\n"
