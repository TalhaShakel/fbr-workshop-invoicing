"""
SQLite database layer for FBR Digital Invoicing Desktop App (Engineering Workshop) — v3.0.
Includes safe auto-migrations so existing data/fbr_workshop.db files upgrade without data loss.
"""
import json
import sqlite3
from datetime import datetime
from pathlib import Path

DEFAULT_DB_PATH = Path(__file__).resolve().parent / "data" / "fbr_workshop.db"

PROVINCES = [
    "Sindh",
    "Punjab",
    "Khyber Pakhtunkhwa",
    "Balochistan",
    "Islamabad Capital Territory",
    "Azad Jammu and Kashmir",
    "Gilgit-Baltistan",
]

DEFAULT_SETTINGS = {
    "business_name": "[Your Engineering Workshop Name]",
    "proprietor_name": "[Proprietor Name]",
    "ntn_cnic": "",
    "strn": "",
    "province": "Sindh",
    "address": "[Workshop Address, City]",
    "phone": "",
    "email": "",
    "api_mode": "simulator",  # simulator | sandbox | production
    "fbr_token": "",
    "proxy_url": "",
    "default_tax_rate": "18%",
    "default_further_tax_pct": "3",
    "default_scenario_id": "SN001",
    "invoice_prefix": "EW",
}

DEFAULT_CATALOG = [
    ("1001", "7308.9090", "Custom Steel Structure Fabrication", "Numbers, pieces, units", 10000.0, 15000.0, "18%", "Goods at Standard Rate (default)", ""),
    ("1002", "8483.4090", "CNC Gear & Sprocket Machining", "Numbers, pieces, units", 3000.0, 4500.0, "18%", "Goods at Standard Rate (default)", ""),
    ("1003", "8483.1090", "Industrial Shaft Turning & Lathe Work", "Numbers, pieces, units", 2200.0, 3500.0, "18%", "Goods at Standard Rate (default)", ""),
    ("1004", "7326.9090", "Heavy Duty Metal Brackets & Mounts", "Numbers, pieces, units", 800.0, 1200.0, "18%", "Goods at Standard Rate (default)", ""),
    ("1005", "8409.9999", "Industrial Machine & Engine Spare Parts", "Numbers, pieces, units", 4000.0, 6000.0, "18%", "Goods at Standard Rate (default)", ""),
    ("1006", "9819.9090", "Workshop Welding, Milling & Repair Service", "Numbers, pieces, units", 3000.0, 5000.0, "18%", "Services", ""),
]

BUILTIN_HS_CODES = [
    ("7308.9090", "STRUCTURES AND PARTS OF STRUCTURES OF IRON OR STEEL - OTHER"),
    ("7308.3000", "DOORS, WINDOWS AND THEIR FRAMES AND THRESHOLDS FOR DOORS OF IRON OR STEEL"),
    ("7308.4000", "EQUIPMENT FOR SCAFFOLDING, SHUTTERING, PROPPING OR PIT-PROPPING"),
    ("7318.1590", "OTHER SCREWS AND BOLTS, WHETHER OR NOT WITH THEIR NUTS OR WASHERS"),
    ("7326.9090", "OTHER ARTICLES OF IRON OR STEEL - OTHER"),
    ("7204.4990", "FERROUS WASTE AND SCRAP; REMELTING SCRAP INGOTS OF IRON OR STEEL"),
    ("7214.2010", "BARS AND RODS OF IRON OR NON-ALLOY STEEL (DEFORMED)"),
    ("7216.3110", "ANGLES, SHAPES AND SECTIONS OF IRON OR NON-ALLOY STEEL - U SECTIONS"),
    ("7306.3090", "OTHER TUBES, PIPES AND HOLLOW PROFILES OF IRON OR STEEL"),
    ("8409.9999", "PARTS SUITABLE FOR USE SOLELY OR PRINCIPALLY WITH ENGINES - OTHER"),
    ("8483.1090", "TRANSMISSION SHAFTS (INCLUDING CAM SHAFTS AND CRANK SHAFTS) AND CRANKS"),
    ("8483.4090", "GEARS AND GEARING; BALL OR ROLLER SCREWS; GEAR BOXES AND SPEED CHANGERS"),
    ("8483.5010", "FLYWHEELS AND PULLEYS, INCLUDING PULLEY BLOCKS"),
    ("8482.1000", "BALL BEARINGS"),
    ("8481.8090", "TAPS, COCKS, VALVES AND SIMILAR APPLIANCES FOR PIPES, BOILER SHELLS, TANKS"),
    ("8466.9390", "PARTS AND ACCESSORIES FOR MACHINE-TOOLS (CNC / LATHE / MILLING)"),
    ("8501.5290", "OTHER AC MOTORS, MULTI-PHASE"),
    ("4819.1000", "CARTONS, BOXES AND CASES, OF CORRUGATED PAPER OR PAPERBOARD"),
    ("9819.9090", "WORKSHOP FABRICATION, WELDING, MILLING & ENGINEERING SERVICES"),
    ("9809.0000", "SERVICES PROVIDED OR RENDERED BY PERSONS ENGAGED IN CONTRACTUAL EXECUTION OF WORK"),
]


