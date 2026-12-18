# Documents

Everything below runs offline. `!markitdown file.docx` prints DOCX, PPTX, XLSX
and PDF files as Markdown; `pd.read_excel(path, engine="calamine")` also reads
.xls, .xlsb and .ods.

## Converting with LibreOffice

```python
import subprocess

subprocess.run(["soffice", "--headless", "--convert-to", "pdf",
                "--outdir", "out", "report.docx"], check=True)
```

It also turns legacy .doc and .ppt into .docx and .pptx. Convert one after
another: parallel runs fail silently. Calibri, Cambria, Arial, Times New Roman
and Courier New keep their real widths.

## PDF

For laid-out documents, write HTML and CSS, with Jinja2 for data, and render
them with WeasyPrint; use reportlab for exact positioning. From Markdown:
`pandoc notes.md -o notes.pdf --pdf-engine=weasyprint`; there is no LaTeX.
reportlab's built-in fonts draw characters such as ₂ as black boxes, so
register a TrueType font:

```python
from reportlab.pdfbase.pdfmetrics import registerFont
from reportlab.pdfbase.ttfonts import TTFont

registerFont(TTFont("DejaVu", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"))
```

## Excel

Write formulas rather than computed values. openpyxl stores them without
results, so recalculate a copy with LibreOffice and check it for errors:

```python
import subprocess
from openpyxl import load_workbook

subprocess.run(["soffice", "--headless", "--convert-to", "xlsx",
                "--outdir", "/tmp/recalc", "report.xlsx"], check=True)

book = load_workbook("/tmp/recalc/report.xlsx", data_only=True)
print([f"{sheet.title}!{cell.coordinate} {cell.value}"
       for sheet in book for row in sheet.iter_rows() for cell in row
       if cell.data_type == "e"])
```

Functions newer than Excel 2007 need the `_xlfn.` prefix, as in
`=_xlfn.XLOOKUP(...)`. SORT, UNIQUE, FILTER and SEQUENCE fill only their
first cell, so sort and filter in pandas instead.

## PowerPoint

python-pptx starts with a 4:3 slide, and its placeholders do not follow a new
size. For 16:9:

```python
from pptx import Presentation
from pptx.util import Inches

deck = Presentation()
scale = Inches(13.333) / deck.slide_width
deck.slide_width = Inches(13.333)

# Layouts first: unset positions are inherited from the master.
for owner in [*deck.slide_layouts, deck.slide_master]:
    for shape in owner.placeholders:
        left, top, width, height = shape.left, shape.top, shape.width, shape.height
        shape.left, shape.top = int(left * scale), top
        shape.width, shape.height = int(width * scale), height
```

Use native charts (`shapes.add_chart`) so they stay editable. Text neither
shrinks nor warns, so keep slides short. After converting the deck to PDF,
find text that runs off a slide:

```python
import pymupdf

for number, page in enumerate(pymupdf.open("out/deck.pdf"), 1):
    blocks = page.get_text("blocks", clip=pymupdf.INFINITE_RECT())
    if any(block[3] > page.rect.height for block in blocks):
        print("slide", number, "overflows")
```
