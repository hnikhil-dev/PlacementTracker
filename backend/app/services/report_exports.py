import csv
from decimal import Decimal
from io import BytesIO, StringIO
import xlsxwriter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import LongTable, SimpleDocTemplate, Spacer, TableStyle

from .pdf_text import escape_pdf_text, shaped_paragraph


TITLE_COLOR = "#263b34"
HEADER_FILL = "#e9eeea"
NUMERIC = (int, float, Decimal)


def text_value(value):
    if value is None:
        return ""
    if isinstance(value, (float, Decimal)):
        return f"{value:.2f}"
    return str(value)


def csv_cell(value):
    if isinstance(value, str) and (value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(("=", "+", "-", "@"))):
        return "'" + value
    return text_value(value)


def csv_report(report):
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow([report["title"], "Academic year", csv_cell(report["year"])])
    for section in report["tables"]:
        writer.writerow([])
        writer.writerow([section["title"]])
        writer.writerow(section["columns"])
        writer.writerows([csv_cell(value) for value in row] for row in section["rows"])
    writer.writerow([])
    writer.writerows([note] for note in report["notes"])
    return output.getvalue().encode("utf-8-sig")


def excel_report(report):
    output = BytesIO()
    with xlsxwriter.Workbook(output, {"in_memory": True, "strings_to_formulas": False,
                                      "strings_to_urls": False, "strings_to_numbers": False}) as book:
        title = book.add_format({"font_size": 14, "bold": True, "font_color": TITLE_COLOR})
        header = book.add_format({"bold": True, "bg_color": HEADER_FILL, "text_wrap": True, "valign": "vcenter"})
        decimal = book.add_format({"num_format": "0.00", "valign": "top"})
        entry = book.add_format({"text_wrap": True, "valign": "top"})
        note_format = book.add_format({"text_wrap": True, "italic": True, "font_color": "#46564d"})
        for index, section in enumerate(report["tables"]):
            name = "Summary" if index == 0 and report["title"] == "Annual summary" else section["title"]
            sheet = book.add_worksheet(name[:31])
            sheet.write_string(0, 0, section["title"], title)
            sheet.write_string(1, 0, f"Academic year {report['year']}")
            sheet.hide_gridlines(2)
            columns, rows = section["columns"], section["rows"]
            sheet.write_row(3, 0, columns, header)
            sheet.set_row(3, 28)
            widths = []
            for column, label in enumerate(columns):
                lengths = [len(text_value(row[column])) for row in rows]
                width = min(44, max(14, len(label) + 2, max(lengths, default=0) + 2))
                widths.append(width)
                sheet.set_column(column, column, width, entry)
            for row_number, row in enumerate(rows, start=4):
                lines = 1
                for column, value in enumerate(row):
                    if isinstance(value, NUMERIC):
                        style = decimal if isinstance(value, (Decimal, float)) else entry
                        sheet.write_number(row_number, column, float(value), style)
                    elif value is not None:
                        sheet.write_string(row_number, column, str(value), entry)
                        lines = max(lines, (len(str(value)) // (widths[column] - 3)) + 1)
                sheet.set_row(row_number, 15 * lines + 4)
            sheet.freeze_panes(4, 0)
            if rows:
                sheet.autofilter(3, 0, 3 + len(rows), len(columns) - 1)
        notes = book.add_worksheet("Notes")
        notes.set_column(0, 0, 110)
        notes.write_string(0, 0, "How the report is counted", title)
        for row, note in enumerate(report["notes"], start=2):
            notes.write_string(row, 0, note, note_format)
            notes.set_row(row, 32)
    return output.getvalue()


def pdf_report(report):
    output = BytesIO()
    doc = SimpleDocTemplate(output, pagesize=landscape(A4), leftMargin=34, rightMargin=34,
                            topMargin=30, bottomMargin=34, title=report["title"])
    body = ParagraphStyle("Report cell", fontName="ReportRegular", fontSize=10, leading=14,
                          textColor=colors.HexColor("#172621"))
    heading = ParagraphStyle("Report heading", parent=body, fontName="ReportBold", fontSize=20, leading=25)
    subhead = ParagraphStyle("Report section", parent=body, fontName="ReportBold", fontSize=13, leading=17,
                             spaceBefore=14, spaceAfter=6, keepWithNext=True)
    label = ParagraphStyle("Column label", parent=body, fontName="ReportBold")
    number = ParagraphStyle("Report number", parent=body, alignment=2)
    small_note = ParagraphStyle("Report note", parent=body, fontSize=9, leading=12)

    def paragraph(value, style=body):
        # User-entered university names can contain characters that ReportLab parses as markup.
        return shaped_paragraph(escape_pdf_text(text_value(value)).replace("\n", "<br/>") or " ", style)

    def footer(canvas, document):
        canvas.setFont("ReportRegular", 9)
        canvas.setFillColor(colors.HexColor("#46564d"))
        canvas.drawRightString(document.pagesize[0] - 34, 18, f"Page {document.page}")

    def section_flowables(section, width):
        flowables = []
        if section["title"] != report["title"]:
            flowables.append(paragraph(section["title"], subhead))
        if not section["rows"]:
            return [*flowables, paragraph("No records for this academic year.")]
        columns = section["columns"]
        rows = [[paragraph(column, label) for column in columns]]
        rows += [[paragraph(value, number if isinstance(value, NUMERIC) else body) for value in row]
                 for row in section["rows"]]
        wide = {"Student", "Institution", "Course", "Company", "Role", "Metric", "Measure", "Branch"}
        weights = [1.6 if column in wide else 1 for column in columns]
        display = LongTable(rows, colWidths=[width * weight / sum(weights) for weight in weights],
                            repeatRows=1, splitInRow=1, hAlign="LEFT")
        display.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(HEADER_FILL)),
            ("LINEBELOW", (0, 0), (-1, 0), 0.7, colors.HexColor("#b7c4bb")),
            ("LINEBELOW", (0, 1), (-1, -1), 0.35, colors.HexColor("#dae1db")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        return [*flowables, display]

    story = [paragraph(report["title"], heading), Spacer(1, 5),
             paragraph(f"Academic year {report['year']}"), Spacer(1, 8)]
    sections = report["tables"]
    if report["title"] == "Annual summary":
        width = (doc.width - 18) / 2
        outcomes = dict(sections[0], title="Student outcomes")
        panels = LongTable([[section_flowables(outcomes, width), "", section_flowables(sections[1], width)]],
                           colWidths=[width, 18, width], hAlign="LEFT")
        panels.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ]))
        story.append(panels)
        sections = sections[2:]
    for section in sections:
        story.extend(section_flowables(section, doc.width))
    story.append(paragraph("How the report is counted", subhead))
    for note in report["notes"]:
        story.extend([paragraph(note, small_note), Spacer(1, 4)])
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return output.getvalue()


def render_report(report, format):
    return {"csv": csv_report, "xlsx": excel_report, "pdf": pdf_report}[format](report)
