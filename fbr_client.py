"""
FBR PRAL Digital Invoicing API (v1.12) client + Offline Local Simulator — v3.0.

Official Endpoints (PRAL / FBR DI API v1.12):
- Sandbox Validate:    https://gw.fbr.gov.pk/di_data/v1/di/validateinvoicedata_sb
- Sandbox Post:        https://gw.fbr.gov.pk/di_data/v1/di/postinvoicedata_sb
- Production Validate: https://gw.fbr.gov.pk/di_data/v1/di/validateinvoicedata
- Production Post:     https://gw.fbr.gov.pk/di_data/v1/di/postinvoicedata
- Reference Provinces: https://gw.fbr.gov.pk/pdi/v1/provinces
- Reference HS Codes:  https://gw.fbr.gov.pk/pdi/v1/itemdesccode
- Reference HS UoMs:   https://gw.fbr.gov.pk/pdi/v2/HS_UOM
"""
from datetime import datetime
import re
import time
import requests

FBR_ENDPOINTS = {
    "sandbox": {
        "validate": "https://gw.fbr.gov.pk/di_data/v1/di/validateinvoicedata_sb",
        "post": "https://gw.fbr.gov.pk/di_data/v1/di/postinvoicedata_sb",
    },
    "production": {
        "validate": "https://gw.fbr.gov.pk/di_data/v1/di/validateinvoicedata",
        "post": "https://gw.fbr.gov.pk/di_data/v1/di/postinvoicedata",
    },
}

# Exact 28 Sandbox Scenarios & Sale Types from FBR DI API v1.12 (Page 46)
ALL_28_SCENARIOS = [
    ("SN001", "SN001 - Goods at standard rate to registered buyers", "Goods at Standard Rate (default)"),
    ("SN002", "SN002 - Goods at standard rate to unregistered buyers", "Goods at Standard Rate (default)"),
    ("SN003", "SN003 - Sale of Steel (Melted and Re-Rolled)", "Steel Melting and re-rolling"),
    ("SN004", "SN004 - Sale by Ship Breakers", "Ship breaking"),
    ("SN005", "SN005 - Reduced rate sale (Eighth Schedule)", "Goods at Reduced Rate"),
    ("SN006", "SN006 - Exempt goods sale (Sixth Schedule)", "Exempt Goods"),
    ("SN007", "SN007 - Zero-rated sale (Fifth Schedule)", "Goods at zero-rate"),
    ("SN008", "SN008 - Sale of 3rd schedule goods", "3rd Schedule Goods"),
    ("SN009", "SN009 - Cotton Spinners purchase from Cotton Ginners", "Cotton Ginners"),
    ("SN010", "SN010 - Telecom services rendered or provided", "Telecommunication services"),
    ("SN011", "SN011 - Toll Manufacturing sale by Steel sector", "Toll Manufacturing"),
    ("SN012", "SN012 - Sale of Petroleum products", "Petroleum Products"),
    ("SN013", "SN013 - Electricity Supply to Retailers", "Electricity Supply to Retailers"),
    ("SN014", "SN014 - Sale of Gas to CNG stations", "Gas to CNG stations"),
    ("SN015", "SN015 - Sale of mobile phones (Ninth Schedule)", "Mobile Phones"),
    ("SN016", "SN016 - Processing / Conversion of Goods", "Processing/Conversion of Goods"),
    ("SN017", "SN017 - Sale of Goods where FED is charged in ST mode", "Goods (FED in ST Mode)"),
    ("SN018", "SN018 - Services where FED is charged in ST mode", "Services (FED in ST Mode)"),
    ("SN019", "SN019 - Services rendered or provided", "Services"),
    ("SN020", "SN020 - Sale of Electric Vehicles", "Electric Vehicle"),
    ("SN021", "SN021 - Sale of Cement / Concrete Block", "Cement /Concrete Block"),
    ("SN022", "SN022 - Sale of Potassium Chlorate", "Potassium Chlorate"),
    ("SN023", "SN023 - Sale of CNG", "CNG Sales"),
    ("SN024", "SN024 - Goods listed in SRO 297(1)/2023", "Goods as per SRO.297(|)/2023"),
    ("SN025", "SN025 - Drugs at fixed ST rate (8th Schedule)", "Non-Adjustable Supplies"),
    ("SN026", "SN026 - Sale to End Consumer by retailers (Std Rate)", "Goods at Standard Rate (default)"),
    ("SN027", "SN027 - Sale to End Consumer by retailers (3rd Sch.)", "3rd Schedule Goods"),
    ("SN028", "SN028 - Sale to End Consumer by retailers (Reduced)", "Goods at Reduced Rate"),
]

