"""Payslip builder and PDF (Task 8 / LF-08).

The figures come from the payroll ENGINE (Task 7), calculated when the payslip is asked for. Nothing is copied
from the official payroll_items table, so the payslip can never disagree with the engine.
"""
from __future__ import annotations

import io
from calendar import month_name
from decimal import Decimal

from sqlalchemy.orm import Session

from ..models import Department, Employee, Role
from .payroll import PayrollResult
from .payroll_run import calculate_one, get_run

COMPANY = "Zenith Nova Technologies Pvt Ltd"
ZERO = Decimal("0")


def format_inr(amount: Decimal | int | float | str) -> str:
    """Indian digit grouping with 2 decimals: 123456 -> '1,23,456.00', 1234567.5 -> '12,34,567.50'."""
    value = Decimal(str(amount)).quantize(Decimal("0.01"))
    sign = "-" if value < 0 else ""
    whole, frac = f"{abs(value):.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    return f"{sign}{whole}.{frac}"


def _line(label: str, amount: Decimal) -> dict:
    return {"label": label, "amount": amount, "amount_display": format_inr(amount)}


def build_payslip(db: Session, employee_id: str, run_id: str) -> dict:
    run = get_run(db, run_id)
    role_id, r = calculate_one(db, employee_id, run_id)
    emp = db.get(Employee, employee_id)
    dept = db.get(Department, emp.department_id)
    role = db.get(Role, role_id)

    earnings = [
        _line("Basic", r.basic), _line("House rent allowance", r.hra), _line("Conveyance", r.conveyance),
        _line("Medical", r.medical), _line("Special allowance", r.special_allowance),
    ]
    if r.overtime_pay > 0:
        earnings.append(_line(f"Overtime ({r.overtime_hours_paid} hours)", r.overtime_pay))
    if r.variable_pay > 0:
        earnings.append(_line("Variable pay (bonus, incentive or award)", r.variable_pay))

    deductions = [
        _line("Provident fund (employee)", r.pf_employee), _line("ESI (employee)", r.esi_employee),
        _line("Professional tax", r.professional_tax), _line("Income tax (TDS)", r.tds),
    ]
    if r.other_deductions > 0:
        deductions.append(_line("Other deductions", r.other_deductions))
    deductions = [d for d in deductions if d["amount"] > 0 or d["label"].startswith(("Provident", "Income"))]

    return {
        "company": COMPANY,
        "run_id": run.run_id,
        "period_label": f"{month_name[run.period_start.month]} {run.period_start.year}",
        "period_start": run.period_start,
        "period_end": run.period_end,
        "pay_date": run.pay_date,
        "employee": {
            "employee_id": emp.employee_id, "name": emp.full_name, "department": dept.department_name,
            "role_title": role.role_title, "hire_date": emp.hire_date, "work_location": emp.work_location,
        },
        "days": {
            "calendar_days": r.calendar_days, "days_employed": r.days_employed, "lop_days": r.lop_days, "payable_days": r.payable_days,
        },
        "earnings": earnings,
        "deductions": deductions,
        "gross_pay": r.gross_pay, "gross_pay_display": format_inr(r.gross_pay),
        "total_deductions": r.total_deductions, "total_deductions_display": format_inr(r.total_deductions),
        "net_pay": r.net_pay, "net_pay_display": format_inr(r.net_pay),
        "employer_contributions": [_line("Employer provident fund", r.pf_employer), _line("Employer ESI", r.esi_employer)],
        "calculation_steps": list(r.steps),
    }


