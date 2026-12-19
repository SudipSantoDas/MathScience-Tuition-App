from __future__ import annotations

import streamlit as st
import streamlit.components.v1 as components
import sqlite3
import hashlib
import secrets
import datetime
import os
import base64
import html
import csv
import io
import re
import json
import urllib.request
import urllib.error
import urllib.parse
import smtplib
import ssl
import zipfile
import hmac
import struct
import time
from email.message import EmailMessage
from zoneinfo import ZoneInfo

# ----------------------------------------------------
# 1. PAGE CONFIGURATION
# ----------------------------------------------------
_RUN_T0 = time.perf_counter()
st.set_page_config(
    page_title="MathScience Tuition Academy",
    page_icon="🎓",
    layout="wide",
    initial_sidebar_state="expanded"
)
@st.cache_data(ttl=3600, show_spinner=False)
def _fetch_mathscience_posts_cached(limit=5):
    # Raises on failure so a failed request is NOT cached for an hour.
    url = f"https://mathscience.in/wp-json/wp/v2/posts?per_page={int(limit)}&_fields=title,excerpt,link"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=3) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    posts = []
    for item in data:
        title = html.unescape((item.get("title") or {}).get("rendered", ""))
        raw_excerpt = (item.get("excerpt") or {}).get("rendered", "")
        no_style = re.sub(r"<style.*?>.*?</style>", "", raw_excerpt, flags=re.DOTALL)
        clean_excerpt = html.unescape(re.sub(r"<[^>]+>", "", no_style)).strip()
        clean_excerpt = re.sub(r"\s+", " ", clean_excerpt)
        if not clean_excerpt or clean_excerpt.startswith("."):
            clean_excerpt = (
                "Read complete step-by-step study notes and exam guides on"
                " MathScience.in."
            )
        elif len(clean_excerpt) > 130:
            clean_excerpt = clean_excerpt[:130].rsplit(" ", 1)[0] + "..."
        posts.append({
            "title": title,
            "excerpt": clean_excerpt,
            "link": item.get("link") or "https://mathscience.in",
        })
    if not posts:
        raise ValueError("No posts returned")
    return posts

@st.cache_resource
def _posts_failure_state():
    return {"failed_at": 0.0}

def fetch_mathscience_posts(limit=5):
    state = _posts_failure_state()
    if time.time() - state["failed_at"] < 300:
        return []  # failed recently; don't make every click wait on a slow site
    try:
        return _fetch_mathscience_posts_cached(limit)
    except Exception:
        state["failed_at"] = time.time()
        return []

def render_mathscience_resources(limit=5):
    st.markdown("### 📚 Free Study Notes & Exam Guides")
    posts = fetch_mathscience_posts(limit=limit)
    if not posts:
        st.markdown(
            '<a href="https://mathscience.in" target="_blank"'
            ' rel="noopener noreferrer" style="color:#38bdf8; font-weight:600;">'
            'Explore Free Study Notes on MathScience.in ↗</a>',
            unsafe_allow_html=True,
        )
        return
    for post in posts:
        link = str(post["link"])
        if not link.startswith(("https://", "http://")):
            link = "https://mathscience.in"
        st.markdown(
            f"""
            <div style="background:#111827; border:1px solid rgba(56,189,248,0.25); border-radius:12px; padding:14px; margin-bottom:10px;">
                <div style="color:#f8fafc; font-weight:700; font-size:15px; margin-bottom:6px;">{esc(post['title'])}</div>
                <div style="color:#94a3b8; font-size:13px; margin-bottom:10px;">{esc(post['excerpt'])}</div>
                <a href="{esc(link)}" target="_blank" rel="noopener noreferrer" style="color:#38bdf8; font-weight:600; font-size:13px; text-decoration:none;">Open Guide on MathScience.in ↗</a>
            </div>
            """,
            unsafe_allow_html=True,
        )

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "academy.db")

# Free-tier student cap. Institutes above this need to be flipped to Premium
# (manually, via the Super Admin console, until online billing is wired up).
FREE_STUDENT_LIMIT = 15
CURRENCY_OPTIONS = {
    "INR (₹)": ("INR", "₹"),
    "USD ($)": ("USD", "$"),
    "EUR (€)": ("EUR", "€"),
    "GBP (£)": ("GBP", "£"),
    "AED (د.إ)": ("AED", "د.إ"),
    "SAR (﷼)": ("SAR", "﷼"),
    "SGD (S$)": ("SGD", "S$"),
    "MYR (RM)": ("MYR", "RM"),
    "AUD (A$)": ("AUD", "A$"),
    "CAD (C$)": ("CAD", "C$"),
    "CHF (CHF)": ("CHF", "CHF"),
    "ZAR (R)": ("ZAR", "R"),
    "NGN (₦)": ("NGN", "₦"),
    "KES (KSh)": ("KES", "KSh"),
    "PKR (₨)": ("PKR", "₨"),
    "BDT (৳)": ("BDT", "৳"),
    "LKR (Rs)": ("LKR", "Rs"),
    "PHP (₱)": ("PHP", "₱"),
}
CURRENCY_SYMBOLS = {code: sym for code, sym in CURRENCY_OPTIONS.values()}

GROUP_LABEL_OPTIONS = ["Batch", "Class", "Cohort", "Section"]


def ensure_institute_locale_columns(conn):
    """Safely adds currency and group label columns to existing institutes tables."""
    existing_cols = set()
    try:
        rows = conn.execute("PRAGMA table_info(institutes)").fetchall()
        for row in rows:
            col_name = row[1] if isinstance(row, (tuple, list)) else row["name"]
            existing_cols.add(col_name)
    except Exception:
        pass

    migrations = [
        ("currency_code", "TEXT DEFAULT 'INR'"),
        ("currency_symbol", "TEXT DEFAULT '₹'"),
        ("group_label", "TEXT DEFAULT 'Batch'"),
        ("timezone", "TEXT DEFAULT 'Asia/Kolkata'"),
        ("consent_at", "TEXT"),
    ]
    for col_name, col_def in migrations:
        if col_name not in existing_cols:
            try:
                conn.execute(f"ALTER TABLE institutes ADD COLUMN {col_name} {col_def}")
            except Exception:
                pass
    try:
        conn.commit()
    except Exception:
        pass

def get_institute_locale(conn, institute_id):
    defaults = {
        "currency_code": "INR",
        "currency_symbol": "₹",
        "group_label": "Batch",
        "timezone": "UTC",
    }
    if not institute_id:
        return defaults
    try:
        row = conn.execute(
            "SELECT currency_code, currency_symbol, group_label, timezone FROM institutes WHERE id = ? LIMIT 1",
            (institute_id,),
        ).fetchone()
        if row:
            return {
                "currency_code": row["currency_code"] or "INR",
                "currency_symbol": row["currency_symbol"] or "₹",
                "group_label": row["group_label"] or "Batch",
                "timezone": row["timezone"] or "Asia/Kolkata",
            }
    except Exception:
        pass
    return defaults

# Super Admin (platform owner) credentials — only used the very first time the
# app runs against a brand-new database, to seed the account. Set these as
# environment variables on Streamlit Cloud (Settings -> Secrets) BEFORE first
# deploy so the seeded account isn't the public default. After that first run,
# use the in-app "Change Password" form in the Super Admin console instead —
# these env vars won't touch an already-seeded account on later restarts.
def _get_secret_or_env(key: str, default: str = "") -> str:
    try:
        if key in st.secrets:
            return str(st.secrets[key])
    except Exception:
        pass
    return os.environ.get(key, default)

SUPER_ADMIN_EMAIL = _get_secret_or_env("SUPER_ADMIN_EMAIL", "")
SUPER_ADMIN_PASSWORD = _get_secret_or_env("SUPER_ADMIN_PASSWORD", "")

# Demo credentials are never shown on the login page.

# Minimum acceptable password length, enforced everywhere a password is set.
MIN_PASSWORD_LENGTH = 8

# ----------------------------------------------------
# 1B2. RAZORPAY CONFIGURATION (self-serve Premium upgrade)
# ----------------------------------------------------
RAZORPAY_KEY_ID = _get_secret_or_env("RAZORPAY_KEY_ID", "")
RAZORPAY_KEY_SECRET = _get_secret_or_env("RAZORPAY_KEY_SECRET", "")
try:
    PREMIUM_UPGRADE_AMOUNT_INR = int(_get_secret_or_env("PREMIUM_UPGRADE_AMOUNT_INR", "99"))
except (ValueError, TypeError):
    PREMIUM_UPGRADE_AMOUNT_INR = 99

def razorpay_configured() -> bool:
    return bool(RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET)

def _razorpay_request(method: str, path: str, payload: dict | None = None) -> dict:
    url = f"https://api.razorpay.com/v1{path}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    auth = base64.b64encode(f"{RAZORPAY_KEY_ID}:{RAZORPAY_KEY_SECRET}".encode()).decode()
    req.add_header("Authorization", f"Basic {auth}")
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read().decode())
            msg = body.get("error", {}).get("description", str(e))
        except Exception:
            msg = str(e)
        raise RuntimeError(f"Razorpay error: {msg}")
    except Exception as e:
        raise RuntimeError(f"Could not reach Razorpay: {e}")

# ----------------------------------------------------
# 1B1. GLOBAL CONFIGURATION (company, email, Stripe, prices)
# ----------------------------------------------------
COMPANY_NAME = _get_secret_or_env("COMPANY_NAME", "MathScience")
SUPPORT_EMAIL = _get_secret_or_env("SUPPORT_EMAIL", "")
APP_URL = _get_secret_or_env("APP_URL", "https://mathscience.in")

SMTP_HOST = _get_secret_or_env("SMTP_HOST", "")
SMTP_PORT = int(_get_secret_or_env("SMTP_PORT", "587") or 587)
SMTP_USER = _get_secret_or_env("SMTP_USER", "")
SMTP_PASSWORD = _get_secret_or_env("SMTP_PASSWORD", "")
SMTP_FROM = _get_secret_or_env("SMTP_FROM", "")

STRIPE_SECRET_KEY = _get_secret_or_env("STRIPE_SECRET_KEY", "")

# One-time Premium upgrade price per currency (major units). These are
# PLACEHOLDERS - set your own with PREMIUM_PRICES_JSON, e.g. {"USD": 5, "AED": 18}.
PREMIUM_PRICES = {
    "INR": PREMIUM_UPGRADE_AMOUNT_INR, "USD": 3, "EUR": 3, "GBP": 3, "AED": 12,
    "SAR": 12, "SGD": 4, "MYR": 14, "AUD": 5, "CAD": 4, "CHF": 3, "ZAR": 55,
    "NGN": 4500, "KES": 400, "PKR": 800, "BDT": 350, "LKR": 900, "PHP": 170,
}
try:
    _extra_prices = json.loads(_get_secret_or_env("PREMIUM_PRICES_JSON", "") or "{}")
    for _k, _v in _extra_prices.items():
        PREMIUM_PRICES[str(_k).upper()] = float(_v)
except Exception:
    pass

TIMEZONE_OPTIONS = [
    "Asia/Kolkata", "Asia/Dubai", "Asia/Riyadh", "Asia/Karachi", "Asia/Dhaka",
    "Asia/Colombo", "Asia/Kathmandu", "Asia/Singapore", "Asia/Kuala_Lumpur",
    "Asia/Manila", "Asia/Jakarta", "Africa/Lagos", "Africa/Nairobi",
    "Africa/Johannesburg", "Africa/Cairo", "Europe/London", "Europe/Paris",
    "Europe/Berlin", "Europe/Madrid", "America/New_York", "America/Chicago",
    "America/Denver", "America/Los_Angeles", "America/Toronto",
    "America/Sao_Paulo", "Australia/Sydney", "Pacific/Auckland", "UTC",
]

def stripe_configured() -> bool:
    return bool(STRIPE_SECRET_KEY)

def smtp_configured() -> bool:
    return bool(SMTP_HOST and SMTP_FROM)

def _stripe_request(method: str, path: str, form: dict | None = None) -> dict:
    url = f"https://api.stripe.com/v1{path}"
    data = urllib.parse.urlencode(form).encode("utf-8") if form else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", f"Bearer {STRIPE_SECRET_KEY}")
    if data:
        req.add_header("Content-Type", "application/x-www-form-urlencoded")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode()).get("error", {}).get("message", str(e))
        except Exception:
            msg = str(e)
        raise RuntimeError(f"Stripe error: {msg}")
    except Exception as e:
        raise RuntimeError(f"Could not reach Stripe: {e}")

def send_email(to_addr: str, subject: str, body: str):
    msg = EmailMessage()
    msg["From"] = SMTP_FROM
    msg["To"] = to_addr
    msg["Subject"] = subject
    msg.set_content(body)
    ctx = ssl.create_default_context()
    if SMTP_PORT == 465:
        with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, context=ctx, timeout=15) as s:
            if SMTP_USER:
                s.login(SMTP_USER, SMTP_PASSWORD)
            s.send_message(msg)
    else:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=15) as s:
            s.starttls(context=ctx)
            if SMTP_USER:
                s.login(SMTP_USER, SMTP_PASSWORD)
            s.send_message(msg)

# ----------------------------------------------------
# 1B. TURSO (REMOTE, PERSISTENT DATABASE) CONFIGURATION
# ----------------------------------------------------
TURSO_DATABASE_URL = _get_secret_or_env("TURSO_DATABASE_URL", "")
TURSO_AUTH_TOKEN = _get_secret_or_env("TURSO_AUTH_TOKEN", "")
USE_TURSO = bool(TURSO_DATABASE_URL and TURSO_AUTH_TOKEN)

# ----------------------------------------------------
# 1C. TURSO COMPATIBILITY LAYER
# ----------------------------------------------------
class _CompatRow:
    def __init__(self, columns, values):
        self._columns = columns
        self._values = list(values)

    def __getitem__(self, key):
        if isinstance(key, str):
            return self._values[self._columns.index(key)]
        return self._values[key]

    def get(self, key, default=None):
        try:
            return self[key]
        except (ValueError, IndexError):
            return default

    def keys(self):
        return list(self._columns)

    def __iter__(self):
        return iter(self._values)

    def __len__(self):
        return len(self._values)

class _CompatCursor:
    def __init__(self, raw_cursor):
        self._raw = raw_cursor

    def _columns(self):
        desc = getattr(self._raw, "description", None)
        return [d[0] for d in desc] if desc else []

    def _wrap(self, row):
        if row is None:
            return None
        return _CompatRow(self._columns(), row)

    def fetchone(self):
        row = self._raw.fetchone()
        return self._wrap(row)

    def fetchall(self):
        return [self._wrap(r) for r in self._raw.fetchall()]

_SQL_LEVEL_ERROR_MARKERS = (
    "constraint", "unique", "syntax error", "no such table", "no such column",
    "has no column", "datatype mismatch", "not null",
)

def _is_sql_level_error(exc) -> bool:
    msg = str(exc).lower()
    return any(m in msg for m in _SQL_LEVEL_ERROR_MARKERS)

class _TursoConnWrapper:
    def __init__(self, raw_conn, url=None, auth_token=None):
        self._raw = raw_conn
        self.url = url if url is not None else globals().get("TURSO_DATABASE_URL")
        self.auth_token = auth_token if auth_token is not None else globals().get("TURSO_AUTH_TOKEN")

    def execute(self, sql, params=()):
        t0 = time.perf_counter()
        try:
            return self._execute_impl(sql, params)
        finally:
            try:
                st.session_state["_dbq_n"] = st.session_state.get("_dbq_n", 0) + 1
                st.session_state["_dbq_t"] = st.session_state.get("_dbq_t", 0.0) + (time.perf_counter() - t0)
            except Exception:
                pass

    def _execute_impl(self, sql, params=()):
        if sql is None:
            sql_str = ""
        elif isinstance(sql, str):
            sql_str = sql
        else:
            try:
                sql_str = str(sql)
            except Exception:
                sql_str = ""
    
        if params is None:
            bound = []
        elif isinstance(params, (str, bytes, int, float, bool)):
            bound = [params]
        elif isinstance(params, (list, tuple)):
            bound = list(params)
        else:
            try:
                bound = list(params)
            except Exception:
                bound = [params]
    
        def _run_with_reconnect(op):
            try:
                return op(self._raw)
            except Exception as exc:
                if _is_sql_level_error(exc):
                    raise
                self._reconnect()
                return op(self._raw)

        has_q = "?" in sql_str
        if has_q and len(bound) > 0:
            try:
                cur = _run_with_reconnect(lambda raw: raw.execute(sql_str, bound))
            except Exception as exc:
                if _is_sql_level_error(exc):
                    raise
                cur = _run_with_reconnect(lambda raw: raw.execute(sql_str, tuple(bound)))
        else:
            cur = _run_with_reconnect(lambda raw: raw.execute(sql_str))

        return _CompatCursor(cur)

    def executemany(self, sql, seq_of_params):
        for params in seq_of_params:
            try:
                self._raw.execute(sql, params)
            except Exception as exc:
                if _is_sql_level_error(exc):
                    raise
                self._reconnect()
                self._raw.execute(sql, params)

    def executescript(self, script: str):
        if not script:
            return
        for statement in script.split(";"):
            stmt = statement.strip()
            if stmt:
                try:
                    self.execute(stmt)
                except Exception:
                    pass

    def commit(self):
        try:
            self._raw.commit()
        except Exception as e:
            st.warning(f"Database commit warning: {e}")

    def _reconnect(self):
        # Drop reference to the stale stream without calling .close() on a dead Hrana handle
        self._raw = None
        if hasattr(self, "_connect") and callable(self._connect):
            self._raw = self._connect()
        elif hasattr(self, "url") and self.url:
            import libsql
            self._raw = libsql.connect(
                database=self.url,
                auth_token=getattr(self, "auth_token", None),
            )
# ----------------------------------------------------
# 2. PASSWORD HASHING
# ----------------------------------------------------
PBKDF2_ITERATIONS = 600_000
_LEGACY_PBKDF2_ITERATIONS = 100_000

def hash_password(password: str, salt_hex: str | None = None, iterations: int = PBKDF2_ITERATIONS) -> str:
    if salt_hex is None:
        salt_hex = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), iterations)
    return f"pbkdf2_sha256${iterations}${salt_hex}${dk.hex()}"

def verify_password(password: str, stored: str) -> bool:
    """Accepts the new versioned format and the legacy 'salt$hash' (100k) format."""
    try:
        parts = stored.split("$")
        if len(parts) == 2:
            iterations, salt_hex = _LEGACY_PBKDF2_ITERATIONS, parts[0]
        elif len(parts) == 4 and parts[0] == "pbkdf2_sha256":
            iterations, salt_hex = int(parts[1]), parts[2]
        else:
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), iterations)
    except (ValueError, TypeError, AttributeError):
        return False
    return secrets.compare_digest(dk.hex(), parts[-1])

def password_needs_rehash(stored: str) -> bool:
    return not str(stored).startswith(f"pbkdf2_sha256${PBKDF2_ITERATIONS}$")

def is_password_strong_enough(password: str) -> bool:
    return bool(password) and len(password) >= MIN_PASSWORD_LENGTH

_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

def is_valid_email(email: str) -> bool:
    return bool(email) and bool(_EMAIL_PATTERN.match(email))

# ----------------------------------------------------
# 3. DATABASE LAYER
# ----------------------------------------------------
_DB_INITIALIZED = False

def _open_turso_wrapper():
    import libsql
    raw_conn = libsql.connect(database=TURSO_DATABASE_URL, auth_token=TURSO_AUTH_TOKEN)
    return _TursoConnWrapper(raw_conn)

def _create_raw_connection():
    global _DB_INITIALIZED
    if USE_TURSO:
        conn = _open_turso_wrapper()
        if not _DB_INITIALIZED:
            _create_schema(conn)
            _ensure_multitenancy_columns(conn)
            _migrate_local_file_into_turso_if_needed(conn)
            init_db(conn)
            _DB_INITIALIZED = True
    else:
        conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        if not _DB_INITIALIZED:
            _create_schema(conn)
            init_db(conn)
            _DB_INITIALIZED = True
    return conn

@st.cache_resource
def _get_cached_connection_holder():
    return {"conn": _create_raw_connection()}

def get_connection():
    holder = _get_cached_connection_holder()
    conn = holder.get("conn")
    if conn is None:
        conn = _create_raw_connection()
        holder["conn"] = conn
        holder["checked_at"] = time.time()
        return conn

    if time.time() - holder.get("checked_at", 0) < 120:
        return conn  # checked recently; the wrapper also reconnects on real connection errors

    try:
        conn.execute("SELECT 1").fetchone()
        holder["checked_at"] = time.time()
    except (KeyboardInterrupt, SystemExit):
        raise
    except BaseException:
        # Discard stale/panicked connection and create a fresh one once
        holder["conn"] = None
        conn = _create_raw_connection()
        holder["conn"] = conn
        holder["checked_at"] = time.time()

    return conn

def _create_schema(conn):
    for _stmt in """
    CREATE TABLE IF NOT EXISTS institutes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        owner_email TEXT,
        plan TEXT DEFAULT 'Free',
        student_limit INTEGER DEFAULT 15,
        created_at TEXT
    );
    CREATE TABLE IF NOT EXISTS users (
        email TEXT PRIMARY KEY,
        password_hash TEXT NOT NULL,
        role TEXT NOT NULL CHECK(role IN ('Admin','Teacher','Parent'))
    );
    CREATE TABLE IF NOT EXISTS students (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        grade TEXT,
        subject TEXT,
        fee INTEGER DEFAULT 0,
        parent_email TEXT
    );
    CREATE TABLE IF NOT EXISTS classrooms (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT,
        subject TEXT,
        section TEXT,
        fee INTEGER
    );
    CREATE TABLE IF NOT EXISTS attendance (
        date TEXT,
        student_id TEXT,
        status TEXT,
        class_name TEXT,
        PRIMARY KEY (date, student_id)
    );
    CREATE TABLE IF NOT EXISTS payment_status (
        student_id TEXT PRIMARY KEY,
        status TEXT
    );
    CREATE TABLE IF NOT EXISTS financial_records (
        tx_id TEXT PRIMARY KEY,
        student TEXT,
        student_id TEXT,
        date TEXT,
        amount INTEGER,
        type TEXT,
        method TEXT
    );
    CREATE TABLE IF NOT EXISTS notices (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT,
        body TEXT,
        priority TEXT,
        date TEXT
    );
    CREATE TABLE IF NOT EXISTS audit_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        timestamp TEXT,
        actor_email TEXT,
        action TEXT,
        details TEXT,
        institute_id INTEGER
    );
    CREATE TABLE IF NOT EXISTS login_attempts (
        email TEXT PRIMARY KEY,
        failed_count INTEGER DEFAULT 0,
        locked_until TEXT
    );
    CREATE TABLE IF NOT EXISTS signup_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        timestamp TEXT
    );
    CREATE TABLE IF NOT EXISTS premium_payment_links (
        link_id TEXT PRIMARY KEY,
        institute_id INTEGER,
        amount INTEGER,
        short_url TEXT,
        status TEXT,
        created_at TEXT
    );
    """.split(";"):
        if _stmt.strip():
            conn.execute(_stmt.strip())
    if hasattr(conn, "commit"):
        conn.commit()
    elif hasattr(conn, "_raw") and hasattr(conn._raw, "commit"):
        conn._raw.commit()
    for _idx in [
        "CREATE INDEX IF NOT EXISTS idx_audit_inst ON audit_log(institute_id)",
        "CREATE INDEX IF NOT EXISTS idx_payment_links_inst ON premium_payment_links(institute_id)",
    ]:
        try:
            conn.execute(_idx)
        except Exception:
            pass
    ensure_institute_locale_columns(conn)
