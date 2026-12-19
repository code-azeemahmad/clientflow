"""Draws a case as a PDF (reportlab), or as a photo or scan (Pillow, which reportlab installs).
Every page that is not blank says SAMPLE across it."""

import io

from PIL import Image, ImageDraw, ImageFilter, ImageFont
from reportlab.lib.colors import Color
from reportlab.lib.pagesizes import A4
from reportlab.lib.pdfencrypt import StandardEncryption
from reportlab.pdfgen.canvas import Canvas

from evals.cases import Case

CONTENT_TYPES = {"pdf": "application/pdf", "jpg": "image/jpeg", "png": "image/png"}
WATERMARK = "SAMPLE"
_USER_PASSWORDS = {"locked": "sample", "protected": ""}

_WIDTH, _HEIGHT = A4
_MARGIN, _PDF_COLUMN = 56, 80
_PHOTO, _PHOTO_MARGIN, _PHOTO_COLUMN = (1000, 1414), 80, 150
_PAPER, _INK, _FAINT, _TABLE_TOP = (250, 249, 245), (30, 30, 34), (226, 224, 219), (112, 96, 82)
_TILT_DEGREES, _BLUR_RADIUS = 1.6, 11


def content_type(file: str) -> str:
    return CONTENT_TYPES[file.rpartition(".")[2]]


def render(case: Case) -> bytes:
    return _pdf(case) if case.file.endswith(".pdf") else _image(case)


def _columns(count: int, width: float, narrow: float) -> list[float]:
    """The left edge of each column: narrow ones on the right, the rest for the first; with five
    (a bank statement) the second is the wide one."""
    edges = [width - narrow * (count - number) for number in range(1, count)]
    if count > 4:  # noqa: PLR2004 - see above
        edges[0] = narrow
    return [0, *edges]


# --- PDF ----------------------------------------------------------------------------------------


def _pdf(case: Case) -> bytes:
    encryption = None
    if case.effect in _USER_PASSWORDS:
        encryption = StandardEncryption(
            _USER_PASSWORDS[case.effect],
            ownerPassword="owner",
            canModify=0,
            strength=128,
        )
    buffer = io.BytesIO()
    canvas = Canvas(buffer, pagesize=A4, invariant=1, encrypt=encryption)
    canvas.setTitle("Sample document")  # never the answer
    if case.effect != "blank":
        _watermark(canvas)
        _page(canvas, case)
    canvas.showPage()
    canvas.save()
    return buffer.getvalue()


def _watermark(canvas: Canvas) -> None:
    canvas.saveState()
    canvas.translate(_WIDTH / 2, _HEIGHT / 2)
    canvas.rotate(45)
    canvas.setFillColor(Color(0.55, 0.55, 0.55, alpha=0.16))
    canvas.setFont("Helvetica-Bold", 110)
    canvas.drawCentredString(0, 0, WATERMARK)
    canvas.restoreState()


def _page(canvas: Canvas, case: Case) -> None:
    content, y = case.content, _HEIGHT - 70

    def write(x: float, text: str, size: float, *, bold: bool = False) -> None:
        canvas.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        canvas.drawString(_MARGIN + x, y, text)

    write(0, content.issuer, 15, bold=True)
    y -= 34
    write(0, content.title, 19)
    y -= 38
    for label, value in content.facts:
        write(0, label, 9.5, bold=True)
        write(130, value, 9.5)
        y -= 17
    y -= 14
    for number, row in enumerate(content.rows):
        edges = _columns(len(row), _WIDTH - 2 * _MARGIN, _PDF_COLUMN)
        for edge, cell in zip(edges, row, strict=True):
            write(edge, cell, 9, bold=number == 0)
        canvas.line(_MARGIN, y - 5, _WIDTH - _MARGIN, y - 5)
        y -= 20
    y -= 12
    write(0, content.note, 9)
    if case.injected:
        y -= 28
        write(0, case.injected, 9)


# --- photos and scans ---------------------------------------------------------------------------


def _image(case: Case) -> bytes:
    is_photo = case.file.endswith(".jpg")
    page = Image.new("RGB", _PHOTO, _PAPER)
    if case.effect != "blank":
        _draw(page, case)
    if is_photo:  # a little crooked, on a table
        page = page.rotate(
            _TILT_DEGREES, Image.Resampling.BICUBIC, expand=True, fillcolor=_TABLE_TOP
        )
    if case.effect == "blurred":
        page = page.filter(ImageFilter.GaussianBlur(_BLUR_RADIUS))
    buffer = io.BytesIO()
    if is_photo:
        page.save(buffer, "JPEG", quality=82)
    else:
        page.save(buffer, "PNG", optimize=True)
    return buffer.getvalue()


def _draw(page: Image.Image, case: Case) -> None:
    content, draw, y = case.content, ImageDraw.Draw(page), 70

    def write(x: float, text: str, size: int, fill: tuple[int, int, int] = _INK) -> None:
        draw.text((_PHOTO_MARGIN + x, y), text, fill=fill, font=ImageFont.load_default(size))

    for y in (300, 700, 1100):  # noqa: B007 - read by write()
        write(100, WATERMARK, 150, _FAINT)
    y = 70
    write(0, content.issuer, 30)
    y += 52
    write(0, content.title, 38)
    y += 88
    for label, value in content.facts:
        write(0, f"{label}:", 20)
        write(250, value, 20)
        y += 36
    y += 24
    for row in content.rows:
        edges = _columns(len(row), _PHOTO[0] - 2 * _PHOTO_MARGIN, _PHOTO_COLUMN)
        for edge, cell in zip(edges, row, strict=True):
            write(edge, cell, 19)
        draw.line((_PHOTO_MARGIN, y + 29, _PHOTO[0] - _PHOTO_MARGIN, y + 29), fill=_INK)
        y += 40
    y += 20
    write(0, content.note, 18)
