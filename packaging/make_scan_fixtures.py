"""Write fake scans, a bank statement and a payroll workbook for the packaged-app check."""

import sys
from pathlib import Path

import openpyxl
import pymupdf

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)

src = pymupdf.open()
page = src.new_page(width=400, height=120)
page.insert_text((20, 60), "SSN: 123-45-6789", fontsize=20)
png = page.get_pixmap(dpi=200).tobytes("png")
(out / "photo.png").write_bytes(png)

for name, text in (("scanned.pdf", ""), ("mixed.pdf", "Please see the attached card below.")):
    doc = pymupdf.open()
    page = doc.new_page()
    if text:
        page.insert_text((72, 72), text)
    page.insert_image(pymupdf.Rect(72, 100, 472, 220), stream=png)
    doc.save(out / name)

doc = pymupdf.open()
page = doc.new_page()
for i, line in enumerate(("MARIA LOPEZ", "123 MAIN ST APT 4", "DALLAS TX 75201-1234", "",
                          "01/05 ZELLE PAYMENT TO JOHN SMITH 500.00")):
    page.insert_text((72, 100 + 14 * i), line)
doc.save(out / "statement.pdf")

book = openpyxl.Workbook()
book.active.append(["Employee", "Account Number", "Net Pay"])
book.active.append(["Maria Lopez", 555000123456, 1850])
book.save(out / "payroll.xlsx")