def _ensure_column(conn, table: str, column: str, coltype: str):
    try:
        rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
        existing_cols = []
        for r in rows:
            if isinstance(r, dict):
                existing_cols.append(r.get("name"))
            else:
                try:
                    existing_cols.append(r["name"])
                except Exception:
                    existing_cols.append(r[1])
        if column not in existing_cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {coltype}")
            conn.commit()
    except Exception as e:
        st.warning(f"Could not verify/add column '{column}' on '{table}': {e}")


def _ensure_extra_tables(conn):
    try:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS password_resets (
                email TEXT PRIMARY KEY, code_hash TEXT NOT NULL, expires_at TEXT NOT NULL,
                attempts INTEGER DEFAULT 0, created_at TEXT
            )"""
        )
        conn.commit()
    except Exception as e:
        st.warning(f"Could not verify password reset table: {e}")


def _ensure_multitenancy_columns(conn):
    _ensure_column(conn, "financial_records", "student_id", "TEXT")
    _ensure_column(conn, "users", "institute_id", "INTEGER")
    _ensure_column(conn, "users", "is_super_admin", "INTEGER DEFAULT 0")
    _ensure_column(conn, "students", "institute_id", "INTEGER")
    _ensure_column(conn, "classrooms", "institute_id", "INTEGER")
    _ensure_column(conn, "attendance", "institute_id", "INTEGER")
    _ensure_column(conn, "payment_status", "institute_id", "INTEGER")
    _ensure_column(conn, "financial_records", "institute_id", "INTEGER")
    _ensure_column(conn, "notices", "institute_id", "INTEGER")
    _ensure_column(conn, "notices", "target_grade", "TEXT")
    _ensure_column(conn, "students", "is_deleted", "INTEGER DEFAULT 0")
    _ensure_column(conn, "users", "totp_secret", "TEXT")
    _ensure_column(conn, "premium_payment_links", "provider", "TEXT")
    _ensure_column(conn, "premium_payment_links", "currency", "TEXT")
    for col_name, col_def in [
        ("billing_provider", "TEXT"),
        ("provider_subscription_id", "TEXT"),
        ("plan_status", "TEXT DEFAULT 'active'"),
        ("plan_expires_at", "TEXT"),
    ]:
        _ensure_column(conn, "institutes", col_name, col_def)
    for _idx in [
        "CREATE INDEX IF NOT EXISTS idx_users_inst ON users(institute_id)",
        "CREATE INDEX IF NOT EXISTS idx_students_inst ON students(institute_id)",
        "CREATE INDEX IF NOT EXISTS idx_classrooms_inst ON classrooms(institute_id)",
        "CREATE INDEX IF NOT EXISTS idx_attendance_inst_date ON attendance(institute_id, date)",
        "CREATE INDEX IF NOT EXISTS idx_fin_inst_date ON financial_records(institute_id, date)",
        "CREATE INDEX IF NOT EXISTS idx_notices_inst ON notices(institute_id)",
    ]:
        try:
            conn.execute(_idx)
        except Exception:
            pass
    _ensure_extra_tables(conn)

def _migrate_local_file_into_turso_if_needed(turso_conn):
    if not os.path.exists(DB_PATH):
        return
    try:
        existing = turso_conn.execute("SELECT COUNT(*) FROM institutes").fetchone()
        if existing and existing[0] > 0:
            return
    except Exception:
        pass
    try:
        local = sqlite3.connect(DB_PATH)
        local.row_factory = sqlite3.Row
    except Exception:
        return
    tables = ["institutes", "users", "students", "classrooms", "attendance",
              "payment_status", "financial_records", "notices"]
    copied_any = False
    for table in tables:
        try:
            cols_info = local.execute(f"PRAGMA table_info({table})").fetchall()
            if not cols_info:
                continue
            col_names = [c["name"] for c in cols_info]
            rows = local.execute(f"SELECT * FROM {table}").fetchall()
            placeholders = ",".join("?" for _ in col_names)
            col_list = ",".join(col_names)
            for row in rows:
                values = tuple(row[c] for c in col_names)
                turso_conn.execute(
                    f"INSERT OR IGNORE INTO {table}({col_list}) VALUES ({placeholders})",
                    values,
                )
                copied_any = True
        except Exception as e:
            st.warning(f"Could not migrate table '{table}' to Turso: {e}")
    turso_conn.commit()
    local.close()
    if copied_any:
        st.success("✅ Existing local data was migrated into your Turso database.")

def _last_insert_id(conn) -> int:
    row = conn.execute("SELECT last_insert_rowid()").fetchone()
    return row[0] if row else None

def log_audit_event(conn, actor_email: str, action: str, details: str = "", institute_id: int | None = None):
    try:
        conn.execute(
            "INSERT INTO audit_log(timestamp, actor_email, action, details, institute_id) VALUES (?,?,?,?,?)",
            (datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), actor_email, action, details, institute_id),
        )
        conn.commit()
    except Exception as e:
        st.warning(f"Could not record audit log entry: {e}")

def list_audit_log(conn, institute_id: int | None = None, limit: int = 200):
    if institute_id is not None:
        rows = conn.execute(
            "SELECT * FROM audit_log WHERE institute_id=? ORDER BY id DESC LIMIT ?",
            (institute_id, limit),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]

def init_db(conn):
    _ensure_multitenancy_columns(conn)

    legacy_users = conn.execute(
        "SELECT COUNT(*) FROM users WHERE institute_id IS NULL AND (is_super_admin IS NULL OR is_super_admin=0)"
    ).fetchone()[0]
    legacy_students = conn.execute(
        "SELECT COUNT(*) FROM students WHERE institute_id IS NULL"
    ).fetchone()[0]

    if legacy_users > 0 or legacy_students > 0:
        admin_row = conn.execute(
            "SELECT email FROM users WHERE role='Admin' AND institute_id IS NULL ORDER BY email LIMIT 1"
        ).fetchone()
        owner_email = admin_row["email"] if admin_row else "admin@academy.com"

        existing_institute = conn.execute(
            "SELECT id FROM institutes WHERE owner_email=?", (owner_email,)
        ).fetchone()
        if existing_institute:
            legacy_institute_id = existing_institute["id"]
        else:
            conn.execute(
                "INSERT INTO institutes(name, owner_email, plan, student_limit, created_at) VALUES (?,?,?,?,?)",
                ("My Academy", owner_email, "Premium", 999999, datetime.date.today().strftime("%Y-%m-%d")),
            )
            legacy_institute_id = _last_insert_id(conn)

        conn.execute(
            "UPDATE users SET institute_id=? WHERE institute_id IS NULL AND (is_super_admin IS NULL OR is_super_admin=0)",
            (legacy_institute_id,),
        )
        for table in ["students", "classrooms", "attendance", "payment_status", "financial_records", "notices"]:
            conn.execute(f"UPDATE {table} SET institute_id=? WHERE institute_id IS NULL", (legacy_institute_id,))
        conn.commit()

    seed_demo = os.environ.get("SEED_DEMO_DATA", "").strip().lower() in ("1", "true", "yes")
    try:
            if seed_demo and conn.execute("SELECT COUNT(*) FROM institutes").fetchone()[0] == 0:
                conn.execute(
                    "INSERT INTO institutes(name, owner_email, plan, student_limit, created_at) VALUES (?,?,?,?,?)",
                    ("Demo Academy", "admin@academy.com", "Premium", 999999, datetime.date.today().strftime("%Y-%m-%d")),
                )
                demo_institute_id = _last_insert_id(conn)
    
                conn.execute(
                    "INSERT INTO users(email, password_hash, role, institute_id, is_super_admin) VALUES (?,?,?,?,0)",
                    ("admin@academy.com", hash_password("admin123"), "Admin", demo_institute_id),
                )
                conn.execute(
                    "INSERT INTO users(email, password_hash, role, institute_id, is_super_admin) VALUES (?,?,?,?,0)",
                    ("teacher@academy.com", hash_password("teacher123"), "Teacher", demo_institute_id),
                )
    
                demo_students = [
                    ("STU101", "Aarav Sharma", "Class 10", "Science", 1500, "parent1@academy.com"),
                    ("STU102", "Rohan Das", "Class 10", "Science", 1500, "parent2@academy.com"),
                ]
                conn.executemany(
                    "INSERT INTO students(id, name, grade, subject, fee, parent_email, institute_id) VALUES (?,?,?,?,?,?,?)",
                    [s + (demo_institute_id,) for s in demo_students],
                )
                conn.executemany(
                    "INSERT INTO users(email, password_hash, role, institute_id, is_super_admin) VALUES (?,?,?,?,0)",
                    [
                        ("parent1@academy.com", hash_password("parent123"), "Parent", demo_institute_id),
                        ("parent2@academy.com", hash_password("parent123"), "Parent", demo_institute_id),
                    ],
                )
                conn.executemany(
                    "INSERT INTO financial_records(tx_id, student, student_id, date, amount, type, method, institute_id) VALUES (?,?,?,?,?,?,?,?)",
                    [
                        ("TXN901", "Aarav Sharma", "STU101", "2026-09-01", 1500, "Tuition Fee", "UPI / Online", demo_institute_id),
                        ("TXN902", "Rohan Das", "STU102", "2026-09-03", 1500, "Tuition Fee", "Cash", demo_institute_id),
                    ],
                )
                conn.execute(
                    "INSERT INTO payment_status(student_id, status, institute_id) VALUES (?,?,?)",
                    ("STU101", "Paid", demo_institute_id),
                )
                conn.commit()
    except Exception:
        st.warning("Demo data setup is temporarily busy. Please refresh or try again in a moment.")

    clean_sa_email = (SUPER_ADMIN_EMAIL or "").strip().lower()
    if (
        conn.execute("SELECT COUNT(*) FROM users WHERE is_super_admin=1").fetchone()[0] == 0
        and is_valid_email(clean_sa_email)
        and is_password_strong_enough(SUPER_ADMIN_PASSWORD)
    ):
        conn.execute(
            "INSERT INTO users(email, password_hash, role, institute_id, is_super_admin) VALUES (?,?,?,?,1)",
            (clean_sa_email, hash_password(SUPER_ADMIN_PASSWORD), "Admin", None),
        )
        conn.commit()
# ---- Auth ----
LOGIN_MAX_ATTEMPTS = 5
LOGIN_LOCKOUT_MINUTES = 15
SIGNUP_MAX_PER_HOUR = 10

def _ensure_signup_log_table(conn):
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS signup_log (id INTEGER PRIMARY KEY AUTOINCREMENT, timestamp TEXT)")
        conn.commit()
    except Exception:
        pass

def check_signup_rate_limit(conn):
    try:
        _ensure_signup_log_table(conn)
        one_hour_ago = (datetime.datetime.now() - datetime.timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S")
        row = conn.execute("SELECT COUNT(*) FROM signup_log WHERE timestamp > ?", (one_hour_ago,)).fetchone()
        count = row[0] if row else 0
        if count >= SIGNUP_MAX_PER_HOUR:
            return False, "A lot of new academies have signed up in the last hour. Please try again shortly."
        return True, None
    except Exception:
        return True, None

def record_signup_attempt(conn):
    try:
        _ensure_signup_log_table(conn)
        conn.execute(
            "INSERT INTO signup_log(timestamp) VALUES (?)",
            (datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),),
        )
        conn.commit()
    except Exception:
        pass

def _ensure_login_attempts_table(conn):
    try:
        conn.execute("""CREATE TABLE IF NOT EXISTS login_attempts (
            email TEXT PRIMARY KEY, failed_count INTEGER DEFAULT 0, locked_until TEXT
        )""")
        conn.commit()
    except Exception:
        pass

def check_login_lock(conn, email: str):
    try:
        _ensure_login_attempts_table(conn)
        row = conn.execute("SELECT locked_until FROM login_attempts WHERE email=?", (email,)).fetchone()
    except Exception:
        return False, 0
    if not row or not row["locked_until"]:
        return False, 0
    try:
        locked_until = datetime.datetime.strptime(row["locked_until"], "%Y-%m-%d %H:%M:%S")
    except (ValueError, TypeError):
        return False, 0
    now = datetime.datetime.now()
    if now < locked_until:
        return True, int((locked_until - now).total_seconds())
    return False, 0

def record_failed_login(conn, email: str):
    try:
        _ensure_login_attempts_table(conn)
        row = conn.execute("SELECT failed_count FROM login_attempts WHERE email=?", (email,)).fetchone()
        failed_count = (row["failed_count"] if row else 0) + 1
        locked_until = None
        if failed_count >= LOGIN_MAX_ATTEMPTS:
            locked_until = (datetime.datetime.now() + datetime.timedelta(minutes=LOGIN_LOCKOUT_MINUTES)).strftime("%Y-%m-%d %H:%M:%S")
            failed_count = 0
        conn.execute(
            """INSERT INTO login_attempts(email, failed_count, locked_until) VALUES (?,?,?)
               ON CONFLICT(email) DO UPDATE SET failed_count=excluded.failed_count, locked_until=excluded.locked_until""",
            (email, failed_count, locked_until),
        )
        conn.commit()
    except Exception:
        pass

def clear_failed_login(conn, email: str):
    try:
        _ensure_login_attempts_table(conn)
        conn.execute("DELETE FROM login_attempts WHERE email=?", (email,))
        conn.commit()
    except Exception:
        pass

def update_password(conn, email: str, new_password: str):
    conn.execute(
        "UPDATE users SET password_hash=? WHERE email=?", (hash_password(new_password), email)
    )
    conn.commit()

def authenticate(conn, email: str, password: str):
    row = conn.execute(
        "SELECT password_hash, role, institute_id, is_super_admin, totp_secret FROM users WHERE email=?", (email,)
    ).fetchone()
    if row and verify_password(password, row["password_hash"]):
        if password_needs_rehash(row["password_hash"]):
            try:
                update_password(conn, email, password)  # silently upgrade old hashes
            except Exception:
                pass
        return {
            "role": row["role"],
            "institute_id": row["institute_id"],
            "is_super_admin": bool(row["is_super_admin"]),
            "totp_secret": row["totp_secret"],
        }
    return None

def create_user_account(conn, institute_id: int, email: str, password: str, role: str):
    conn.execute(
        "INSERT INTO users(email, password_hash, role, institute_id, is_super_admin) VALUES (?,?,?,?,0)",
        (email, hash_password(password), role, institute_id),
    )
    conn.commit()

def list_accounts_by_role(conn, institute_id: int, role: str):
    return [dict(r) for r in conn.execute(
        "SELECT email FROM users WHERE role=? AND institute_id=? ORDER BY email", (role, institute_id)
    ).fetchall()]

def delete_account(conn, institute_id: int, email: str, role: str):
    conn.execute("DELETE FROM users WHERE email=? AND role=? AND institute_id=?", (email, role, institute_id))
    if role == "Parent":
        conn.execute("UPDATE students SET parent_email=NULL WHERE parent_email=? AND institute_id=?", (email, institute_id))
    conn.commit()

def create_parent_account(conn, institute_id: int, email: str, password: str):
    create_user_account(conn, institute_id, email, password, "Parent")

def list_parent_accounts(conn, institute_id: int):
    return list_accounts_by_role(conn, institute_id, "Parent")

def delete_parent_account(conn, institute_id: int, email: str):
    delete_account(conn, institute_id, email, "Parent")

def list_teacher_accounts(conn, institute_id: int):
    return list_accounts_by_role(conn, institute_id, "Teacher")

def create_teacher_account(conn, institute_id: int, email: str, password: str):
    create_user_account(conn, institute_id, email, password, "Teacher")

def delete_teacher_account(conn, institute_id: int, email: str):
    delete_account(conn, institute_id, email, "Teacher")

# ---- Institutes (multi-tenancy) ----
def create_institute_and_admin(
    conn, institute_name: str, owner_email: str, password: str,
    currency_code: str = "INR", currency_symbol: str = "₹",
    timezone: str = "Asia/Kolkata", consent: bool = True,
):
    existing = conn.execute("SELECT 1 FROM users WHERE email=?", (owner_email,)).fetchone()
    if existing:
        raise ValueError("An account with that email already exists.")
    cur = conn.execute(
        "INSERT INTO institutes(name, owner_email, plan, student_limit, created_at, currency_code, currency_symbol, timezone, consent_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (
            institute_name, owner_email, "Free", FREE_STUDENT_LIMIT,
            datetime.date.today().strftime("%Y-%m-%d"),
            currency_code, currency_symbol, timezone,
            datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S") if consent else None,
        ),
    )
    institute_id = _last_insert_id(conn)
    try:
        conn.execute(
            "INSERT INTO users(email, password_hash, role, institute_id, is_super_admin) VALUES (?,?,?,?,0)",
            (owner_email, hash_password(password), "Admin", institute_id),
        )
    except Exception:
        conn.execute("DELETE FROM institutes WHERE id=?", (institute_id,))
        conn.commit()
        raise ValueError("An account with that email already exists.")
    conn.commit()
    return institute_id

def get_institute(conn, institute_id: int):
    row = conn.execute("SELECT * FROM institutes WHERE id=?", (institute_id,)).fetchone()
    return dict(row) if row else None

def list_institutes(conn):
    rows = conn.execute("SELECT * FROM institutes ORDER BY id").fetchall()
    count_rows = conn.execute(
        "SELECT institute_id, COUNT(*) as cnt FROM students WHERE (is_deleted IS NULL OR is_deleted=0) GROUP BY institute_id"
    ).fetchall()
    counts_by_institute = {r["institute_id"]: r["cnt"] for r in count_rows}
    result = []
    for r in rows:
        d = dict(r)
        d["student_count"] = counts_by_institute.get(d["id"], 0)
        result.append(d)
    return result

def set_institute_plan(conn, institute_id: int, plan: str, student_limit: int, actor_email: str = ""):
    _RUN_MEMO.clear()
    conn.execute(
        "UPDATE institutes SET plan=?, student_limit=?, plan_status='active', plan_expires_at=NULL WHERE id=?", (plan, student_limit, institute_id)
    )
    conn.commit()
    log_audit_event(conn, actor_email, "plan_change", f"Set plan to {plan} (limit {student_limit})", institute_id)

def seed_demo_institute(conn) -> int:
    demo_name = "MathScience Demo Academy"
    row = conn.execute(
        "SELECT id FROM institutes WHERE name = ? LIMIT 1",
        (demo_name,),
    ).fetchone()
    if row:
        return int(row["id"] if isinstance(row, dict) else row[0])

    cur = conn.execute(
        "INSERT INTO institutes (name, plan, student_limit, created_at) VALUES (?, ?, ?, ?)",
        (demo_name, "Free", FREE_STUDENT_LIMIT, datetime.date.today().strftime("%Y-%m-%d")),
    )
    conn.commit()
    inst_id = int(_last_insert_id(conn))

    sample_students = [
        ("DEMO-S01", "Aarav Sharma", "Class 9", "Science & Maths", 800, "parent.aarav@example.com", "Paid"),
        ("DEMO-S02", "Ananya Das", "Class 9", "Science", 700, "parent.ananya@example.com", "Unpaid"),
        ("DEMO-S03", "Rohan Borah", "Class 10", "Mathematics", 900, "parent.rohan@example.com", "Unpaid"),
        ("DEMO-S04", "Priya Kalita", "Class 10", "Science & Maths", 850, "parent.priya@example.com", "Paid"),
    ]
    today_str = datetime.date.today().isoformat()

    for sid, name, grade, subject, fee, p_email, pay_st in sample_students:
        conn.execute(
            """
            INSERT OR IGNORE INTO students (id, name, grade, subject, fee, parent_email, institute_id)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (sid, name, grade, subject, fee, p_email, inst_id),
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO payment_status (student_id, status, institute_id)
            VALUES (?, ?, ?)
            """,
            (sid, pay_st, inst_id),
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO attendance (date, student_id, status, class_name, institute_id)
            VALUES (?, ?, ?, ?, ?)
            """,
            (today_str, sid, "Present" if pay_st == "Paid" else "Absent", grade, inst_id),
        )

    conn.execute(
        """
        INSERT OR IGNORE INTO classrooms (title, subject, section, fee, institute_id)
        VALUES (?, ?, ?, ?, ?)
        """,
        ("Class 9 Foundation Batch", "Science & Maths", "Morning", 800, inst_id),
    )
    conn.commit()
    return inst_id


CURRENCY_SYMBOL_LOOKUP = CURRENCY_SYMBOLS

def premium_offer(conn, institute_id: int):
    """(provider, currency, amount) for this institute, or None if no gateway is configured."""
    code = get_institute_locale(conn, institute_id)["currency_code"]
    if code == "INR" and razorpay_configured():
        return ("razorpay", "INR", PREMIUM_PRICES.get("INR", PREMIUM_UPGRADE_AMOUNT_INR))
    if stripe_configured():
        cur = code if code in PREMIUM_PRICES else "USD"
        return ("stripe", cur, PREMIUM_PRICES[cur])
    if razorpay_configured():
        return ("razorpay", "INR", PREMIUM_PRICES.get("INR", PREMIUM_UPGRADE_AMOUNT_INR))
    return None