COMMON_SCENARIOS = [(s[0], s[1]) for s in ALL_28_SCENARIOS]
SCENARIO_SALE_TYPE_MAP = {s[0]: s[2] for s in ALL_28_SCENARIOS}
SALE_TYPES = list(dict.fromkeys([s[2] for s in ALL_28_SCENARIOS]))

COMMON_UOMS = [
    "Numbers, pieces, units",
    "KG",
    "Square Metre",
    "Square Meter",
    "Liter",
    "Metre",
    "KWH",
    "Metric Ton",
    "Set",
]

HS_CODE_RE = re.compile(r"^\d{4}\.\d{4}$")
NTN_REF_RE = re.compile(r"^(\d{7})-\d$")


def clean_ntn_cnic(value: str) -> str:
    """
    Clean NTN (7 digits) or CNIC (13 digits) for FBR DI API v1.12.
    Smartly handles FBR Reference No format like '6622439-5' -> '6622439' (drops check digit).
    """
    raw = (value or "").strip()
    m = NTN_REF_RE.match(raw)
    if m:
        return m.group(1)
    return re.sub(r"[^0-9A-Za-z]", "", raw)


def _get_proxies(settings: dict) -> dict | None:
    proxy = (settings.get("proxy_url") or "").strip()
    if not proxy:
        return None
    return {"http": proxy, "https": proxy}


def build_fbr_payload(invoice: dict, include_scenario: bool = True) -> dict:
    """Construct exact FBR PRAL DI API v1.12 JSON payload from local invoice record."""
    payload = {
        "invoiceType": invoice.get("invoice_type", "Sale Invoice"),
        "invoiceDate": invoice.get("invoice_date", datetime.now().strftime("%Y-%m-%d")),
        "sellerNTNCNIC": clean_ntn_cnic(invoice.get("seller_ntn_cnic", "")),
        "sellerBusinessName": (invoice.get("seller_business_name") or "").strip(),
        "sellerProvince": (invoice.get("seller_province") or "Sindh").strip(),
        "sellerAddress": (invoice.get("seller_address") or "").strip(),
        "buyerNTNCNIC": clean_ntn_cnic(invoice.get("buyer_ntn_cnic", "")),
        "buyerBusinessName": (invoice.get("buyer_business_name") or "").strip(),
        "buyerProvince": (invoice.get("buyer_province") or "Sindh").strip(),
        "buyerAddress": (invoice.get("buyer_address") or "").strip(),
        "buyerRegistrationType": invoice.get("buyer_registration_type", "Registered"),
        "invoiceRefNo": (invoice.get("invoice_ref_no") or "").strip(),
        "items": [],
    }
    if include_scenario and invoice.get("scenario_id"):
        payload["scenarioId"] = invoice["scenario_id"]

    for item in invoice.get("items", []):
        st_val = round(float(item["sales_tax_applicable"]), 2)
        tot_val = round(float(item["total_values"]), 2)
        rate_str = str(item.get("rate", ""))
        m_pct = re.search(r"(\d+(?:\.\d+)?)\s*%", rate_str)
        m_rs = re.search(r"(?:Rs\.?|rupees)\s*(\d+(?:\.\d+)?)", rate_str, re.I)
        if m_pct and m_rs and st_val == 0:
            st_val = round(float(item["value_sales_excluding_st"]) * float(m_pct.group(1)) / 100 + float(item["quantity"]) * float(m_rs.group(1)), 2)
            tot_val = round(float(item["value_sales_excluding_st"]) + st_val + float(item.get("further_tax") or 0) + float(item.get("fed_payable") or 0), 2)

        payload["items"].append(
            {
                "hsCode": item["hs_code"],
                "productDescription": item["product_description"],
                "rate": item["rate"],
                "uoM": item["uom"],
                "quantity": round(float(item["quantity"]), 4),
                "totalValues": tot_val,
                                "valueSalesExcludingST": round(float(item["value_sales_excluding_st"]), 2),

                "fixedNotifiedValueOrRetailPrice": round(
                    float(item.get("fixed_notified_value", 0) or 0), 2
                ),
                                "salesTaxApplicable": st_val,
                "salesTaxWithheldAtSource": round(
                    float(item.get("sales_tax_withheld_at_source", 0) or 0), 2
                ),
                "extraTax": round(float(item["extra_tax"]), 2) if float(item.get("extra_tax") or 0) > 0 else "",
                "furtherTax": round(float(item.get("further_tax", 0) or 0), 2),
                "sroScheduleNo": item.get("sro_schedule_no", "") or "",
                "fedPayable": round(float(item.get("fed_payable", 0) or 0), 2),
                "discount": round(float(item.get("discount", 0) or 0), 2),
                "saleType": item.get("sale_type", "Goods at Standard Rate (default)"),
                "sroItemSerialNo": item.get("sro_item_serial_no", "") or "",
            }
        )
    return payload