def _compute_items(items: list[dict]) -> tuple[list[dict], dict]:
    """Validate and compute line-item & invoice-level totals consistently."""
    if not items:
        raise ValueError("Invoice must have at least one line item.")

    computed_items = []
    sub_excl = 0.0
    tot_st = 0.0
    tot_ft = 0.0
    tot_et = 0.0
    tot_fed = 0.0
    tot_wht = 0.0
    tot_disc = 0.0
    tot_qty = 0.0
    grand_tot = 0.0

    for idx, it in enumerate(items, start=1):
        qty = float(it.get("quantity", 1) or 0)
        unit_price = float(it.get("unit_price", 0) or 0)
        disc = round(float(it.get("discount", 0) or 0), 2)
        excl = it.get("value_sales_excluding_st")
        if excl is None or excl == "":
            excl = round(max(0.0, qty * unit_price - disc), 2)
        else:
            excl = round(float(excl), 2)

        rate_str = str(it.get("rate", "18%")).strip()
        fnv = round(float(it.get("fixed_notified_value", 0) or 0), 2)

        st = it.get("sales_tax_applicable")
        if st is None or st == "":
            tax_base = fnv if fnv > 0 and str(it.get("sale_type", "")).lower().startswith("3rd") else excl
            if rate_str.endswith("%"):
                try:
                    pct = float(rate_str.replace("%", "").strip())
                    st = round(tax_base * pct / 100.0, 2)
                except ValueError:
                    st = 0.0
            else:
                st = 0.0
        else:
            st = round(float(st), 2)

        ft = round(float(it.get("further_tax", 0) or 0), 2)
        et = round(float(it.get("extra_tax", 0) or 0), 2)
        fed = round(float(it.get("fed_payable", 0) or 0), 2)
        wht = round(float(it.get("sales_tax_withheld_at_source", 0) or 0), 2)
        line_total = round(excl + st + ft + et + fed, 2)

        sub_excl += excl
        tot_st += st
        tot_ft += ft
        tot_et += et
        tot_fed += fed
        tot_wht += wht
        tot_disc += disc
        tot_qty += qty
        grand_tot += line_total

        computed_items.append(
            {
                "line_no": idx,
                "hs_code": str(it.get("hs_code", "")).strip(),
                "product_description": str(it.get("product_description", "")).strip(),
                "uom": str(it.get("uom", "Numbers, pieces, units")).strip(),
                "quantity": qty,
                "unit_price": unit_price,
                "rate": rate_str,
                "sale_type": str(
                    it.get("sale_type", "Goods at Standard Rate (default)")
                ).strip(),
                "value_sales_excluding_st": excl,
                "sales_tax_applicable": st,
                "sales_tax_withheld_at_source": wht,
                "extra_tax": et,
                "further_tax": ft,
                "fed_payable": fed,
                "discount": disc,
                "fixed_notified_value": fnv,
                "sro_schedule_no": str(it.get("sro_schedule_no", "")).strip(),
                "sro_item_serial_no": str(it.get("sro_item_serial_no", "")).strip(),
                "total_values": line_total,
            }
        )

    totals = {
        "subtotal_excl_tax": round(sub_excl, 2),
        "total_sales_tax": round(tot_st, 2),
        "total_further_tax": round(tot_ft, 2),
        "total_extra_tax": round(tot_et, 2),
        "total_fed": round(tot_fed, 2),
        "total_wht": round(tot_wht, 2),
        "total_discount": round(tot_disc, 2),
        "total_qty": round(tot_qty, 4),
        "grand_total": round(grand_tot, 2),
    }
    return computed_items, totals