def _stripe_checkout(institute_id: int, institute_name: str, admin_email: str, currency: str, amount: float):
    form = {
        "mode": "payment",
        "success_url": APP_URL,
        "cancel_url": APP_URL,
        "client_reference_id": f"premium-{institute_id}",
        "metadata[institute_id]": str(institute_id),
        "line_items[0][quantity]": "1",
        "line_items[0][price_data][currency]": currency.lower(),
        "line_items[0][price_data][unit_amount]": str(int(round(amount * 100))),
        "line_items[0][price_data][product_data][name]": f"Premium upgrade - {institute_name}",
    }
    if is_valid_email(admin_email or ""):
        form["customer_email"] = admin_email
    result = _stripe_request("POST", "/checkout/sessions", form)
    return result["id"], result["url"], "created"

def get_or_create_premium_payment_link(conn, institute_id: int, institute_name: str, admin_email: str, force_new: bool = False) -> dict:
    if not force_new:
        existing = conn.execute(
            "SELECT * FROM premium_payment_links WHERE institute_id=? AND status='created' ORDER BY created_at DESC LIMIT 1",
            (institute_id,),
        ).fetchone()
        if existing:
            return dict(existing)
    else:
        conn.execute(
            "UPDATE premium_payment_links SET status='superseded' WHERE institute_id=? AND status='created'",
            (institute_id,),
        )
        conn.commit()

    offer = premium_offer(conn, institute_id)
    if not offer:
        raise RuntimeError("Online payments are not configured yet. Please contact the platform owner.")
    provider, currency, amount = offer

    if provider == "razorpay":
        payload = {
            "amount": int(round(amount * 100)),
            "currency": "INR",
            "description": f"Premium upgrade — {institute_name}",
            "reference_id": f"premium-{institute_id}-{int(datetime.datetime.now().timestamp())}",
            "notify": {"sms": False, "email": False},
            "reminder_enable": False,
        }
        if admin_email:
            payload["customer"] = {"email": admin_email}
        result = _razorpay_request("POST", "/payment_links", payload)
        link_id, short_url, status = result["id"], result["short_url"], result.get("status", "created")
    else:
        try:
            link_id, short_url, status = _stripe_checkout(institute_id, institute_name, admin_email, currency, amount)
        except RuntimeError:
            if currency == "USD" or "USD" not in PREMIUM_PRICES:
                raise
            currency, amount = "USD", PREMIUM_PRICES["USD"]  # this currency isn't enabled on the Stripe account
            link_id, short_url, status = _stripe_checkout(institute_id, institute_name, admin_email, currency, amount)

    created_at = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        "INSERT INTO premium_payment_links(link_id, institute_id, amount, short_url, status, created_at, provider, currency) VALUES (?,?,?,?,?,?,?,?)",
        (link_id, institute_id, amount, short_url, status, created_at, provider, currency),
    )
    conn.commit()
    return {
        "link_id": link_id, "institute_id": institute_id, "amount": amount, "short_url": short_url,
        "status": status, "created_at": created_at, "provider": provider, "currency": currency,
    }

def refresh_premium_payment_link_status(conn, institute_id: int, link_id: str, actor_email: str) -> str:
    row = conn.execute(
        "SELECT provider FROM premium_payment_links WHERE link_id=? AND institute_id=?",
        (link_id, institute_id),
    ).fetchone()
    if not row:
        raise RuntimeError("That payment link does not belong to this academy.")
    provider = dict(row).get("provider") or "razorpay"
    if provider == "stripe":
        result = _stripe_request("GET", f"/checkout/sessions/{link_id}")
        if result.get("payment_status") == "paid":
            status = "paid"
        elif result.get("status") == "expired":
            status = "expired"
        else:
            status = "created"
    else:
        result = _razorpay_request("GET", f"/payment_links/{link_id}")
        status = result.get("status", "created")
    conn.execute("UPDATE premium_payment_links SET status=? WHERE link_id=?", (status, link_id))
    conn.commit()
    if status == "paid":
        inst = get_institute(conn, institute_id)
        if not inst or inst.get("plan") != "Premium":
            set_institute_plan(conn, institute_id, "Premium", 999999, actor_email=actor_email)
            log_audit_event(conn, actor_email, "premium_self_upgrade", f"Paid via {provider} link {link_id}", institute_id)
    return status

def count_students(conn, institute_id: int) -> int:
    return conn.execute(
        "SELECT COUNT(*) FROM students WHERE institute_id=? AND (is_deleted IS NULL OR is_deleted=0)", (institute_id,)
    ).fetchone()[0]

def can_add_student(conn, institute_id: int):
    inst = get_institute(conn, institute_id)
    if not inst:
        return False, "Institute not found."
    plan = (inst.get("plan") or "Free").strip()
    status = (inst.get("plan_status") or "active").strip().lower()
    expires_raw = inst.get("plan_expires_at")

    is_active_premium = plan == "Premium" and status in {"active", "grace"}
    if is_active_premium and expires_raw:
        try:
            expires_dt = datetime.datetime.fromisoformat(str(expires_raw).replace("Z", "+00:00"))
            if expires_dt.tzinfo is None:
                expires_dt = expires_dt.replace(tzinfo=datetime.timezone.utc)
            if expires_dt < datetime.datetime.now(datetime.timezone.utc):
                is_active_premium = False
        except ValueError:
            is_active_premium = False

    if is_active_premium:
        return True, None

    # Expired / cancelled Premium falls back to the Free limit (not the 999999 stored for Premium)
    limit = FREE_STUDENT_LIMIT if plan == "Premium" else (inst.get("student_limit") or FREE_STUDENT_LIMIT)
    current = count_students(conn, institute_id)
    if current >= limit:
        return False, (
            f"Your institute is on the Free plan limit ({limit} students). "
            f"Renew or upgrade to Premium to add more."
        )
    return True, None

# ---- Students ----
def list_students(conn, institute_id: int, parent_email: str | None = None):
    if parent_email:
        rows = conn.execute(
            "SELECT * FROM students WHERE institute_id=? AND parent_email=? AND (is_deleted IS NULL OR is_deleted=0) ORDER BY name",
            (institute_id, parent_email),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM students WHERE institute_id=? AND (is_deleted IS NULL OR is_deleted=0) ORDER BY name", (institute_id,)
        ).fetchall()
    return [dict(r) for r in rows]

def _student_id_prefix(institute_id: int) -> str:
    return f"STU{institute_id}-"

def add_student(conn, institute_id: int, name, grade, subject, fee, parent_email=None):
    prefix = _student_id_prefix(institute_id)
    row = conn.execute(
        "SELECT MAX(CAST(SUBSTR(id, ?) AS INTEGER)) FROM students WHERE id LIKE ? AND institute_id=?",
        (len(prefix) + 1, prefix + "%", institute_id),
    ).fetchone()
    highest = row[0] if row and row[0] is not None else 100
    new_id = f"{prefix}{highest + 1}"
    conn.execute(
        "INSERT INTO students(id, name, grade, subject, fee, parent_email, institute_id) VALUES (?,?,?,?,?,?,?)",
        (new_id, name, grade, subject, _clean_fee(fee), parent_email or None, institute_id),
    )
    conn.commit()
    return new_id

def bulk_add_students(conn, institute_id: int, rows: list[dict]) -> int:
    if not rows:
        return 0
    prefix = _student_id_prefix(institute_id)
    row = conn.execute(
        "SELECT MAX(CAST(SUBSTR(id, ?) AS INTEGER)) FROM students WHERE id LIKE ? AND institute_id=?",
        (len(prefix) + 1, prefix + "%", institute_id),
    ).fetchone()
    next_num = (row[0] if row and row[0] is not None else 100) + 1
    inserted = 0
    for r in rows:
        name = (r.get("name") or "").strip()
        if not name:
            continue
        new_id = f"{prefix}{next_num}"
        next_num += 1
        try:
            fee_val = _clean_fee(r.get("fee"))
        except (ValueError, TypeError):
            fee_val = 0
        conn.execute(
            "INSERT INTO students(id, name, grade, subject, fee, parent_email, institute_id) VALUES (?,?,?,?,?,?,?)",
            (
                new_id,
                name,
                (r.get("grade") or "General").strip() or "General",
                (r.get("subject") or "General").strip() or "General",
                fee_val,
                (r.get("parent_email") or "").strip().lower() or None,
                institute_id,
            ),
        )
        inserted += 1
    conn.commit()
    return inserted

def delete_student(conn, institute_id: int, student_id: str, actor_email: str = ""):
    student = get_student(conn, institute_id, student_id)
    conn.execute("UPDATE students SET is_deleted=1 WHERE id=? AND institute_id=?", (student_id, institute_id))
    conn.commit()
    student_name = student["name"] if student else student_id
    log_audit_event(conn, actor_email, "student_deleted", f"Removed {student_name} ({student_id})", institute_id)

def update_student_parent_email(conn, institute_id: int, student_id: str, parent_email: str | None):
    conn.execute(
        "UPDATE students SET parent_email=? WHERE id=? AND institute_id=?",
        (parent_email or None, student_id, institute_id),
    )
    conn.commit()

def update_student(conn, institute_id: int, student_id: str, name: str, grade: str, subject: str, fee: int):
    conn.execute(
        "UPDATE students SET name=?, grade=?, subject=?, fee=? WHERE id=? AND institute_id=?",
        (name, grade, subject, _clean_fee(fee), student_id, institute_id),
    )
    conn.commit()

def get_student(conn, institute_id: int, student_id: str):
    row = conn.execute(
        "SELECT * FROM students WHERE id=? AND institute_id=?", (student_id, institute_id)
    ).fetchone()
    return dict(row) if row else None

# ---- Classrooms ----
def list_classrooms(conn, institute_id: int):
    return [dict(r) for r in conn.execute(
        "SELECT * FROM classrooms WHERE institute_id=? ORDER BY id", (institute_id,)
    ).fetchall()]

def add_classroom(conn, institute_id: int, title, subject, section, fee):
    conn.execute(
        "INSERT INTO classrooms(title, subject, section, fee, institute_id) VALUES (?,?,?,?,?)",
        (title, subject, section, _clean_fee(fee), institute_id),
    )
    conn.commit()

# ---- Attendance ----
def save_attendance(conn, institute_id: int, date_str: str, entries: list[dict]):
    for e in entries:
        conn.execute(
            """INSERT INTO attendance(date, student_id, status, class_name, institute_id) VALUES (?,?,?,?,?)
               ON CONFLICT(date, student_id) DO UPDATE SET status=excluded.status, class_name=excluded.class_name""",
            (date_str, e["student_id"], e["status"], e["class_name"], institute_id),
        )
    conn.commit()

def attendance_for_date(conn, institute_id: int, date_str: str) -> dict:
    rows = conn.execute(
        "SELECT student_id, status FROM attendance WHERE institute_id=? AND date=?",
        (institute_id, date_str),
    ).fetchall()
    return {r["student_id"]: r["status"] for r in rows}

def attendance_history(conn, institute_id: int, student_id: str):
    rows = conn.execute(
        "SELECT date, status FROM attendance WHERE student_id=? AND institute_id=? ORDER BY date DESC",
        (student_id, institute_id),
    ).fetchall()
    return [(r["date"], r["status"]) for r in rows]

# ---- Fees ----
def get_payment_status(conn, institute_id: int, student_id: str) -> str:
    row = conn.execute(
        "SELECT status FROM payment_status WHERE student_id=? AND institute_id=?", (student_id, institute_id)
    ).fetchone()
    return row["status"] if row else "Unpaid"

def get_payment_statuses_bulk(conn, institute_id: int) -> dict:
    rows = conn.execute(
        "SELECT student_id, status FROM payment_status WHERE institute_id=?", (institute_id,)
    ).fetchall()
    return {r["student_id"]: r["status"] for r in rows}

def _next_tx_id(conn, institute_id: int) -> str:
    prefix = f"TXN{institute_id}-"
    row = conn.execute(
        "SELECT MAX(CAST(SUBSTR(tx_id, ?) AS INTEGER)) FROM financial_records WHERE tx_id LIKE ? AND institute_id=?",
        (len(prefix) + 1, prefix + "%", institute_id),
    ).fetchone()
    highest = row[0] if row and row[0] is not None else 900
    return f"{prefix}{highest + 1}"

def set_payment_status(conn, institute_id: int, student_id: str, status: str):
    previous_status = get_payment_status(conn, institute_id, student_id)

    conn.execute(
        """INSERT INTO payment_status(student_id, status, institute_id) VALUES (?,?,?)
           ON CONFLICT(student_id) DO UPDATE SET status=excluded.status""",
        (student_id, status, institute_id),
    )

    if status == "Paid" and previous_status != "Paid":
        student = get_student(conn, institute_id, student_id)
        if student:
            conn.execute(
                "INSERT INTO financial_records(tx_id, student, student_id, date, amount, type, method, institute_id) VALUES (?,?,?,?,?,?,?,?)",
                (
                    _next_tx_id(conn, institute_id),
                    student["name"],
                    student_id,
                    institute_today(get_institute_locale(conn, institute_id)["timezone"]).strftime("%Y-%m-%d"),
                    student.get("fee", 0),
                    "Tuition Fee",
                    "Marked Paid (Fee Desk)",
                    institute_id,
                ),
            )

    conn.commit()

def list_financial_records(conn, institute_id: int, student_id: str | None = None, student_name: str | None = None):
    if student_id or student_name:
        rows = conn.execute(
            """SELECT * FROM financial_records
               WHERE institute_id=? AND (
                     (student_id IS NOT NULL AND student_id=?)
                  OR (student_id IS NULL AND student=?)
               )
               ORDER BY date DESC""",
            (institute_id, student_id, student_name),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM financial_records WHERE institute_id=? ORDER BY date DESC", (institute_id,)
        ).fetchall()
    return [dict(r) for r in rows]

# ---- Notices ----
def list_notices(conn, institute_id: int, grade: str | None = None):
    if grade:
        rows = conn.execute(
            """SELECT * FROM notices
               WHERE institute_id=? AND (target_grade IS NULL OR target_grade='' OR target_grade=?)
               ORDER BY id DESC""",
            (institute_id, grade),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM notices WHERE institute_id=? ORDER BY id DESC", (institute_id,)
        ).fetchall()
    return [dict(r) for r in rows]

def add_notice(conn, institute_id: int, title, body, priority, date_str, target_grade: str | None = None):
    conn.execute(
        "INSERT INTO notices(title, body, priority, date, institute_id, target_grade) VALUES (?,?,?,?,?,?)",
        (title, body, priority, date_str, institute_id, target_grade or None),
    )
    conn.commit()

# ----------------------------------------------------
# 3B. GLOBAL-READINESS: money, time, 2FA, password reset, privacy tools
# ----------------------------------------------------
def fmt_money(amount, symbol: str = "₹") -> str:
    try:
        a = float(amount or 0)
    except (TypeError, ValueError):
        a = 0.0
    return f"{symbol}{a:,.0f}" if abs(a - round(a)) < 0.005 else f"{symbol}{a:,.2f}"

def _clean_fee(value):
    try:
        f = float(value or 0)
    except (TypeError, ValueError):
        return 0
    f = max(f, 0.0)
    return int(f) if f == int(f) else round(f, 2)

def institute_today(tz_name: str | None) -> datetime.date:
    try:
        return datetime.datetime.now(ZoneInfo(tz_name or "UTC")).date()
    except Exception:
        return datetime.date.today()

# ---- TOTP two-factor (RFC 6238, no external dependency) ----
def generate_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")

def _hotp(secret: str, counter: int) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8), casefold=True)
    mac = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = mac[-1] & 0x0F
    code = (struct.unpack(">I", mac[offset:offset + 4])[0] & 0x7FFFFFFF) % 1_000_000
    return f"{code:06d}"

def verify_totp(secret: str, code: str, window: int = 1) -> bool:
    code = (code or "").strip().replace(" ", "")
    if not (len(code) == 6 and code.isdigit()):
        return False
    counter = int(time.time() // 30)
    return any(hmac.compare_digest(_hotp(secret, counter + d), code) for d in range(-window, window + 1))

# ---- Password reset by emailed one-time code ----
RESET_CODE_MINUTES = 15
RESET_MAX_ATTEMPTS = 5

def _reset_hash(email: str, code: str) -> str:
    return hashlib.sha256(f"{email}:{code}".encode()).hexdigest()

def issue_password_reset(conn, email: str) -> None:
    """Emails a 6-digit code if the account exists. Never reveals whether it does."""
    email = (email or "").strip().lower()
    if not is_valid_email(email) or not smtp_configured():
        return
    if not conn.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
        return
    now = datetime.datetime.now()
    existing = conn.execute("SELECT created_at FROM password_resets WHERE email=?", (email,)).fetchone()
    if existing and existing["created_at"]:
        try:
            if now - datetime.datetime.strptime(existing["created_at"], "%Y-%m-%d %H:%M:%S") < datetime.timedelta(seconds=60):
                return  # one code per minute
        except ValueError:
            pass
    code = f"{secrets.randbelow(10 ** 6):06d}"
    expires = (now + datetime.timedelta(minutes=RESET_CODE_MINUTES)).strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        """INSERT INTO password_resets(email, code_hash, expires_at, attempts, created_at) VALUES (?,?,?,0,?)
           ON CONFLICT(email) DO UPDATE SET code_hash=excluded.code_hash, expires_at=excluded.expires_at,
                                            attempts=0, created_at=excluded.created_at""",
        (email, _reset_hash(email, code), expires, now.strftime("%Y-%m-%d %H:%M:%S")),
    )
    conn.commit()
    try:
        send_email(
            email, f"{COMPANY_NAME}: your password reset code",
            f"Your password reset code is {code}. It expires in {RESET_CODE_MINUTES} minutes.\n"
            "If you did not request this, you can ignore this email.",
        )
    except Exception:
        log_audit_event(conn, email, "reset_email_failed", "Could not send reset email (check SMTP settings)", None)