def preflight_validate_payload(payload: dict) -> list[str]:
    """Offline validation matching FBR DI API v1.12 rules before network submission."""
    errors = []

    seller_id = payload.get("sellerNTNCNIC", "")
    if not seller_id or len(seller_id) not in (7, 13) or not seller_id.isdigit():
        errors.append(
            "Seller NTN/CNIC must be 7 digits (NTN) or 13 digits (CNIC without dashes). Update it in Settings."
        )
    if not payload.get("sellerBusinessName") or payload["sellerBusinessName"].startswith("["):
        errors.append("Seller Business Name is required in Settings.")
    if not payload.get("sellerProvince"):
        errors.append("Seller Province is required.")

    if not payload.get("buyerBusinessName"):
        errors.append("Buyer Business Name is required.")

    buyer_reg = payload.get("buyerRegistrationType", "Registered")
    buyer_id = payload.get("buyerNTNCNIC", "")
    if buyer_reg == "Registered":
        if not buyer_id or len(buyer_id) not in (7, 13) or not buyer_id.isdigit():
            errors.append(
                "Registered Buyer requires a valid 7-digit NTN (e.g. 6622439 or 6622439-5) or 13-digit CNIC."
            )
    elif buyer_id and (len(buyer_id) not in (7, 13) or not buyer_id.isdigit()):
        errors.append("Buyer NTN/CNIC, if provided, must be 7 or 13 digits.")

    if payload.get("invoiceType") in ("Debit Note", "Credit Note") and not payload.get("invoiceRefNo"):
        errors.append("Debit/Credit Note requires original FBR Invoice Reference No (invoiceRefNo).")

    items = payload.get("items", [])
    if not items:
        errors.append("At least one line item is required.")

    for idx, it in enumerate(items, start=1):
        if not HS_CODE_RE.match(str(it.get("hsCode", ""))):
            errors.append(f"Item #{idx}: HS Code must follow XXXX.XXXX format (e.g. 7308.9090).")
        if not it.get("productDescription"):
            errors.append(f"Item #{idx}: Product description is required.")
        if float(it.get("quantity", 0)) <= 0:
            errors.append(f"Item #{idx}: Quantity must be greater than 0.")
        if float(it.get("valueSalesExcludingST", 0)) < 0:
            errors.append(f"Item #{idx}: Value excluding sales tax cannot be negative.")
        if it.get("saleType") == "3rd Schedule Goods" and float(it.get("fixedNotifiedValueOrRetailPrice", 0)) <= 0:
            errors.append(f"Item #{idx}: 3rd Schedule Goods requires Retail Price (Fixed Notified Value) > 0 in SRO drawer.")
        expected_total = round(
            float(it.get("valueSalesExcludingST", 0))
            + float(it.get("salesTaxApplicable", 0))
            + float(it.get("furtherTax", 0))
            + float(it.get("extraTax") or 0)
            + float(it.get("fedPayable", 0)),
            2,
        )
        actual_total = round(float(it.get("totalValues", 0)), 2)
        if abs(expected_total - actual_total) > 0.05:
            errors.append(
                f"Item #{idx}: totalValues ({actual_total}) does not match sum of value + taxes ({expected_total})."
            )

    return errors


