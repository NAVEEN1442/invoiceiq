"""Generate 5 realistic synthetic Indian GST invoices for Milestone 1 testing."""

from __future__ import annotations

import json
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT / "backend" / "core"))
sys.path.insert(0, str(_ROOT / "backend"))
sys.path.insert(0, str(_ROOT))

from domains.gst import compute_gstin_checksum  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402
from reportlab.lib import colors  # noqa: E402
from reportlab.lib.pagesizes import A4  # noqa: E402
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet  # noqa: E402
from reportlab.lib.units import mm  # noqa: E402
from reportlab.platypus import (  # noqa: E402
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


def make_valid_gstin(prefix14: str) -> str:
    return prefix14 + compute_gstin_checksum(prefix14)


# Deterministic valid GSTINs for synthetic entities
VENDOR_KA = make_valid_gstin("29AABCK4321L1Z")  # Karnataka
BUYER_KA = make_valid_gstin("29AADCA9981M1Z")   # Karnataka
VENDOR_MH = make_valid_gstin("27AABCS8123D1Z")  # Maharashtra
BUYER_TN = make_valid_gstin("33AABCC7712K1Z")   # Tamil Nadu
VENDOR_DL = make_valid_gstin("07AAACI5544P1Z")  # Delhi
VENDOR_TS = make_valid_gstin("36AABCD6677Q1Z")  # Telangana
VENDOR_RJ_BAD = "08ABCDE1234F1Z9"              # Deliberately invalid checksum


def _table_style() -> TableStyle:
    return TableStyle(
        [
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F4E78")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 8.5),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CCCCCC")),
            ("ALIGN", (2, 1), (-1, -1), "RIGHT"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]
    )


def _wrap_descriptions(rows: list[list[object]]) -> list[list[object]]:
    cell_style = ParagraphStyle("TableCell", fontName="Helvetica", fontSize=8.2, leading=10)
    wrapped: list[list[object]] = [rows[0]]
    for row in rows[1:]:
        new_row = list(row)
        new_row[0] = Paragraph(str(row[0]), cell_style)
        wrapped.append(new_row)
    return wrapped


def build_invoice_01(out_dir: Path) -> None:
    path = out_dir / "01_intra_state_it_services.pdf"
    doc = SimpleDocTemplate(str(path), pagesize=A4, rightMargin=15 * mm, leftMargin=15 * mm, topMargin=15 * mm, bottomMargin=15 * mm)
    styles = getSampleStyleSheet()
    story = [
        Paragraph("<b>TAX INVOICE</b>", styles["Title"]),
        Spacer(1, 4 * mm),
        Paragraph(
            f"<b>Supplier Name:</b> Kaveri Cloud Systems Pvt Ltd<br/>"
            f"<b>Supplier GSTIN:</b> {VENDOR_KA}<br/>"
            f"<b>Address:</b> Outer Ring Road, Bengaluru, Karnataka - 560103",
            styles["Normal"],
        ),
        Spacer(1, 3 * mm),
        Paragraph(
            f"<b>Buyer Name:</b> Apex Retail Solutions LLP<br/>"
            f"<b>Buyer GSTIN:</b> {BUYER_KA}<br/>"
            f"<b>Place of Supply:</b> 29 - Karnataka",
            styles["Normal"],
        ),
        Spacer(1, 3 * mm),
        Paragraph(
            "<b>Invoice Number:</b> KCS/2026-27/0042<br/>"
            "<b>Invoice Date:</b> 15/11/2026<br/>"
            "<b>Due Date:</b> 15/12/2026",
            styles["Normal"],
        ),
        Spacer(1, 5 * mm),
    ]

    data = [
        ["Description", "HSN/SAC", "Qty", "Unit", "Unit Price", "Taxable", "GST %", "CGST", "SGST", "Total"],
        ["Managed Cloud Hosting (Nov 2026)", "998315", "2", "MON", "25000.00", "50000.00", "18%", "4500.00", "4500.00", "59000.00"],
        ["Enterprise Firewall Appliance", "851762", "1", "PCS", "32000.00", "32000.00", "18%", "2880.00", "2880.00", "37760.00"],
        ["24x7 SLA Support Pack", "998313", "1", "LOT", "15000.00", "15000.00", "18%", "1350.00", "1350.00", "17700.00"],
    ]
    t = Table(_wrap_descriptions(data), repeatRows=1, colWidths=[44 * mm, 16 * mm, 10 * mm, 12 * mm, 18 * mm, 18 * mm, 12 * mm, 16 * mm, 16 * mm, 18 * mm])
    t.setStyle(_table_style())
    story.append(t)
    story.append(Spacer(1, 5 * mm))
    story.append(
        Paragraph(
            "<b>Taxable Value:</b> 97000.00<br/>"
            "<b>Total CGST:</b> 8730.00<br/>"
            "<b>Total SGST:</b> 8730.00<br/>"
            "<b>Total IGST:</b> 0.00<br/>"
            "<b>Round Off:</b> 0.00<br/>"
            "<b>Grand Total:</b> 114460.00",
            styles["Normal"],
        )
    )
    doc.build(story)


