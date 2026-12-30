import io
import hashlib
import datetime
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.units import mm
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Spacer, HRFlowable, Table, TableStyle

from .pdf_text import escape_pdf_text, shaped_paragraph as Paragraph


def _p(text: str | None) -> str:
    return escape_pdf_text(str(text or ""))


def generate_ats_resume_pdf(payload: dict) -> bytes:
    """
    Server-side ATS Resume PDF Generator (Loopholes 1.4 & 1.5).
    Pulls verified academic marks from the database or application snapshot and clearly separates
    Portal-Assessed Verified Skills from Additional Self-Reported Skills.
    """
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title=f"{payload.get('full_name', 'Student')} - ATS Resume",
    )

    template = (payload.get("selected_template") or "ats-classic").lower()
    accent = colors.HexColor("#1a7a32") if template == "ats-modern" else (
        colors.HexColor("#1e3a8a") if template == "ats-compact" else colors.HexColor("#1e293b")
    )
    muted = colors.HexColor("#475569")
    border_col = colors.HexColor("#cbd5e1")

    styles = getSampleStyleSheet()
    name_style = ParagraphStyle(
        "NameHeader", parent=styles["Heading1"], fontName="Helvetica-Bold",
        fontSize=18, leading=22, textColor=accent, spaceAfter=2,
    )
    headline_style = ParagraphStyle(
        "Headline", parent=styles["Normal"], fontName="Helvetica-Bold",
        fontSize=10, leading=13, textColor=muted, spaceAfter=4,
    )
    meta_style = ParagraphStyle(
        "Meta", parent=styles["Normal"], fontName="Helvetica",
        fontSize=8.8, leading=12, textColor=muted, spaceAfter=6,
    )
    sec_style = ParagraphStyle(
        "SectionTitle", parent=styles["Heading2"], fontName="Helvetica-Bold",
        fontSize=10.5, leading=14, textColor=accent, spaceBefore=8, spaceAfter=3,
    )
    body_style = ParagraphStyle(
        "Body", parent=styles["Normal"], fontName="Helvetica",
        fontSize=9.2, leading=13, textColor=colors.HexColor("#0f172a"), spaceAfter=3,
    )
    sub_bold = ParagraphStyle(
        "SubBold", parent=styles["Normal"], fontName="Helvetica-Bold",
        fontSize=9.4, leading=13, textColor=colors.HexColor("#0f172a"), spaceAfter=1,
    )
    footer_style = ParagraphStyle(
        "Footer", parent=styles["Normal"], fontName="Helvetica",
        fontSize=7.5, leading=10, textColor=colors.HexColor("#64748b"), spaceBefore=10,
    )

    story = []
    full_name = payload.get("full_name") or "Student"
    email = payload.get("email") or ""
    resume = payload.get("resume") or {}
    acad = payload.get("academics") or {}

    # Header
    story.append(Paragraph(_p(full_name), name_style))
    if resume.get("headline"):
        story.append(Paragraph(_p(resume["headline"]), headline_style))

    contact_parts = [p for p in [
        email,
        resume.get("phone"),
        resume.get("linkedin_url"),
        resume.get("github_url"),
        resume.get("portfolio_url"),
    ] if p and str(p).strip()]
    if contact_parts:
        story.append(Paragraph(_p(" | ".join(contact_parts)), meta_style))

    story.append(HRFlowable(width="100%", thickness=1.2, color=accent, spaceAfter=6))

    # Career Objective
    if resume.get("career_objective"):
        story.append(Paragraph("CAREER OBJECTIVE", sec_style))
        story.append(Paragraph(_p(resume["career_objective"]), body_style))

    # Verified Academic Credentials (pulled directly from Exam-Verified DB / Snapshot)
    story.append(Paragraph("ACADEMIC CREDENTIALS", sec_style))
    ver_badge = "Exam-Verified & Locked" if (acad.get("verification_status") == "Verified") else f"Status: {acad.get('verification_status') or 'Pending'}"
    branch_str = acad.get("branch_name") or acad.get("branch_code") or "Engineering"
    dse_tag = "Direct Second Year (DSE)" if acad.get("is_dse") else "Regular Entry"
    study_yr = f"Year {acad.get('study_year')}" if acad.get("study_year") else ""
    batch_yr = f"Batch {acad.get('batch_year')}" if acad.get("batch_year") else ""
    roll_str = f"Roll No: {acad.get('roll_number')}" if acad.get("roll_number") else ""

    header_line = " | ".join([x for x in [branch_str, study_yr, batch_yr, dse_tag, roll_str, ver_badge] if x])
    story.append(Paragraph(_p(header_line), sub_bold))

    sec_label = "Diploma %" if acad.get("is_dse") else "12th %"
    sec_val = acad.get("diploma_pct") if acad.get("is_dse") else acad.get("twelfth_pct")
    acad_rows = [[
        "10th %",
        sec_label,
        "Aggregate %",
        "CGPA",
        "Active ATKTs",
    ], [
        f"{acad['tenth_pct']}%" if acad.get("tenth_pct") is not None else "—",
        f"{sec_val}%" if sec_val is not None else "—",
        f"{acad['aggregate_pct']}%" if acad.get("aggregate_pct") is not None else "—",
        f"{acad['cgpa']}" if acad.get("cgpa") is not None else "—",
        str(acad["active_atkt_count"]) if acad.get("active_atkt_count") is not None else "—",
    ]]
    t = Table(acad_rows, colWidths=[33 * mm, 36 * mm, 36 * mm, 33 * mm, 38 * mm])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f1f5f9")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#334155")),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("GRID", (0, 0), (-1, -1), 0.5, border_col),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(t)
    story.append(Spacer(1, 4))

    # Skills Section (Loophole 1.5: clearly split Verified vs Additional Self-Reported)
    verified_skills = payload.get("verified_skills") or []
    self_skills = payload.get("self_reported_skills") or []
    verified_lower = {s.lower() for s in verified_skills}
    additional_skills = [s for s in self_skills if s.lower() not in verified_lower][:15]

    story.append(Paragraph("TECHNICAL SKILLS", sec_style))
    if verified_skills:
        story.append(Paragraph(
            f"<b>Verified Skills (Portal Assessed):</b> {_p(', '.join(verified_skills))}",
            body_style,
        ))
    else:
        story.append(Paragraph("<b>Verified Skills (Portal Assessed):</b> None yet", body_style))

    if additional_skills:
        story.append(Paragraph(
            f"<b>Additional Self-Reported Skills:</b> {_p(', '.join(additional_skills))}",
            body_style,
        ))

    # Projects
    projects = resume.get("projects") or []
    if projects:
        story.append(Paragraph("PROJECTS", sec_style))
        for proj in projects:
            if not isinstance(proj, dict):
                continue
            title = proj.get("title") or "Project"
            role = proj.get("role")
            dur = proj.get("duration")
            stack = proj.get("tech_stack")
            header = " — ".join([x for x in [title, role, dur] if x])
            story.append(Paragraph(_p(header), sub_bold))
            if stack:
                story.append(Paragraph(f"<i>Tech Stack:</i> {_p(stack)}", meta_style))
            if proj.get("description"):
                story.append(Paragraph(_p(proj["description"]), body_style))
            if proj.get("link"):
                story.append(Paragraph(f"Link: {_p(proj['link'])}", meta_style))

    # Experience / Internships
    experience = resume.get("experience") or []
    if experience:
        story.append(Paragraph("EXPERIENCE & INTERNSHIPS", sec_style))
        for exp in experience:
            if not isinstance(exp, dict):
                continue
            header = " — ".join([x for x in [exp.get("role") or exp.get("title"), exp.get("organization"), exp.get("duration")] if x])
            story.append(Paragraph(_p(header or "Experience"), sub_bold))
            if exp.get("description"):
                story.append(Paragraph(_p(exp["description"]), body_style))

    # Certifications
    certs = resume.get("certifications") or []
    if certs:
        story.append(Paragraph("CERTIFICATIONS", sec_style))
        for c in certs:
            if not isinstance(c, dict):
                continue
            line = " — ".join([x for x in [c.get("name"), c.get("issuer"), c.get("year")] if x])
            story.append(Paragraph(f"• {_p(line)}", body_style))

    # Achievements
    achievements = resume.get("achievements") or []
    if achievements:
        story.append(Paragraph("ACHIEVEMENTS", sec_style))
        for a in achievements:
            if not isinstance(a, dict):
                continue
            line = " — ".join([x for x in [a.get("title"), a.get("year"), a.get("description")] if x])
            story.append(Paragraph(f"• {_p(line)}", body_style))

    # Official Verification Footer Stamp (Loophole 1.4)
    now_iso = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    sig_seed = f"{payload.get('user_id', '')}:{payload.get('academic_year', '')}:{acad.get('aggregate_pct', '')}:{now_iso}"
    doc_hash = hashlib.sha256(sig_seed.encode("utf-8")).hexdigest()[:12].upper()
    story.append(HRFlowable(width="100%", thickness=0.6, color=border_col, spaceBefore=8, spaceAfter=4))
    story.append(Paragraph(
        _p(
            f"Officially generated by Placement Tracker Server | Academic Year: {payload.get('academic_year') or 'Active'} | "
            f"Doc ID: PT-{doc_hash} | Generated: {now_iso}"
        ),
        footer_style,
    ))

    doc.build(story)
    return buf.getvalue()