def confirm_password_reset(conn, email: str, code: str, new_password: str):
    email = (email or "").strip().lower()
    bad = (False, "Invalid or expired code.")
    row = conn.execute("SELECT code_hash, expires_at, attempts FROM password_resets WHERE email=?", (email,)).fetchone()
    if not row:
        return bad
    try:
        expired = datetime.datetime.now() > datetime.datetime.strptime(row["expires_at"], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        expired = True
    if expired or (row["attempts"] or 0) >= RESET_MAX_ATTEMPTS:
        conn.execute("DELETE FROM password_resets WHERE email=?", (email,))
        conn.commit()
        return bad
    if not secrets.compare_digest(row["code_hash"], _reset_hash(email, (code or "").strip())):
        conn.execute("UPDATE password_resets SET attempts=attempts+1 WHERE email=?", (email,))
        conn.commit()
        return bad
    if not is_password_strong_enough(new_password):
        return False, f"New password should be at least {MIN_PASSWORD_LENGTH} characters."
    update_password(conn, email, new_password)
    conn.execute("DELETE FROM password_resets WHERE email=?", (email,))
    conn.commit()
    clear_failed_login(conn, email)
    return True, "Password updated. You can log in now."

def admin_reset_user_password(conn, institute_id: int, email: str, new_password: str, actor_email: str = ""):
    row = conn.execute(
        "SELECT role FROM users WHERE email=? AND institute_id=? AND (is_super_admin IS NULL OR is_super_admin=0)",
        (email, institute_id),
    ).fetchone()
    if not row or row["role"] not in ("Teacher", "Parent"):
        raise ValueError("No such Teacher/Parent account in your academy.")
    update_password(conn, email, new_password)
    clear_failed_login(conn, email)
    log_audit_event(conn, actor_email, "password_reset", f"Admin reset password for {email}", institute_id)

# ---- Privacy tools: export / erase ----
def export_institute_data(conn, institute_id: int) -> bytes:
    queries = {
        "institute": "SELECT * FROM institutes WHERE id=?",
        "students": "SELECT * FROM students WHERE institute_id=?",
        "classrooms": "SELECT * FROM classrooms WHERE institute_id=?",
        "attendance": "SELECT * FROM attendance WHERE institute_id=?",
        "payment_status": "SELECT * FROM payment_status WHERE institute_id=?",
        "financial_records": "SELECT * FROM financial_records WHERE institute_id=?",
        "notices": "SELECT * FROM notices WHERE institute_id=?",
        "accounts": "SELECT email, role FROM users WHERE institute_id=?",
        "audit_log": "SELECT * FROM audit_log WHERE institute_id=?",
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, q in queries.items():
            rows = [dict(r) for r in conn.execute(q, (institute_id,)).fetchall()]
            z.writestr(f"{name}.csv", rows_to_csv_bytes(rows))
        z.writestr(
            "README.txt",
            f"Full data export generated {datetime.datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}.\n"
            "Password hashes and security secrets are never included.\n",
        )
    return buf.getvalue()

def erase_student(conn, institute_id: int, student_id: str, actor_email: str = ""):
    """Permanent erasure (right to be forgotten). Fee transactions are kept, anonymised."""
    conn.execute("DELETE FROM attendance WHERE student_id=? AND institute_id=?", (student_id, institute_id))
    conn.execute("DELETE FROM payment_status WHERE student_id=? AND institute_id=?", (student_id, institute_id))
    conn.execute(
        "UPDATE financial_records SET student='[erased]', student_id=NULL WHERE student_id=? AND institute_id=?",
        (student_id, institute_id),
    )
    conn.execute("DELETE FROM students WHERE id=? AND institute_id=?", (student_id, institute_id))
    conn.commit()
    log_audit_event(conn, actor_email, "student_erased", f"Permanently erased student record {student_id}", institute_id)

def delete_institute(conn, institute_id: int, actor_email: str = ""):
    inst = get_institute(conn, institute_id)
    _RUN_MEMO.clear()
    if not inst:
        return
    log_audit_event(
        conn, actor_email, "institute_deleted",
        f"Deleted academy '{inst['name']}' (id {institute_id}) at the owner's request", None,
    )
    conn.execute("DELETE FROM password_resets WHERE email IN (SELECT email FROM users WHERE institute_id=?)", (institute_id,))
    conn.execute("DELETE FROM login_attempts WHERE email IN (SELECT email FROM users WHERE institute_id=?)", (institute_id,))
    for table in ["attendance", "payment_status", "financial_records", "notices", "classrooms",
                  "students", "premium_payment_links", "audit_log"]:
        conn.execute(f"DELETE FROM {table} WHERE institute_id=?", (institute_id,))
    conn.execute(
        "DELETE FROM users WHERE institute_id=? AND (is_super_admin IS NULL OR is_super_admin=0)", (institute_id,)
    )
    conn.execute("DELETE FROM institutes WHERE id=?", (institute_id,))
    conn.commit()

st.session_state["_dbq_n"] = 0
st.session_state["_dbq_t"] = 0.0

_RUN_MEMO = {}  # lives for one script run only (the script namespace is rebuilt on every rerun)

_get_institute_locale_uncached = get_institute_locale
def get_institute_locale(conn, institute_id):
    key = ("locale", institute_id)
    if key not in _RUN_MEMO:
        _RUN_MEMO[key] = _get_institute_locale_uncached(conn, institute_id)
    return dict(_RUN_MEMO[key])

_get_institute_uncached = get_institute
def get_institute(conn, institute_id):
    key = ("institute", institute_id)
    if key not in _RUN_MEMO:
        _RUN_MEMO[key] = _get_institute_uncached(conn, institute_id)
    return dict(_RUN_MEMO[key]) if _RUN_MEMO[key] else None

SCHEMA_VERSION = "2026-12-19-global-2"

@st.cache_resource(show_spinner=False)
def _ensure_schema_current(version: str, _conn):
    """Runs the (idempotent) schema + column migrations once per process per SCHEMA_VERSION,
    even when Streamlit keeps a cached DB connection across code updates."""
    _create_schema(_conn)
    _ensure_multitenancy_columns(_conn)
    return version

conn = get_connection()
_ensure_schema_current(SCHEMA_VERSION, conn)

# ----------------------------------------------------
# 4. SESSION STATE
# ----------------------------------------------------
for key, default in {
    "logged_in": False,
    "logged_in_role": None,
    "user_email": "",
    "active_view": None,
    "institute_id": None,
    "institute_name": None,
    "institute_plan": "Free",
    "student_limit": FREE_STUDENT_LIMIT,
    "is_super_admin": False,
    "lang": "en",
    "legal_view": None,
}.items():
    if key not in st.session_state:
        st.session_state[key] = default

# ----------------------------------------------------
# 5. STATIC ASSETS
# ----------------------------------------------------
if os.path.exists("logo.jpg"):
    with open("logo.jpg", "rb") as img_file:
        logo_b64_str = f"data:image/jpeg;base64,{base64.b64encode(img_file.read()).decode()}"
else:
    logo_b64_str = "https://mathscience.in/logo.jpg"

def logo_img_tag(size=48):
    return (
        f'<img src="{logo_b64_str}" '
        f'style="width: {size}px; height: {size}px; border-radius: 12px; '
        f'border: 1.5px solid #38bdf8; object-fit: cover;" />'
    )

def filter_students(students: list[dict], query: str) -> list[dict]:
    q = (query or "").strip().lower()
    if not q:
        return students
    return [
        s for s in students
        if q in str(s.get("name", "")).lower()
        or q in str(s.get("id", "")).lower()
        or q in str(s.get("grade", "")).lower()
        or q in str(s.get("subject", "")).lower()
        or q in str(s.get("parent_email", "") or "").lower()
    ]

def rows_to_csv_bytes(rows: list[dict]) -> bytes:
    if not rows:
        return b""
    def _csv_safe(v):
        if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
            return "'" + v
        return v

    fieldnames = []
    for r in rows:
        for k in r.keys():
            if k not in fieldnames:
                fieldnames.append(k)
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fieldnames, extrasaction="ignore")
    writer.writeheader()
    writer.writerows([{k: _csv_safe(v) for k, v in r.items()} for r in rows])
    return buf.getvalue().encode("utf-8")

def esc(value) -> str:
    if value is None:
        return ""
    return html.escape(str(value), quote=True)
def whatsapp_fee_link(student: dict, institute_name: str, currency_symbol: str = "₹") -> str:
    import urllib.parse
    name = student.get("name", "your ward")
    fee_text = fmt_money(student.get("fee"), currency_symbol)
    grade = student.get("grade", "")
    msg = (
        f"Hello, gentle reminder from *{institute_name}* that the tuition fee of "
        f"*{fee_text}* for *{name}* ({grade}) is currently pending. Please share once paid. Thank you!"
    )
    return "https://wa.me/?text=" + urllib.parse.quote(msg)
# ----------------------------------------------------
# 5B. TRANSLATIONS (landing, login, navigation, tabs). Add keys/languages freely;
# anything missing falls back to English. Have native speakers review them.
# ----------------------------------------------------
def _b(s: str) -> str:
    return f'<strong style="color: #ffffff;">{s}</strong>'

LANGUAGES = {"en": "English", "hi": "हिन्दी", "es": "Español", "ar": "العربية"}

TRANSLATIONS = {
    "en": {
        "btn_login_register": "🔐 Login / Register",
        "hero_badge": "COACHING AND TUITION OS",
        "hero_title": "Students, Attendance and Fees in One Place",
        "hero_sub": f"Dedicated portals for {_b('Admins')}, {_b('Teachers')}, and {_b('Parents')} — set up in under 60 seconds.",
        "cta_start": "🚀 Start Free ({n} Students)",
        "cta_login": "🔑 Existing User Login",
        "cta_demo": "🎮 Try Live Demo",
        "sec_features": "✨ Everything Your Academy Needs",
        "sec_pricing": "💳 Simple, Transparent Pricing",
        "sec_faq": "❓ Frequently Asked Questions",
        "tab_login": "🔐 Login", "tab_register": "📝 Registration",
        "email": "Email", "password": "Password", "login": "Login", "register": "Register",
        "academy_name": "Academy Name", "create_password": "Create Password",
        "logout": "🚪 Logout", "go_to_desk": "Go to Desk:",
        "tab_students": "👥 Student Management", "tab_attendance": "📅 Attendance Desk",
        "tab_financial": "💰 Financial Desk", "tab_notices": "📢 Notice Board", "tab_settings": "⚙️ Settings",
        "legal_btn": "📄 Privacy, Terms & Children's Data",
    },
    "hi": {
        "btn_login_register": "🔐 लॉगिन / रजिस्टर",
        "hero_badge": "कोचिंग और ट्यूशन ओएस",
        "hero_title": "छात्र, उपस्थिति और फीस — सब एक जगह",
        "hero_sub": f"{_b('एडमिन')}, {_b('शिक्षकों')} और {_b('अभिभावकों')} के लिए अलग पोर्टल — 60 सेकंड से कम में शुरू करें।",
        "cta_start": "🚀 मुफ़्त शुरू करें ({n} छात्र)",
        "cta_login": "🔑 मौजूदा यूज़र लॉगिन",
        "cta_demo": "🎮 लाइव डेमो आज़माएँ",
        "sec_features": "✨ आपकी अकादमी को जो कुछ चाहिए",
        "sec_pricing": "💳 सरल और पारदर्शी मूल्य",
        "sec_faq": "❓ अक्सर पूछे जाने वाले प्रश्न",
        "tab_login": "🔐 लॉगिन", "tab_register": "📝 रजिस्ट्रेशन",
        "email": "ईमेल", "password": "पासवर्ड", "login": "लॉगिन", "register": "रजिस्टर करें",
        "academy_name": "अकादमी का नाम", "create_password": "पासवर्ड बनाएँ",
        "logout": "🚪 लॉगआउट", "go_to_desk": "डेस्क चुनें:",
        "tab_students": "👥 छात्र प्रबंधन", "tab_attendance": "📅 उपस्थिति डेस्क",
        "tab_financial": "💰 वित्त डेस्क", "tab_notices": "📢 सूचना पट", "tab_settings": "⚙️ सेटिंग्स",
        "legal_btn": "📄 गोपनीयता, शर्तें और बच्चों का डेटा",
    },
    "es": {
        "btn_login_register": "🔐 Iniciar sesión / Registrarse",
        "hero_badge": "SISTEMA PARA ACADEMIAS Y CLASES PARTICULARES",
        "hero_title": "Alumnos, asistencia y pagos en un solo lugar",
        "hero_sub": f"Portales dedicados para {_b('administradores')}, {_b('profesores')} y {_b('familias')}: listo en menos de 60 segundos.",
        "cta_start": "🚀 Empieza gratis ({n} alumnos)",
        "cta_login": "🔑 Acceso de usuarios",
        "cta_demo": "🎮 Probar demo en vivo",
        "sec_features": "✨ Todo lo que tu academia necesita",
        "sec_pricing": "💳 Precios simples y transparentes",
        "sec_faq": "❓ Preguntas frecuentes",
        "tab_login": "🔐 Iniciar sesión", "tab_register": "📝 Registro",
        "email": "Correo electrónico", "password": "Contraseña", "login": "Entrar", "register": "Registrarse",
        "academy_name": "Nombre de la academia", "create_password": "Crear contraseña",
        "logout": "🚪 Cerrar sesión", "go_to_desk": "Ir al escritorio:",
        "tab_students": "👥 Gestión de alumnos", "tab_attendance": "📅 Asistencia",
        "tab_financial": "💰 Finanzas", "tab_notices": "📢 Avisos", "tab_settings": "⚙️ Ajustes",
        "legal_btn": "📄 Privacidad, términos y datos de menores",
    },
    "ar": {
        "btn_login_register": "🔐 تسجيل الدخول / إنشاء حساب",
        "hero_badge": "نظام إدارة الدروس والأكاديميات",
        "hero_title": "الطلاب والحضور والرسوم في مكان واحد",
        "hero_sub": f"بوابات مخصصة لـ {_b('المديرين')} و{_b('المعلمين')} و{_b('أولياء الأمور')} — جاهزة في أقل من 60 ثانية.",
        "cta_start": "🚀 ابدأ مجانًا ({n} طالبًا)",
        "cta_login": "🔑 دخول المستخدمين",
        "cta_demo": "🎮 جرّب العرض التجريبي",
        "sec_features": "✨ كل ما تحتاجه أكاديميتك",
        "sec_pricing": "💳 أسعار بسيطة وشفافة",
        "sec_faq": "❓ الأسئلة الشائعة",
        "tab_login": "🔐 تسجيل الدخول", "tab_register": "📝 إنشاء حساب",
        "email": "البريد الإلكتروني", "password": "كلمة المرور", "login": "دخول", "register": "تسجيل",
        "academy_name": "اسم الأكاديمية", "create_password": "إنشاء كلمة مرور",
        "logout": "🚪 تسجيل الخروج", "go_to_desk": "اذهب إلى:",
        "tab_students": "👥 إدارة الطلاب", "tab_attendance": "📅 الحضور",
        "tab_financial": "💰 المالية", "tab_notices": "📢 لوحة الإعلانات", "tab_settings": "⚙️ الإعدادات",
        "legal_btn": "📄 الخصوصية والشروط وبيانات الأطفال",
    },
}

def t(key: str, **kw) -> str:
    lang = st.session_state.get("lang", "en")
    text = TRANSLATIONS.get(lang, {}).get(key) or TRANSLATIONS["en"].get(key, key)
    if kw:
        try:
            return text.format(**kw)
        except (KeyError, IndexError):
            return text
    return text

def _on_lang_change(widget_key: str):
    st.session_state.lang = st.session_state[widget_key]

def render_language_selector(key: str):
    codes = list(LANGUAGES.keys())
    current = st.session_state.get("lang", "en")
    st.selectbox(
        "🌐 Language", codes, index=codes.index(current) if current in codes else 0,
        format_func=lambda c: "🌐 " + LANGUAGES[c], key=key,
        on_change=_on_lang_change, args=(key,), label_visibility="collapsed",
    )

def render_legal_buttons(prefix: str):
    if st.button(t("legal_btn"), key=f"{prefix}_legal_btn"):
        st.session_state.legal_view = True
        st.rerun()

# ---- Reminder links (WhatsApp is not universal, so email too) ----
def email_fee_link(student: dict, institute_name: str, currency_symbol: str = "₹") -> str:
    name = student.get("name", "your ward")
    body = (
        f"Hello,\n\nThis is a gentle reminder from {institute_name} that the tuition fee of "
        f"{fmt_money(student.get('fee'), currency_symbol)} for {name} ({student.get('grade', '')}) "
        "is currently pending. Please share confirmation once paid.\n\nThank you!"
    )
    to = student.get("parent_email") or ""
    return (
        f"mailto:{urllib.parse.quote(to)}?subject={urllib.parse.quote('Fee reminder - ' + institute_name)}"
        f"&body={urllib.parse.quote(body)}"
    )

def render_reminder_links(unpaid_students: list, institute_name: str, currency_symbol: str):
    with st.expander("📨 Send reminders per student (WhatsApp / Email)", expanded=False):
        for s in unpaid_students:
            wa = whatsapp_fee_link(s, institute_name, currency_symbol)
            line = f"**{esc(s.get('name'))}** ({esc(s.get('grade'))}) — [WhatsApp]({wa})"
            if s.get("parent_email"):
                line += f" · [Email]({email_fee_link(s, institute_name, currency_symbol)})"
            st.markdown(line)

# ---- Legal pages (TEMPLATES - have a qualified lawyer review before launch) ----
def show_legal_page():
    if st.button("← Back", key="legal_back_btn"):
        st.session_state.legal_view = None
        st.rerun()
    contact = SUPPORT_EMAIL or "the support contact shown on our website"
    tab_p, tab_t, tab_c = st.tabs(["🔒 Privacy Policy", "📜 Terms of Service", "👶 Children's Data"])
    with tab_p:
        st.markdown(f"""
## Privacy Policy

**Who we are.** {COMPANY_NAME} operates this platform. Each academy that registers is the *data controller* for its students' and parents' data; we act as its *processor / service provider* for that data, and as controller for academy owners' account data.

**Data we process.** Account data (email, role, password hash), academy details, student records (name, grade, subject, fee, parent email), attendance, fee status and payment records, notices, audit logs, and login-security data (failed-login counters, optional two-factor secret).

**Why.** To provide the service, keep it secure, bill Premium upgrades, give support, and meet legal duties. Legal bases (GDPR): contract, legitimate interests, legal obligation, and consent where required.

**Who we share with.** Infrastructure and payment providers that help run the service (hosting, database, email, and Razorpay or Stripe for payments — card details never reach our servers). We do **not** sell personal data and do **not** show advertising.

**International transfers.** Data may be processed in other countries where our providers operate, protected by contractual safeguards such as Standard Contractual Clauses.

**Retention.** Data is kept while the academy account is active. Academy owners can export or permanently erase data at any time (Admin → Data & Privacy). Deleted academies are removed from the live database immediately; provider backups expire on their normal cycle. Fee transactions may be kept in anonymised form where accounting law requires.

**Your rights.** Depending on where you live (GDPR / UK GDPR, CCPA/CPRA, India DPDP Act 2023 and similar laws) you may request access, correction, export, deletion, or object to processing, and complain to your data-protection authority. Parents and students should first contact their academy; you can also write to {contact}.

**Security.** TLS in transit, salted PBKDF2 password hashing, per-academy data separation, login lockouts, audit logging, and optional two-factor authentication. No online service is perfectly secure.

**Cookies.** Only essential session cookies are used. No analytics or advertising cookies.

**Changes & contact.** We will post updates on this page. Questions: {contact}.
""")
    with tab_t:
        st.markdown(f"""
## Terms of Service

1. **The service.** {COMPANY_NAME} provides tools for tuition and coaching academies to manage students, attendance, fees and notices.
2. **Accounts.** You must give accurate information, keep credentials safe, and are responsible for activity under your academy's accounts, including those you create for teachers and parents.
3. **Your data.** The academy owns its data. You confirm you have the right (and, for children, the guardians' consent where required) to store it here.
4. **Plans & payments.** The Free plan has a student limit shown in the app. Premium is a one-time upgrade paid online; prices are shown before you pay. Payments are processed by Razorpay or Stripe. Except where law requires otherwise, payments are non-refundable once the upgrade is activated.
5. **Acceptable use.** No unlawful, abusive or fraudulent use; no attempts to access other academies' data or disrupt the service.
6. **Availability.** We work to keep the service available but do not guarantee uninterrupted operation. Keep your own exports as backups.
7. **Liability.** To the extent permitted by law, the service is provided "as is" and our total liability is limited to the amount you paid us in the previous 12 months.
8. **Termination.** You may delete your academy at any time. We may suspend accounts that breach these terms.
9. **Governing law.** [Set your governing law and courts here.]
10. **Contact.** {contact}.
""")
    with tab_c:
        st.markdown(f"""
## Children's Data

Student records often concern minors, so we keep this simple and strict:

- **Students never log in.** Only academy staff and parents/guardians have accounts; we do not collect data directly from children.
- **Academy responsibility.** The academy must obtain any parental or guardian consent required by local law (for example COPPA in the US for under-13s, GDPR Art. 8 age thresholds in the EU/UK, and verifiable parental consent under India's DPDP Act for under-18s).
- **Minimal data.** We store only what is needed to run a class: name, grade, subject, fee, attendance and a parent contact email.
- **No profiling or ads.** We do not track children's behaviour, build profiles, or use their data for advertising.
- **Parents' rights.** Parents can see only their own child's data, can download it from their portal, and can ask the academy (or us at {contact}) to correct or erase it. Academies can permanently erase any student record from Admin → Data & Privacy.
""")

# ---- Admin security & privacy UI ----
def render_change_password_form(key_prefix: str):
    st.subheader("🔑 Change Your Password")
    with st.form(f"{key_prefix}_form", clear_on_submit=True):
        cur_pw = st.text_input("Current Password", type="password")
        new_pw = st.text_input("New Password", type="password")
        conf_pw = st.text_input("Confirm New Password", type="password")
        if st.form_submit_button("Update Password", use_container_width=True):
            my_email = st.session_state.get("user_email", "")
            row = conn.execute("SELECT password_hash FROM users WHERE email=?", (my_email,)).fetchone()
            if st.session_state.get("demo_mode") or not row:
                st.info("Not available in demo mode.")
            elif not verify_password(cur_pw, row["password_hash"]):
                st.error("Current password is incorrect.")
            elif not is_password_strong_enough(new_pw):
                st.warning(f"New password should be at least {MIN_PASSWORD_LENGTH} characters.")
            elif new_pw != conf_pw:
                st.warning("New password and confirmation don't match.")
            else:
                update_password(conn, my_email, new_pw)
                st.success("Password updated. Use it next time you log in.")

def render_staff_password_reset(institute_id: int):
    st.subheader("🔓 Reset a Teacher / Parent Password")
    st.caption("For staff or parents who are locked out. Share the new password with them directly.")
    accounts = [a["email"] for a in list_teacher_accounts(conn, institute_id)] + \
               [a["email"] for a in list_parent_accounts(conn, institute_id)]
    if not accounts:
        st.info("No teacher or parent accounts yet.")
        return
    with st.form("admin_reset_staff_pw_form", clear_on_submit=True):
        target = st.selectbox("Account", accounts)
        new_pw = st.text_input("New Password", type="password")
        if st.form_submit_button("Reset Password", use_container_width=True):
            if not is_password_strong_enough(new_pw):
                st.warning(f"New password should be at least {MIN_PASSWORD_LENGTH} characters.")
            else:
                try:
                    admin_reset_user_password(conn, institute_id, target, new_pw, st.session_state.get("user_email", ""))
                    st.success(f"Password reset for {target}.")
                except ValueError as e:
                    st.error(str(e))

def render_2fa_settings():
    st.subheader("🔐 Two-Factor Authentication")
    if st.session_state.get("demo_mode"):
        st.info("Not available in demo mode.")
        return
    my_email = st.session_state.get("user_email", "")
    row = conn.execute("SELECT totp_secret FROM users WHERE email=?", (my_email,)).fetchone()
    if not row:
        return
    if row["totp_secret"]:
        st.success("2FA is ON for your account.")
        code = st.text_input("Enter a current code to turn 2FA off", key="totp_disable_code", max_chars=6)
        if st.button("Disable 2FA", key="totp_disable_btn"):
            if verify_totp(row["totp_secret"], code):
                conn.execute("UPDATE users SET totp_secret=NULL WHERE email=?", (my_email,))
                conn.commit()
                log_audit_event(conn, my_email, "2fa_disabled", "Two-factor turned off", st.session_state.get("institute_id"))
                st.rerun()
            else:
                st.error("Incorrect code.")
        return
    st.caption("Adds a one-time code from an authenticator app (Google Authenticator, Authy, 1Password…) at login.")
    if st.button("Set up 2FA", key="totp_setup_btn"):
        st.session_state.pending_totp_secret = generate_totp_secret()
    secret = st.session_state.get("pending_totp_secret")
    if secret:
        uri = (f"otpauth://totp/{urllib.parse.quote(COMPANY_NAME)}:{urllib.parse.quote(my_email)}"
               f"?secret={secret}&issuer={urllib.parse.quote(COMPANY_NAME)}")
        st.write("Add this key in your authenticator app (time-based, account = your email):")
        st.code(secret)
        st.caption("Or paste this setup link into the app:")
        st.code(uri)
        code = st.text_input("Enter the 6-digit code to confirm", key="totp_confirm_code", max_chars=6)
        if st.button("Enable 2FA", key="totp_enable_btn"):
            if verify_totp(secret, code):
                conn.execute("UPDATE users SET totp_secret=? WHERE email=?", (secret, my_email))
                conn.commit()
                st.session_state.pop("pending_totp_secret", None)
                log_audit_event(conn, my_email, "2fa_enabled", "Two-factor turned on", st.session_state.get("institute_id"))
                st.rerun()
            else:
                st.error("That code didn't match. Check your phone's clock and try again.")

def render_privacy_tools(institute_id: int, institute_name: str):
    st.subheader("🔒 Data & Privacy")
    if st.session_state.get("demo_mode"):
        st.info("Not available in demo mode.")
        return
    actor = st.session_state.get("user_email", "")
    st.caption("You are the data controller for your students' data. Export or permanently erase it on request (GDPR, UK GDPR, CCPA, India DPDP).")

    if st.button("📦 Prepare full data export (ZIP)", key="prep_export_btn", use_container_width=True):
        st.session_state.export_zip = export_institute_data(conn, institute_id)
        log_audit_event(conn, actor, "data_export", "Full academy export", institute_id)
    if st.session_state.get("export_zip"):
        st.download_button(
            "⬇️ Download export", st.session_state.export_zip,
            file_name="academy_data_export.zip", mime="application/zip", key="download_export_zip",
        )

    with st.expander("🧹 Permanently erase a student (right to be forgotten)", expanded=False):
        rows = conn.execute("SELECT id, name FROM students WHERE institute_id=? ORDER BY name", (institute_id,)).fetchall()
        if rows:
            labels = [f"{r['name']} ({r['id']})" for r in rows]
            pick = st.selectbox("Student", labels, key="erase_stu_select")
            confirm = st.text_input("Type ERASE to confirm", key="erase_stu_confirm")
            if st.button("Erase permanently", type="primary", key="erase_stu_btn"):
                if confirm.strip() == "ERASE":
                    erase_student(conn, institute_id, pick.rsplit("(", 1)[-1].rstrip(")").strip(), actor)
                    st.success("Student erased.")
                    st.rerun()
                else:
                    st.warning("Type ERASE exactly to confirm.")
        else:
            st.write("No student records.")

    with st.expander("⚠️ Delete this entire academy", expanded=False):
        st.caption("Removes all students, attendance, fees, notices and every teacher/parent account. This cannot be undone — export first.")
        name_confirm = st.text_input(f"Type the academy name ({institute_name}) to confirm", key="del_inst_name")
        pw_confirm = st.text_input("Your password", type="password", key="del_inst_pw")
        if st.button("Delete academy permanently", type="primary", key="del_inst_btn"):
            row = conn.execute("SELECT password_hash FROM users WHERE email=?", (actor,)).fetchone()
            if name_confirm.strip() != institute_name:
                st.warning("Academy name doesn't match.")
            elif not row or not verify_password(pw_confirm, row["password_hash"]):
                st.error("Incorrect password.")
            else:
                delete_institute(conn, institute_id, actor)
                st.session_state.clear()
                st.rerun()

def render_forgot_password_ui():
    with st.expander("🔑 Forgot password?", expanded=False):
        if not smtp_configured():
            st.info(
                "Ask your academy admin to reset your password"
                + (f", or email {SUPPORT_EMAIL}" if SUPPORT_EMAIL else "") + "."
            )
            return
        fp_email = st.text_input("Your account email", key="fp_email")
        if st.button("Send reset code", key="fp_send_btn"):
            issue_password_reset(conn, fp_email)
            st.success("If that account exists, a 6-digit code has been emailed (valid 15 minutes).")
        fp_code = st.text_input("6-digit code", key="fp_code", max_chars=6)
        fp_new = st.text_input("New password", type="password", key="fp_new")
        if st.button("Reset password", key="fp_reset_btn"):
            ok, msg = confirm_password_reset(conn, fp_email, fp_code, fp_new)
            (st.success if ok else st.error)(msg)

# 6. MASTER HIGH-CONTRAST CSS STYLING
# ----------------------------------------------------
st.markdown(f"""
<style>
    html, body, #root, [data-testid="stAppViewContainer"], .main, .stApp {{
        background-color: #141414 !important;
        background: #141414 !important;
        max-width: 100vw !important;
        overflow-x: hidden !important;
        overscroll-behavior-y: contain !important;
    }}
    html, body, #root, .stApp,
    [data-testid="stAppViewContainer"],
    [data-testid="stAppViewBlockContainer"],
    .main, .block-container, iframe {{
        border: none !important;
        outline: none !important;
        box-shadow: none !important;
    }}

    /* Scale section headings below hero so H1 stays the clear boss */
    [data-testid="stMarkdownContainer"] h2,
    [data-testid="stMarkdownContainer"] h3 {{
        font-size: clamp(18px, 2.2vw, 22px) !important;
        line-height: 1.3 !important;
        margin-top: 1.2rem !important;
        margin-bottom: 0.6rem !important;
    }}

    /* Normalize card titles inside lower sections */
    [data-testid="stMarkdownContainer"] h4 {{
        font-size: 16.5px !important;
        line-height: 1.35 !important;
    }}

    /* Unify card spacing & prevent horizontal clipping on 3-column rows */
    [data-testid="stHorizontalBlock"] {{
        gap: 14px !important;
        max-width: 100% !important;
    }}

    p, span, label, .stMarkdown p, [data-testid="stMarkdownContainer"] p {{
        color: #f1f5f9 !important;
    }}

    [data-testid="stToolbar"],
    [data-testid="stDecoration"],
    #MainMenu,
    footer,
    div[class*="viewerBadge"] {{
        display: none !important;
        visibility: hidden !important;
    }}

    header[data-testid="stHeader"] {{
        background: transparent !important;
        z-index: 999995 !important;
    }}

    [data-testid="collapsedControl"],
    [data-testid="collapsedControl"] > button,
    [data-testid="stSidebarCollapseButton"],
    [data-testid="stSidebarCollapseButton"] > button,
    [data-testid="stSidebarCollapsedControl"],
    [data-testid="stSidebarCollapsedControl"] > button {{
        display: flex !important;
        align-items: center !important;
        justify-content: center !important;
        visibility: visible !important;
        opacity: 1 !important;
        pointer-events: auto !important;
        position: fixed !important;
        top: 12px !important;
        left: 12px !important;
        z-index: 999999 !important;
    }}

    [data-testid="collapsedControl"] > button,
    [data-testid="stSidebarCollapseButton"] > button,
    [data-testid="stSidebarCollapsedControl"] > button {{
        background: linear-gradient(135deg, #0284c7 0%, #4f46e5 100%) !important;
        border: 1.5px solid #7dd3fc !important;
        border-radius: 50% !important;
        width: 40px !important;
        height: 40px !important;
        min-width: 40px !important;
        min-height: 40px !important;
        box-shadow: 0 0 18px rgba(56, 189, 248, 0.7) !important;
    }}

    [data-testid="collapsedControl"] svg,
    [data-testid="stSidebarCollapseButton"] svg,
    [data-testid="stSidebarCollapsedControl"] svg {{
        fill: #ffffff !important;
        stroke: #ffffff !important;
        color: #ffffff !important;
        width: 20px !important;
        height: 20px !important;
    }}

    section[data-testid="stSidebar"] {{
        background-color: #0b1329 !important;
        background: linear-gradient(180deg, #091426 0%, #030a16 100%) !important;
        border-right: 2px solid #38bdf8 !important;
        box-shadow: 6px 0 25px rgba(0, 0, 0, 0.8) !important;
        position: relative !important;
        left: 0 !important;
        transform: translateX(0) !important;
        visibility: visible !important;
        opacity: 1 !important;
        z-index: 999990 !important;
    }}

    section[data-testid="stSidebar"][data-collapsed="false"] {{
        display: flex !important;
        visibility: visible !important;
        opacity: 1 !important;
        transform: translateX(0px) !important;
        z-index: 999990 !important;
    }}

    section[data-testid="stSidebar"] * {{
        color: #f1f5f9 !important;
    }}

    section[data-testid="stSidebar"] h2,
    section[data-testid="stSidebar"] h2 span {{
        color: #ffffff !important;
        font-weight: 700 !important;
    }}

    div[data-baseweb="select"] > div {{
        background-color: #1e293b !important;
        border: 1px solid #38bdf8 !important;
        color: #ffffff !important;
    }}

    ul[data-baseweb="menu"],
    ul[data-baseweb="menu"] li,
    ul[data-baseweb="menu"] li div,
    ul[data-baseweb="menu"] li span {{
        background-color: #ffffff !important;
        color: #0f172a !important;
        font-weight: 700 !important;
    }}

    ul[data-baseweb="menu"] li:hover,
    ul[data-baseweb="menu"] li[aria-selected="true"] {{
        background-color: #e0f2fe !important;
        color: #0284c7 !important;
    }}

    div[data-baseweb="input"] > div,
    input.st-bc,
    input[type="text"],
    input[type="number"] {{
        background-color: #0f172a !important;
        color: #ffffff !important;
        -webkit-text-fill-color: #ffffff !important;
        border: 1.5px solid #334155 !important;
        font-weight: 600 !important;
        border-radius: 10px !important;
        transition: border-color 0.15s ease, box-shadow 0.15s ease !important;
    }}

    div[data-baseweb="input"] > div:focus-within {{
        border-color: #38bdf8 !important;
        box-shadow: 0 0 0 3px rgba(56, 189, 248, 0.18) !important;
    }}

    input::placeholder {{
        color: #94a3b8 !important;
        -webkit-text-fill-color: #94a3b8 !important;
        opacity: 1 !important;
    }}

    div[data-testid="stNumberInput"] button {{
        background-color: #1e293b !important;
        color: #38bdf8 !important;
        border: 1px solid #334155 !important;
    }}

    [data-testid="stExpander"] {{
        background: rgba(30, 41, 59, 0.72) !important;
        border: 1px solid rgba(56, 189, 248, 0.28) !important;
        border-radius: 12px !important;
    }}

    [data-testid="stExpander"] summary {{
        background: #1e293b !important;
        border-radius: 12px 12px 0 0 !important;
    }}

    [data-testid="stExpander"] summary * {{
        color: #ffffff !important;
        font-weight: 700 !important;
        font-size: 15px !important;
    }}

    [data-testid="stExpander"] summary svg {{
        fill: #38bdf8 !important;
    }}

    h1, h2, h3, h4, h5, h6 {{
        color: #ffffff !important;
        font-weight: 700 !important;
    }}

    div[data-testid="stFormSubmitButton"] button,
    .stButton button,
    button[kind="primaryFormSubmit"] {{
        background: linear-gradient(135deg, #0284c7 0%, #06b6d4 100%) !important;
        color: #ffffff !important;
        font-weight: 700 !important;
        border: 1px solid rgba(125, 211, 252, 0.55) !important;
        border-radius: 12px !important;
        padding: 9px 18px !important;
        box-shadow: 0 0 18px rgba(6, 182, 212, 0.35) !important;
        transition: transform 0.16s ease, box-shadow 0.16s ease, filter 0.16s ease !important;
        width: 100% !important;
    }}

    button[kind="primary"] {{
        background: #E50914 !important;
        color: #FFFFFF !important;
        border: none !important;
        border-radius: 6px !important;
        font-weight: 700 !important;
        font-size: 0.95rem !important;
        letter-spacing: 0.02em !important;
        padding: 0.62rem 1.35rem !important;
        box-shadow: 0 4px 16px rgba(229, 9, 20, 0.35) !important;
        transition: background 0.15s ease, transform 0.15s ease, box-shadow 0.15s ease !important;
    }}

    button[kind="primary"]:hover {{
        background: #F40612 !important;
        transform: translateY(-1px) !important;
        box-shadow: 0 8px 24px rgba(229, 9, 20, 0.5) !important;
    }}

    button[kind="secondary"] {{
        background: rgba(109, 109, 110, 0.38) !important;
        color: #FFFFFF !important;
        border: 1px solid rgba(255, 255, 255, 0.18) !important;
        border-radius: 6px !important;
        font-weight: 600 !important;
        font-size: 0.92rem !important;
        padding: 0.6rem 1.25rem !important;
        backdrop-filter: blur(8px) !important;
        box-shadow: none !important;
        transition: background 0.15s ease, transform 0.15s ease !important;
    }}

    button[kind="secondary"]:hover {{
        background: rgba(109, 109, 110, 0.62) !important;
        border-color: rgba(255, 255, 255, 0.35) !important;
        color: #FFFFFF !important;
        transform: translateY(-1px) !important;
    }}

    .st-key-gen_premium_link button {{
        position: fixed !important;
        right: 22px !important;
        bottom: 22px !important;
        z-index: 999 !important;
        width: auto !important;
        min-width: unset !important;
        padding: 8px 14px !important;
        font-size: 0.8rem !important;
        font-weight: 700 !important;
        border-radius: 999px !important;
        background: linear-gradient(135deg, #0891b2 0%, #059669 100%) !important;
        color: #f8fafc !important;
        border: 1px solid rgba(110, 231, 183, 0.55) !important;
        box-shadow: 0 0 16px rgba(16, 185, 129, 0.35), 0 4px 14px rgba(2, 6, 23, 0.55) !important;
        transition: transform 0.16s ease, box-shadow 0.16s ease, filter 0.16s ease !important;
    }}

    .st-key-gen_premium_link button:hover {{
        transform: translateY(-2px) scale(1.02) !important;
        filter: brightness(1.08) !important;
        box-shadow: 0 0 22px rgba(56, 189, 248, 0.55), 0 8px 20px rgba(2, 6, 23, 0.65) !important;
    }}

    div[data-testid="stMetric"] {{
        background: linear-gradient(180deg, rgba(15, 23, 42, 0.92) 0%, rgba(15, 23, 42, 0.72) 100%) !important;
        border: 1px solid rgba(56, 189, 248, 0.28) !important;
        border-top: 3px solid #38bdf8 !important;
        border-radius: 14px !important;
        padding: 16px 20px !important;
        box-shadow: 0 8px 24px rgba(2, 6, 23, 0.45) !important;
    }}

    div[data-testid="column"]:nth-of-type(2) div[data-testid="stMetric"] {{
        border-top-color: #818cf8 !important;
        border-color: rgba(129, 140, 248, 0.28) !important;
    }}

    div[data-testid="column"]:nth-of-type(3) div[data-testid="stMetric"] {{
        border-top-color: #10b981 !important;
        border-color: rgba(16, 185, 129, 0.28) !important;
    }}

    [data-testid="stMetricValue"] {{
        font-size: 26px !important;
        font-weight: 800;
        color: #22d3ee !important;
    }}

    [data-testid="stMetricLabel"] {{
        color: #cbd5e1 !important;
        font-weight: 600 !important;
    }}

    button[data-baseweb="tab"] {{
        color: #94a3b8 !important;
        font-weight: 600 !important;
        font-size: 15px !important;
    }}

    button[data-baseweb="tab"][aria-selected="true"] {{
        color: #38bdf8 !important;
        font-weight: 700 !important;
    }}

    .glass-card {{
        background: rgba(30, 41, 59, 0.65);
        backdrop-filter: blur(12px);
        -webkit-backdrop-filter: blur(12px);
        border: 1px solid rgba(56, 189, 248, 0.28);
        border-radius: 18px;
        padding: 18px;
        margin-bottom: 14px;
    }}

    .portal-btn {{
        display: inline-block;
        background: linear-gradient(135deg, #0284c7 0%, #06b6d4 100%);
        color: #ffffff !important;
        font-size: 13px;
        font-weight: 700;
        padding: 10px 22px;
        border-radius: 12px;
        text-decoration: none;
        box-shadow: 0 0 16px rgba(6, 182, 212, 0.35);
    }}

    [data-testid="stAlert"],
    [data-testid="stNotification"],
    div[data-baseweb="notification"],
    div[role="alert"] {{
        background-color: #1e293b !important;
        background: #1e293b !important;
        border: 1px solid rgba(56, 189, 248, 0.45) !important;
        border-radius: 12px !important;
        color: #f8fafc !important;
    }}

    [data-testid="stAlert"] *,
    [data-testid="stNotification"] *,
    div[data-baseweb="notification"] *,
    div[role="alert"] * {{
        color: #f8fafc !important;
        -webkit-text-fill-color: #f8fafc !important;
    }}

    div[data-testid="stToast"] {{
        background-color: #1e293b !important;
        border: 1.5px solid #38bdf8 !important;
        box-shadow: 0 4px 20px rgba(0, 0, 0, 0.5) !important;
    }}

    div[data-testid="stToast"] * {{
        color: #ffffff !important;
        opacity: 1 !important;
    }}

    input[type="password"],
    input[type="date"] {{
        background-color: #0f172a !important;
        color: #ffffff !important;
        -webkit-text-fill-color: #ffffff !important;
        border: 1.5px solid #334155 !important;
        font-weight: 600 !important;
        color-scheme: dark;
    }}

    input[type="date"]::-webkit-calendar-picker-indicator {{
        filter: invert(1);
        opacity: 0.8;
    }}

    .stButton button:active,
    div[data-testid="stFormSubmitButton"] button:active {{
        transform: scale(0.97) !important;
        opacity: 0.85 !important;
        transition: transform 0.05s ease, opacity 0.05s ease !important;
    }}

    .login-guide-box {{
        background: rgba(56, 189, 248, 0.08);
        border: 1.5px solid #38bdf8;
        border-radius: 12px;
        padding: 14px 18px;
        margin-bottom: 16px;
    }}

    .login-guide-box.signup {{
        background: rgba(74, 222, 128, 0.08);
        border-color: #4ade80;
    }}

    /* Visible progress bar while the app is working, so clicks never feel dead */
    .stApp[data-test-script-state="running"]::before {{
        content: "";
        position: fixed;
        top: 0; left: 0;
        width: 100%; height: 4px;
        background: linear-gradient(90deg, #38bdf8, #6366f1, #22d3ee, #38bdf8);
        background-size: 300% 100%;
        animation: ms-progress 1s linear infinite;
        z-index: 1000000;
    }}
    @keyframes ms-progress {{
        0% {{ background-position: 300% 0; }}
        100% {{ background-position: 0 0; }}
    }}
    .stApp[data-test-script-state="running"] button {{ cursor: progress !important; }}
    [data-testid="stStatusWidget"] {{
        background: rgba(15, 23, 42, 0.92) !important;
        border: 1px solid #38bdf8 !important;
        border-radius: 999px !important;
        padding: 2px 10px !important;
        z-index: 1000001 !important;
    }}
    [data-testid="stStatusWidget"] * {{ color: #f8fafc !important; }}

    .block-container {{
        padding-top: 1.25rem !important;
        padding-bottom: 3rem !important;
        padding-left: 1rem !important;
        padding-right: 1rem !important;
    }}

    @media (max-width: 768px) {{
        section[data-testid="stSidebar"][data-collapsed="true"] {{
            display: none !important;
            visibility: hidden !important;
            width: 0 !important;
            min-width: 0 !important;
            max-width: 0 !important;
            transform: translateX(-100%) !important;
            pointer-events: none !important;
        }}
        section[data-testid="stSidebar"][data-collapsed="false"] {{
            display: flex !important;
            visibility: visible !important;
            opacity: 1 !important;
            position: fixed !important;
            top: 0 !important;
            left: 0 !important;
            height: 100vh !important;
            width: 82vw !important;
            max-width: 320px !important;
            transform: translateX(0px) !important;
            z-index: 999990 !important;
        }}
        .st-key-gen_premium_link button {{
        position: static !important;
        right: auto !important;
        bottom: auto !important;
        width: 100% !important;
        border-radius: 12px !important;
        margin-top: 8px !important;
    }}
    }}
</style>
""", unsafe_allow_html=True)
if st.session_state.get("lang") == "ar":
    st.markdown(
        """<style>
        [data-testid="stAppViewContainer"], section[data-testid="stSidebar"] { direction: rtl; text-align: right; }
        [data-testid="stDataFrame"], [data-testid="stCodeBlock"] { direction: ltr; }
        </style>""",
        unsafe_allow_html=True,
    )
# ----------------------------------------------------
# 7. SHARED HELPERS
# ----------------------------------------------------
def go_to(view: str):
    st.session_state.active_view = view

def render_header(title: str, subtitle: str, size: int = 48):
    components.html(
        """
        <script>
        (function() {
            const doc = window.parent.document;
            let btn = doc.getElementById('ms-reopen-sidebar-btn');
            if (!btn) {
                btn = doc.createElement('button');
                btn.id = 'ms-reopen-sidebar-btn';
                btn.type = 'button';
                btn.title = 'Open Sidebar';
                btn.innerHTML = '&#9776;';
                btn.style.cssText = [
                    'position: fixed',
                    'top: 12px',
                    'left: 12px',
                    'width: 40px',
                    'height: 40px',
                    'border-radius: 50%',
                    'border: 1.5px solid #7dd3fc',
                    'background: linear-gradient(135deg, #0284c7 0%, #4f46e5 100%)',
                    'color: #ffffff',
                    'font-size: 18px',
                    'font-weight: 700',
                    'cursor: pointer',
                    'z-index: 999999',
                    'display: flex',
                    'align-items: center',
                    'justify-content: center',
                    'box-shadow: 0 0 18px rgba(56, 189, 248, 0.7)'
                ].join(';');
                btn.addEventListener('click', function() {
                    const nativeBtn = doc.querySelector(
                        '[data-testid="stSidebarCollapsedControl"] button, [data-testid="collapsedControl"] button, button[aria-label*="sidebar" i]'
                    );
                    if (nativeBtn) {
                        nativeBtn.click();
                    }
                    const sb = doc.querySelector('section[data-testid="stSidebar"]');
                    if (sb) {
                        sb.setAttribute('data-collapsed', 'false');
                        sb.style.display = 'flex';
                        sb.style.visibility = 'visible';
                        sb.style.opacity = '1';
                        sb.style.transform = 'translateX(0px)';
                        sb.style.marginLeft = '0px';
                    }
                });
                doc.body.appendChild(btn);
            }
            const sb = doc.querySelector('section[data-testid="stSidebar"]');
            const isCollapsed = !sb || sb.getAttribute('data-collapsed') === 'true' || getComputedStyle(sb).display === 'none';
            btn.style.display = isCollapsed ? 'flex' : 'none';
        })();
        </script>
        """,
        height=0,
    )
    st.markdown(f"""
    <div style="display: flex; align-items: center; gap: 14px; margin-bottom: 14px; background: rgba(30, 41, 59, 0.7); padding: 12px 16px; border-radius: 14px; border: 1px solid rgba(56, 189, 248, 0.3);">
        {logo_img_tag(size)}
        <div>
            <h2 style="margin: 0; font-size: 20px; font-weight: 700; color: #ffffff;">{esc(title)}</h2>
            <p style="margin: 0; color: #38bdf8; font-size: 13px; font-weight: 500;">{esc(subtitle)}</p>
        </div>
    </div>
    """, unsafe_allow_html=True)
def render_admin_quick_nav(current: str):
    if st.session_state.get("logged_in_role") != "Admin" or st.session_state.get("is_super_admin"):
        return
    labels = {
        "Admin": "⬅ Return to Admin Console",
        "Teacher": "🧑‍🏫 Open Teacher Desk",
        "Parent": "👨‍👩‍👧 Open Parent Portal",
    }
    others = [(key, label) for key, label in labels.items() if key != current]
    cols = st.columns(len(others))
    for col, (target, label) in zip(cols, others):
        with col:
            if st.button(label, use_container_width=True, key=f"nav_{current}_to_{target}"):
                st.toast(f"Opening {target} desk…", icon="🔄")
                go_to(target)
                st.rerun()
    st.write("---")

def logout_button(key: str):
    st.write("---")
    if st.button(t("logout"), use_container_width=True, key=key):
        st.toast("Logging out…", icon="👋")
        st.session_state.clear()
        st.rerun()

def render_plan_banner(institute_id: int):
    plan = st.session_state.get("institute_plan", "Free")
    if plan == "Premium":
        return
    limit = st.session_state.get("student_limit", FREE_STUDENT_LIMIT)
    used = count_students(conn, institute_id)
    st.markdown(f"""
    <div style="background: rgba(56, 189, 248, 0.1); border: 1px solid #38bdf8; border-radius: 12px; padding: 14px 18px; margin-bottom: 18px;">
        <strong style="color: #38bdf8;">Free Plan</strong>
        <span style="color: #e2e8f0;"> — {used}/{limit} students used.</span>
        <span style="color: #94a3b8;"> Need more? Pay the platform owner directly (UPI/bank transfer) and ask to be upgraded to Premium — it's a manual flip on their end, usually same-day.</span>
    </div>
    """, unsafe_allow_html=True)

def render_premium_upgrade_widget(institute_id: int, institute_name: str, admin_email: str):
    plan = st.session_state.get("institute_plan", "Free")
    if plan == "Premium":
        return
    offer = premium_offer(conn, institute_id)
    if not offer:
        return
    provider, offer_cur, offer_amount = offer
    offer_text = fmt_money(offer_amount, CURRENCY_SYMBOLS.get(offer_cur, offer_cur + " "))

    st.markdown(f"#### 💳 Upgrade to Premium — pay online ({offer_text})")
    st.caption("Unlocks unlimited students immediately once your payment clears.")

    pending = conn.execute(
        "SELECT * FROM premium_payment_links WHERE institute_id=? AND status='created' ORDER BY created_at DESC LIMIT 1",
        (institute_id,),
    ).fetchone()
    pending = dict(pending) if pending else None

    if not pending:
        if st.button("💳 Generate Payment Link", type="primary", use_container_width=True, key="gen_premium_link"):
            try:
                st.toast("Creating payment link…", icon="⏳")
                with st.spinner("Creating payment link…"):
                    get_or_create_premium_payment_link(conn, institute_id, institute_name, admin_email, force_new=False)
                st.rerun()
            except RuntimeError as e:
                st.error(str(e))
    else:
        col1, col2 = st.columns(2)
        with col1:
            if st.button("🔄 Get New Payment Link", use_container_width=True, key="gen_premium_link"):
                try:
                    st.toast("Creating payment link…", icon="⏳")
                    with st.spinner("Creating payment link…"):
                        get_or_create_premium_payment_link(conn, institute_id, institute_name, admin_email, force_new=True)
                    st.rerun()
                except RuntimeError as e:
                    st.error(str(e))
        with col2:
            if st.button("✅ I've Paid — Check Status", use_container_width=True, key="check_premium_link"):
                try:
                    st.toast("Checking payment status…", icon="⏳")
                    with st.spinner("Checking payment status…"):
                        status = refresh_premium_payment_link_status(conn, institute_id, pending["link_id"], admin_email)
                    if status == "paid":
                        st.success("Payment confirmed! You're now on Premium.")
                        st.rerun()
                    else:
                        st.info(f"Not received yet (status: {status}). Complete the payment, then check again.")
                except RuntimeError as e:
                    st.error(str(e))

    if pending:
        p_cur = pending.get("currency") or "INR"
        p_text = fmt_money(pending["amount"], CURRENCY_SYMBOLS.get(p_cur, p_cur + " "))
        st.markdown(f"[👉 Click here to pay {p_text}]({pending['short_url']})")
        if p_cur != offer_cur or float(pending["amount"] or 0) != float(offer_amount):
            st.caption(
                f"⚠️ This link was created at an older price ({p_text}). "
                f"The current price is {offer_text} — click '🔄 Get New Payment Link' above for a link at the new price."
            )

    st.write("---")

def refresh_institute_session(institute_id: int):
    if not institute_id:
        return
    inst = get_institute(conn, institute_id)
    if inst:
        st.session_state.institute_name = inst["name"]
        st.session_state.institute_plan = inst["plan"]
        st.session_state.student_limit = inst["student_limit"]

def render_csv_import_widget(institute_id: int, key_prefix: str):
    st.caption("CSV columns: **name** (required), grade, subject, fee, parent_email (all optional).")
    uploaded = st.file_uploader("Choose a CSV file", type=["csv"], key=f"{key_prefix}_csv_uploader")
    if not uploaded:
        return

    try:
        text = uploaded.getvalue().decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text))
        parsed_rows = []
        for raw_row in reader:
            norm_row = {(k or "").strip().lower(): v for k, v in raw_row.items()}
            parsed_rows.append(norm_row)
    except Exception as e:
        st.error(f"Couldn't read that CSV: {e}")
        return

    valid_rows = [r for r in parsed_rows if (r.get("name") or "").strip()]
    skipped = len(parsed_rows) - len(valid_rows)

    if not valid_rows:
        st.warning("No valid rows found — make sure the CSV has a 'name' column.")
        return

    st.write(f"Found **{len(valid_rows)}** student(s) to import" + (f" ({skipped} row(s) skipped — missing name)" if skipped else "") + ":")
    st.dataframe(valid_rows[:20], use_container_width=True, hide_index=True)
    if len(valid_rows) > 20:
        st.caption(f"…and {len(valid_rows) - 20} more.")

    plan = st.session_state.get("institute_plan", "Free")
    if plan != "Premium":
        limit = st.session_state.get("student_limit", FREE_STUDENT_LIMIT)
        current = count_students(conn, institute_id)
        if current + len(valid_rows) > limit:
            st.error(
                f"This import would bring you to {current + len(valid_rows)} students, "
                f"over the Free plan limit of {limit}. Ask the platform owner to upgrade to Premium first, "
                f"or trim the CSV."
            )
            return

    if st.button(f"✅ Import {len(valid_rows)} Student(s)", use_container_width=True, key=f"{key_prefix}_confirm_import"):
        st.toast(f"Importing {len(valid_rows)} student(s)…", icon="⏳")
        with st.spinner(f"Importing {len(valid_rows)} student(s)…"):
            inserted = bulk_add_students(conn, institute_id, valid_rows)
            log_audit_event(conn, st.session_state.get("user_email", ""), "bulk_import", f"Imported {inserted} students via CSV", institute_id)
        st.success(f"Imported {inserted} student(s) successfully!")
        st.rerun()

