"""
FBR-Compliant A4 Tax Invoice & Product List PDF Generator — v3.0.
- 1.0 x 1.0 inch Vector QR Code + FBR Digital Invoicing System badge (DI API v1.12 Section 6)
- Full XML escaping so '&', '<', '>' never crash ReportLab
- Supports Challan No./Date, P.O. No., Total Qty, and Section 236 Tax %
"""
from io import BytesIO
from xml.sax.saxutils import escape as xml_esc
from reportlab.graphics.barcode import qr
from reportlab.graphics.shapes import Drawing, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch, mm
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

NAVY = colors.HexColor("#102A43")
STEEL = colors.HexColor("#334E68")
ACCENT = colors.HexColor("#0F766E")
FBR_BLUE = colors.HexColor("#005691")
FBR_GREEN = colors.HexColor("#1B8A4B")
LIGHT_BG = colors.HexColor("#F0F4F8")
BORDER = colors.HexColor("#CBD5E1")
MUTED = colors.HexColor("#64748B")
GREEN_BG = colors.HexColor("#DCFCE7")
AMBER_BG = colors.HexColor("#FEF3C7")


def _fmt_pkr(val: float) -> str:
    return f"{float(val or 0):,.2f}"



_ONES = [
    "", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine",
    "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen",
    "Seventeen", "Eighteen", "Nineteen",
]
_TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def _int_to_words(n: int) -> str:
    if n == 0:
        return "Zero"
    parts = []
    for scale_val, scale_name in [(1_000_000_000, "Billion"), (1_000_000, "Million"), (1_000, "Thousand")]:
        if n >= scale_val:
            parts.append(f"{_int_to_words(n // scale_val)} {scale_name}")
            n %= scale_val
    if n >= 100:
        parts.append(f"{_ONES[n // 100]} Hundred")
        n %= 100
    if n >= 20:
        tens_part = _TENS[n // 10]
        ones_part = _ONES[n % 10]
        parts.append(f"{tens_part} {ones_part}".strip())
    elif n > 0:
        parts.append(_ONES[n])
    return " ".join(parts)


def _amount_to_words(amount: float) -> str:
    amount = round(max(0.0, float(amount or 0)), 2)
    rupees = int(amount)
    paisa = int(round((amount - rupees) * 100))
    if paisa == 100:
        rupees += 1
        paisa = 0
    txt = f"Rupees {_int_to_words(rupees)}"
    if paisa > 0:
        txt += f" and Paisa {_int_to_words(paisa)}"
    return txt + " Only"


def _esc(val) -> str:
    return xml_esc(str(val or ""))


def _make_qr_drawing(data: str, size_pt: float = 1.0 * inch) -> Drawing:
    """Create exact 1.0 x 1.0 inch vector QR code per FBR DI API v1.12 Section 6."""
    widget = qr.QrCodeWidget(data or "DRAFT-NOT-SUBMITTED")
    bounds = widget.getBounds()
    w = bounds[2] - bounds[0]
    h = bounds[3] - bounds[1]
    d = Drawing(
        size_pt,
        size_pt,
        transform=[size_pt / w, 0, 0, size_pt / h, 0, 0],
    )
    d.add(widget)
    return d


def _make_fbr_di_badge() -> Drawing:
    """Vector badge representing FBR Digital Invoicing System mark (Section 6)."""
    d = Drawing(82, 34)
    d.add(Rect(0, 0, 82, 34, rx=4, ry=4, fillColor=FBR_BLUE, strokeColor=colors.white, strokeWidth=0.8))
    d.add(Rect(0, 23, 82, 11, rx=3, ry=3, fillColor=FBR_GREEN, strokeColor=None, strokeWidth=0))
    d.add(String(41, 25.5, "FBR PAKISTAN", fontName="Helvetica-Bold", fontSize=6.5, fillColor=colors.white, textAnchor="middle"))
    d.add(String(41, 13.5, "DIGITAL", fontName="Helvetica-Bold", fontSize=8.5, fillColor=colors.white, textAnchor="middle"))
    d.add(String(41, 4.5, "INVOICING SYSTEM", fontName="Helvetica-Bold", fontSize=6, fillColor=colors.HexColor("#D9E2EC"), textAnchor="middle"))
    return d


def generate_invoice_pdf(invoice: dict, settings: dict) -> bytes:
    """Render a clean, FBR-compliant A4 Tax Invoice PDF and return raw bytes."""
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title=f"FBR Tax Invoice {invoice.get('local_invoice_no', '')}",
    )

    styles = getSampleStyleSheet()
    s_title = ParagraphStyle("TitleCustom", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=15, leading=19, textColor=colors.white)
    s_sub = ParagraphStyle("SubCustom", parent=styles["Normal"], fontName="Helvetica", fontSize=8.5, leading=11.5, textColor=colors.HexColor("#D9E2EC"))
    s_badge = ParagraphStyle("BadgeCustom", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=8.5, leading=11.5, alignment=2, textColor=colors.white)
    s_body = ParagraphStyle("BodyCustom", parent=styles["Normal"], fontName="Helvetica", fontSize=8.5, leading=12, textColor=colors.HexColor("#1E293B"))
    s_body_right = ParagraphStyle("BodyRight", parent=s_body, alignment=2)
    s_bold_right = ParagraphStyle("BoldRight", parent=s_body, fontName="Helvetica-Bold", alignment=2)
    s_muted = ParagraphStyle("MutedCustom", parent=styles["Normal"], fontName="Helvetica", fontSize=7.5, leading=10, textColor=MUTED)

    story = []
    usable_w = A4[0] - 32 * mm

    seller_name_raw = invoice.get("seller_business_name") or settings.get("business_name", "Engineering Workshop")
    seller_name = _esc(seller_name_raw)
    proprietor = (settings.get("proprietor_name") or "").strip()
    strn = _esc(settings.get("strn", ""))
    phone = _esc(settings.get("phone", ""))
    sub_parts = ["Sole Proprietorship | FBR Digital Invoicing System"]
    if proprietor and not proprietor.startswith("["):
        sub_parts.append(f"Proprietor: {_esc(proprietor)}")
    if phone:
        sub_parts.append(f"Tel: {phone}")

    inv_type = _esc((invoice.get("invoice_type") or "Sale Invoice").upper())
    status = str(invoice.get("status", "Draft"))
    mode = (invoice.get("api_mode") or "simulator").upper()
    mode_tag = "SIMULATOR TEST" if mode == "SIMULATOR" else ("FBR SANDBOX" if mode == "SANDBOX" else "FBR LIVE")

    header_tbl = Table(
        [
            [
                _make_fbr_di_badge(),
                Paragraph(seller_name, s_title),
                Paragraph(f"<b>SALES TAX INVOICE</b><br/>{inv_type} · {mode_tag}<br/>Status: <b>{_esc(status.upper())}</b>", s_badge),
            ],
            ["", Paragraph(" | ".join(sub_parts), s_sub), ""],
        ],
        colWidths=[90, usable_w - 90 - usable_w * 0.31, usable_w * 0.31],
    )
    header_tbl.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), NAVY),
            ("SPAN", (0, 0), (0, 1)),
            ("SPAN", (2, 0), (2, 1)),
            ("LEFTPADDING", (0, 0), (-1, -1), 10),
            ("RIGHTPADDING", (0, 0), (-1, -1), 10),
            ("TOPPADDING", (0, 0), (-1, 0), 9),
            ("BOTTOMPADDING", (0, 1), (-1, 1), 9),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ])
    )
    story.append(header_tbl)
    story.append(Spacer(1, 5 * mm))

    seller_block = (
        f"<b>SELLER (SUPPLIER)</b><br/>"
        f"<b>{seller_name}</b><br/>"
        f"NTN / CNIC: <b>{_esc(invoice.get('seller_ntn_cnic') or '—')}</b>"
        + (f" &nbsp;|&nbsp; STRN: <b>{strn}</b>" if strn else "")
        + f"<br/>Province: {_esc(invoice.get('seller_province', ''))}<br/>"
        f"Address: {_esc(invoice.get('seller_address', ''))}"
    )

    buyer_block = (
        f"<b>BUYER (CUSTOMER)</b><br/>"
        f"<b>{_esc(invoice.get('buyer_business_name', ''))}</b><br/>"
        f"NTN / CNIC: <b>{_esc(invoice.get('buyer_ntn_cnic') or 'Unregistered / N/A')}</b><br/>"
        f"{('STRN: <b>' + _esc(invoice.get('buyer_strn')) + '</b><br/>') if invoice.get('buyer_strn') else ''}"
        f"Reg. Type: {_esc(invoice.get('buyer_registration_type', 'Registered'))} &nbsp;|&nbsp; "
        f"Province: {_esc(invoice.get('buyer_province', ''))}<br/>"
        f"Address: {_esc(invoice.get('buyer_address') or '—')}"
    )

    irn_raw = invoice.get("fbr_irn") or "Not yet submitted to FBR"
    irn = _esc(irn_raw)
    extra_meta = ""
    if invoice.get("challan_no"):
        ch_dt = f" ({_esc(invoice.get('challan_date'))})" if invoice.get("challan_date") else ""
        extra_meta += f"<br/>Challan No: <b>{_esc(invoice.get('challan_no'))}</b>{ch_dt}"
    if invoice.get("po_no"):
        extra_meta += f"<br/>P.O. No: <b>{_esc(invoice.get('po_no'))}</b>"
    if invoice.get("invoice_ref_no"):
        extra_meta += f"<br/>Ref IRN: {_esc(invoice.get('invoice_ref_no'))}"

    meta_block = (
        f"<b>INVOICE DETAILS</b><br/>"
        f"Invoice No: <b>{_esc(invoice.get('local_invoice_no', ''))}</b><br/>"
        f"Date: <b>{_esc(invoice.get('invoice_date', ''))}</b><br/>"
        f"Scenario: {_esc(invoice.get('scenario_id') or 'Production')}"
        f"{extra_meta}<br/>"
        f"FBR IRN: <b>{irn}</b>"
    )

    info_tbl = Table(
        [[Paragraph(seller_block, s_body), Paragraph(buyer_block, s_body), Paragraph(meta_block, s_body)]],
        colWidths=[usable_w * 0.34, usable_w * 0.34, usable_w * 0.32],
    )
    info_tbl.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), LIGHT_BG),
            ("BOX", (0, 0), (-1, -1), 0.6, BORDER),
            ("INNERGRID", (0, 0), (-1, -1), 0.5, BORDER),
            ("LEFTPADDING", (0, 0), (-1, -1), 8),
            ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ("TOPPADDING", (0, 0), (-1, -1), 7),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ])
    )
    story.append(info_tbl)
    story.append(Spacer(1, 5 * mm))

    col_widths = [
        usable_w * 0.05,
        usable_w * 0.12,
        usable_w * 0.28,
        usable_w * 0.08,
        usable_w * 0.11,
        usable_w * 0.07,
        usable_w * 0.10,
        usable_w * 0.08,
        usable_w * 0.11,
    ]
    s_th = ParagraphStyle("TH", parent=s_body, fontName="Helvetica-Bold", fontSize=8, textColor=colors.white)
    s_th_r = ParagraphStyle("THR", parent=s_th, alignment=2)

    rows = [[
        Paragraph("#", s_th),
        Paragraph("HS Code", s_th),
        Paragraph("Description / UoM", s_th),
        Paragraph("Qty", s_th_r),
        Paragraph("Excl. Tax", s_th_r),
        Paragraph("Rate", s_th_r),
        Paragraph("Sales Tax", s_th_r),
        Paragraph("F. Tax", s_th_r),
        Paragraph("Total (PKR)", s_th_r),
    ]]

    total_qty = 0.0
    for item in invoice.get("items", []):
        total_qty += float(item.get("quantity") or 0)
        sro_txt = f" · SRO: {_esc(item['sro_schedule_no'])}" if item.get("sro_schedule_no") else ""
        if item.get("sro_item_serial_no"):
            sro_txt += f" (#{_esc(item['sro_item_serial_no'])})"
        desc = (
            f"<b>{_esc(item['product_description'])}</b><br/>"
            f"<font size='7' color='#64748B'>{_esc(item['uom'])} · {_esc(item['sale_type'])}{sro_txt}</font>"
        )
        rows.append([
            Paragraph(str(item["line_no"]), s_body),
            Paragraph(_esc(item["hs_code"]), s_body),
            Paragraph(desc, s_body),
            Paragraph(f"{float(item['quantity']):g}", s_body_right),
            Paragraph(_fmt_pkr(item["value_sales_excluding_st"]), s_body_right),
            Paragraph(_esc(item["rate"]), s_body_right),
            Paragraph(_fmt_pkr(item["sales_tax_applicable"]), s_body_right),
            Paragraph(_fmt_pkr(item.get("further_tax", 0)), s_body_right),
            Paragraph(_fmt_pkr(item["total_values"]), s_bold_right),
        ])

    items_tbl = Table(rows, colWidths=col_widths, repeatRows=1)
    items_tbl.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), STEEL),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
            ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ])
    )
    story.append(items_tbl)
    story.append(Spacer(1, 6 * mm))

    qr_payload = invoice.get("fbr_irn") or f"DRAFT:{invoice.get('local_invoice_no', '')}"
    qr_drawing = _make_qr_drawing(qr_payload, size_pt=1.0 * inch)
    qr_info_text = (
        f"<b>FBR DIGITAL INVOICING VERIFICATION</b><br/>"
        f"<b>FBR Invoice No (IRN):</b><br/>"
        f"<font size='9.5' color='#102A43'><b>{irn}</b></font><br/>"
        f"<b>Reported At:</b> {_esc(invoice.get('fbr_dated') or 'Pending Submission')}<br/>"
        f"<font size='7.2' color='#64748B'>Scan this 1.0\"×1.0\" QR code via FBR Tax Asaan App "
        f"or verify at fbr.gov.pk/online-invoice-verification.</font>"
    )
    qr_box = Table([[qr_drawing, Paragraph(qr_info_text, s_body)]], colWidths=[1.12 * inch, usable_w * 0.56 - 1.12 * inch])
    qr_box.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), GREEN_BG if status == "Submitted" else AMBER_BG),
            ("BOX", (0, 0), (-1, -1), 0.8, ACCENT if status == "Submitted" else BORDER),
            ("LEFTPADDING", (0, 0), (-1, -1), 7),
            ("RIGHTPADDING", (0, 0), (-1, -1), 7),
            ("TOPPADDING", (0, 0), (-1, -1), 7),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ])
    )

    totals_rows = [
        [Paragraph("Total Quantity", s_body), Paragraph(f"{total_qty:g}", s_body_right)],
        [Paragraph("Subtotal (Excl. Sales Tax)", s_body), Paragraph(f"PKR {_fmt_pkr(invoice['subtotal_excl_tax'])}", s_body_right)],
        [Paragraph("Sales Tax Applicable", s_body), Paragraph(f"PKR {_fmt_pkr(invoice['total_sales_tax'])}", s_body_right)],
    ]
    if float(invoice.get("total_further_tax") or 0) > 0:
        totals_rows.append([Paragraph("Further Tax (Unregistered)", s_body), Paragraph(f"PKR {_fmt_pkr(invoice['total_further_tax'])}", s_body_right)])
    if float(invoice.get("total_extra_tax") or 0) > 0:
        totals_rows.append([Paragraph("Extra Tax", s_body), Paragraph(f"PKR {_fmt_pkr(invoice['total_extra_tax'])}", s_body_right)])
    if float(invoice.get("total_fed") or 0) > 0:
        totals_rows.append([Paragraph("FED Payable", s_body), Paragraph(f"PKR {_fmt_pkr(invoice['total_fed'])}", s_body_right)])
    if float(invoice.get("total_discount") or 0) > 0:
        totals_rows.append([Paragraph("Total Discount", s_body), Paragraph(f"- PKR {_fmt_pkr(invoice['total_discount'])}", s_body_right)])
    if float(invoice.get("total_wht") or 0) > 0:
        totals_rows.append([Paragraph("Sales Tax Withheld at Source", s_body), Paragraph(f"PKR {_fmt_pkr(invoice['total_wht'])}", s_body_right)])

    tax_236_amt = float(invoice.get("tax_236_amount") or 0)
    tax_236_pct = float(invoice.get("tax_236_pct") or 0)
    gross_val = float(invoice.get("gross_total") or invoice.get("grand_total") or 0)
    if tax_236_amt > 0:
        totals_rows.append([Paragraph("FBR Invoice Total", s_body), Paragraph(f"PKR {_fmt_pkr(invoice['grand_total'])}", s_bold_right)])
        totals_rows.append([Paragraph(f"Advance Tax u/s 236 ({tax_236_pct:g}%)", s_body), Paragraph(f"PKR {_fmt_pkr(tax_236_amt)}", s_body_right)])

    s_grand_l = ParagraphStyle("GrandL", parent=s_body, fontName="Helvetica-Bold", fontSize=10, textColor=colors.white)
    s_grand_r = ParagraphStyle("GrandR", parent=s_grand_l, alignment=2)
    totals_rows.append([
        Paragraph("GROSS PAYABLE" if tax_236_amt > 0 else "GRAND TOTAL", s_grand_l),
        Paragraph(f"PKR {_fmt_pkr(gross_val)}", s_grand_r),
    ])

    totals_tbl = Table(totals_rows, colWidths=[usable_w * 0.24, usable_w * 0.18])
    totals_tbl.setStyle(
        TableStyle([
            ("GRID", (0, 0), (-1, -2), 0.4, BORDER),
            ("BACKGROUND", (0, -1), (-1, -1), NAVY),
            ("LEFTPADDING", (0, 0), (-1, -1), 7),
            ("RIGHTPADDING", (0, 0), (-1, -1), 7),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ])
    )

    bottom_tbl = Table([[qr_box, "", totals_tbl]], colWidths=[usable_w * 0.56, usable_w * 0.02, usable_w * 0.42])
    bottom_tbl.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    story.append(bottom_tbl)
    story.append(Spacer(1, 3 * mm))
    story.append(Paragraph(f"<b>Amount in Words:</b> {_esc(_amount_to_words(gross_val))}", s_body))

    if invoice.get("notes"):
        story.append(Spacer(1, 5 * mm))
        story.append(Paragraph(f"<b>Comments / Work Order Notes:</b> {_esc(invoice['notes'])}", s_body))

    story.append(Spacer(1, 8 * mm))
    story.append(
        Paragraph(
            "This is a computer-generated FBR Digital Invoice issued under the Sales Tax Act, 1990 (Rule 150Q). "
            "No physical signature is required. Verify authenticity using the FBR IRN and QR code above.",
            s_muted,
        )
    )

    doc.build(story)
    return buf.getvalue()


