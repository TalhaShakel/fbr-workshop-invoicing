"""
FBR Digital Invoicing Desktop App — Local Server & Native Window Launcher (v3.0).
Features:
- Full Customer & Catalog Edit/Search + Print Product List PDF
- FBR Live HS Code Sync (pdi/v1/itemdesccode) + HS_UOM Check + Offline Excel/CSV HS Import
- Section 236 Tax %, Challan No/Date, P.O. No., 28 Scenarios, SRO/3rd Schedule
- Edit Draft/Rejected Invoices, Credit Note, Bulk Invoice Excel/CSV Import
- Sales Master & Sales Detail Reports for FBR (JSON + CSV)
"""
import argparse
import base64
import csv
import io
import json
import os
import platform
import re
import shutil
import subprocess
import threading
import time
import urllib.parse
import webbrowser
import xml.etree.ElementTree as ET
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from db import Database, PROVINCES
from fbr_client import (
    COMMON_SCENARIOS,
    COMMON_UOMS,
    SALE_TYPES,
    SCENARIO_SALE_TYPE_MAP,
    build_fbr_payload,
    call_fbr_api,
    fetch_hs_uoms,
    sync_fbr_hs_codes,
    test_fbr_connection,
)
from pdf_generator import generate_catalog_pdf, generate_invoice_pdf

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"


