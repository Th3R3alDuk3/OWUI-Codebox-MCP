# Text in images

Two OCR engines run offline. RapidOCR reads photos, screenshots and skewed or
noisy scans reliably, in Latin script, Chinese and Japanese, but not Cyrillic
or Greek. Tesseract (`pytesseract`, `lang="deu+eng"`) suits clean German or
English scans and makes searchable PDFs.

```python
from rapidocr import RapidOCR

ocr = RapidOCR(params={"Global.log_level": "warning"})

result = ocr("photo.jpg")
lines = result.txts or ()
```

`ocr` also takes image bytes or a NumPy array. `result.boxes` holds each
line's four corners and `result.scores` its confidence; to rebuild a table,
group the boxes into rows by their top edge.

For PDFs, use a page's text layer and OCR only pages without one:

```python
import numpy as np
import pymupdf

pages = []
for page in pymupdf.open("scan.pdf"):
    text = page.get_text()
    if not text.strip():
        pix = page.get_pixmap(dpi=200)
        image = np.frombuffer(pix.samples, np.uint8).reshape(
            pix.height, pix.width, pix.n)
        text = "\n".join(ocr(image).txts or ())
    pages.append(text)
```

A dense A4 page takes about 5 s on 2 vCPUs, so OCR long scans in batches
across calls. For a searchable PDF of a clean scan,
`pytesseract.image_to_pdf_or_hocr(image, extension="pdf", lang="deu+eng")`
returns the PDF's bytes.