def _simulate_fbr_call(payload: dict, action: str) -> dict:
    """Offline simulator returning exact FBR PRAL DI API v1.12 response shape."""
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    errors = preflight_validate_payload(payload)
    if errors:
        return {
            "invoiceNumber": "",
            "dated": now_str,
            "validationResponse": {
                "statusCode": "01",
                "status": "Invalid",
                "errorCode": "LOCAL_SIM_ERR",
                "error": "; ".join(errors),
                "invoiceStatuses": [],
            },
            "_simulated": True,
        }

    seller_prefix = (payload.get("sellerNTNCNIC") or "7000007")[:7].ljust(7, "0")
    ts_ms = int(time.time() * 1000)
    irn = f"{seller_prefix}DI{ts_ms}" if action == "post" else ""

    item_statuses = []
    for idx, _ in enumerate(payload.get("items", []), start=1):
        item_statuses.append(
            {
                "itemSNo": str(idx),
                "statusCode": "00",
                "status": "Valid",
                "invoiceNo": f"{irn}-{idx}" if irn else "",
                "errorCode": "",
                "error": "",
            }
        )

    return {
        "invoiceNumber": irn,
        "dated": now_str,
        "validationResponse": {
            "statusCode": "00",
            "status": "Valid",
            "error": "",
            "invoiceStatuses": item_statuses,
        },
        "_simulated": True,
    }


def test_fbr_connection(settings: dict) -> tuple[bool, str]:
    """Verify FBR PRAL Bearer Token and IP Whitelist via Reference API 5.1 (provinces)."""
    mode = (settings.get("api_mode") or "simulator").lower()
    if mode == "simulator":
        return True, "Local Simulator mode active (offline). Switch to Sandbox or Production to test live PRAL."
    token = (settings.get("fbr_token") or "").strip()
    if not token:
        return False, "FBR Bearer Token is empty. Paste your token from iris.fbr.gov.pk first."

    url = "https://gw.fbr.gov.pk/pdi/v1/provinces"
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    try:
        r = requests.get(url, headers=headers, proxies=_get_proxies(settings), timeout=20)
        if r.status_code == 200:
            try:
                data = r.json()
                cnt = len(data) if isinstance(data, list) else 0
                extra = f" ({cnt} provinces received)" if cnt else ""
            except Exception:
                extra = ""
            return True, f"Connected to FBR PRAL successfully (HTTP 200 OK — Token & IP accepted{extra})."
        if r.status_code == 401:
            return False, "Unauthorized (401): Token is invalid/expired, or your Static IP is not whitelisted yet."
        return False, f"FBR PRAL returned HTTP {r.status_code}: {r.text[:250]}"
    except requests.RequestException as exc:
        return False, f"Network error reaching FBR PRAL: {exc}"


def sync_fbr_hs_codes(settings: dict) -> tuple[bool, list[tuple[str, str]], str]:
    """Fetch official 8-digit HS Code list from FBR PRAL Reference API 5.3 (itemdesccode)."""
    token = (settings.get("fbr_token") or "").strip()
    if not token:
        return False, [], "FBR Bearer Token is required in Settings to sync live HS Codes from FBR."
    url = "https://gw.fbr.gov.pk/pdi/v1/itemdesccode"
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    try:
        r = requests.get(url, headers=headers, proxies=_get_proxies(settings), timeout=45)
        if r.status_code == 401:
            return False, [], "Unauthorized (401): Token invalid or Static IP not whitelisted yet."
        if r.status_code != 200:
            return False, [], f"FBR returned HTTP {r.status_code}: {r.text[:250]}"
        data = r.json()
        if not isinstance(data, list):
            return False, [], "Unexpected FBR response format for itemdesccode."
        out = []
        for row in data:
            if not isinstance(row, dict):
                continue
            code = str(row.get("hS_CODE") or row.get("hs_code") or row.get("hsCode") or "").strip()
            desc = str(row.get("description") or row.get("Description") or "").strip()
            if code and desc:
                out.append((code, desc))
        return True, out, f"Synced {len(out)} official HS Codes from FBR PRAL."
    except requests.RequestException as exc:
        return False, [], f"Network error fetching FBR HS Codes: {exc}"