def _safe_filename(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", str(name or "file")).strip("_") or "file"


def _read_xlsx_matrix(data: bytes) -> list[list[str]]:
    """Zero-dependency XLSX first-sheet reader returning raw row matrix."""
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        shared_strings = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root.findall("m:si", ns):
                shared_strings.append("".join(t.text or "" for t in si.findall(".//m:t", ns)))

        sheet_name = None
        for cand in ("xl/worksheets/sheet1.xml", "xl/worksheets/sheet.xml"):
            if cand in zf.namelist():
                sheet_name = cand
                break
        if not sheet_name:
            for name in sorted(zf.namelist()):
                if name.startswith("xl/worksheets/sheet") and name.endswith(".xml"):
                    sheet_name = name
                    break
        if not sheet_name:
            raise ValueError("No worksheet found in Excel file.")

        root = ET.fromstring(zf.read(sheet_name))
        raw_rows = []
        for row_el in root.findall(".//m:sheetData/m:row", ns):
            row_map = {}
            max_col = -1
            for c_el in row_el.findall("m:c", ns):
                ref = c_el.attrib.get("r", "")
                col_letters = "".join(ch for ch in ref if ch.isalpha())
                col_idx = 0
                for ch in col_letters:
                    col_idx = col_idx * 26 + (ord(ch.upper()) - ord("A") + 1)
                col_idx = max(0, col_idx - 1)
                max_col = max(max_col, col_idx)

                ctype = c_el.attrib.get("t", "")
                val = ""
                if ctype == "inlineStr":
                    val = "".join(t.text or "" for t in c_el.findall(".//m:t", ns))
                else:
                    v_el = c_el.find("m:v", ns)
                    if v_el is not None and v_el.text is not None:
                        if ctype == "s":
                            s_idx = int(v_el.text)
                            val = shared_strings[s_idx] if s_idx < len(shared_strings) else ""
                        else:
                            val = v_el.text
                row_map[col_idx] = str(val).strip()
            if max_col >= 0:
                raw_rows.append([row_map.get(i, "") for i in range(max_col + 1)])
    return raw_rows


def _matrix_to_dicts(raw_rows: list[list[str]]) -> list[dict]:
    if not raw_rows:
        return []
    headers = [h.strip().lower().replace(" ", "_") for h in raw_rows[0]]
    out = []
    for r in raw_rows[1:]:
        if not any(cell.strip() for cell in r):
            continue
        obj = {}
        for i, h in enumerate(headers):
            if h:
                obj[h] = r[i] if i < len(r) else ""
        out.append(obj)
    return out


def _read_csv_rows(data: bytes) -> list[dict]:
    text = data.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    rows = []
    for r in reader:
        clean = {
            (k or "").strip().lower().replace(" ", "_"): (v or "").strip()
            for k, v in r.items()
            if k is not None
        }
        if any(clean.values()):
            rows.append(clean)
    return rows


def _extract_hs_pairs(filename: str, raw_bytes: bytes) -> list[tuple[str, str]]:
    """Parse 8-digit HS Code Excel (.xlsx) or CSV (supports FBR 2-col or multi-col formats)."""
    hs_re = re.compile(r"^\d{4}\.\d{4}$")
    pairs: list[tuple[str, str]] = []
    if filename.endswith(".xlsx"):
        matrix = _read_xlsx_matrix(raw_bytes)
        for row in matrix:
            if not row:
                continue
            code = ""
            desc = ""
            for i, cell in enumerate(row):
                c = cell.strip()
                if not code and hs_re.match(c):
                    code = c
                    rest = [x.strip() for x in row[i + 1 :] if x and x.strip()]
                    desc = rest[0] if rest else ""
                    break
            if code and desc:
                pairs.append((code, desc))
    elif filename.endswith(".csv"):
        text = raw_bytes.decode("utf-8-sig", errors="replace")
        for row in csv.reader(io.StringIO(text)):
            code = ""
            desc = ""
            for i, cell in enumerate(row):
                c = cell.strip()
                if not code and hs_re.match(c):
                    code = c
                    rest = [x.strip() for x in row[i + 1 :] if x and x.strip()]
                    desc = rest[0] if rest else ""
                    break
            if code and desc:
                pairs.append((code, desc))
    else:
        raise ValueError("Only .xlsx and .csv files are supported for HS Code import.")
    return pairs


def _group_import_rows(rows: list[dict], db: Database) -> list[dict]:
    settings = db.get_settings()
    groups: dict[str, dict] = {}
    order: list[str] = []

    def _pick(row: dict, *keys: str, default: str = "") -> str:
        for k in keys:
            v = row.get(k)
            if v not in (None, ""):
                return str(v).strip()
        return default

    for idx, row in enumerate(rows, start=1):
        inv_no = _pick(row, "local_invoice_no", "invoice_no", "invoice_number", "bill_no") or f"__AUTO_{idx}"
        buyer_name = _pick(row, "buyer_business_name", "buyer_name", "customer_name", "customer", "party")
        if not buyer_name:
            raise ValueError(f"Row {idx + 1}: buyer_business_name (or customer_name) is required.")

        if inv_no not in groups:
            reg_type = _pick(row, "buyer_registration_type", "registration_type", "reg_type", default="Registered")
            reg_type = "Unregistered" if reg_type.lower().startswith("unreg") else "Registered"
            sc_id = _pick(row, "scenario_id", "scenario", default="SN002" if reg_type == "Unregistered" else "SN001")
            groups[inv_no] = {
                "local_invoice_no": "" if inv_no.startswith("__AUTO_") else inv_no,
                "invoice_date": _pick(row, "invoice_date", "date"),
                "invoice_type": _pick(row, "invoice_type", "type", default="Sale Invoice"),
                "scenario_id": sc_id,
                "invoice_ref_no": _pick(row, "invoice_ref_no", "ref_no"),
                "challan_no": _pick(row, "challan_no", "challan"),
                "challan_date": _pick(row, "challan_date"),
                "po_no": _pick(row, "po_no", "po_number"),
                "tax_236_pct": float(_pick(row, "tax_236_pct", "236_tax_pct", default="0") or 0),
                "buyer_business_name": buyer_name,
                "buyer_ntn_cnic": _pick(row, "buyer_ntn_cnic", "ntn_cnic", "ntn", "cnic"),
                "buyer_registration_type": reg_type,
                "buyer_province": _pick(row, "buyer_province", "province", default=settings.get("province", "Sindh")),
                "buyer_address": _pick(row, "buyer_address", "address"),
                "notes": _pick(row, "notes", "work_order", "remarks"),
                "items": [],
            }
            order.append(inv_no)

        qty = float(_pick(row, "quantity", "qty", default="1") or 1)
        unit_price = float(_pick(row, "unit_price", "price", "rate_per_unit", default="0") or 0)
        disc = float(_pick(row, "discount", default="0") or 0)
        rate = _pick(row, "rate", "tax_rate", "sales_tax_rate", default=settings.get("default_tax_rate", "18%"))
        if rate and rate.replace(".", "", 1).isdigit():
            rate = f"{rate}%"
        ft_raw = _pick(row, "further_tax", default="")
        excl = max(0.0, qty * unit_price - disc)
        ft_pct = float(settings.get("default_further_tax_pct", "3") or 3)
        ft = round(excl * ft_pct / 100.0, 2) if (ft_raw == "" and groups[inv_no]["buyer_registration_type"] == "Unregistered") else float(ft_raw or 0)

        sc_id = groups[inv_no]["scenario_id"]
        default_st = SCENARIO_SALE_TYPE_MAP.get(sc_id, "Goods at Standard Rate (default)")
        groups[inv_no]["items"].append({
            "hs_code": _pick(row, "hs_code", "hscode", "pct_code", default="7308.9090"),
            "product_description": _pick(row, "product_description", "description", "item", "item_name", default="Workshop Item"),
            "uom": _pick(row, "uom", "unit", default="Numbers, pieces, units"),
            "quantity": qty,
            "unit_price": unit_price,
            "discount": disc,
            "rate": rate,
            "sale_type": _pick(row, "sale_type", default=default_st),
            "further_tax": ft,
            "extra_tax": float(_pick(row, "extra_tax", default="0") or 0),
            "fed_payable": float(_pick(row, "fed_payable", "fed", default="0") or 0),
            "fixed_notified_value": float(_pick(row, "fixed_notified_value", "retail_price", default="0") or 0),
            "sales_tax_withheld_at_source": float(_pick(row, "sales_tax_withheld_at_source", "wht", default="0") or 0),
            "sro_schedule_no": _pick(row, "sro_schedule_no", "sro"),
            "sro_item_serial_no": _pick(row, "sro_item_serial_no", "sro_item"),
        })

    return [groups[k] for k in order]


class AppContext:
    def __init__(self, db_path: str | Path | None = None):
        self.db = Database(db_path)


def make_handler(ctx: AppContext):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            if os.environ.get("FBR_APP_VERBOSE") == "1":
                super().log_message(format, *args)

        def _send_json(self, data, status: int = 200):
            raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _send_bytes(self, data: bytes, content_type: str, filename: str | None = None):
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            if filename:
                self.send_header("Content-Disposition", f'attachment; filename="{_safe_filename(filename)}"')
            self.end_headers()
            self.wfile.write(data)

        def _read_json_body(self) -> dict:
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length <= 0:
                return {}
            raw = self.rfile.read(length).decode("utf-8")
            return json.loads(raw) if raw.strip() else {}

        def _hydrate_seller_if_blank(self, inv: dict, settings: dict) -> dict:
            merged = dict(inv)
            if not (merged.get("seller_ntn_cnic") or "").strip():
                merged["seller_ntn_cnic"] = settings.get("ntn_cnic", "")
            if not (merged.get("seller_business_name") or "").strip() or str(merged.get("seller_business_name", "")).startswith("["):
                merged["seller_business_name"] = settings.get("business_name", "")
            if not (merged.get("seller_province") or "").strip():
                merged["seller_province"] = settings.get("province", "Sindh")
            if not (merged.get("seller_address") or "").strip() or str(merged.get("seller_address", "")).startswith("["):
                merged["seller_address"] = settings.get("address", "")
            return merged

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)

            try:
                if path == "/" or path == "/index.html":
                    return self._send_bytes((STATIC_DIR / "index.html").read_bytes(), "text/html; charset=utf-8")

                if path == "/api/meta":
                    return self._send_json({
                        "provinces": PROVINCES,
                        "scenarios": [{"id": k, "label": v} for k, v in COMMON_SCENARIOS],
                        "scenario_sale_types": SCENARIO_SALE_TYPE_MAP,
                        "sale_types": SALE_TYPES,
                        "uoms": COMMON_UOMS,
                        "next_invoice_no": ctx.db.next_local_invoice_no(),
                        "hs_codes_count": ctx.db.count_hs_codes(),
                    })

                if path == "/api/dashboard":
                    return self._send_json(ctx.db.get_dashboard_stats())

                if path == "/api/settings":
                    return self._send_json(ctx.db.get_settings())

                if path == "/api/customers":
                    return self._send_json(ctx.db.list_customers(search=qs.get("search", [None])[0]))

                if path == "/api/catalog":
                    return self._send_json(ctx.db.list_catalog(search=qs.get("search", [None])[0]))

                if path == "/api/catalog/pdf":
                    pdf_bytes = generate_catalog_pdf(ctx.db.list_catalog(), ctx.db.get_settings())
                    return self._send_bytes(pdf_bytes, "application/pdf", filename="Workshop_Product_List.pdf")

                if path == "/api/hs-codes":
                    q = qs.get("q", [""])[0]
                    limit = int(qs.get("limit", ["30"])[0] or 30)
                    return self._send_json({
                        "total": ctx.db.count_hs_codes(),
                        "items": ctx.db.search_hs_codes(q, limit=min(limit, 200)),
                    })

                if path == "/api/hs-codes/uoms":
                    code = qs.get("hs_code", [""])[0]
                    ok, uoms, msg = fetch_hs_uoms(code, ctx.db.get_settings())
                    return self._send_json({"ok": ok, "uoms": uoms, "message": msg})

                if path == "/api/invoices":
                    return self._send_json(ctx.db.list_invoices(
                        status=qs.get("status", [None])[0],
                        search=qs.get("search", [None])[0],
                    ))

                if path == "/api/purchases":
                    search = qs.get("search", [""])[0]
                    return self._send_json(ctx.db.list_purchases(search=search))
                if path == "/api/reports/stock":
                    as_of = qs.get("to", [""])[0] or qs.get("date_to", [""])[0] or qs.get("as_of", [""])[0]
                    rows = ctx.db.get_stock_in_hand_report(as_of_date=as_of)
                    if qs.get("format", [""])[0].lower() == "csv":
                        buf = io.StringIO()
                        w = csv.writer(buf)
                        w.writerow(["Product ID", "HS Code", "Description", "UoM", "Purchased Qty", "Sold Qty", "Stock In Hand", "Unit Cost (PKR)", "Stock Value (PKR)"])
                        for r in rows:
                            w.writerow([
                                r["product_code"], r["hs_code"], r["description"], r["uom"],
                                r["purchased_qty"], r["sold_qty"], r["stock_in_hand"],
                                r["cost_price"], r["stock_value"],
                            ])
                        return self._send_bytes(buf.getvalue().encode("utf-8"), "text/csv; charset=utf-8", "stock_in_hand_report.csv")
                    return self._send_json(rows)
                if path == "/api/reports/sales-master":
                    d_from = qs.get("from", [""])[0]
                    d_to = qs.get("to", [""])[0]
                    st = qs.get("status", ["All"])[0]
                    rows = ctx.db.get_sales_master_report(d_from, d_to, st)
                    if qs.get("format", ["json"])[0] == "csv":
                        buf = io.StringIO()
                        w = csv.writer(buf)
                        w.writerow([
                            "Invoice No", "Date", "Type", "Status", "FBR IRN", "Buyer Name", "Buyer NTN/CNIC",
                            "Challan No", "PO No", "Total Qty", "Excl Tax", "Sales Tax", "Further Tax",
                            "Extra/FED", "FBR Total", "236 Tax %", "236 Tax Amt", "Gross Payable"
                        ])
                        for r in rows:
                            w.writerow([
                                r["local_invoice_no"], r["invoice_date"], r["invoice_type"], r["status"],
                                r["fbr_irn"], r["buyer_business_name"], r["buyer_ntn_cnic"],
                                r.get("challan_no", ""), r.get("po_no", ""), r.get("total_qty", 0),
                                r["subtotal_excl_tax"], r["total_sales_tax"], r["total_further_tax"],
                                round(float(r["total_extra_tax"] or 0) + float(r["total_fed"] or 0), 2),
                                r["grand_total"], r.get("tax_236_pct", 0), r.get("tax_236_amount", 0),
                                r.get("gross_total", r["grand_total"]),
                            ])
                        return self._send_bytes(buf.getvalue().encode("utf-8"), "text/csv; charset=utf-8", filename="Sales_Master_Report_FBR.csv")
                    return self._send_json(rows)

                if path == "/api/reports/sales-detail":
                    d_from = qs.get("from", [""])[0]
                    d_to = qs.get("to", [""])[0]
                    st = qs.get("status", ["All"])[0]
                    rows = ctx.db.get_sales_detail_report(d_from, d_to, st)
                    if qs.get("format", ["json"])[0] == "csv":
                        buf = io.StringIO()
                        w = csv.writer(buf)
                        w.writerow([
                            "Invoice No", "Date", "Status", "FBR IRN", "Buyer", "Buyer NTN", "Challan", "PO",
                            "Scenario", "Line", "HS Code", "Description", "UoM", "Qty", "Unit Price",
                            "Excl Tax", "Rate", "Sales Tax", "Further Tax", "Line Total"
                        ])
                        for r in rows:
                            w.writerow([
                                r["local_invoice_no"], r["invoice_date"], r["status"], r["fbr_irn"],
                                r["buyer_business_name"], r["buyer_ntn_cnic"], r.get("challan_no", ""), r.get("po_no", ""),
                                r["scenario_id"], r["line_no"], r["hs_code"], r["product_description"], r["uom"],
                                r["quantity"], r["unit_price"], r["value_sales_excluding_st"], r["rate"],
                                r["sales_tax_applicable"], r["further_tax"], r["total_values"],
                            ])
                        return self._send_bytes(buf.getvalue().encode("utf-8"), "text/csv; charset=utf-8", filename="Sales_Detail_Report_FBR.csv")
                    return self._send_json(rows)

                if path == "/api/import/template":
                    buf = io.StringIO()
                    w = csv.writer(buf)
                    w.writerow([
                        "local_invoice_no", "invoice_date", "scenario_id", "buyer_business_name",
                        "buyer_ntn_cnic", "buyer_registration_type", "buyer_province", "buyer_address",
                        "challan_no", "challan_date", "po_no", "tax_236_pct",
                        "hs_code", "product_description", "uom", "quantity", "unit_price", "discount",
                        "rate", "sale_type", "further_tax", "extra_tax", "fed_payable",
                        "fixed_notified_value", "sro_schedule_no", "sro_item_serial_no", "notes"
                    ])
                    w.writerow([
                        "EW-IMP-001", "2026-12-20", "SN001", "SKITE (PRIVATE) LIMITED",
                        "6622439-5", "Registered", "Sindh", "Plot No. A-03, Sector- 32/A, Zia Colony, Korangi, Pakistan",
                        "DC-101", "2026-12-20", "PO-554", "0",
                        "7308.9090", "Custom Steel Structure Fabrication", "Numbers, pieces, units", "2", "15000", "0",
                        "18%", "Goods at Standard Rate (default)", "0", "0", "0",
                        "0", "", "", "Imported from Excel"
                    ])
                    return self._send_bytes(buf.getvalue().encode("utf-8"), "text/csv; charset=utf-8", filename="fbr_invoice_import_template.csv")

                if path == "/api/backup/db":
                    import sqlite3, tempfile
                    from datetime import datetime
                    tmp_path = None
                    try:
                        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tf:
                            tmp_path = tf.name
                        with sqlite3.connect(str(ctx.db.db_path)) as src_conn, sqlite3.connect(tmp_path) as dst_conn:
                            src_conn.backup(dst_conn)
                        raw_db = Path(tmp_path).read_bytes()
                        fname = f"fbr_workshop_backup_{datetime.now().strftime('%Y%m%d_%H%M')}.db"
                        return self._send_bytes(raw_db, "application/octet-stream", fname)
                    finally:
                        if tmp_path and os.path.exists(tmp_path):
                            try:
                                os.unlink(tmp_path)
                            except OSError:
                                pass

                if path == "/api/export/csv":
                    invs = ctx.db.list_invoices()
                    buf = io.StringIO()
                    w = csv.writer(buf)
                    w.writerow([
                        "Local Invoice No", "Date", "Type", "Status", "Mode", "FBR IRN",
                        "Buyer Name", "Buyer NTN/CNIC", "Buyer Reg Type", "Challan No", "PO No",
                        "Subtotal Excl Tax (PKR)", "Sales Tax (PKR)", "Further Tax (PKR)",
                        "Extra Tax (PKR)", "FED Payable (PKR)", "FBR Total (PKR)",
                        "236 Tax (PKR)", "Gross Payable (PKR)"
                    ])
                    for r in invs:
                        w.writerow([
                            r["local_invoice_no"], r["invoice_date"], r["invoice_type"], r["status"],
                            r["api_mode"], r["fbr_irn"], r["buyer_business_name"], r["buyer_ntn_cnic"],
                            r["buyer_registration_type"], r.get("challan_no", ""), r.get("po_no", ""),
                            r["subtotal_excl_tax"], r["total_sales_tax"], r["total_further_tax"],
                            r["total_extra_tax"], r["total_fed"], r["grand_total"],
                            r.get("tax_236_amount", 0), r.get("gross_total", r["grand_total"]),
                        ])
                    return self._send_bytes(buf.getvalue().encode("utf-8"), "text/csv; charset=utf-8", filename="fbr_invoices_register.csv")

                parts = [p for p in path.split("/") if p]
                if len(parts) >= 3 and parts[0] == "api" and parts[1] == "invoices":
                    inv_id = int(parts[2])
                    inv = ctx.db.get_invoice(inv_id)
                    if not inv:
                        return self._send_json({"error": "Invoice not found"}, 404)
                    if len(parts) == 3:
                        return self._send_json(inv)
                    if len(parts) == 4 and parts[3] == "pdf":
                        pdf_bytes = generate_invoice_pdf(inv, ctx.db.get_settings())
                        return self._send_bytes(pdf_bytes, "application/pdf", filename=f"{inv['local_invoice_no']}_FBR.pdf")
                    if len(parts) == 4 and parts[3] == "json":
                        settings = ctx.db.get_settings()
                        mode = (settings.get("api_mode") or "simulator").lower()
                        payload = build_fbr_payload(self._hydrate_seller_if_blank(inv, settings), include_scenario=(mode != "production"))
                        return self._send_json({
                            "request_payload": payload,
                            "last_fbr_response": json.loads(inv["fbr_response_json"]) if inv.get("fbr_response_json") else None,
                        })

                self._send_json({"error": "Not found"}, 404)
            except ValueError:
                self._send_json({"error": "Invalid identifier"}, 400)
            except Exception as exc:
                self._send_json({"error": str(exc)}, 500)

        def do_POST(self):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path

            try:
                body = self._read_json_body()

                if path == "/api/settings":
                    return self._send_json(ctx.db.update_settings(body))

                if path == "/api/test-connection":
                    ok, msg = test_fbr_connection(ctx.db.get_settings())
                    return self._send_json({"ok": ok, "message": msg})

                if path == "/api/hs-codes/sync-fbr":
                    ok, pairs, msg = sync_fbr_hs_codes(ctx.db.get_settings())
                    if not ok:
                        return self._send_json({"ok": False, "message": msg, "count": 0}, 400)
                    saved = ctx.db.bulk_upsert_hs_codes(pairs, source="fbr_api")
                    return self._send_json({"ok": True, "message": msg, "count": saved, "total": ctx.db.count_hs_codes()})

                if path == "/api/hs-codes/import":
                    filename = str(body.get("filename") or "").lower()
                    b64 = body.get("content_base64") or ""
                    if not b64:
                        return self._send_json({"error": "No file data received."}, 400)
                    pairs = _extract_hs_pairs(filename, base64.b64decode(b64))
                    if not pairs:
                        return self._send_json({"error": "No valid 8-digit HS Codes (XXXX.XXXX) found in file."}, 400)
                    saved = ctx.db.bulk_upsert_hs_codes(pairs, source="excel_import")
                    return self._send_json({"ok": True, "imported_count": saved, "total": ctx.db.count_hs_codes()}, 201)

                if path == "/api/customers":
                    if not (body.get("business_name") or "").strip():
                        return self._send_json({"error": "Business name is required"}, 400)
                    return self._send_json(ctx.db.create_customer(body), 201)

                if path == "/api/catalog":
                    if not (body.get("hs_code") and body.get("description")):
                        return self._send_json({"error": "HS Code and Description are required"}, 400)
                    return self._send_json(ctx.db.create_catalog_item(body), 201)

                if path == "/api/purchases":
                    if not (body.get("supplier_name") and body.get("description")):
                        return self._send_json({"error": "Supplier Name and Item Description are required"}, 400)
                    return self._send_json(ctx.db.create_purchase(body), 201)

                if path == "/api/invoices/import":
                    filename = str(body.get("filename") or "").lower()
                    b64 = body.get("content_base64") or ""
                    if not b64:
                        return self._send_json({"error": "No file data received."}, 400)
                    raw_bytes = base64.b64decode(b64)
                    if filename.endswith(".xlsx"):
                        rows = _matrix_to_dicts(_read_xlsx_matrix(raw_bytes))
                    elif filename.endswith(".csv"):
                        rows = _read_csv_rows(raw_bytes)
                    else:
                        return self._send_json({"error": "Only .xlsx and .csv files are supported."}, 400)
                    if not rows:
                        return self._send_json({"error": "Spreadsheet has no data rows."}, 400)
                    grouped = _group_import_rows(rows, ctx.db)
                    created, errors = [], []
                    for inv_data in grouped:
                        try:
                            created.append(ctx.db.create_invoice(inv_data))
                        except Exception as exc:
                            errors.append(f"{inv_data.get('local_invoice_no') or inv_data.get('buyer_business_name')}: {exc}")
                    return self._send_json({
                        "imported_count": len(created),
                        "error_count": len(errors),
                        "errors": errors,
                        "invoices": [i["local_invoice_no"] for i in created],
                    }, 201 if created else 400)

                if path == "/api/invoices":
                    return self._send_json(ctx.db.create_invoice(body), 201)

                parts = [p for p in path.split("/") if p]
                if len(parts) == 4 and parts[0] == "api" and parts[1] == "invoices":
                    inv_id = int(parts[2])
                    action_verb = parts[3]
                    inv = ctx.db.get_invoice(inv_id)
                    if not inv:
                        return self._send_json({"error": "Invoice not found"}, 404)
                    settings = ctx.db.get_settings()
                    mode = (settings.get("api_mode") or "simulator").lower()
                    inv_for_api = self._hydrate_seller_if_blank(inv, settings)

                    if action_verb == "validate":
                        ok, req_json, resp_json, err = call_fbr_api(inv_for_api, settings, action="validate")
                        updated = ctx.db.update_invoice_fbr_result(
                            inv_id, status="Validated" if ok else "Rejected", api_mode=mode,
                            request_json=req_json, response_json=resp_json,
                            fbr_irn=inv.get("fbr_irn", ""), fbr_dated=resp_json.get("dated", ""), fbr_error=err,
                        )
                        return self._send_json({"ok": ok, "error": err, "invoice": updated, "response": resp_json})

                    if action_verb == "submit":
                        if inv["status"] == "Submitted" and inv.get("fbr_irn"):
                            return self._send_json({"ok": True, "error": "", "invoice": inv, "message": "Already submitted."})
                        ok, req_json, resp_json, err = call_fbr_api(inv_for_api, settings, action="post")
                        updated = ctx.db.update_invoice_fbr_result(
                            inv_id, status="Submitted" if ok else "Rejected", api_mode=mode,
                            request_json=req_json, response_json=resp_json,
                            fbr_irn=resp_json.get("invoiceNumber", "") if ok else "",
                            fbr_dated=resp_json.get("dated", ""), fbr_error=err,
                        )
                        return self._send_json({"ok": ok, "error": err, "invoice": updated, "response": resp_json})

                self._send_json({"error": "Not found"}, 404)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, 400)
            except Exception as exc:
                self._send_json({"error": str(exc)}, 500)

        def do_PUT(self):
            parsed = urllib.parse.urlparse(self.path)
            parts = [p for p in parsed.path.split("/") if p]
            try:
                body = self._read_json_body()
                if len(parts) == 3 and parts[0] == "api":
                    res_id = int(parts[2])
                    if parts[1] == "invoices":
                        return self._send_json(ctx.db.update_invoice(res_id, body))
                    if parts[1] == "customers":
                        return self._send_json(ctx.db.update_customer(res_id, body))
                    if parts[1] == "catalog":
                        return self._send_json(ctx.db.update_catalog_item(res_id, body))
                self._send_json({"error": "Not found"}, 404)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, 400)
            except Exception as exc:
                self._send_json({"error": str(exc)}, 500)

        def do_DELETE(self):
            parsed = urllib.parse.urlparse(self.path)
            parts = [p for p in parsed.path.split("/") if p]
            try:
                if len(parts) == 3 and parts[0] == "api":
                    res_id = int(parts[2])
                    if parts[1] == "customers":
                        return self._send_json({"deleted": ctx.db.delete_customer(res_id)})
                    if parts[1] == "purchases":
                        return self._send_json({"deleted": ctx.db.delete_purchase(res_id)})
                    if parts[1] == "catalog":
                        return self._send_json({"deleted": ctx.db.delete_catalog_item(res_id)})
                    if parts[1] == "invoices":
                        return self._send_json({"deleted": ctx.db.delete_invoice(res_id)})
                self._send_json({"error": "Not found"}, 404)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, 400)
            except Exception as exc:
                self._send_json({"error": str(exc)}, 500)

    return Handler