def generate_catalog_pdf(catalog: list[dict], settings: dict) -> bytes:
    """Render a printable A4 Product / HS Code Catalog PDF."""
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=14 * mm, bottomMargin=14 * mm, title="Workshop Product List")
    styles = getSampleStyleSheet()
    s_title = ParagraphStyle("CatTitle", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=14, textColor=NAVY)
    s_sub = ParagraphStyle("CatSub", parent=styles["Normal"], fontSize=8.5, textColor=MUTED)
    s_body = ParagraphStyle("CatBody", parent=styles["Normal"], fontSize=8, leading=11)
    s_body_r = ParagraphStyle("CatBodyR", parent=s_body, alignment=2)
    s_th = ParagraphStyle("CatTH", parent=s_body, fontName="Helvetica-Bold", textColor=colors.white)
    s_th_r = ParagraphStyle("CatTHR", parent=s_th, alignment=2)

    usable_w = A4[0] - 28 * mm
    biz = _esc(settings.get("business_name") or "Engineering Workshop")
    story = [
        Paragraph(f"{biz} — Workshop Product &amp; HS Code List", s_title),
        Spacer(1, 2 * mm),
        Paragraph(f"Total Saved Items: {len(catalog)}", s_sub),
        Spacer(1, 4 * mm),
    ]
    rows = [[
        Paragraph("ID", s_th),
        Paragraph("HS Code", s_th),
        Paragraph("Description", s_th),
        Paragraph("UoM", s_th),
        Paragraph("Rate", s_th_r),
        Paragraph("Cost (PKR)", s_th_r),
        Paragraph("Sale (PKR)", s_th_r),
    ]]
    for it in catalog:
        rows.append([
            Paragraph(_esc(it.get("product_code") or it.get("id")), s_body),
            Paragraph(_esc(it.get("hs_code")), s_body),
            Paragraph(_esc(it.get("description")), s_body),
            Paragraph(_esc(it.get("uom")), s_body),
            Paragraph(_esc(it.get("tax_rate")), s_body_r),
            Paragraph(_fmt_pkr(it.get("cost_price", 0)), s_body_r),
            Paragraph(_fmt_pkr(it.get("unit_price", 0)), s_body_r),
        ])
    tbl = Table(rows, colWidths=[usable_w*0.08, usable_w*0.13, usable_w*0.34, usable_w*0.15, usable_w*0.08, usable_w*0.11, usable_w*0.11], repeatRows=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
        ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    story.append(tbl)
    doc.build(story)
    return buf.getvalue()