def build_invoice_02(out_dir: Path) -> None:
    path = out_dir / "02_inter_state_manufacturing.pdf"
    doc = SimpleDocTemplate(str(path), pagesize=A4, rightMargin=15 * mm, leftMargin=15 * mm, topMargin=15 * mm, bottomMargin=15 * mm)
    styles = getSampleStyleSheet()
    story = [
        Paragraph("<b>TAX INVOICE (INTER-STATE)</b>", styles["Title"]),
        Spacer(1, 4 * mm),
        Paragraph(
            f"<b>Vendor Name:</b> Sahyadri Precision Tools Ltd<br/>"
            f"<b>Vendor GSTIN:</b> {VENDOR_MH}<br/>"
            f"<b>Address:</b> MIDC Bhosari, Pune, Maharashtra - 411026",
            styles["Normal"],
        ),
        Spacer(1, 3 * mm),
        Paragraph(
            f"<b>Bill To:</b> Coromandel Motors Pvt Ltd<br/>"
            f"<b>Buyer GSTIN:</b> {BUYER_TN}<br/>"
            f"<b>Place of Supply:</b> 33 - Tamil Nadu",
            styles["Normal"],
        ),
        Spacer(1, 3 * mm),
        Paragraph(
            "<b>Invoice Number:</b> SPT/MH/2026/889<br/>"
            "<b>Invoice Date:</b> 20-Nov-2026<br/>"
            "<b>Due Date:</b> 20-Dec-2026",
            styles["Normal"],
        ),
        Spacer(1, 5 * mm),
    ]

    data = [
        ["Description", "HSN/SAC", "Qty", "Unit", "Unit Price", "Disc", "Taxable", "GST %", "IGST", "Total"],
        ["CNC Carbide Milling Inserts", "8209", "50", "PCS", "1200.00", "2000.00", "58000.00", "18%", "10440.00", "68440.00"],
        ["Hydraulic Chuck Assembly", "8466", "2", "SET", "21000.00", "0.00", "42000.00", "18%", "7560.00", "49560.00"],
    ]
    t = Table(_wrap_descriptions(data), repeatRows=1, colWidths=[42 * mm, 16 * mm, 10 * mm, 12 * mm, 18 * mm, 14 * mm, 18 * mm, 12 * mm, 18 * mm, 20 * mm])
    t.setStyle(_table_style())
    story.append(t)
    story.append(Spacer(1, 5 * mm))
    story.append(
        Paragraph(
            "<b>Taxable Value:</b> 100000.00<br/>"
            "<b>Total IGST:</b> 18000.00<br/>"
            "<b>Freight / Packing:</b> 1500.00<br/>"
            "<b>Round Off:</b> 0.00<br/>"
            "<b>Grand Total:</b> 119500.00",
            styles["Normal"],
        )
    )
    doc.build(story)


