"""Paginated in-memory incident snapshots. No model, filesystem or network access."""
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib.colors import HexColor, white
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, TableStyle

from src.explainability.incident import analyze_incident

INK = HexColor("#142D42")
TEAL = HexColor("#08786F")
MUTED = HexColor("#475F73")
PALE = HexColor("#EDF5F6")
WIDTH = 498


def style(name, size, color=INK, bold=False, **kwargs):
    return ParagraphStyle(name, fontName="Helvetica-Bold" if bold else "Helvetica",
                          fontSize=size, leading=size*1.3, textColor=color, **kwargs)


TITLE = style("title", 22, bold=True, spaceAfter=3)
SECTION = style("section", 12, TEAL, True, keepWithNext=True, spaceBefore=12, spaceAfter=4)
BODY = style("body", 9.5, spaceAfter=4)
NOTE = style("note", 8.5, MUTED, spaceAfter=4)
CELL = style("cell", 8.5)
HEADER = style("header", 8.5, white, True)


def paragraph(value, fmt=BODY):
    # Built-in PDF fonts use WinAnsi. Keep unsupported identifiers recoverable
    # as literal escapes and never interpret user headers as ReportLab markup.
    text = str(value).encode("cp1252", "backslashreplace").decode("cp1252")
    return Paragraph(escape(text), fmt)


def table(headers, rows, widths):
    cells = [[paragraph(h, HEADER) for h in headers]]
    cells.extend([paragraph(v, CELL) for v in row] for row in rows)
    return LongTable(cells, colWidths=widths, repeatRows=1, hAlign="LEFT", style=TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), INK),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [PALE, white]),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))


def number(value, spec=".4g"):
    return "N/A" if value is None else format(value, spec)


def render(report, history):
    run, alert = report["run"], report["alert"]
    risk, m = run["risk"], run["metrics"]
    analysis = analyze_incident(report)
    key = run["id"]
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=42, rightMargin=42,
                            topMargin=55, bottomMargin=48, author="DriftWatch",
                            title=f"DriftWatch incident report - Run {key}")

    def frame(canvas, document):
        canvas.saveState()
        canvas.setFillColor(TEAL)
        canvas.rect(48, 798, WIDTH, 2, fill=1, stroke=0)
        canvas.setFont("Helvetica-Bold", 10)
        canvas.drawString(48, 808, "DRIFTWATCH    /    MONITORING")
        canvas.setFont("Helvetica", 9)
        canvas.setFillColor(MUTED)
        canvas.drawRightString(546, 808, f"RUN  #{key}")
        canvas.drawString(48, 30, "DriftWatch    /    Stored monitoring evidence    /    UTC")
        canvas.drawRightString(546, 30, f"Page {document.page}")
        canvas.restoreState()

    story = [paragraph("Incident report", TITLE),
             paragraph(f"{run['source']}   /   Window {run['window']}   /   {run['rows']:,} rows", BODY),
             paragraph(f"Recorded {run['created_at']}   |   Resolved {alert['resolved_at'] or 'N/A'}", NOTE),
             table(["Decision", "Drift status", "Max PSI", "Anomalies", "MAE"],
                   [[alert["level"].replace("_", " "), run["status"].replace("_", " "),
                     number(m.get("max_psi")), number(m.get("anomaly_rate"), ".2%"),
                     number(m.get("rolling_mae"))]], [133, 133, 72, 86, 74]),
             paragraph("Signals: " + (", ".join(alert["reasons"]) or "none") +
                       "   |   Confirmed: " + (", ".join(alert["confirmed"]) or "none")),
             paragraph(f"Missing cells: {number(m.get('missing_count'), '.0f')}   /   "
                       f"Range errors: {number(m.get('range_error_count'), '.0f')}   /   "
                       f"Scored rows: {number(m.get('scored_count'), '.0f')}   /   N/A = unavailable", NOTE),
             paragraph("Recommended checks", SECTION)]
    for i, action in enumerate(analysis["actions"], 1):
        story.append(paragraph(f"{i}.   {action}"))

    ranked = analysis["contributions"]
    story.append(paragraph("Ranked feature contributions", SECTION))
    if ranked:
        story.append(table(["Rank", "Feature", "Shift share", "JS bits", "Severity"],
                           [[i, f["name"], number(f["share"], ".2%"), number(f["js"]), f["severity"]]
                            for i, f in enumerate(ranked, 1)], [40, 225, 80, 70, 83]))
        story.append(paragraph("Share is each flagged feature's fraction of summed Jensen-Shannon "
                               "divergence. Signals may overlap and do not prove causation.", NOTE))
    else:
        story.append(paragraph("No flagged feature has a recorded JS score."))
    story.append(paragraph("Drift evidence", SECTION))
    if report["features"]:
        rows = []
        for f in report["features"]:
            flag = {True: "Flagged", False: "Clear", None: "Untested"}[f["drift"]]
            test = "KS" if f["test"] == "ks" else "Chi-sq"
            rows.append([f["name"], flag, test + ("*" if f.get("sparse_expected") else ""),
                         number(f["statistic"]), number(f["q_value"]), number(f["psi"]),
                         number(f["js"]), f"{f['reference_n']} / {f['current_n']}"])
        story.append(table(["Feature", "Result", "Test", "Statistic", "BH q", "PSI", "JS bits", "Ref / now"],
                           rows, [110, 55, 45, 58, 53, 51, 53, 73]))
        story.append(paragraph("BH q = adjusted p-value. Ref / now = observed sample counts. "
                               "* Sparse expected counts weaken the chi-square approximation.", NOTE))
    else:
        story.append(paragraph("No feature measurements were recorded for this run."))

    story.append(paragraph("Model B   /   EXPERIMENTAL", SECTION))
    story.append(paragraph(f"Failure probability: {number(risk['probability'], '.2%')}   /   {risk['status']}"))
    if analysis["effects"]:
        story.append(table(["Monitoring input", "Signed effect (pp)"],
                           [[name, f"{100*value:+.3f}"] for name, value in analysis["effects"]], [365, 133]))
        story.append(paragraph("Original probability minus the estimate after replacing one input "
                               "with its training median. Percentage-point effects are not additive.", NOTE))

    story.append(paragraph("Alert history", SECTION))
    story.append(paragraph("Up to 10 decisions for this source through the selected run, newest first. "
                           "Resolution times reflect current records. Uploads may cover different datasets.", NOTE))
    story.append(table(["Run", "Recorded UTC", "Decision", "Signals", "Resolved UTC"],
                       [[h["run_id"], h["created_at"][:19].replace("T", " "), h["level"].replace("_", " "),
                         ", ".join(h["reasons"]) or "None",
                         h["resolved_at"][:19].replace("T", " ") if h["resolved_at"] else "-"]
                        for h in history], [38, 104, 108, 144, 104]))
    doc.build(story, onFirstPage=frame, onLaterPages=frame)
    return buffer.getvalue()