def render_pdf(p: dict) -> bytes:
    """One A4 page. The net pay is the biggest thing on it."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    navy, grey, light = colors.HexColor("#1F3A5F"), colors.HexColor("#5A6472"), colors.HexColor("#EEF2F7")
    ss = getSampleStyleSheet()
    small = ParagraphStyle("small", parent=ss["Normal"], fontSize=8.5, textColor=grey, leading=11)
    body = ParagraphStyle("body", parent=ss["Normal"], fontSize=9.5, leading=12)
    bold = ParagraphStyle("bold", parent=body, fontName="Helvetica-Bold")
    right = ParagraphStyle("right", parent=body, alignment=2)
    right_bold = ParagraphStyle("rb", parent=right, fontName="Helvetica-Bold")

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=14 * mm, bottomMargin=14 * mm,
                            title=f"Payslip {p['employee']['employee_id']} {p['period_label']}", author=p["company"])
    width = A4[0] - 32 * mm
    e = p["employee"]
    story = []

    head = Table([[Paragraph(f"<font color='white' size=15><b>{p['company']}</b></font>", body),
                   Paragraph(f"<font color='white' size=12><b>Payslip for {p['period_label']}</b></font>", right)]],
                 colWidths=[width * 0.58, width * 0.42])
    head.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), navy), ("TOPPADDING", (0, 0), (-1, -1), 9), ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
                              ("LEFTPADDING", (0, 0), (-1, -1), 10), ("RIGHTPADDING", (0, 0), (-1, -1), 10)]))
    story += [head, Spacer(1, 6 * mm)]

    d = p["days"]
    info = [
        [Paragraph("<b>Employee</b>", body), Paragraph(f"{e['name']} ({e['employee_id']})", body),
         Paragraph("<b>Pay period</b>", body), Paragraph(f"{p['period_start']:%d %b %Y} to {p['period_end']:%d %b %Y}", body)],
        [Paragraph("<b>Department</b>", body), Paragraph(e["department"], body),
         Paragraph("<b>Pay date</b>", body), Paragraph(f"{p['pay_date']:%d %b %Y}" if p["pay_date"] else "-", body)],
        [Paragraph("<b>Role</b>", body), Paragraph(e["role_title"], body),
         Paragraph("<b>Days paid</b>", body), Paragraph(f"{d['payable_days']} of {d['calendar_days']} (loss of pay {d['lop_days']})", body)],
        [Paragraph("<b>Joined</b>", body), Paragraph(f"{e['hire_date']:%d %b %Y}", body),
         Paragraph("<b>Location</b>", body), Paragraph(e["work_location"] or "-", body)],
    ]
    t = Table(info, colWidths=[width * 0.14, width * 0.36, width * 0.14, width * 0.36])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), light), ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                           ("LEFTPADDING", (0, 0), (-1, -1), 7)]))
    story += [t, Spacer(1, 6 * mm)]

    rows = [[Paragraph("<font color='white'><b>Earnings</b></font>", body), Paragraph("<font color='white'><b>Amount (INR)</b></font>", right),
             Paragraph("<font color='white'><b>Deductions</b></font>", body), Paragraph("<font color='white'><b>Amount (INR)</b></font>", right)]]
    n = max(len(p["earnings"]), len(p["deductions"]))
    for i in range(n):
        le = p["earnings"][i] if i < len(p["earnings"]) else None
        ld = p["deductions"][i] if i < len(p["deductions"]) else None
        rows.append([Paragraph(le["label"], body) if le else "", Paragraph(le["amount_display"], right) if le else "",
                     Paragraph(ld["label"], body) if ld else "", Paragraph(ld["amount_display"], right) if ld else ""])
    rows.append([Paragraph("Gross pay", bold), Paragraph(p["gross_pay_display"], right_bold),
                 Paragraph("Total deductions", bold), Paragraph(p["total_deductions_display"], right_bold)])
    cw = [width * 0.30, width * 0.20, width * 0.30, width * 0.20]
    t = Table(rows, colWidths=cw, repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), navy), ("BACKGROUND", (0, -1), (-1, -1), light),
                           ("LINEBELOW", (0, 0), (-1, -2), 0.25, colors.HexColor("#C9D1DB")), ("LINEABOVE", (0, -1), (-1, -1), 0.8, navy),
                           ("LINEAFTER", (1, 0), (1, -1), 0.5, colors.HexColor("#C9D1DB")), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                           ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    story += [t, Spacer(1, 7 * mm)]

    net_label = ParagraphStyle("net_label", parent=body, fontName="Helvetica-Bold", fontSize=12, textColor=colors.white, leading=16)
    net_value = ParagraphStyle("net_value", parent=body, fontName="Helvetica-Bold", fontSize=24, textColor=colors.white, leading=30, alignment=2)
    net = Table([[Paragraph("NET PAY", net_label), Paragraph(f"INR {p['net_pay_display']}", net_value)]], colWidths=[width * 0.35, width * 0.65])
    net.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), navy), ("TOPPADDING", (0, 0), (-1, -1), 12), ("BOTTOMPADDING", (0, 0), (-1, -1), 12),
                             ("LEFTPADDING", (0, 0), (-1, -1), 12), ("RIGHTPADDING", (0, 0), (-1, -1), 12), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    story += [net, Spacer(1, 5 * mm)]

    employer = "; ".join(f"{c['label']} {c['amount_display']}" for c in p["employer_contributions"])
    story += [Paragraph(f"Paid by the company on top of your pay (not deducted from you): {employer}", small), Spacer(1, 3 * mm),
              Paragraph("This payslip was generated by the LedgerForge payroll engine from stored data. All names and figures are fictional and "
                        "for training only; the tax, PF and ESI rules are sample values.", small)]
    doc.build(story)
    return buf.getvalue()