def build_invoice_03(out_dir: Path) -> None:
    path = out_dir / "03_multipage_consultancy.pdf"
    doc = SimpleDocTemplate(str(path), pagesize=A4, rightMargin=15 * mm, leftMargin=15 * mm, topMargin=15 * mm, bottomMargin=15 * mm)
    styles = getSampleStyleSheet()

    page1_table = Table(
        _wrap_descriptions([
            ["Description", "HSN/SAC", "Qty", "Unit", "Unit Price", "Taxable", "GST %", "IGST", "Total"],
            ["ERP Financial Architecture Audit", "998231", "1", "JOB", "45000.00", "45000.00", "18%", "8100.00", "53100.00"],
            ["GST Compliance Automation Workshop", "998231", "2", "DAY", "15000.00", "30000.00", "18%", "5400.00", "35400.00"],
        ]),
        repeatRows=1,
        colWidths=[52 * mm, 16 * mm, 10 * mm, 12 * mm, 18 * mm, 18 * mm, 12 * mm, 18 * mm, 22 * mm],
    )
    page1_table.setStyle(_table_style())

    page2_table = Table(
        _wrap_descriptions([
            ["Description", "HSN/SAC", "Qty", "Unit", "Unit Price", "Taxable", "GST %", "IGST", "Total"],
            ["Data Migration Validation Scripts", "998314", "1", "LOT", "25000.00", "25000.00", "18%", "4500.00", "29500.00"],
            ["Post Go-Live Hypercare Retainer", "998313", "1", "MON", "20000.00", "20000.00", "18%", "3600.00", "23600.00"],
        ]),
        repeatRows=1,
        colWidths=[52 * mm, 16 * mm, 10 * mm, 12 * mm, 18 * mm, 18 * mm, 12 * mm, 18 * mm, 22 * mm],
    )
    page2_table.setStyle(_table_style())

    story = [
        Paragraph("<b>TAX INVOICE (PAGE 1 OF 2)</b>", styles["Title"]),
        Spacer(1, 4 * mm),
        Paragraph(
            f"<b>Vendor Name:</b> Indraprastha Advisory Partners<br/>"
            f"<b>Vendor GSTIN:</b> {VENDOR_DL}<br/>"
            f"<b>Address:</b> Connaught Place, New Delhi - 110001",
            styles["Normal"],
        ),
        Spacer(1, 3 * mm),
        Paragraph(
            f"<b>Buyer Name:</b> Apex Retail Solutions LLP<br/>"
            f"<b>Buyer GSTIN:</b> {BUYER_KA}<br/>"
            f"<b>Place of Supply:</b> 29 - Karnataka",
            styles["Normal"],
        ),
        Spacer(1, 3 * mm),
        Paragraph(
            "<b>Invoice Number:</b> IAP/2026-27/114<br/>"
            "<b>Invoice Date:</b> 01/12/2026<br/>"
            "<b>Due Date:</b> 31/12/2026",
            styles["Normal"],
        ),
        Spacer(1, 5 * mm),
        page1_table,
        PageBreak(),
        Paragraph("<b>TAX INVOICE — CONTINUED (PAGE 2 OF 2)</b>", styles["Title"]),
        Spacer(1, 4 * mm),
        Paragraph("<b>Invoice Number:</b> IAP/2026-27/114 (Continued from Page 1)", styles["Normal"]),
        Spacer(1, 4 * mm),
        page2_table,
        Spacer(1, 5 * mm),
        Paragraph(
            "<b>Taxable Value:</b> 120000.00<br/>"
            "<b>Total IGST:</b> 21600.00<br/>"
            "<b>Round Off:</b> 0.00<br/>"
            "<b>Grand Total:</b> 141600.00",
            styles["Normal"],
        ),
    ]
    doc.build(story)