def open_desktop_window(url: str):
    time.sleep(0.6)
    system = platform.system()
    candidates = []
    if system == "Windows":
        candidates = [
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        ]
    elif system == "Darwin":
        candidates = [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        ]
    else:
        for name in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge"):
            found = shutil.which(name)
            if found:
                candidates.append(found)

    for exe in candidates:
        if os.path.exists(exe):
            try:
                subprocess.Popen([exe, f"--app={url}", "--window-size=1320,840"])
                return
            except Exception:
                pass
    webbrowser.open(url)


def run_server(host: str = "127.0.0.1", port: int = 8765, db_path: str | None = None, headless: bool = False):
    ctx = AppContext(db_path)
    server = None
    chosen_port = port
    for candidate_port in range(port, port + 20):
        try:
            server = ThreadingHTTPServer((host, candidate_port), make_handler(ctx))
            chosen_port = candidate_port
            break
        except OSError:
            continue
    if server is None:
        raise RuntimeError(f"Ports {port}-{port + 19} are all busy. Close old instances and try again.")
    url = f"http://{host}:{chosen_port}"
    print(f"FBR Digital Invoicing Desktop App v3.1 running at {url}")
    print("Press Ctrl+C to stop.")
    if not headless:
        threading.Thread(target=open_desktop_window, args=(url,), daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down FBR Digital Invoicing Desktop App...")
        server.shutdown()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="FBR Digital Invoicing Desktop App (Engineering Workshop)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--db", default=None, help="Optional custom SQLite database path")
    parser.add_argument("--headless", action="store_true", help="Do not launch browser window")
    args = parser.parse_args()
    run_server(host=args.host, port=args.port, db_path=args.db, headless=args.headless)
