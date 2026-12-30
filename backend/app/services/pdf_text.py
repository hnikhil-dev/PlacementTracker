import re
from pathlib import Path
from xml.sax.saxutils import escape

import reportlab
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph


DEVANAGARI = re.compile(r"[\u0900-\u097f\u200c\u200d\ua8e0-\ua8ff]+")
DEVANAGARI_FONT = '<font name="PlacementDevanagari">'
FONT_DIR = Path(__file__).resolve().parents[1] / "assets" / "fonts"
VERA_DIR = Path(reportlab.__file__).with_name("fonts")

for name, path in (
    ("ReportRegular", VERA_DIR / "Vera.ttf"),
    ("ReportBold", VERA_DIR / "VeraBd.ttf"),
    ("PlacementDevanagari", FONT_DIR / "NotoSansDevanagari-Regular.ttf"),
    ("PlacementDevanagariBold", FONT_DIR / "NotoSansDevanagari-Bold.ttf"),
):
    pdfmetrics.registerFont(TTFont(name, str(path), shapable=True))

pdfmetrics.registerFontFamily("ReportRegular", normal="ReportRegular", bold="ReportBold")


def escape_pdf_text(text: str) -> str:
    return DEVANAGARI.sub(lambda match: f"{DEVANAGARI_FONT}{match[0]}</font>", escape(text))


def shaped_paragraph(text: str, style: ParagraphStyle) -> Paragraph:
    if DEVANAGARI_FONT in text:
        bold = style.fontName.endswith("Bold")
        if bold:
            text = text.replace(DEVANAGARI_FONT, '<font name="PlacementDevanagariBold">')
        # ReportLab activates shaping only when the base font supports it.
        style = ParagraphStyle(style.name, parent=style, shaping=1,
                               fontName="ReportBold" if bold else "ReportRegular")
    return Paragraph(text, style)