def build_invoice_04(out_dir: Path) -> None:
    """Create a scanned PNG invoice + companion simulated Textract ExpenseDocuments JSON."""
    img_path = out_dir / "04_scanned_invalid_gstin_tax_mismatch.png"
    img = Image.new("RGB", (1100, 1400), color=(250, 249, 245))
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default()

    lines = [
        "RAJPUTANA LOGISTICS & WAREHOUSING (SCANNED COPY)",
        "---------------------------------------------------------------",
        "Vendor Name : Rajputana Logistics & Warehousing",
        f"Vendor GSTIN: {VENDOR_RJ_BAD}   [INVALID CHECKSUM TEST]",
        "Buyer Name  : Apex Retail Solutions LLP",
        f"Buyer GSTIN : {BUYER_KA}",
        "Place of Supply: 08 - Rajasthan",
        "",
        "Invoice Number: RLW-2026-091",
        "Invoice Date  : 03/12/2026",
        "",
        "Item Description                  HSN      Qty   Rate       Taxable    CGST     SGST     Total",
        "Cold Chain Freight - Jaipur Hub   996511   1     20000.00   20000.00   1800.00  1800.00  23600.00",
        "",
        "Taxable Value : INR 20,000.00",
        "CGST @ 9%     : INR 1,800.00",
        "SGST @ 9%     : INR 1,800.00",
        "Grand Total   : INR 24,100.00   [DELIBERATE 500.00 MISMATCH]",
    ]
    y = 60
    for line in lines:
        draw.text((60, y), line, fill=(25, 25, 30), font=font)
        y += 38
    img.save(img_path)

    # Simulated AWS Textract ExpenseDocuments response (for zero-credit offline testing of TextractParser)
    textract_payload = {
        "DocumentMetadata": {"Pages": 1},
        "ExpenseDocuments": [
            {
                "ExpenseIndex": 1,
                "SummaryFields": [
                    {"Type": {"Text": "VENDOR_NAME"}, "LabelDetection": {"Text": "Vendor Name"}, "ValueDetection": {"Text": "Rajputana Logistics & Warehousing", "Confidence": 96.2}, "PageNumber": 1},
                    {"Type": {"Text": "VENDOR_GST_NUMBER"}, "LabelDetection": {"Text": "Vendor GSTIN"}, "ValueDetection": {"Text": VENDOR_RJ_BAD, "Confidence": 81.5}, "PageNumber": 1},
                    {"Type": {"Text": "RECEIVER_NAME"}, "LabelDetection": {"Text": "Buyer Name"}, "ValueDetection": {"Text": "Apex Retail Solutions LLP", "Confidence": 95.1}, "PageNumber": 1},
                    {"Type": {"Text": "TAX_PAYER_ID"}, "LabelDetection": {"Text": "Buyer GSTIN"}, "ValueDetection": {"Text": BUYER_KA, "Confidence": 94.0}, "PageNumber": 1},
                    {"Type": {"Text": "INVOICE_RECEIPT_ID"}, "LabelDetection": {"Text": "Invoice Number"}, "ValueDetection": {"Text": "RLW-2026-091", "Confidence": 97.4}, "PageNumber": 1},
                    {"Type": {"Text": "INVOICE_RECEIPT_DATE"}, "LabelDetection": {"Text": "Invoice Date"}, "ValueDetection": {"Text": "03/12/2026", "Confidence": 76.4}, "PageNumber": 1},
                    {"Type": {"Text": "OTHER"}, "LabelDetection": {"Text": "Place of Supply"}, "ValueDetection": {"Text": "08 - Rajasthan", "Confidence": 92.0}, "PageNumber": 1},
                    {"Type": {"Text": "SUBTOTAL"}, "LabelDetection": {"Text": "Taxable Value"}, "ValueDetection": {"Text": "20000.00", "Confidence": 98.1}, "PageNumber": 1},
                    {"Type": {"Text": "TAX"}, "LabelDetection": {"Text": "CGST"}, "ValueDetection": {"Text": "1800.00", "Confidence": 97.0}, "PageNumber": 1},
                    {"Type": {"Text": "TAX"}, "LabelDetection": {"Text": "SGST"}, "ValueDetection": {"Text": "1800.00", "Confidence": 97.0}, "PageNumber": 1},
                    {"Type": {"Text": "TOTAL"}, "LabelDetection": {"Text": "Grand Total"}, "ValueDetection": {"Text": "24100.00", "Confidence": 91.5}, "PageNumber": 1},
                ],
                "LineItemGroups": [
                    {
                        "LineItemGroupIndex": 0,
                        "LineItems": [
                            {
                                "LineItemExpenseFields": [
                                    {"Type": {"Text": "ITEM"}, "ValueDetection": {"Text": "Cold Chain Freight - Jaipur Hub", "Confidence": 95.0}, "PageNumber": 1},
                                    {"Type": {"Text": "OTHER"}, "LabelDetection": {"Text": "HSN/SAC"}, "ValueDetection": {"Text": "996511", "Confidence": 94.0}, "PageNumber": 1},
                                    {"Type": {"Text": "QUANTITY"}, "ValueDetection": {"Text": "1", "Confidence": 99.0}, "PageNumber": 1},
                                    {"Type": {"Text": "UNIT_PRICE"}, "ValueDetection": {"Text": "20000.00", "Confidence": 98.0}, "PageNumber": 1},
                                    {"Type": {"Text": "OTHER"}, "LabelDetection": {"Text": "Taxable Value"}, "ValueDetection": {"Text": "20000.00", "Confidence": 98.0}, "PageNumber": 1},
                                    {"Type": {"Text": "OTHER"}, "LabelDetection": {"Text": "GST %"}, "ValueDetection": {"Text": "18%", "Confidence": 96.0}, "PageNumber": 1},
                                    {"Type": {"Text": "OTHER"}, "LabelDetection": {"Text": "CGST"}, "ValueDetection": {"Text": "1800.00", "Confidence": 97.0}, "PageNumber": 1},
                                    {"Type": {"Text": "OTHER"}, "LabelDetection": {"Text": "SGST"}, "ValueDetection": {"Text": "1800.00", "Confidence": 97.0}, "PageNumber": 1},
                                    {"Type": {"Text": "PRICE"}, "ValueDetection": {"Text": "23600.00", "Confidence": 97.5}, "PageNumber": 1},
                                ]
                            }
                        ],
                    }
                ],
            }
        ],
    }
    Path(f"{img_path}.textract.json").write_text(json.dumps(textract_payload, indent=2), encoding="utf-8")