def show_landing_page():
    # Top Nav Bar
    nav_col1, nav_col2 = st.columns([5.2, 1.3])
    with nav_col1:
        st.markdown(f"""
        <div style="display: flex; align-items: center; gap: 12px;">
            {logo_img_tag(42)}
            <div>
                <strong style="font-size: 18px; color: #ffffff;">MathScience Tuition Manager</strong><br>
                <span style="font-size: 12px; color: #b3b3b3;">All-in-One Coaching &amp; Academy OS</span>
            </div>
        </div>
        """, unsafe_allow_html=True)
    with nav_col2:
        if st.button(t("btn_login_register"), use_container_width=True, key="hero_top_login"):
            st.session_state.show_auth_portal = True
            st.rerun()

    st.write("")

    _sp, _sel_lang, _sel_cur = st.columns([3, 2, 2])
    with _sel_lang:
        render_language_selector("landing_lang")
    with _sel_cur:
        _price_labels = [lbl for lbl, (code, _s) in CURRENCY_OPTIONS.items() if code in PREMIUM_PRICES]
        _pick = st.selectbox("Prices in", _price_labels, key="landing_currency_label", label_visibility="collapsed")
    landing_code, landing_sym = CURRENCY_OPTIONS[_pick]
    landing_price = PREMIUM_PRICES.get(landing_code, PREMIUM_PRICES["USD"])

    # Hero Banner (Responsive for Mobile & Desktop)
    st.markdown(f"""
    <div style="background: radial-gradient(circle at 50% 0%, rgba(229, 9, 20, 0.18) 0%, rgba(24, 24, 24, 0.96) 62%), #181818;
                border: 1px solid rgba(255, 255, 255, 0.1);
                border-top: 2px solid #E50914;
                border-radius: 14px;
                padding: clamp(22px, 4vw, 36px) clamp(16px, 3vw, 24px);
                text-align: center;
                margin: 8px 0 12px 0;
                box-shadow: 0 20px 50px rgba(0, 0, 0, 0.55);">
        <span style="display: inline-block; background: rgba(229, 9, 20, 0.16); color: #f87171; border: 1px solid rgba(229, 9, 20, 0.35); padding: 4px 12px; border-radius: 20px; font-size: clamp(10px, 2.5vw, 11.5px); font-weight: 700; letter-spacing: 0.05em;">
            {t('hero_badge')}
        </span>
        <h1 style="font-size: clamp(22px, 5vw, 34px); margin: 14px auto 10px auto; max-width: 680px; color: #ffffff; line-height: 1.22; font-weight: 800; letter-spacing: -0.01em;">
            {t('hero_title')}
        </h1>
        <p style="color: #d4d4d8; font-size: clamp(13.5px, 3.5vw, 15.5px); max-width: 600px; margin: 0 auto 20px auto; line-height: 1.55;">
            {t('hero_sub')}
        </p>
        <div style="display: flex; justify-content: space-around; align-items: center; gap: 12px; padding-top: 14px; border-top: 1px solid rgba(255, 255, 255, 0.08); max-width: 560px; margin: 0 auto;">
            <div style="min-width: 0;">
                <div style="font-size: clamp(14px, 3.8vw, 18px); font-weight: 800; color: #ffffff; white-space: nowrap;">{landing_sym}0 Free</div>
                <div style="font-size: clamp(10.5px, 2.7vw, 12px); color: #a1a1aa;">Up to {FREE_STUDENT_LIMIT} Students</div>
            </div>
            <div style="min-width: 0;">
                <div style="font-size: clamp(14px, 3.8vw, 18px); font-weight: 800; color: #ffffff; white-space: nowrap;">60 Secs</div>
                <div style="font-size: clamp(10.5px, 2.7vw, 12px); color: #a1a1aa;">Quick Setup</div>
            </div>
            <div style="min-width: 0;">
                <div style="font-size: clamp(14px, 3.8vw, 18px); font-weight: 800; color: #ffffff; white-space: nowrap;">3 Portals</div>
                <div style="font-size: clamp(10.5px, 2.7vw, 12px); color: #a1a1aa;">Admin • Teacher • Parent</div>
            </div>
        </div>
    </div>
    """, unsafe_allow_html=True)
    cta1, cta2, cta3 = st.columns([1, 2, 1])
    with cta2:
        b1, b2, b3 = st.columns(3)
        with b1:
            if st.button(t("cta_start", n=FREE_STUDENT_LIMIT), type="primary", use_container_width=True, key="hero_cta_signup"):
                st.session_state.show_auth_portal = True
                st.rerun()
        with b2:
            if st.button(t("cta_login"), use_container_width=True, key="hero_cta_login"):
                st.session_state.show_auth_portal = True
                st.rerun()
        with b3:
            if st.button(t("cta_demo"), use_container_width=True, key="hero_cta_demo"):
                conn = get_connection()
                demo_inst_id = seed_demo_institute(conn)
                st.session_state.demo_mode = True
                st.session_state.logged_in = True
                st.session_state.institute_id = demo_inst_id
                st.session_state.logged_in_role = "Admin"
                st.session_state.user_role = "Admin"
                st.session_state.active_view = "Admin"
                st.session_state.is_super_admin = False
                st.session_state.user_email = "demo@mathscience.in"
                st.session_state.show_auth_portal = False
                st.rerun()
    st.write("---")

    # Three Role Pillars
    st.subheader(t("sec_features"))
    f1, f2, f3 = st.columns(3)
    with f1:
        st.markdown("""
        <div class="glass-card">
            <h4 style="color: #38bdf8; margin-top: 0;">🛠️ Admin Master Console</h4>
            <p style="font-size: 13px; color: #cbd5e1; line-height: 1.5;">
                Track expected vs. collected revenue, bulk import students via CSV, and create separate logins for your staff and parents.
            </p>
        </div>
        """, unsafe_allow_html=True)
    with f2:
        st.markdown("""
        <div class="glass-card">
            <h4 style="color: #38bdf8; margin-top: 0;">🧑‍🏫 Teacher Desk</h4>
            <p style="font-size: 13px; color: #cbd5e1; line-height: 1.5;">
                Create batches, mark daily attendance in seconds, update monthly fee statuses, and broadcast class-specific announcements.
            </p>
        </div>
        """, unsafe_allow_html=True)
    with f3:
        st.markdown("""
        <div class="glass-card">
            <h4 style="color: #38bdf8; margin-top: 0;">👨‍👩‍👧 Private Parent Portal</h4>
            <p style="font-size: 13px; color: #cbd5e1; line-height: 1.5;">
                Parents log in to view only their own child's attendance percentage, fee receipts, and upcoming exam notices.
            </p>
        </div>
        """, unsafe_allow_html=True)

    st.write("---")

    # Simple Pricing
    st.subheader(t("sec_pricing"))
    p1, p2 = st.columns(2)
    with p1:
        st.markdown(f"""
        <div class="glass-card">
            <h3 style="margin-top: 0; color: #ffffff;">Free Starter</h3>
            <p style="font-size: 24px; font-weight: 800; color: #38bdf8; margin: 6px 0;">{landing_sym}0 <span style="font-size: 13px; color: #94a3b8;">/ forever</span></p>
            <ul style="color: #cbd5e1; font-size: 13px; line-height: 1.8; padding-left: 18px;">
                <li>Up to <strong>{FREE_STUDENT_LIMIT} students</strong></li>
                <li>Unlimited batches, attendance & fee tracking</li>
                <li>Dedicated Teacher & Parent logins</li>
                <li>CSV roster & ledger exports</li>
            </ul>
        </div>
        """, unsafe_allow_html=True)
    with p2:
        st.markdown(f"""
        <div class="glass-card" style="border-color: #4ade80;">
            <h3 style="margin-top: 0; color: #4ade80;">Premium Academy</h3>
            <p style="font-size: 24px; font-weight: 800; color: #4ade80; margin: 6px 0;">{fmt_money(landing_price, landing_sym)} <span style="font-size: 13px; color: #94a3b8;">/ upgrade</span></p>
            <ul style="color: #cbd5e1; font-size: 13px; line-height: 1.8; padding-left: 18px;">
                <li><strong>Unlimited students</strong> across all batches</li>
                <li>Everything in Free Starter</li>
                <li>Instant online activation</li>
                <li>Priority platform support</li>
            </ul>
        </div>
        """, unsafe_allow_html=True)
        st.write("---")

    # Frequently Asked Questions
    st.subheader(t("sec_faq"))
    with st.expander("Can I really start for free with no upfront payment?"):
        st.write(
            f"Yes. The Free Starter tier supports up to {FREE_STUDENT_LIMIT} students so you can "
            "set up batches, test attendance and fee tracking, and invite staff or parents before upgrading."
        )
    with st.expander("How do Teachers and Parents get access to their portals?"):
        st.write(
            "After registering your academy as Admin, you create accounts for your teachers and link "
            "parent email addresses to student records. Teachers and parents then log in using those credentials."
        )
    with st.expander("Is each coaching institute's data kept separate and secure?"):
        st.write(
            "Yes. Every academy operates under its own isolated workspace so student records, attendance, "
            "and fee logs stay private to that institute, with CSV export options available anytime."
        )
    with st.expander("How do I upgrade from Free to Premium?"):
        st.write(
            f"Once you reach the {FREE_STUDENT_LIMIT}-student cap—or whenever you're ready for unlimited "
            f"students—you can upgrade directly from your academy dashboard ({fmt_money(landing_price, landing_sym)})."
        )

    st.write("---")

    render_legal_buttons("landing")

    # Footer
    st.markdown("""
    <div style="text-align: center; color: #94a3b8; font-size: 13px; padding: 8px 0 20px 0;">
        <strong>MathScience Tuition Manager</strong> · Powered by
        <a href="https://mathscience.in" target="_blank" style="color: #38bdf8; text-decoration: none;">mathscience.in</a><br>
        <span style="font-size: 12px;">Need help setting up your coaching center? Reach out via your academy support channel.</span>
    </div>
    """, unsafe_allow_html=True)            