class Database:
    def __init__(self, db_path: str | Path | None = None):
        self.db_path = Path(db_path) if db_path else DEFAULT_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _ensure_column(self, conn: sqlite3.Connection, table: str, col: str, ddl: str):
        existing = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if col not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")

    def _init_schema(self):
        with self._conn() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS customers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    customer_code TEXT DEFAULT '',
                    business_name TEXT NOT NULL,
                    full_name TEXT DEFAULT '',
                    ntn_cnic TEXT DEFAULT '',
                    strn TEXT DEFAULT '',
                    registration_type TEXT NOT NULL DEFAULT 'Registered',
                    province TEXT NOT NULL DEFAULT 'Sindh',
                    address TEXT DEFAULT '',
                    phone TEXT DEFAULT '',
                    tax_236_pct REAL NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS catalog (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    product_code TEXT DEFAULT '',
                    hs_code TEXT NOT NULL,
                    description TEXT NOT NULL,
                    uom TEXT NOT NULL DEFAULT 'Numbers, pieces, units',
                    cost_price REAL NOT NULL DEFAULT 0,
                    unit_price REAL NOT NULL DEFAULT 0,
                    tax_rate TEXT NOT NULL DEFAULT '18%',
                    sale_type TEXT NOT NULL DEFAULT 'Goods at Standard Rate (default)',
                    comments TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS hs_codes (
                    hs_code TEXT PRIMARY KEY,
                    description TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT 'builtin'
                );

                CREATE TABLE IF NOT EXISTS invoices (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    local_invoice_no TEXT UNIQUE NOT NULL,
                    invoice_type TEXT NOT NULL DEFAULT 'Sale Invoice',
                    invoice_date TEXT NOT NULL,
                    invoice_ref_no TEXT DEFAULT '',
                    challan_no TEXT DEFAULT '',
                    challan_date TEXT DEFAULT '',
                    po_no TEXT DEFAULT '',
                    scenario_id TEXT DEFAULT 'SN001',
                    api_mode TEXT NOT NULL DEFAULT 'simulator',
                    seller_ntn_cnic TEXT NOT NULL,
                    seller_business_name TEXT NOT NULL,
                    seller_province TEXT NOT NULL,
                    seller_address TEXT NOT NULL,
                    buyer_id INTEGER,
                    buyer_ntn_cnic TEXT DEFAULT '',
                    buyer_strn TEXT DEFAULT '',
                    buyer_business_name TEXT NOT NULL,
                    buyer_registration_type TEXT NOT NULL DEFAULT 'Registered',
                    buyer_province TEXT NOT NULL DEFAULT 'Sindh',
                    buyer_address TEXT DEFAULT '',
                    subtotal_excl_tax REAL NOT NULL DEFAULT 0,
                    total_sales_tax REAL NOT NULL DEFAULT 0,
                    total_further_tax REAL NOT NULL DEFAULT 0,
                    total_extra_tax REAL NOT NULL DEFAULT 0,
                    total_fed REAL NOT NULL DEFAULT 0,
                    total_wht REAL NOT NULL DEFAULT 0,
                    total_discount REAL NOT NULL DEFAULT 0,
                    total_qty REAL NOT NULL DEFAULT 0,
                    grand_total REAL NOT NULL DEFAULT 0,
                    tax_236_pct REAL NOT NULL DEFAULT 0,
                    tax_236_amount REAL NOT NULL DEFAULT 0,
                    gross_total REAL NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'Draft',
                    fbr_irn TEXT DEFAULT '',
                    fbr_dated TEXT DEFAULT '',
                    fbr_error TEXT DEFAULT '',
                    fbr_request_json TEXT DEFAULT '',
                    fbr_response_json TEXT DEFAULT '',
                    notes TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS invoice_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    invoice_id INTEGER NOT NULL,
                    line_no INTEGER NOT NULL,
                    hs_code TEXT NOT NULL,
                    product_description TEXT NOT NULL,
                    uom TEXT NOT NULL DEFAULT 'Numbers, pieces, units',
                    quantity REAL NOT NULL DEFAULT 1,
                    unit_price REAL NOT NULL DEFAULT 0,
                    rate TEXT NOT NULL DEFAULT '18%',
                    sale_type TEXT NOT NULL DEFAULT 'Goods at Standard Rate (default)',
                    value_sales_excluding_st REAL NOT NULL DEFAULT 0,
                    sales_tax_applicable REAL NOT NULL DEFAULT 0,
                    sales_tax_withheld_at_source REAL NOT NULL DEFAULT 0,
                    extra_tax REAL NOT NULL DEFAULT 0,
                    further_tax REAL NOT NULL DEFAULT 0,
                    fed_payable REAL NOT NULL DEFAULT 0,
                    discount REAL NOT NULL DEFAULT 0,
                    fixed_notified_value REAL NOT NULL DEFAULT 0,
                    sro_schedule_no TEXT DEFAULT '',
                    sro_item_serial_no TEXT DEFAULT '',
                    total_values REAL NOT NULL DEFAULT 0,
                    FOREIGN KEY (invoice_id) REFERENCES invoices(id) ON DELETE CASCADE
                );
                """
            )


            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS purchases (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    purchase_date TEXT NOT NULL,
                    supplier_name TEXT NOT NULL,
                    supplier_ntn TEXT DEFAULT '',
                    invoice_ref TEXT DEFAULT '',
                    product_code TEXT DEFAULT '',
                    hs_code TEXT DEFAULT '',
                    description TEXT NOT NULL,
                    uom TEXT DEFAULT 'Numbers, pieces, units',
                    quantity REAL NOT NULL DEFAULT 0,
                    cost_price REAL NOT NULL DEFAULT 0,
                    total_amount REAL NOT NULL DEFAULT 0,
                    notes TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );
                """
            )

            # Safe migrations for pre-existing v1/v2 databases
            self._ensure_column(conn, "customers", "customer_code", "TEXT DEFAULT ''")
            self._ensure_column(conn, "customers", "full_name", "TEXT DEFAULT ''")
            self._ensure_column(conn, "customers", "strn", "TEXT DEFAULT ''")
            self._ensure_column(conn, "customers", "tax_236_pct", "REAL NOT NULL DEFAULT 0")

            self._ensure_column(conn, "catalog", "product_code", "TEXT DEFAULT ''")
            self._ensure_column(conn, "catalog", "cost_price", "REAL NOT NULL DEFAULT 0")
            self._ensure_column(conn, "catalog", "comments", "TEXT DEFAULT ''")

            self._ensure_column(conn, "invoices", "buyer_strn", "TEXT DEFAULT ''")
            self._ensure_column(conn, "invoices", "challan_no", "TEXT DEFAULT ''")
            self._ensure_column(conn, "invoices", "challan_date", "TEXT DEFAULT ''")
            self._ensure_column(conn, "invoices", "po_no", "TEXT DEFAULT ''")
            self._ensure_column(conn, "invoices", "total_qty", "REAL NOT NULL DEFAULT 0")
            self._ensure_column(conn, "invoices", "tax_236_pct", "REAL NOT NULL DEFAULT 0")
            self._ensure_column(conn, "invoices", "tax_236_amount", "REAL NOT NULL DEFAULT 0")
            self._ensure_column(conn, "invoices", "gross_total", "REAL NOT NULL DEFAULT 0")

            # Backfill gross_total for legacy rows
            conn.execute("UPDATE invoices SET gross_total = grand_total WHERE gross_total = 0 AND grand_total > 0")
            # Backfill missing customer_code / product_code
            for r in conn.execute("SELECT id FROM customers WHERE customer_code = '' OR customer_code IS NULL").fetchall():
                conn.execute("UPDATE customers SET customer_code = ? WHERE id = ?", (f"CUS{r['id']:03d}", r["id"]))
            for r in conn.execute("SELECT id FROM catalog WHERE product_code = '' OR product_code IS NULL").fetchall():
                conn.execute("UPDATE catalog SET product_code = ? WHERE id = ?", (str(1000 + r["id"]), r["id"]))

            for k, v in DEFAULT_SETTINGS.items():
                conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, v))

            if conn.execute("SELECT COUNT(*) FROM catalog").fetchone()[0] == 0:
                now = datetime.now().isoformat(timespec="seconds")
                for item in DEFAULT_CATALOG:
                    conn.execute(
                        """
                        INSERT INTO catalog (product_code, hs_code, description, uom, cost_price, unit_price, tax_rate, sale_type, comments, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (*item, now),
                    )

            if conn.execute("SELECT COUNT(*) FROM hs_codes").fetchone()[0] == 0:
                conn.executemany(
                    "INSERT OR IGNORE INTO hs_codes (hs_code, description, source) VALUES (?, ?, 'builtin')",
                    BUILTIN_HS_CODES,
                )

    def get_settings(self) -> dict:
        with self._conn() as conn:
            rows = conn.execute("SELECT key, value FROM settings").fetchall()
            data = dict(DEFAULT_SETTINGS)
            for r in rows:
                data[r["key"]] = r["value"]
            return data

    def update_settings(self, updates: dict) -> dict:
        with self._conn() as conn:
            for k, v in updates.items():
                if k in DEFAULT_SETTINGS:
                    conn.execute(
                        "INSERT INTO settings (key, value) VALUES (?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                        (k, str(v) if v is not None else ""),
                    )
        return self.get_settings()

    # ---------------- CUSTOMERS ----------------
    def _next_customer_code(self, conn: sqlite3.Connection) -> str:
        row = conn.execute("SELECT COALESCE(MAX(id), 0) AS m FROM customers").fetchone()
        seq = (row["m"] if row else 0) + 1
        while True:
            cand = f"CUS{seq:03d}"
            if not conn.execute("SELECT 1 FROM customers WHERE customer_code = ?", (cand,)).fetchone():
                return cand
            seq += 1

    def list_customers(self, search: str | None = None) -> list[dict]:
        query = "SELECT * FROM customers WHERE 1=1"
        params = []
        if search and search.strip():
            q = f"%{search.strip()}%"
            query += " AND (business_name LIKE ? OR full_name LIKE ? OR ntn_cnic LIKE ? OR strn LIKE ? OR customer_code LIKE ?)"
            params.extend([q, q, q, q, q])
        query += " ORDER BY business_name COLLATE NOCASE ASC"
        with self._conn() as conn:
            return [dict(r) for r in conn.execute(query, params).fetchall()]

    def create_customer(self, payload: dict) -> dict:
        now = datetime.now().isoformat(timespec="seconds")
        with self._conn() as conn:
            code = (payload.get("customer_code") or "").strip() or self._next_customer_code(conn)
            cur = conn.execute(
                """
                INSERT INTO customers (
                    customer_code, business_name, full_name, ntn_cnic, strn,
                    registration_type, province, address, phone, tax_236_pct, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    code,
                    payload["business_name"].strip(),
                    (payload.get("full_name") or "").strip(),
                    (payload.get("ntn_cnic") or "").strip(),
                    (payload.get("strn") or "").strip(),
                    payload.get("registration_type", "Registered"),
                    payload.get("province", "Sindh"),
                    (payload.get("address") or "").strip(),
                    (payload.get("phone") or "").strip(),
                    round(float(payload.get("tax_236_pct", 0) or 0), 3),
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM customers WHERE id = ?", (cur.lastrowid,)).fetchone()
            return dict(row)

    def update_customer(self, customer_id: int, payload: dict) -> dict:
        with self._conn() as conn:
            existing = conn.execute("SELECT * FROM customers WHERE id = ?", (customer_id,)).fetchone()
            if not existing:
                raise ValueError("Customer not found.")
            conn.execute(
                """
                UPDATE customers
                SET customer_code = ?, business_name = ?, full_name = ?, ntn_cnic = ?, strn = ?,
                    registration_type = ?, province = ?, address = ?, phone = ?, tax_236_pct = ?
                WHERE id = ?
                """,
                (
                    (payload.get("customer_code") or existing["customer_code"]).strip(),
                    (payload.get("business_name") or existing["business_name"]).strip(),
                    (payload.get("full_name", existing["full_name"]) or "").strip(),
                    (payload.get("ntn_cnic", existing["ntn_cnic"]) or "").strip(),
                    (payload.get("strn", existing["strn"]) or "").strip(),
                    payload.get("registration_type", existing["registration_type"]),
                    payload.get("province", existing["province"]),
                    (payload.get("address", existing["address"]) or "").strip(),
                    (payload.get("phone", existing["phone"]) or "").strip(),
                    round(float(payload.get("tax_236_pct", existing["tax_236_pct"]) or 0), 3),
                    customer_id,
                ),
            )
            row = conn.execute("SELECT * FROM customers WHERE id = ?", (customer_id,)).fetchone()
            return dict(row)

    def delete_customer(self, customer_id: int) -> bool:
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM customers WHERE id = ?", (customer_id,))
            return cur.rowcount > 0

    # ---------------- CATALOG ----------------
    def _next_product_code(self, conn: sqlite3.Connection) -> str:
        row = conn.execute("SELECT COALESCE(MAX(id), 0) AS m FROM catalog").fetchone()
        seq = 1001 + (row["m"] if row else 0)
        while True:
            cand = str(seq)
            if not conn.execute("SELECT 1 FROM catalog WHERE product_code = ?", (cand,)).fetchone():
                return cand
            seq += 1

    def list_catalog(self, search: str | None = None) -> list[dict]:
        query = "SELECT * FROM catalog WHERE 1=1"
        params = []
        if search and search.strip():
            q = f"%{search.strip()}%"
            query += " AND (product_code LIKE ? OR hs_code LIKE ? OR description LIKE ? OR comments LIKE ?)"
            params.extend([q, q, q, q])
        query += " ORDER BY id ASC"
        with self._conn() as conn:
            return [dict(r) for r in conn.execute(query, params).fetchall()]

    def create_catalog_item(self, payload: dict) -> dict:
        now = datetime.now().isoformat(timespec="seconds")
        with self._conn() as conn:
            code = (payload.get("product_code") or "").strip() or self._next_product_code(conn)
            cur = conn.execute(
                """
                INSERT INTO catalog (
                    product_code, hs_code, description, uom, cost_price, unit_price,
                    tax_rate, sale_type, comments, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    code,
                    payload["hs_code"].strip(),
                    payload["description"].strip(),
                    (payload.get("uom") or "Numbers, pieces, units").strip(),
                    float(payload.get("cost_price", 0) or 0),
                    float(payload.get("unit_price", 0) or 0),
                    (payload.get("tax_rate") or "18%").strip(),
                    payload.get("sale_type", "Goods at Standard Rate (default)"),
                    (payload.get("comments") or "").strip(),
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM catalog WHERE id = ?", (cur.lastrowid,)).fetchone()
            return dict(row)

    def update_catalog_item(self, item_id: int, payload: dict) -> dict:
        with self._conn() as conn:
            existing = conn.execute("SELECT * FROM catalog WHERE id = ?", (item_id,)).fetchone()
            if not existing:
                raise ValueError("Catalog item not found.")
            conn.execute(
                """
                UPDATE catalog
                SET product_code = ?, hs_code = ?, description = ?, uom = ?, cost_price = ?,
                    unit_price = ?, tax_rate = ?, sale_type = ?, comments = ?
                WHERE id = ?
                """,
                (
                    (payload.get("product_code") or existing["product_code"]).strip(),
                    (payload.get("hs_code") or existing["hs_code"]).strip(),
                    (payload.get("description") or existing["description"]).strip(),
                    (payload.get("uom") or existing["uom"]).strip(),
                    float(payload.get("cost_price", existing["cost_price"]) or 0),
                    float(payload.get("unit_price", existing["unit_price"]) or 0),
                    (payload.get("tax_rate") or existing["tax_rate"]).strip(),
                    payload.get("sale_type", existing["sale_type"]),
                    (payload.get("comments", existing["comments"]) or "").strip(),
                    item_id,
                ),
            )
            row = conn.execute("SELECT * FROM catalog WHERE id = ?", (item_id,)).fetchone()
            return dict(row)

    def delete_catalog_item(self, item_id: int) -> bool:
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM catalog WHERE id = ?", (item_id,))
            return cur.rowcount > 0

    # ---------------- HS CODES MASTER ----------------
    def search_hs_codes(self, query: str = "", limit: int = 30) -> list[dict]:
        with self._conn() as conn:
            if query and query.strip():
                q = f"%{query.strip()}%"
                rows = conn.execute(
                    "SELECT hs_code, description, source FROM hs_codes "
                    "WHERE hs_code LIKE ? OR description LIKE ? "
                    "ORDER BY CASE WHEN hs_code LIKE ? THEN 0 ELSE 1 END, hs_code ASC LIMIT ?",
                    (q, q, f"{query.strip()}%", limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT hs_code, description, source FROM hs_codes ORDER BY hs_code ASC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [dict(r) for r in rows]

    def count_hs_codes(self) -> int:
        with self._conn() as conn:
            return conn.execute("SELECT COUNT(*) FROM hs_codes").fetchone()[0]

    def bulk_upsert_hs_codes(self, entries: list[tuple[str, str]], source: str = "import") -> int:
        clean = [(c.strip(), d.strip(), source) for c, d in entries if c and c.strip() and d and d.strip()]
        if not clean:
            return 0
        with self._conn() as conn:
            conn.executemany(
                "INSERT INTO hs_codes (hs_code, description, source) VALUES (?, ?, ?) "
                "ON CONFLICT(hs_code) DO UPDATE SET description = excluded.description, source = excluded.source",
                clean,
            )
        return len(clean)

    # ---------------- INVOICES ----------------
    def next_local_invoice_no(self) -> str:
        settings = self.get_settings()
        prefix = (settings.get("invoice_prefix") or "EW").strip().upper()
        year = datetime.now().strftime("%Y")
        with self._conn() as conn:
            row = conn.execute("SELECT COUNT(*) as cnt FROM invoices").fetchone()
            seq = (row["cnt"] if row else 0) + 1
            while True:
                candidate = f"{prefix}-{year}-{seq:04d}"
                exists = conn.execute(
                    "SELECT 1 FROM invoices WHERE local_invoice_no = ?", (candidate,)
                ).fetchone()
                if not exists:
                    return candidate
                seq += 1

    def create_invoice(self, data: dict) -> dict:
        settings = self.get_settings()
        now = datetime.now().isoformat(timespec="seconds")
        local_no = (data.get("local_invoice_no") or "").strip() or self.next_local_invoice_no()
        computed_items, totals = _compute_items(data.get("items") or [])

        tax_236_pct = round(float(data.get("tax_236_pct", 0) or 0), 3)
        tax_236_amount = round(totals["grand_total"] * tax_236_pct / 100.0, 2)
        gross_total = round(totals["grand_total"] + tax_236_amount, 2)

        try:
            with self._conn() as conn:
                cur = conn.execute(
                    """
                    INSERT INTO invoices (
                        local_invoice_no, invoice_type, invoice_date, invoice_ref_no,
                        challan_no, challan_date, po_no, scenario_id, api_mode,
                        seller_ntn_cnic, seller_business_name, seller_province, seller_address,
                        buyer_id, buyer_ntn_cnic, buyer_strn, buyer_business_name, buyer_registration_type,
                        buyer_province, buyer_address,
                        subtotal_excl_tax, total_sales_tax, total_further_tax, total_extra_tax,
                        total_fed, total_wht, total_discount, total_qty, grand_total,
                        tax_236_pct, tax_236_amount, gross_total,
                        status, notes, created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        local_no,
                        data.get("invoice_type", "Sale Invoice"),
                        data.get("invoice_date") or datetime.now().strftime("%Y-%m-%d"),
                        (data.get("invoice_ref_no") or "").strip(),
                        (data.get("challan_no") or "").strip(),
                        (data.get("challan_date") or "").strip(),
                        (data.get("po_no") or "").strip(),
                        data.get("scenario_id") or settings.get("default_scenario_id", "SN001"),
                        data.get("api_mode") or settings.get("api_mode", "simulator"),
                        (data.get("seller_ntn_cnic") or settings.get("ntn_cnic", "")).strip(),
                        (data.get("seller_business_name") or settings.get("business_name", "")).strip(),
                        (data.get("seller_province") or settings.get("province", "Sindh")).strip(),
                        (data.get("seller_address") or settings.get("address", "")).strip(),
                        data.get("buyer_id"),
                        (data.get("buyer_ntn_cnic") or "").strip(),
                        (data.get("buyer_strn") or "").strip(),
                        (data.get("buyer_business_name") or "").strip(),
                        data.get("buyer_registration_type", "Registered"),
                        data.get("buyer_province", "Sindh"),
                        (data.get("buyer_address") or "").strip(),
                        totals["subtotal_excl_tax"],
                        totals["total_sales_tax"],
                        totals["total_further_tax"],
                        totals["total_extra_tax"],
                        totals["total_fed"],
                        totals["total_wht"],
                        totals["total_discount"],
                        totals["total_qty"],
                        totals["grand_total"],
                        tax_236_pct,
                        tax_236_amount,
                        gross_total,
                        "Draft",
                        (data.get("notes") or "").strip(),
                        now,
                        now,
                    ),
                )
                inv_id = cur.lastrowid
                self._insert_items(conn, inv_id, computed_items)
        except sqlite3.IntegrityError:
            raise ValueError(f"Invoice number '{local_no}' already exists. Please use a unique invoice number.")

        return self.get_invoice(inv_id)

    def update_invoice(self, invoice_id: int, data: dict) -> dict:
        settings = self.get_settings()
        now = datetime.now().isoformat(timespec="seconds")
        existing = self.get_invoice(invoice_id)
        if not existing:
            raise ValueError("Invoice not found.")
        if existing["status"] == "Submitted":
            raise ValueError("Submitted FBR invoices cannot be edited; issue a Credit Note instead.")

        local_no = (data.get("local_invoice_no") or existing["local_invoice_no"]).strip()
        computed_items, totals = _compute_items(data.get("items") or [])
        tax_236_pct = round(float(data.get("tax_236_pct", existing.get("tax_236_pct", 0)) or 0), 3)
        tax_236_amount = round(totals["grand_total"] * tax_236_pct / 100.0, 2)
        gross_total = round(totals["grand_total"] + tax_236_amount, 2)

        try:
            with self._conn() as conn:
                conn.execute(
                    """
                    UPDATE invoices
                    SET local_invoice_no = ?, invoice_type = ?, invoice_date = ?, invoice_ref_no = ?,
                        challan_no = ?, challan_date = ?, po_no = ?, scenario_id = ?, api_mode = ?,
                        seller_ntn_cnic = ?, seller_business_name = ?, seller_province = ?, seller_address = ?,
                        buyer_id = ?, buyer_ntn_cnic = ?, buyer_strn = ?, buyer_business_name = ?, buyer_registration_type = ?,
                        buyer_province = ?, buyer_address = ?,
                        subtotal_excl_tax = ?, total_sales_tax = ?, total_further_tax = ?, total_extra_tax = ?,
                        total_fed = ?, total_wht = ?, total_discount = ?, total_qty = ?, grand_total = ?,
                        tax_236_pct = ?, tax_236_amount = ?, gross_total = ?,
                        status = 'Draft', fbr_error = '', notes = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        local_no,
                        data.get("invoice_type", existing["invoice_type"]),
                        data.get("invoice_date") or existing["invoice_date"],
                        (data.get("invoice_ref_no") or "").strip(),
                        (data.get("challan_no") or "").strip(),
                        (data.get("challan_date") or "").strip(),
                        (data.get("po_no") or "").strip(),
                        data.get("scenario_id") or settings.get("default_scenario_id", "SN001"),
                        data.get("api_mode") or settings.get("api_mode", "simulator"),
                        (data.get("seller_ntn_cnic") or settings.get("ntn_cnic", "")).strip(),
                        (data.get("seller_business_name") or settings.get("business_name", "")).strip(),
                        (data.get("seller_province") or settings.get("province", "Sindh")).strip(),
                        (data.get("seller_address") or settings.get("address", "")).strip(),
                        data.get("buyer_id"),
                        (data.get("buyer_ntn_cnic") or "").strip(),
                        (data.get("buyer_strn") or "").strip(),
                        (data.get("buyer_business_name") or "").strip(),
                        data.get("buyer_registration_type", "Registered"),
                        data.get("buyer_province", "Sindh"),
                        (data.get("buyer_address") or "").strip(),
                        totals["subtotal_excl_tax"],
                        totals["total_sales_tax"],
                        totals["total_further_tax"],
                        totals["total_extra_tax"],
                        totals["total_fed"],
                        totals["total_wht"],
                        totals["total_discount"],
                        totals["total_qty"],
                        totals["grand_total"],
                        tax_236_pct,
                        tax_236_amount,
                        gross_total,
                        (data.get("notes") or "").strip(),
                        now,
                        invoice_id,
                    ),
                )
                conn.execute("DELETE FROM invoice_items WHERE invoice_id = ?", (invoice_id,))
                self._insert_items(conn, invoice_id, computed_items)
        except sqlite3.IntegrityError:
            raise ValueError(f"Invoice number '{local_no}' already exists.")

        return self.get_invoice(invoice_id)

    def _insert_items(self, conn: sqlite3.Connection, inv_id: int, computed_items: list[dict]):
        for it in computed_items:
            conn.execute(
                """
                INSERT INTO invoice_items (
                    invoice_id, line_no, hs_code, product_description, uom, quantity,
                    unit_price, rate, sale_type, value_sales_excluding_st, sales_tax_applicable,
                    sales_tax_withheld_at_source, extra_tax, further_tax, fed_payable,
                    discount, fixed_notified_value, sro_schedule_no, sro_item_serial_no, total_values
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    inv_id,
                    it["line_no"],
                    it["hs_code"],
                    it["product_description"],
                    it["uom"],
                    it["quantity"],
                    it["unit_price"],
                    it["rate"],
                    it["sale_type"],
                    it["value_sales_excluding_st"],
                    it["sales_tax_applicable"],
                    it["sales_tax_withheld_at_source"],
                    it["extra_tax"],
                    it["further_tax"],
                    it["fed_payable"],
                    it["discount"],
                    it["fixed_notified_value"],
                    it["sro_schedule_no"],
                    it["sro_item_serial_no"],
                    it["total_values"],
                ),
            )

    def list_invoices(self, status: str | None = None, search: str | None = None) -> list[dict]:
        query = "SELECT * FROM invoices WHERE 1=1"
        params = []
        if status and status != "All":
            query += " AND status = ?"
            params.append(status)
        if search and search.strip():
            q = f"%{search.strip()}%"
            query += " AND (local_invoice_no LIKE ? OR buyer_business_name LIKE ? OR fbr_irn LIKE ? OR buyer_ntn_cnic LIKE ? OR challan_no LIKE ? OR po_no LIKE ?)"
            params.extend([q, q, q, q, q, q])
        query += " ORDER BY id DESC"
        with self._conn() as conn:
            return [dict(r) for r in conn.execute(query, params).fetchall()]

    def get_invoice(self, invoice_id: int) -> dict | None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
            if not row:
                return None
            inv = dict(row)
            items = conn.execute(
                "SELECT * FROM invoice_items WHERE invoice_id = ? ORDER BY line_no ASC",
                (invoice_id,),
            ).fetchall()
            inv["items"] = [dict(i) for i in items]
            return inv

    def update_invoice_fbr_result(
        self,
        invoice_id: int,
        status: str,
        api_mode: str,
        request_json: dict,
        response_json: dict,
        fbr_irn: str = "",
        fbr_dated: str = "",
        fbr_error: str = "",
    ) -> dict:
        now = datetime.now().isoformat(timespec="seconds")
        with self._conn() as conn:
            conn.execute(
                """
                UPDATE invoices
                SET status = ?, api_mode = ?, fbr_irn = ?, fbr_dated = ?, fbr_error = ?,
                    fbr_request_json = ?, fbr_response_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    status,
                    api_mode,
                    fbr_irn,
                    fbr_dated,
                    fbr_error,
                    json.dumps(request_json, indent=2),
                    json.dumps(response_json, indent=2),
                    now,
                    invoice_id,
                ),
            )
        return self.get_invoice(invoice_id)

    def delete_invoice(self, invoice_id: int) -> bool:
        with self._conn() as conn:
            row = conn.execute("SELECT status FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
            if not row:
                return False
            if row["status"] == "Submitted":
                raise ValueError("Submitted FBR invoices cannot be deleted; issue a Credit Note instead.")
            conn.execute("DELETE FROM invoices WHERE id = ?", (invoice_id,))
            return True

    # ---------------- REPORTS ----------------
    def get_sales_master_report(self, date_from: str = "", date_to: str = "", status: str = "All") -> list[dict]:
        query = "SELECT * FROM invoices WHERE 1=1"
        params = []
        if date_from:
            query += " AND invoice_date >= ?"
            params.append(date_from)
        if date_to:
            query += " AND invoice_date <= ?"
            params.append(date_to)
        if status and status != "All":
            query += " AND status = ?"
            params.append(status)
        query += " ORDER BY invoice_date DESC, id DESC"
        with self._conn() as conn:
            return [dict(r) for r in conn.execute(query, params).fetchall()]

    def get_sales_detail_report(self, date_from: str = "", date_to: str = "", status: str = "All") -> list[dict]:
        query = """
            SELECT
                i.local_invoice_no, i.invoice_date, i.invoice_type, i.status, i.api_mode,
                i.fbr_irn, i.buyer_business_name, i.buyer_ntn_cnic, i.buyer_registration_type,
                i.challan_no, i.po_no, i.scenario_id,
                it.line_no, it.hs_code, it.product_description, it.uom, it.quantity,
                it.unit_price, it.rate, it.sale_type, it.value_sales_excluding_st,
                it.sales_tax_applicable, it.further_tax, it.extra_tax, it.fed_payable,
                it.discount, it.total_values
            FROM invoice_items it
            JOIN invoices i ON i.id = it.invoice_id
            WHERE 1=1
        """
        params = []
        if date_from:
            query += " AND i.invoice_date >= ?"
            params.append(date_from)
        if date_to:
            query += " AND i.invoice_date <= ?"
            params.append(date_to)
        if status and status != "All":
            query += " AND i.status = ?"
            params.append(status)
        query += " ORDER BY i.invoice_date DESC, i.id DESC, it.line_no ASC"
        with self._conn() as conn:
            return [dict(r) for r in conn.execute(query, params).fetchall()]


    # ---------------- PURCHASES & STOCK IN HAND ----------------
    def list_purchases(self, search: str | None = None) -> list[dict]:
        query = "SELECT * FROM purchases WHERE 1=1"
        params = []
        if search:
            q = f"%{search.strip()}%"
            query += " AND (supplier_name LIKE ? OR description LIKE ? OR hs_code LIKE ? OR invoice_ref LIKE ? OR product_code LIKE ?)"
            params.extend([q, q, q, q, q])
        query += " ORDER BY purchase_date DESC, id DESC"
        with self._conn() as conn:
            return [dict(r) for r in conn.execute(query, params).fetchall()]

    def create_purchase(self, payload: dict) -> dict:
        now = datetime.now().isoformat(timespec="seconds")
        p_date = (payload.get("purchase_date") or datetime.now().strftime("%Y-%m-%d")).strip()
        qty = round(float(payload.get("quantity", 0) or 0), 4)
        cost = round(float(payload.get("cost_price", 0) or 0), 2)
        total = round(qty * cost, 2)
        with self._conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO purchases (
                    purchase_date, supplier_name, supplier_ntn, invoice_ref,
                    product_code, hs_code, description, uom,
                    quantity, cost_price, total_amount, notes, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    p_date,
                    (payload.get("supplier_name") or "").strip(),
                    (payload.get("supplier_ntn") or "").strip(),
                    (payload.get("invoice_ref") or "").strip(),
                    (payload.get("product_code") or "").strip(),
                    (payload.get("hs_code") or "").strip(),
                    (payload.get("description") or "").strip(),
                    (payload.get("uom") or "Numbers, pieces, units").strip(),
                    qty,
                    cost,
                    total,
                    (payload.get("notes") or "").strip(),
                    now,
                ),
            )
            pid = cur.lastrowid
            row = conn.execute("SELECT * FROM purchases WHERE id = ?", (pid,)).fetchone()
            return dict(row)

    def delete_purchase(self, purchase_id: int) -> bool:
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM purchases WHERE id = ?", (purchase_id,))
            return cur.rowcount > 0

    def get_stock_in_hand_report(self, as_of_date: str = "") -> list[dict]:
        cutoff = (as_of_date or datetime.now().strftime("%Y-%m-%d")).strip()
        with self._conn() as conn:
            catalog_rows = [dict(r) for r in conn.execute("SELECT * FROM catalog ORDER BY product_code ASC, id ASC").fetchall()]
            p_rows = conn.execute(
                """
                SELECT hs_code, description, uom, product_code,
                       SUM(quantity) AS p_qty, AVG(cost_price) AS avg_cost
                FROM purchases
                WHERE purchase_date <= ?
                GROUP BY LOWER(TRIM(hs_code)), LOWER(TRIM(description))
                """,
                (cutoff,),
            ).fetchall()
            s_rows = conn.execute(
                """
                SELECT ii.hs_code, ii.product_description AS description, ii.uom,
                       SUM(CASE WHEN i.invoice_type = 'Credit Note' THEN -ii.quantity ELSE ii.quantity END) AS s_qty
                FROM invoice_items ii
                JOIN invoices i ON i.id = ii.invoice_id
                WHERE i.invoice_date <= ? AND i.status != 'Rejected'
                GROUP BY LOWER(TRIM(ii.hs_code)), LOWER(TRIM(ii.product_description))
                """,
                (cutoff,),
            ).fetchall()

        stock_map: dict[tuple[str, str], dict] = {}
        for c in catalog_rows:
            key = (c.get("hs_code", "").strip().lower(), c.get("description", "").strip().lower())
            stock_map[key] = {
                "product_code": c.get("product_code") or "",
                "hs_code": c.get("hs_code") or "",
                "description": c.get("description") or "",
                "uom": c.get("uom") or "Numbers, pieces, units",
                "cost_price": round(float(c.get("cost_price") or 0), 2),
                "purchased_qty": 0.0,
                "sold_qty": 0.0,
            }

        for r in p_rows:
            key = ((r["hs_code"] or "").strip().lower(), (r["description"] or "").strip().lower())
            if key not in stock_map:
                stock_map[key] = {
                    "product_code": r["product_code"] or "",
                    "hs_code": r["hs_code"] or "",
                    "description": r["description"] or "",
                    "uom": r["uom"] or "Numbers, pieces, units",
                    "cost_price": round(float(r["avg_cost"] or 0), 2),
                    "purchased_qty": 0.0,
                    "sold_qty": 0.0,
                }
            stock_map[key]["purchased_qty"] = round(float(r["p_qty"] or 0), 4)
            if not stock_map[key]["cost_price"] and r["avg_cost"]:
                stock_map[key]["cost_price"] = round(float(r["avg_cost"]), 2)

        for r in s_rows:
            key = ((r["hs_code"] or "").strip().lower(), (r["description"] or "").strip().lower())
            if key not in stock_map:
                stock_map[key] = {
                    "product_code": "",
                    "hs_code": r["hs_code"] or "",
                    "description": r["description"] or "",
                    "uom": r["uom"] or "Numbers, pieces, units",
                    "cost_price": 0.0,
                    "purchased_qty": 0.0,
                    "sold_qty": 0.0,
                }
            stock_map[key]["sold_qty"] = round(float(r["s_qty"] or 0), 4)

        result = []
        for item in stock_map.values():
            in_hand = round(item["purchased_qty"] - item["sold_qty"], 4)
            item["stock_in_hand"] = in_hand
            item["stock_value"] = round(in_hand * item["cost_price"], 2)
            result.append(item)
        result.sort(key=lambda x: (x["product_code"] or "999999", x["description"].lower()))
        return result

    def get_dashboard_stats(self) -> dict:
        with self._conn() as conn:
            totals = conn.execute(
                """
                SELECT
                    COUNT(*) as total_invoices,
                    COALESCE(SUM(CASE WHEN status = 'Submitted' THEN 1 ELSE 0 END), 0) as submitted_count,
                    COALESCE(SUM(CASE WHEN status = 'Draft' THEN 1 ELSE 0 END), 0) as draft_count,
                    COALESCE(SUM(CASE WHEN status = 'Rejected' THEN 1 ELSE 0 END), 0) as rejected_count,
                    COALESCE(SUM(CASE WHEN status = 'Submitted' THEN gross_total ELSE 0 END), 0) as submitted_revenue,
                    COALESCE(SUM(CASE WHEN status = 'Submitted' THEN total_sales_tax + total_further_tax + total_extra_tax + total_fed + tax_236_amount ELSE 0 END), 0) as submitted_tax,
                    COALESCE(SUM(gross_total), 0) as total_billed
                FROM invoices
                """
            ).fetchone()
            recent = conn.execute("SELECT * FROM invoices ORDER BY id DESC LIMIT 6").fetchall()
            cust_count = conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0]
            cat_count = conn.execute("SELECT COUNT(*) FROM catalog").fetchone()[0]
            hs_count = conn.execute("SELECT COUNT(*) FROM hs_codes").fetchone()[0]
            return {
                "summary": dict(totals),
                "customers_count": cust_count,
                "catalog_count": cat_count,
                "hs_codes_count": hs_count,
                "recent_invoices": [dict(r) for r in recent],
            }