def build_invoice_05(out_dir: Path) -> None:
    path = out_dir / "05_cess_and_missing_buyer_gstin.pdf"
    doc = SimpleDocTemplate(str(path), pagesize=A4, rightMargin=15 * mm, leftMargin=15 * mm, topMargin=15 * mm, bottomMargin=15 * mm)
    styles = getSampleStyleSheet()
    story = [
        Paragraph("<b>TAX INVOICE (APPLICABLE CESS)</b>", styles["Title"]),
        Spacer(1, 4 * mm),
        Paragraph(
            f"<b>Vendor Name:</b> Deccan Mobility & Fleet Pvt Ltd<br/>"
            f"<b>Vendor GSTIN:</b> {VENDOR_TS}<br/>"
            f"<b>Address:</b> Madhapur, Hyderabad, Telangana - 500081",
            styles["Normal"],
        ),
        Spacer(1, 3 * mm),
        Paragraph(
            "<b>Buyer Name:</b> Rohan Enterprises (Unregistered)<br/>"
            "<b>Place of Supply:</b> 36 - Telangana",
            styles["Normal"],
        ),
        Spacer(1, 3 * mm),
        Paragraph(
            "<b>Invoice Number:</b> DMF/HYD/2026/307<br/>"
            "<b>Invoice Date:</b> 2026-12-05<br/>"
            "<b>Due Date:</b> 2026-12-20",
            styles["Normal"],
        ),
        Spacer(1, 5 * mm),
    ]

    data = [
        ["Description", "HSN/SAC", "Qty", "Unit", "Unit Price", "Taxable", "GST %", "CGST", "SGST", "Cess", "Total"],
        ["Commercial SUV Utility Vehicle", "8703", "1", "NOS", "800000.00", "800000.00", "28%", "112000.00", "112000.00", "96000.00", "1120000.00"],
    ]
    t = Table(_wrap_descriptions(data), repeatRows=1, colWidths=[38 * mm, 14 * mm, 9 * mm, 10 * mm, 18 * mm, 18 * mm, 11 * mm, 16 * mm, 16 * mm, 15 * mm, 19 * mm])
    t.setStyle(_table_style())
    story.append(t)
    story.append(Spacer(1, 5 * mm))
    story.append(
        Paragraph(
            "<b>Taxable Value:</b> 800000.00<br/>"
            "<b>Total CGST:</b> 112000.00<br/>"
            "<b>Total SGST:</b> 112000.00<br/>"
            "<b>Total Cess:</b> 96000.00<br/>"
            "<b>Round Off:</b> 0.00<br/>"
            "<b>Grand Total:</b> 1120000.00",
            styles["Normal"],
        )
    )
    doc.build(story)


def generate_all(out_dir: Path = Path("sample-invoices")) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    build_invoice_01(out_dir)
    build_invoice_02(out_dir)
    build_invoice_03(out_dir)
    build_invoice_04(out_dir)
    build_invoice_05(out_dir)
    return sorted(out_dir.iterdir())


if __name__ == "__main__":
    created = generate_all()
    print(f"Generated {len(created)} files in sample-invoices/:")
    for p in created:
        print(f"  - {p.name}")