# 8. VIEW: LOGIN / SIGNUP  (rewritten for clarity — see change note below)
# ----------------------------------------------------
def show_login():
    st.markdown(f"""
    <div style="display: flex; align-items: center; gap: 14px; margin-bottom: 20px;">
        {logo_img_tag()}
        <div>
            <h2 style="margin: 0; font-size: 22px; color: #ffffff;">Tuition Academy Platform</h2>
            <p style="margin: 0; color: #94a3b8; font-size: 13px;">Secure Portal Authentication</p>
        </div>
    </div>
    """, unsafe_allow_html=True)

    render_language_selector("login_lang")
    render_legal_buttons("login")
    tab_login, tab_signup = st.tabs([t("tab_login"), t("tab_register")])

    with tab_login:
        st.caption("Teachers & Parents: use the email and password given to you by your academy admin.")

        with st.form("login_form"):
            email_input = st.text_input(t("email"), placeholder="name@academy.com")
            password_input = st.text_input(t("password"), type="password", placeholder="••••••••")
            totp_input = st.text_input("Two-factor code", max_chars=6, key="login_totp", help="Only needed if you turned on 2FA.")
            submit_btn = st.form_submit_button(t("login"), use_container_width=True)

            if submit_btn:
                clean_email = email_input.strip().lower()
                is_locked, seconds_left = check_login_lock(conn, clean_email)
                if is_locked:
                    minutes_left = max(1, seconds_left // 60)
                    st.error(f"Too many failed attempts for this account. Try again in about {minutes_left} minute(s).")
                else:
                    st.toast("Checking credentials…", icon="⏳")
                    with st.spinner("Checking credentials…"):
                        result = authenticate(conn, clean_email, password_input)
                    if result and result.get("totp_secret") and not verify_totp(result["totp_secret"], totp_input):
                        record_failed_login(conn, clean_email)
                        st.error("Two-factor code missing or incorrect.")
                    elif result:
                        clear_failed_login(conn, clean_email)
                        st.session_state.demo_mode = False
                        st.session_state.logged_in = True
                        st.session_state.logged_in_role = result["role"]
                        st.session_state.user_email = clean_email
                        st.session_state.is_super_admin = result["is_super_admin"]
                        st.session_state.institute_id = result["institute_id"]

                        if result["institute_id"]:
                            inst = get_institute(conn, result["institute_id"])
                            if inst:
                                st.session_state.institute_name = inst["name"]
                                st.session_state.institute_plan = inst["plan"]
                                st.session_state.student_limit = inst["student_limit"]

                        st.session_state.active_view = "SuperAdmin" if result["is_super_admin"] else result["role"]
                        st.rerun()
                    else:
                        record_failed_login(conn, clean_email)
                        st.error("Invalid email or password. Teachers & Parents: please check with your academy admin.")

        render_forgot_password_ui()

    with tab_signup:
        st.caption(
            "For academy owners: register your tuition center and become its Admin. "
            "Teachers & Parents do not register here — your admin creates your login."
        )
        st.caption(f"Free plan includes up to {FREE_STUDENT_LIMIT} students, no credit card needed.")

        if "signup_captcha_a" not in st.session_state:
            st.session_state.signup_captcha_a = secrets.randbelow(9) + 1
            st.session_state.signup_captcha_b = secrets.randbelow(9) + 1

        with st.form("signup_form", clear_on_submit=True):
            s_institute = st.text_input(t("academy_name"), placeholder="e.g., Bright Minds Tuition")
            s_email = st.text_input("Your Email (this will be your Admin login)", placeholder="owner@myacademy.com")
            s_pass = st.text_input(t("create_password"), type="password", help=f"At least {MIN_PASSWORD_LENGTH} characters.")
            s_currency_label = st.selectbox("Currency", list(CURRENCY_OPTIONS.keys()), key="signup_currency")
            s_timezone = st.selectbox("Timezone", TIMEZONE_OPTIONS, key="signup_timezone")
            s_consent = st.checkbox(
                "I agree to the Terms of Service and Privacy Policy, and confirm I am authorised to store my students' and parents' details (including children's data, with guardian consent where required).",
                key="signup_consent",
            )
            s_honeypot = st.text_input(
                "Leave this field empty",
                key="signup_honeypot",
                help="Spam protection — please leave this blank."
            )
            captcha_answer = st.number_input(
                f"Quick check — what is {st.session_state.signup_captcha_a} + {st.session_state.signup_captcha_b}?",
                step=1, value=0, key="signup_captcha_answer"
            )

            if st.form_submit_button(t("register"), use_container_width=True):
                clean_s_email = s_email.strip().lower()
                correct_answer = st.session_state.signup_captcha_a + st.session_state.signup_captcha_b

                if s_honeypot.strip():
                    st.error("Something went wrong. Please try again.")
                elif captcha_answer != correct_answer:
                    st.warning("That answer isn't quite right — please try the math check again.")
                    st.session_state.signup_captcha_a = secrets.randbelow(9) + 1
                    st.session_state.signup_captcha_b = secrets.randbelow(9) + 1
                elif not s_consent:
                    st.warning("Please accept the Terms and Privacy Policy to register (links are on the page above).")
                elif s_institute.strip() and clean_s_email and s_pass.strip():
                    if not is_valid_email(clean_s_email):
                        st.warning("Please enter a valid email address.")
                    elif not is_password_strong_enough(s_pass):
                        st.warning(f"Password should be at least {MIN_PASSWORD_LENGTH} characters.")
                    else:
                        allowed, rate_msg = check_signup_rate_limit(conn)
                        if not allowed:
                            st.error(rate_msg)
                        else:
                            try:
                                st.toast("Registering your academy…", icon="⏳")
                                with st.spinner("Registering your academy…"):
                                    create_institute_and_admin(
                                        conn, s_institute.strip(), clean_s_email, s_pass,
                                        currency_code=CURRENCY_OPTIONS[s_currency_label][0],
                                        currency_symbol=CURRENCY_OPTIONS[s_currency_label][1],
                                        timezone=s_timezone, consent=True,
                                    )
                                    record_signup_attempt(conn)
                                st.success(
                                    f"Registration successful! '{s_institute.strip()}' is live on the Free plan "
                                    f"(up to {FREE_STUDENT_LIMIT} students). Now open the Login tab and sign in."
                                )
                                st.session_state.signup_captcha_a = secrets.randbelow(9) + 1
                                st.session_state.signup_captcha_b = secrets.randbelow(9) + 1
                            except (ValueError, sqlite3.IntegrityError):
                                st.error("An account with that email already exists. Please use the Login tab instead.")
                else:
                    st.warning("Please fill in all fields.")
# ----------------------------------------------------

# ----------------------------------------------------
# 9. VIEW: TEACHER DASHBOARD
# ----------------------------------------------------
def show_teacher_dashboard():
    institute_id = st.session_state.get("institute_id")
    refresh_institute_session(institute_id)
    locale = get_institute_locale(conn, institute_id)
    render_admin_quick_nav("Teacher")
    render_header("Tuition Operations Console", "Teacher Desk • Operations Console")

    with st.expander("➕ Create New Classroom / Batch", expanded=False):
        with st.form("create_room_form", clear_on_submit=True):
            r_col1, r_col2 = st.columns(2)
            with r_col1:
                r_title = st.text_input("Grade / Class Level", placeholder="e.g., Class 11, Grade 8, AP Physics")
            with r_col2:
                r_subj = st.text_input("Subject", placeholder="e.g., Physics, Calculus, Chemistry")

            r_col3, r_col4 = st.columns(2)
            with r_col3:
                r_batch = st.text_input("Batch / Section", placeholder="e.g., Batch A, Room 102, Weekend")
            with r_col4:
                r_fee = st.number_input(f"Standard Monthly Fee ({locale['currency_symbol']})", min_value=0.0, value=2500.0, step=1.0, format="%g")

            if st.form_submit_button("Save Classroom", use_container_width=True):
                if r_title.strip() and r_subj.strip():
                    st.toast("Saving classroom…", icon="⏳")
                    with st.spinner("Saving classroom…"):
                        add_classroom(conn, institute_id, r_title.strip(), r_subj.strip(), r_batch.strip() or "Regular", r_fee)
                    st.success("Classroom created successfully!")
                    st.rerun()
                else:
                    st.warning("Please provide both a Class level and a Subject.")

    classrooms = list_classrooms(conn, institute_id)
    active_room = None
    if classrooms:
        room_labels = [f"{r['title']} — {r['subject']} ({r['section']})" for r in classrooms]
        selected_label = st.selectbox("Select Active Classroom to Manage:", room_labels, key="active_room_picker")
        active_room = classrooms[room_labels.index(selected_label)]

        st.markdown(f"""
        <div style="background-color: #1e293b; border: 1.5px solid #38bdf8; border-radius: 12px; padding: 12px 18px; margin: 10px 0 20px 0;">
            <div style="display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px;">
                <div>
                    <span style="color: #38bdf8; font-weight: 700; font-size: 14px; text-transform: uppercase; letter-spacing: 0.5px;">Active Class:</span>
                    <span style="color: #ffffff; font-weight: 700; font-size: 16px; margin-left: 6px;">{esc(active_room['title'])}</span>
                </div>
                <div style="color: #cbd5e1; font-size: 14px;">
                    Subject: <strong style="color: #38bdf8;">{esc(active_room['subject'])}</strong>
                    <span style="color: #64748b; margin: 0 6px;">•</span>
                    Batch: <strong style="color: #f1f5f9;">{esc(active_room['section'])}</strong>
                </div>
            </div>
        </div>
        """, unsafe_allow_html=True)
    tab_students, tab_attendance, tab_financial, tab_notices, tab_settings = st.tabs([
        t("tab_students"),
        t("tab_attendance"),
        t("tab_financial"),
        t("tab_notices"),
        t("tab_settings"),
    ])

    all_students = list_students(conn, institute_id)
    st.caption(f"Currency: **{locale['currency_code']} ({locale['currency_symbol']})** · Group Label: **{locale['group_label']}** · Timezone: **{locale['timezone']}**")
    
    with tab_students:
        st.subheader("Academy Student Roster")

        roster_search = st.text_input(
            " 🔍 Search roster", placeholder=f"Search by name, ID, {locale['group_label'].lower()}, subject, or parent email...",
            key="teacher_roster_search"
        )
        displayed_students = filter_students(all_students, roster_search)

        if all_students:
            if roster_search and not displayed_students:
                st.warning("No students match that search.")
            elif displayed_students:
                st.dataframe(displayed_students, use_container_width=True, hide_index=True)
                st.download_button(
                    "⬇️ Export Roster (CSV)", rows_to_csv_bytes(displayed_students),
                    file_name="roster.csv", mime="text/csv", key="teacher_export_roster"
                )
        else:
            st.info("No students added yet. Use the form below to register your first student.")

        with st.expander("➕ Add New Student to Roster", expanded=False):
            with st.form("new_student_form", clear_on_submit=True):
                stu_name = st.text_input("Full Name", placeholder="e.g., Aarav Sharma")

                default_grade = active_room["title"] if active_room else ""
                default_subject = active_room["subject"] if active_room else ""
                default_fee = float(active_room["fee"] or 0) if active_room else 2500.0

                stu_grade = st.text_input("Grade / Batch / Room", value=default_grade, placeholder="e.g., Class 11 Physics")
                stu_subject = st.text_input("Assigned Subject", value=default_subject, placeholder="e.g., Physics")
                stu_fee = st.number_input(f"Monthly Fee Amount ({locale['currency_symbol']})", min_value=0.0, value=default_fee, step=1.0, format="%g")
                stu_parent_email = st.text_input(
                    "Parent Email (optional)",
                    placeholder="parent@example.com",
                    help="Links this student to a parent account so only that family can see their fees, attendance and notices."
                )

                if st.form_submit_button("Save Student to Records", use_container_width=True):
                    if stu_name.strip():
                        allowed, limit_msg = can_add_student(conn, institute_id)
                        if not allowed:
                            st.error(limit_msg)
                        else:
                            st.toast("Saving student…", icon="⏳")
                            with st.spinner("Saving student…"):
                                add_student(
                                    conn,
                                    institute_id,
                                    stu_name.strip(),
                                    stu_grade.strip() or "General",
                                    stu_subject.strip() or "General",
                                    stu_fee,
                                    stu_parent_email.strip().lower() or None,
                                )
                            st.success(f"Added {stu_name.strip()} successfully!")
                            st.rerun()
                    else:
                        st.warning("Please enter student name.")

        with st.expander("📥 Bulk Import Students (CSV)", expanded=False):
            render_csv_import_widget(institute_id, key_prefix="teacher")

        with st.expander("🔗 Link / Update Parent Email", expanded=False):
            if all_students:
                link_options = [f"{s['name']} ({s['id']})" for s in all_students]
                link_choice = st.selectbox("Select Student", link_options, key="link_parent_select")
                chosen = all_students[link_options.index(link_choice)]
                st.caption(f"Currently linked to: **{chosen.get('parent_email') or 'no parent account'}**")
                new_parent_email = st.text_input(
                    "New Parent Email (leave blank to unlink)",
                    value=chosen.get("parent_email") or "",
                    key="new_parent_email_input"
                )
                if st.button("Update Link", use_container_width=True, key="update_parent_link_btn"):
                    st.toast("Updating…", icon="⏳")
                    with st.spinner("Updating…"):
                        update_student_parent_email(conn, institute_id, chosen["id"], new_parent_email.strip().lower() or None)
                    st.success("Parent link updated.")
                    st.rerun()
            else:
                st.write("No students available yet.")

        with st.expander("🗑️ Delete Student from Roster", expanded=False):
            if all_students:
                student_options = [f"{s['name']} ({s['id']})" for s in all_students]
                del_choice = st.selectbox("Select Student to Remove", student_options, key="del_stu_select")
                if st.button("Confirm Delete", type="primary", use_container_width=True, key="teacher_del_stu_btn"):
                    chosen_id = del_choice.split("(")[-1].replace(")", "").strip()
                    st.toast("Removing student…", icon="⏳")
                    with st.spinner("Removing student…"):
                        delete_student(conn, institute_id, chosen_id, actor_email=st.session_state.get("user_email", ""))
                    st.success("Student removed.")
                    st.rerun()
            else:
                st.write("No students available to remove.")
    
    with tab_attendance:
        st.subheader("Daily Attendance Register")
        selected_date = st.date_input(
            "Attendance Date",
            value=institute_today(locale["timezone"]),
            max_value=institute_today(locale["timezone"]),
            key="att_desk_date_picker",
            help="Pick a past date to correct or fill in attendance you missed logging that day."
            )
        today_str = selected_date.strftime("%Y-%m-%d")
        existing_for_date = attendance_for_date(conn, institute_id, today_str)
        st.caption(f"Logging Record for: **{today_str}**" + (" _(editing a saved record)_" if existing_for_date else ""))
    
        registered_rooms = sorted(list(set(s.get("grade", "").strip() for s in all_students if s.get("grade"))))
    
        if not registered_rooms:
            st.info("No student rooms registered yet. Add students under Student Management first.")
            active_roster = []
        else:
            selected_class = st.selectbox(
                "Select Class / Room to Mark",
                options=["All Classes"] + registered_rooms,
                index=0,
                key="att_desk_room_selector"
            )
            active_roster = all_students if selected_class == "All Classes" else \
                [s for s in all_students if s.get("grade") == selected_class]
    
        col_a, col_b = st.columns(2)
        with col_a:
            if st.button("✅ Mark All Present", use_container_width=True, key="mark_all_btn"):
                st.toast("Marking everyone present…", icon="✅")
                st.session_state.att_override = {"date": today_str, "value": True}
                st.session_state.att_mark_default = True
                st.session_state.att_batch_stamp = st.session_state.get("att_batch_stamp", 0) + 1
        with col_b:
            if st.button("⭕ Clear All", use_container_width=True, key="clear_all_btn"):
                st.toast("Clearing all…", icon="⭕")
                st.session_state.att_override = {"date": today_str, "value": False}
                st.session_state.att_mark_default = False
                st.session_state.att_batch_stamp = st.session_state.get("att_batch_stamp", 0) + 1
    
        if "att_mark_default" not in st.session_state:
            st.session_state.att_mark_default = True
        batch_stamp = st.session_state.get("att_batch_stamp", 0)
    
        attendance_status = {}
        st.write("---")
        with st.form(f"att_form_{today_str}_{batch_stamp}"):
            for s in active_roster:
                s_id = s["id"]
                default_checked = existing_for_date.get(s_id, None)
                override = st.session_state.get("att_override")
                if override and override.get("date") == today_str:
                    default_checked = override["value"]
                else:
                    default_checked = (default_checked == "Present") if default_checked is not None else st.session_state.att_mark_default
                attendance_status[s_id] = st.checkbox(
                    f"{s['name']} — {s['grade']} ({s.get('subject', 'General')})",
                    value=default_checked,
                    key=f"att_check_{s_id}_{today_str}_{batch_stamp}"
                )
            att_submitted = st.form_submit_button("Submit Attendance Register", use_container_width=True)

        if att_submitted:
            entries = [
                {
                    "student_id": s["id"],
                    "status": "Present" if attendance_status.get(s["id"]) else "Absent",
                    "class_name": s.get("grade", "General"),
                }
                for s in active_roster
            ]
            st.toast("Saving attendance…", icon="⏳")
            with st.spinner("Saving attendance…"):
                save_attendance(conn, institute_id, today_str, entries)
            st.session_state.pop("att_override", None)
            present_count = sum(1 for e in entries if e["status"] == "Present")
            st.success(f"Attendance recorded for {today_str}! Present: {present_count} | Absent: {len(entries) - present_count}")

    with tab_financial:
        st.subheader("Tuition Fee Management")

        if all_students:
            payment_statuses = get_payment_statuses_bulk(conn, institute_id)
            total_expected = sum((s.get("fee") or 0) for s in all_students)
            total_collected = sum(
                (s.get("fee") or 0) for s in all_students if payment_statuses.get(s["id"], "Unpaid") == "Paid"
            )
            total_due = total_expected - total_collected

            col_rev1, col_rev2 = st.columns(2)
            with col_rev1:
                st.metric("Total Collected", fmt_money(total_collected, locale['currency_symbol']))
            with col_rev2:
                st.metric("Pending / Due", fmt_money(total_due, locale['currency_symbol']))

            st.write("---")
            st.markdown("### Update Student Payment Status")

            with st.form("fee_status_form"):
                new_statuses = {}
                for student in all_students:
                    s_id = student["id"]
                    current_val = payment_statuses.get(s_id, "Unpaid")

                    f_col1, f_col2 = st.columns([3, 2])
                    with f_col1:
                        badge = "🟢 Paid" if current_val == "Paid" else "🔴 Unpaid"
                        st.markdown(
                            f"**{esc(student['name'])}** ({esc(student['grade'])})<br>"
                            f"<span style='color:#94a3b8;'>Fee: {fmt_money(student.get('fee'), locale['currency_symbol'])} • Status: {badge}</span>",
                            unsafe_allow_html=True
                        )
                    with f_col2:
                        new_statuses[s_id] = st.selectbox(
                            "Status",
                            options=["Unpaid", "Paid"],
                            index=1 if current_val == "Paid" else 0,
                            key=f"select_fee_{s_id}",
                            label_visibility="collapsed"
                        )

                st.write("")
                submit_fee_update = st.form_submit_button("💾 Save Payment Statuses", use_container_width=True, type="primary")

                if submit_fee_update:
                    st.toast("Saving payment statuses…", icon="⏳")
                    with st.spinner("Saving payment statuses…"):
                        for sid, stat in new_statuses.items():
                            set_payment_status(conn, institute_id, sid, stat)
                    st.success("Payment records updated!")
                    st.rerun()

            st.write("---")

            unpaid_students = [s for s in all_students if payment_statuses.get(s["id"], "Unpaid") == "Unpaid"]
            if unpaid_students:
                        sample_wa_url = whatsapp_fee_link(
                            unpaid_students[0],
                            st.session_state.get("institute_name") or "MathScience Academy",
                                locale["currency_symbol"],
                        )
                        st.markdown(f"""
                        <div style="background-color: rgba(239, 68, 68, 0.15); border: 1px solid #ef4444; border-radius: 10px; padding: 12px 16px;">
                            <strong style="color: #ef4444; font-size: 15px;">⚠️ Pending Fee Reminders:</strong>
                            <p style="color: #fecaca; font-size: 13px; margin: 4px 0 0 0;">
                                {len(unpaid_students)} student(s) have unpaid balances totaling <strong>{esc(fmt_money(total_due, locale['currency_symbol']))}</strong>.
                            </p>
                            <a href="{esc(sample_wa_url)}" target="_blank" style="display:inline-block; margin-top:8px; color:#4ade80; font-weight:700; text-decoration:none;">📲 Open WhatsApp Fee Reminder Template →</a>
                        </div>
                        """, unsafe_allow_html=True)
                        render_reminder_links(unpaid_students, st.session_state.get("institute_name") or "MathScience Academy", locale["currency_symbol"])
            else:
                st.success("🎉 All students have paid their dues for this cycle!")
        else:
            st.info("No students enrolled yet to track fees.")

        st.write("---")
        st.markdown("### Raw Transaction Ledger")
        records = list_financial_records(conn, institute_id)
        if records:
            st.dataframe(records, use_container_width=True, hide_index=True)
        else:
            st.info("No transactions recorded yet.")
    
    with tab_notices:
        st.subheader("📢 Academy Notice Board")

        registered_grades_for_notices = sorted(list(set(
            s.get("grade", "").strip() for s in all_students if s.get("grade")
        )))

        with st.expander("➕ Broadcast New Announcement", expanded=False):
            with st.form("new_notice_form", clear_on_submit=True):
                n_title = st.text_input("Announcement Title", placeholder="e.g., Weekly Test Schedule / Holiday")
                n_body = st.text_area("Message / Details", placeholder="Write the announcement details here...")
                n_priority = st.selectbox("Priority Level", ["Normal", "Urgent", "Exam/Test"])
                n_target_grade = st.selectbox(
                    "Send To",
                    options=["All Classes"] + registered_grades_for_notices,
                    help="Pick a specific class so only students (and their parents) in that class see it, or leave as All Classes."
                )

                if st.form_submit_button("Publish Announcement", use_container_width=True):
                    if n_title.strip() and n_body.strip():
                        target = None if n_target_grade == "All Classes" else n_target_grade
                        st.toast("Publishing notice…", icon="⏳")
                        with st.spinner("Publishing notice…"):
                            add_notice(conn, institute_id, n_title.strip(), n_body.strip(), n_priority, institute_today(locale["timezone"]).strftime("%d %b %Y"), target)
                        st.success("Notice published successfully!")
                        st.rerun()
                    else:
                        st.warning("Please provide both a title and details.")

        notices = list_notices(conn, institute_id)
        if notices:
            for notice in notices:
                border_color = "#ef4444" if notice["priority"] == "Urgent" else ("#f59e0b" if notice["priority"] == "Exam/Test" else "#38bdf8")
                target_label = notice.get("target_grade") or "All Classes"
                st.markdown(f"""
                <div style="background-color: #1e293b; border-left: 4px solid {border_color}; border-radius: 8px; padding: 12px 16px; margin: 10px 0;">
                    <div style="display: flex; justify-content: space-between; align-items: center;">
                        <strong style="color: #ffffff; font-size: 16px;">{esc(notice['title'])}</strong>
                        <span style="color: #94a3b8; font-size: 12px;">{esc(notice['date'])}</span>
                    </div>
                    <p style="color: #cbd5e1; font-size: 14px; margin: 8px 0 0 0; line-height: 1.4;">{esc(notice['body'])}</p>
                    <span style="display: inline-block; margin-top: 8px; background: rgba(56,189,248,0.15); color: #38bdf8; font-size: 11px; font-weight: 700; padding: 2px 10px; border-radius: 10px;">{esc(target_label)}</span>
                </div>
                """, unsafe_allow_html=True)
        else:
            st.info("No notices posted yet. Use the form above to broadcast an update.")
    with tab_settings:
        st.subheader("Institute Locale & Terminology")

        currency_labels = list(CURRENCY_OPTIONS.keys())
        current_pair = (locale.get("currency_code", "INR"), locale.get("currency_symbol", "₹"))
        default_curr_idx = 0
        for idx, label in enumerate(currency_labels):
            if CURRENCY_OPTIONS[label] == current_pair:
                default_curr_idx = idx
                break

        selected_curr_label = st.selectbox(
            "Currency",
            options=currency_labels,
            index=default_curr_idx,
            key=f"teacher_curr_select_{institute_id}",
        )

        current_group = locale.get("group_label", "Batch")
        default_group_idx = (
            GROUP_LABEL_OPTIONS.index(current_group)
            if current_group in GROUP_LABEL_OPTIONS
            else 0
        )
        selected_group_label = st.selectbox(
            "Group Label",
            options=GROUP_LABEL_OPTIONS,
            index=default_group_idx,
            key=f"teacher_group_select_{institute_id}",
        )

        tz_options = TIMEZONE_OPTIONS if locale.get("timezone") in TIMEZONE_OPTIONS else [locale.get("timezone", "UTC")] + TIMEZONE_OPTIONS
        selected_tz = st.selectbox(
            "Timezone (used for attendance dates and receipts)",
            options=tz_options,
            index=tz_options.index(locale.get("timezone", "UTC")),
            key=f"teacher_tz_select_{institute_id}",
        )

        if st.button("Save Locale Settings", use_container_width=True, key=f"save_locale_{institute_id}"):
            new_code, new_symbol = CURRENCY_OPTIONS[selected_curr_label]
            conn.execute(
                """
                UPDATE institutes
                SET currency_code = ?, currency_symbol = ?, group_label = ?, timezone = ?
                WHERE id = ?
                """,
                (new_code, new_symbol, selected_group_label, selected_tz, institute_id),
            )
            if hasattr(conn, "commit"):
                conn.commit()
            st.success("Locale settings updated!")
            st.rerun()    
    st.divider()
    render_mathscience_resources(limit=5)
    if st.session_state.get("logged_in_role") == "Teacher":
        logout_button("teacher_logout_btn")
        
      
# ----------------------------------------------------
# 10. VIEW: PARENT DASHBOARD
# ----------------------------------------------------
def render_child_card(child: dict, institute_id: int):
    child_id = child.get("id", "")
    child_name = child.get("name", "")
    currency_symbol = get_institute_locale(conn, institute_id)["currency_symbol"]

    fee_status = get_payment_status(conn, institute_id, child_id)
    status_badge_color = "#4ade80" if fee_status == "Paid" else "#f87171"

    history_rows = attendance_history(conn, institute_id, child_id)
    total_days = len(history_rows)
    present_days = sum(1 for _, status in history_rows if status == "Present")
    attendance_pct = int((present_days / total_days) * 100) if total_days > 0 else 100

    st.markdown(f"""
    <div style="background-color: #1e293b; border: 1.5px solid #334155; border-radius: 14px; padding: 18px; margin-top: 10px;">
        <h3 style="color: #ffffff; margin-top: 0; font-size: 18px; border-bottom: 1px solid #334155; padding-bottom: 8px;">
            {esc(child_name)} — Academic & Tuition Status
        </h3>
        <p style="color: #cbd5e1; margin: 10px 0; font-size: 15px;">
            Batch / Grade: <strong style="color: #38bdf8;">{esc(child.get('grade'))}</strong>
            <span style="color: #64748b;">({esc(child.get('subject', 'General'))})</span>
        </p>
        <p style="color: #cbd5e1; margin: 10px 0; font-size: 15px;">
            Attendance Record: <strong style="color: #38bdf8;">{attendance_pct}%</strong>
            <span style="color: #94a3b8; font-size: 13px;">({present_days}/{total_days} sessions attended)</span>
        </p>
        <p style="color: #cbd5e1; margin: 10px 0; font-size: 15px;">
            Monthly Tuition Fee: <strong style="color: #ffffff;">{esc(fmt_money(child.get('fee'), currency_symbol))}</strong>
        </p>
        <p style="color: #cbd5e1; margin: 10px 0; font-size: 15px;">
            Fee Status: <strong style="color: {status_badge_color};">{fee_status}</strong>
        </p>
    </div>
    """, unsafe_allow_html=True)

    detail_col1, detail_col2 = st.columns(2)

    with detail_col1:
        with st.expander(f"📅 Attendance History — {child_name}", expanded=False):
            if history_rows:
                st.dataframe(
                    [{"Date": d, "Status": s} for d, s in history_rows],
                    use_container_width=True, hide_index=True
                )
            else:
                st.info("No attendance sessions logged yet for this student.")
            if history_rows:
                st.download_button("⬇️ Download (CSV)", rows_to_csv_bytes([{"Date": d, "Status": s} for d, s in history_rows]),
                                   file_name=f"attendance_{child_id}.csv", mime="text/csv", key=f"dl_att_{child_id}")

    with detail_col2:
        with st.expander(f"💳 Payment History — {child_name}", expanded=False):
            tx_list = list_financial_records(conn, institute_id, student_id=child_id, student_name=child_name)
            if tx_list:
                st.dataframe(tx_list, use_container_width=True, hide_index=True)
            else:
                st.info("No recorded transactions yet for this student.")
            if tx_list:
                st.download_button("⬇️ Download (CSV)", rows_to_csv_bytes(tx_list),
                                   file_name=f"payments_{child_id}.csv", mime="text/csv", key=f"dl_pay_{child_id}")

    with st.expander(f"📢 Notices for {child.get('grade', 'this class')}", expanded=False):
        notices = list_notices(conn, institute_id, grade=child.get("grade"))
        if notices:
            for n in notices:
                border_color = "#ef4444" if n["priority"] == "Urgent" else ("#f59e0b" if n["priority"] == "Exam/Test" else "#38bdf8")
                st.markdown(f"""
                <div style="background-color: #0f172a; border-left: 4px solid {border_color}; border-radius: 8px; padding: 10px 14px; margin: 8px 0;">
                    <div style="display: flex; justify-content: space-between; align-items: center;">
                        <strong style="color: #ffffff; font-size: 14px;">{esc(n['title'])}</strong>
                        <span style="color: #94a3b8; font-size: 11px;">{esc(n['date'])}</span>
                    </div>
                    <p style="color: #cbd5e1; font-size: 13px; margin: 6px 0 0 0; line-height: 1.4;">{esc(n['body'])}</p>
                </div>
                """, unsafe_allow_html=True)
        else:
            st.info("No notices posted yet.")

def show_parent_dashboard():
    institute_id = st.session_state.get("institute_id")
    render_admin_quick_nav("Parent")

    is_admin_viewing = st.session_state.get("logged_in_role") == "Admin" and not st.session_state.get("is_super_admin")
    parent_email = st.session_state.get("user_email", "")

    if is_admin_viewing:
        parent_accounts = list_parent_accounts(conn, institute_id)
        parent_emails = [p["email"] for p in parent_accounts]
        if parent_emails:
            chosen = st.selectbox(
                "🔎 View Parent Portal as:",
                options=parent_emails,
                key="admin_view_as_parent"
            )
            parent_email = chosen
        else:
            st.info("No parent accounts exist yet — create one from the Admin Console.")
            return

    my_children = list_students(conn, institute_id, parent_email=parent_email)

    st.markdown(f"""
    <div style="display: flex; align-items: center; gap: 14px; margin-bottom: 20px;">
        {logo_img_tag()}
        <div>
            <h2 style="margin: 0; font-size: 22px; color: #ffffff;">Parent Portal</h2>
            <p style="margin: 0; color: #94a3b8; font-size: 13px;">
                {'Previewing as' if is_admin_viewing else 'Signed in as'} <strong style="color: #38bdf8;">{esc(parent_email)}</strong>
            </p>
        </div>
    </div>
    """, unsafe_allow_html=True)

    if not my_children:
        st.info(
            "No students are linked to this account yet. Ask the academy admin to link "
            "your child's profile to this email address."
        )
    else:
        for child in my_children:
            render_child_card(child, institute_id)

    st.divider()
    render_mathscience_resources(limit=5)
    if st.session_state.get("logged_in_role") == "Parent":
        logout_button("parent_logout_btn")
# ----------------------------------------------------
# 11. VIEW: ADMIN DASHBOARD
# ----------------------------------------------------
def show_admin_dashboard():
    institute_id = st.session_state.get("institute_id")
    refresh_institute_session(institute_id)
    institute_name = st.session_state.get("institute_name") or "Your Academy"
    locale = get_institute_locale(conn, institute_id)
    cur_sym = locale["currency_symbol"]
    render_header("Admin Master Console", f"{institute_name} • Executive Management")

    render_plan_banner(institute_id)
    render_premium_upgrade_widget(institute_id, institute_name, st.session_state.get("user_email", ""))

    col_nav1, col_nav2 = st.columns(2)
    with col_nav1:
        if st.button("🧑‍🏫 Open Teacher Desk", use_container_width=True, key="admin_to_teacher_btn"):
            st.toast("Opening Teacher Desk…", icon="🔄")
            go_to("Teacher")
            st.rerun()
    with col_nav2:
        if st.button("👨‍👩‍👧 Open Parent Portal", use_container_width=True, key="admin_to_parent_btn"):
            st.toast("Opening Parent Portal…", icon="🔄")
            go_to("Parent")
            st.rerun()

    st.write("---")

    all_students = list_students(conn, institute_id)
    enrolled_count = len(all_students)
    total_rev = sum((s.get("fee") or 0) for s in all_students)
    admin_payment_statuses = get_payment_statuses_bulk(conn, institute_id)
    total_collected = sum((s.get("fee") or 0) for s in all_students if admin_payment_statuses.get(s["id"], "Unpaid") == "Paid")

    m_col1, m_col2, m_col3 = st.columns(3)
    with m_col1:
        st.metric("Enrolled Students", enrolled_count)
    with m_col2:
        st.metric("Expected Revenue", fmt_money(total_rev, cur_sym))
    with m_col3:
        st.metric("Collected So Far", fmt_money(total_collected, cur_sym))

    st.write("---")
    st.subheader("🧑‍🎓 Manage Students")

    admin_roster_search = st.text_input(
        "🔎 Search roster", placeholder="Search by name, ID, grade, subject, or parent email…",
        key="admin_roster_search"
    )
    admin_displayed_students = filter_students(all_students, admin_roster_search)

    if all_students:
        if admin_roster_search and not admin_displayed_students:
            st.warning("No students match that search.")
        elif admin_displayed_students:
            st.dataframe(admin_displayed_students, use_container_width=True, hide_index=True)
            st.download_button(
                "⬇️ Export Roster (CSV)", rows_to_csv_bytes(admin_displayed_students),
                file_name=f"{institute_name}_roster.csv", mime="text/csv", key="admin_export_roster"
            )
    else:
        st.info("No student records available.")

    with st.expander("➕ Add New Student", expanded=False):
        with st.form("admin_new_student_form", clear_on_submit=True):
            a_name = st.text_input("Full Name", placeholder="e.g., Aarav Sharma")
            a_grade = st.text_input("Grade / Batch / Room", placeholder="e.g., Class 11 Physics")
            a_subject = st.text_input("Assigned Subject", placeholder="e.g., Physics")
            a_fee = st.number_input(f"Monthly Fee Amount ({cur_sym})", min_value=0.0, value=2500.0, step=1.0, format="%g")
            a_parent_email = st.text_input(
                "Parent Email (optional)",
                placeholder="parent@example.com",
                help="Links this student to a parent account so only that family can see their fees, attendance and notices."
            )
            if st.form_submit_button("Save Student", use_container_width=True):
                if a_name.strip():
                    allowed, limit_msg = can_add_student(conn, institute_id)
                    if not allowed:
                        st.error(limit_msg)
                    else:
                        st.toast("Saving student…", icon="⏳")
                        with st.spinner("Saving student…"):
                            add_student(
                                conn,
                                institute_id,
                                a_name.strip(),
                                a_grade.strip() or "General",
                                a_subject.strip() or "General",
                                a_fee,
                                a_parent_email.strip().lower() or None,
                            )
                        st.success(f"Added {a_name.strip()} successfully!")
                        st.rerun()
                else:
                    st.warning("Please enter student name.")

    with st.expander("📥 Bulk Import Students (CSV)", expanded=False):
        render_csv_import_widget(institute_id, key_prefix="admin")

    with st.expander("✏️ Edit Student", expanded=False):
        if all_students:
            edit_options = [f"{s['name']} ({s['id']})" for s in all_students]
            edit_choice = st.selectbox("Select Student to Edit", edit_options, key="admin_edit_stu_select")
            editing = all_students[edit_options.index(edit_choice)]

            with st.form("admin_edit_student_form"):
                e_name = st.text_input("Full Name", value=editing["name"])
                e_grade = st.text_input("Grade / Batch / Room", value=editing.get("grade", ""))
                e_subject = st.text_input("Assigned Subject", value=editing.get("subject", ""))
                e_fee = st.number_input(f"Monthly Fee Amount ({cur_sym})", min_value=0.0, value=float(editing.get("fee") or 0), step=1.0, format="%g")
                e_parent_email = st.text_input(
                    "Parent Email (leave blank to unlink)",
                    value=editing.get("parent_email") or ""
                )
                if st.form_submit_button("Save Changes", use_container_width=True):
                    st.toast("Saving changes…", icon="⏳")
                    with st.spinner("Saving changes…"):
                        update_student(conn, institute_id, editing["id"], e_name.strip(), e_grade.strip() or "General", e_subject.strip() or "General", e_fee)
                        update_student_parent_email(conn, institute_id, editing["id"], e_parent_email.strip().lower() or None)
                    st.success("Student record updated.")
                    st.rerun()
        else:
            st.write("No students available to edit.")

    with st.expander("🗑️ Delete Student", expanded=False):
        if all_students:
            del_options = [f"{s['name']} ({s['id']})" for s in all_students]
            del_choice = st.selectbox("Select Student to Remove", del_options, key="admin_del_stu_select")
            if st.button("Confirm Delete", type="primary", use_container_width=True, key="admin_del_stu_btn"):
                chosen_id = del_choice.split("(")[-1].replace(")", "").strip()
                st.toast("Removing student…", icon="⏳")
                with st.spinner("Removing student…"):
                    delete_student(conn, institute_id, chosen_id, actor_email=st.session_state.get("user_email", ""))
                st.success("Student removed.")
                st.rerun()
        else:
            st.write("No students available to remove.")

    st.write("---")
    st.subheader("Master Financial Ledger")
    records = list_financial_records(conn, institute_id)
    if records:
        st.dataframe(records, use_container_width=True, hide_index=True)
        st.download_button(
            "⬇️ Export Ledger (CSV)", rows_to_csv_bytes(records),
            file_name=f"{institute_name}_ledger.csv", mime="text/csv", key="admin_export_ledger"
        )
    else:
        st.info("No ledger entries available.")

    st.write("---")
    st.subheader("👪 Parent Accounts")
    st.caption("Each parent account only sees the student(s) linked to it here.")

    with st.expander("➕ Create Parent Account", expanded=False):
        with st.form("create_parent_form", clear_on_submit=True):
            p_email = st.text_input("Parent Email", placeholder="parent@example.com")
            p_pass = st.text_input("Temporary Password", type="password", help=f"At least {MIN_PASSWORD_LENGTH} characters.")
            p_children = st.multiselect(
                "Link to Student(s)",
                options=[s["name"] for s in all_students],
                help="You can also link/relink students later from the Teacher Desk."
            )
            if st.form_submit_button("Create Account", use_container_width=True):
                clean_email = p_email.strip().lower()
                if clean_email and p_pass.strip():
                    if not is_valid_email(clean_email):
                        st.warning("Please enter a valid email address.")
                    elif not is_password_strong_enough(p_pass):
                        st.warning(f"Password should be at least {MIN_PASSWORD_LENGTH} characters.")
                    else:
                        try:
                            st.toast("Creating parent account…", icon="⏳")
                            with st.spinner("Creating parent account…"):
                                create_parent_account(conn, institute_id, clean_email, p_pass)
                                for name in p_children:
                                    match = next((s for s in all_students if s["name"] == name), None)
                                    if match:
                                        update_student_parent_email(conn, institute_id, match["id"], clean_email)
                            st.success(f"Parent account created for {clean_email}. Give them this email + the password you set, and tell them to use the 'Login' tab.")
                            st.rerun()
                        except Exception:
                            st.error("An account with that email already exists.")
                else:
                    st.warning("Email and password are required.")

    parent_accounts = list_parent_accounts(conn, institute_id)
    if parent_accounts:
        for pr in parent_accounts:
            linked_names = [s["name"] for s in all_students if s.get("parent_email") == pr["email"]]
            p_col1, p_col2 = st.columns([4, 1])
            with p_col1:
                linked_text = ", ".join(linked_names) if linked_names else "_no students linked_"
                st.markdown(f"**{pr['email']}** — linked to: {linked_text}")
            with p_col2:
                if st.button("Remove", key=f"del_parent_{pr['email']}", use_container_width=True):
                    st.toast("Removing…", icon="⏳")
                    with st.spinner("Removing…"):
                        delete_parent_account(conn, institute_id, pr["email"])
                    st.rerun()
    else:
        st.info("No parent accounts yet — create one above.")

    st.write("---")
    st.subheader("🧑‍🏫 Teacher Accounts")
    st.caption("Give each real teacher their own login instead of sharing one account.")

    with st.expander("➕ Create Teacher Account", expanded=False):
        with st.form("create_teacher_form", clear_on_submit=True):
            t_email = st.text_input("Teacher Email", placeholder="teacher.name@academy.com")
            t_pass = st.text_input("Temporary Password", type="password", key="new_teacher_pass", help=f"At least {MIN_PASSWORD_LENGTH} characters.")
            if st.form_submit_button("Create Account", use_container_width=True):
                clean_t_email = t_email.strip().lower()
                if clean_t_email and t_pass.strip():
                    if not is_valid_email(clean_t_email):
                        st.warning("Please enter a valid email address.")
                    elif not is_password_strong_enough(t_pass):
                        st.warning(f"Password should be at least {MIN_PASSWORD_LENGTH} characters.")
                    else:
                        try:
                            st.toast("Creating teacher account…", icon="⏳")
                            with st.spinner("Creating teacher account…"):
                                create_teacher_account(conn, institute_id, clean_t_email, t_pass)
                            st.success(f"Teacher account created for {clean_t_email}. Give them this email + the password you set, and tell them to use the 'Login' tab.")
                            st.rerun()
                        except Exception:
                            st.error("An account with that email already exists.")
                else:
                    st.warning("Email and password are required.")

    teacher_accounts = list_teacher_accounts(conn, institute_id)
    if teacher_accounts:
        for tr in teacher_accounts:
            t_col1, t_col2 = st.columns([4, 1])
            with t_col1:
                st.markdown(f"**{tr['email']}**")
            with t_col2:
                if st.button("Remove", key=f"del_teacher_{tr['email']}", use_container_width=True):
                    st.toast("Removing…", icon="⏳")
                    with st.spinner("Removing…"):
                        delete_teacher_account(conn, institute_id, tr["email"])
                    st.rerun()
    else:
        st.info("No teacher accounts yet — create one above.")

    st.write("---")
    render_staff_password_reset(institute_id)
    st.write("---")
    render_change_password_form("admin_change_pw")
    st.write("---")
    render_2fa_settings()
    st.write("---")
    render_privacy_tools(institute_id, institute_name)

    logout_button("admin_logout_btn")

# ----------------------------------------------------
# 12. VIEW: SUPER ADMIN DASHBOARD
# ----------------------------------------------------
def show_super_admin_dashboard():
    render_header("Super Admin Console", "Platform Owner • Manage every institute")

    institutes = list_institutes(conn)
    total_institutes = len(institutes)
    premium_count = sum(1 for i in institutes if i["plan"] == "Premium")
    free_count = total_institutes - premium_count

    c1, c2, c3 = st.columns(3)
    with c1:
        st.metric("Total Institutes", total_institutes)
    with c2:
        st.metric("Premium", premium_count)
    with c3:
        st.metric("Free", free_count)

    st.write("---")
    st.subheader("All Institutes")
    st.caption("Flip an institute to Premium once they've paid you manually (UPI/bank transfer).")

    if institutes:
        for inst in institutes:
            limit_display = "Unlimited" if inst["plan"] == "Premium" else inst["student_limit"]
            with st.expander(f"{inst['name']} — {inst['owner_email']}  ({inst['plan']})", expanded=False):
                i_col1, i_col2, i_col3 = st.columns(3)
                with i_col1:
                    st.metric("Students", inst["student_count"])
                with i_col2:
                    st.write(f"**Plan:** {inst['plan']}")
                    st.write(f"**Limit:** {limit_display}")
                with i_col3:
                    st.write(f"**Created:** {inst.get('created_at', '—')}")

                new_plan = st.selectbox(
                    "Change Plan",
                    ["Free", "Premium"],
                    index=0 if inst["plan"] == "Free" else 1,
                    key=f"plan_select_{inst['id']}"
                )
                if st.button("💾 Save Plan", key=f"save_plan_{inst['id']}", use_container_width=True):
                    new_limit = FREE_STUDENT_LIMIT if new_plan == "Free" else 999999
                    st.toast("Updating plan…", icon="⏳")
                    with st.spinner("Updating plan…"):
                        set_institute_plan(conn, inst["id"], new_plan, new_limit, actor_email=st.session_state.get("user_email", ""))
                    st.success(f"{inst['name']} is now on the {new_plan} plan. They'll see it reflected next time they log in.")
                    st.rerun()
    else:
        st.info("No institutes have signed up yet.")

    st.write("---")
    st.subheader("🔓 Reset a User's Password")
    st.caption("For when an Admin, Teacher, or Parent gets locked out and can't reset it themselves.")

    with st.form("reset_user_pw_form", clear_on_submit=True):
        target_email = st.text_input("Their Email", placeholder="someone@example.com")
        target_new_pw = st.text_input("New Password for Them", type="password")

        if st.form_submit_button("Reset Password", use_container_width=True):
            clean_target = target_email.strip().lower()
            user_row = conn.execute(
                "SELECT email, role, is_super_admin, institute_id FROM users WHERE email=?", (clean_target,)
            ).fetchone()
            if not clean_target or not target_new_pw:
                st.warning("Email and new password are both required.")
            elif not user_row:
                st.error("No account found with that email.")
            elif not is_password_strong_enough(target_new_pw):
                st.warning(f"New password should be at least {MIN_PASSWORD_LENGTH} characters.")
            else:
                st.toast("Resetting password…", icon="⏳")
                with st.spinner("Resetting password…"):
                    update_password(conn, clean_target, target_new_pw)
                    log_audit_event(
                        conn, st.session_state.get("user_email", ""), "password_reset",
                        f"Reset password for {clean_target}", user_row["institute_id"],
                    )
                role_label = "Super Admin" if user_row["is_super_admin"] else user_row["role"]
                st.success(f"Password reset for {clean_target} ({role_label}). Share the new password with them directly.")

    st.write("---")
    st.subheader("🔑 Change Your Password")
    st.caption("Do this now if you're still on the default seeded password.")

    with st.form("super_admin_change_pw_form", clear_on_submit=True):
        current_pw = st.text_input("Current Password", type="password")
        new_pw = st.text_input("New Password", type="password")
        confirm_pw = st.text_input("Confirm New Password", type="password")

        if st.form_submit_button("Update Password", use_container_width=True):
            my_email = st.session_state.get("user_email", "")
            if not verify_password(current_pw, conn.execute(
                "SELECT password_hash FROM users WHERE email=?", (my_email,)
            ).fetchone()["password_hash"]):
                st.error("Current password is incorrect.")
            elif not is_password_strong_enough(new_pw):
                st.warning(f"New password should be at least {MIN_PASSWORD_LENGTH} characters.")
            elif new_pw != confirm_pw:
                st.warning("New password and confirmation don't match.")
            else:
                st.toast("Updating password…", icon="⏳")
                with st.spinner("Updating password…"):
                    update_password(conn, my_email, new_pw)
                st.success("Password updated. Use it next time you log in.")

    st.write("---")
    st.subheader("📜 Audit Log")
    st.caption("Recent platform-wide actions: plan changes, password resets, and student deletions.")
    audit_entries = list_audit_log(conn)
    if audit_entries:
        st.dataframe(
            [{"When": e["timestamp"], "Actor": e["actor_email"], "Action": e["action"], "Details": e["details"]} for e in audit_entries],
            use_container_width=True, hide_index=True
        )
    else:
        st.info("No audit events recorded yet.")

    st.write("---")
    render_2fa_settings()

    logout_button("superadmin_logout_btn")

# ----------------------------------------------------
# 13. CORE APP ROUTER & SIDEBAR CONTROLLER
# ----------------------------------------------------
if st.session_state.get("legal_view"):
    show_legal_page()
elif not st.session_state.get("logged_in", False):
    if st.session_state.get("show_auth_portal", False):
        if st.button("← Back to Home", key="back_to_landing_btn"):
            st.session_state.show_auth_portal = False
            st.rerun()
        show_login()
    else:
        show_landing_page()
else:
    logged_role = st.session_state.get("logged_in_role", "Teacher")
    is_super = bool(st.session_state.get("is_super_admin"))

    if is_super:
        st.session_state.active_view = "SuperAdmin"
    elif logged_role != "Admin":
        st.session_state.active_view = logged_role
    elif st.session_state.get("active_view") not in ("Admin", "Teacher", "Parent"):
        st.session_state.active_view = "Admin"

    with st.sidebar:
        role_label = "Super Admin" if is_super else logged_role
        st.markdown(f"""
        <div style="background: rgba(15, 23, 42, 0.85); border: 1px solid rgba(56, 189, 248, 0.35); border-radius: 14px; padding: 16px; margin-bottom: 20px; text-align: center;">
            <div style="display: inline-block; background: linear-gradient(135deg, #0284c7 0%, #06b6d4 100%); color: #ffffff; padding: 3px 12px; border-radius: 20px; font-size: 12px; font-weight: 700; margin-bottom: 8px;">
                {esc(role_label)} Mode
            </div>
            <p style="color: #cbd5e1; font-size: 13px; margin: 0; font-weight: 500;">{esc(st.session_state.get('user_email', ''))}</p>
        </div>
        """, unsafe_allow_html=True)

        if not is_super and st.session_state.get("institute_name"):
            st.caption(f"🏫 {st.session_state.get('institute_name')} • {st.session_state.get('institute_plan', 'Free')} Plan")

        if logged_role == "Admin" and not is_super:
            st.markdown("### 🛠️ Admin Navigation")
            pages = ["Admin", "Teacher", "Parent"]
            current_idx = pages.index(st.session_state.active_view)

            def sync_sidebar_desk():
                st.session_state.active_view = st.session_state.admin_sidebar_nav

            st.selectbox(
                t("go_to_desk"),
                pages,
                index=current_idx,
                key="admin_sidebar_nav",
                on_change=sync_sidebar_desk
            )

        render_language_selector("sidebar_lang")
        if st.button(t("legal_btn"), key="sidebar_legal_btn", use_container_width=True):
            st.session_state.legal_view = True
            st.rerun()
        if st.button(t("logout"), key="sidebar_logout_btn", use_container_width=True):
            st.toast("Logging out…", icon="👋")
            st.session_state.clear()
            st.rerun()

    dashboard_routes = {
        "Admin": show_admin_dashboard,
        "Teacher": show_teacher_dashboard,
        "Parent": show_parent_dashboard,
        "SuperAdmin": show_super_admin_dashboard,
    }
    dashboard_routes.get(st.session_state.active_view, show_admin_dashboard)()

    try:
        if st.query_params.get("debug") == "1":
            st.sidebar.caption(
                f"⏱ run {time.perf_counter() - _RUN_T0:.2f}s · DB {st.session_state.get('_dbq_n', 0)} queries "
                f"· {st.session_state.get('_dbq_t', 0.0):.2f}s in DB"
            )
    except Exception:
        pass