def fetch_hs_uoms(hs_code: str, settings: dict, annexure_id: int = 3) -> tuple[bool, list[str], str]:
    """Fetch allowed Units of Measure for a specific HS Code via Reference API 5.9 (HS_UOM)."""
    token = (settings.get("fbr_token") or "").strip()
    if not token:
        return False, [], "FBR Bearer Token is required in Settings to check live HS_UOM."
    code = (hs_code or "").strip()
    if not HS_CODE_RE.match(code):
        return False, [], "Enter a valid 8-digit HS Code (e.g. 7308.9090) first."
    url = "https://gw.fbr.gov.pk/pdi/v2/HS_UOM"
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    try:
        r = requests.get(
            url,
            params={"hs_code": code, "annexure_id": annexure_id},
            headers=headers,
            proxies=_get_proxies(settings),
            timeout=20,
        )
        if r.status_code == 401:
            return False, [], "Unauthorized (401): Token invalid or Static IP not whitelisted yet."
        if r.status_code != 200:
            return False, [], f"FBR HS_UOM returned HTTP {r.status_code}: {r.text[:200]}"
        data = r.json()
        uoms = []
        if isinstance(data, list):
            for row in data:
                if isinstance(row, dict) and row.get("description"):
                    uoms.append(str(row["description"]).strip())
        if not uoms:
            return True, [], f"No specific UoM restriction returned for {code}; standard list may be used."
        return True, uoms, f"Allowed FBR UoM for {code}: {', '.join(uoms)}"
    except requests.RequestException as exc:
        return False, [], f"Network error checking FBR HS_UOM: {exc}"


def call_fbr_api(invoice: dict, settings: dict, action: str = "validate") -> tuple[bool, dict, dict, str]:
    """Execute validate or post against Local Simulator, FBR Sandbox, or FBR Production."""
    mode = (settings.get("api_mode") or "simulator").lower()
    include_scenario = mode in ("simulator", "sandbox")
    payload = build_fbr_payload(invoice, include_scenario=include_scenario)

    preflight_errors = preflight_validate_payload(payload)
    if preflight_errors:
        err_msg = "; ".join(preflight_errors)
        resp = {
            "invoiceNumber": "",
            "dated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "validationResponse": {
                "statusCode": "01",
                "status": "Invalid",
                "error": err_msg,
                "invoiceStatuses": [],
            },
        }
        return False, payload, resp, err_msg

    if mode == "simulator":
        resp = _simulate_fbr_call(payload, action=action)
        val = resp.get("validationResponse") or {}
        ok = str(val.get("statusCode")) == "00" and str(val.get("status", "")).lower() == "valid"
        return ok, payload, resp, val.get("error", "")

    token = (settings.get("fbr_token") or "").strip()
    if not token:
        err_msg = f"FBR Bearer Token is missing for {mode.title()} mode. Add it in Settings (from iris.fbr.gov.pk)."
        return False, payload, {"error": err_msg}, err_msg

    url = FBR_ENDPOINTS[mode][action]
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }

    try:
        r = requests.post(
            url,
            json=payload,
            headers=headers,
            proxies=_get_proxies(settings),
            timeout=30,
        )
        try:
            resp = r.json()
        except Exception:
            resp = {"httpStatus": r.status_code, "rawBody": r.text[:1000]}

        if r.status_code == 401:
            return False, payload, resp, "Unauthorized (401): Invalid/expired Bearer Token or IP not whitelisted."

        val = resp.get("validationResponse") or {}
        item_statuses = val.get("invoiceStatuses") or []
        any_item_invalid = any(
            str(st.get("statusCode")) != "00" or str(st.get("status", "")).lower() != "valid"
            for st in item_statuses
        )
        ok = (
            r.status_code == 200
            and str(val.get("statusCode")) == "00"
            and str(val.get("status", "")).lower() == "valid"
            and not any_item_invalid
        )
        err_msg = val.get("error") or ""
        if not ok and not err_msg:
            item_errs = [
                f"Item {st.get('itemSNo')} ({st.get('errorCode', '')}): {st.get('error')}"
                for st in item_statuses
                if st.get("error")
            ]
            err_msg = "; ".join(item_errs) or f"FBR API returned HTTP {r.status_code}"
        return ok, payload, resp, err_msg
    except requests.RequestException as exc:
        err_msg = f"Network error connecting to FBR PRAL gateway: {exc}"
        return False, payload, {"error": err_msg}, err_msg
