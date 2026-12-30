import os
import re
import json
import time
import uuid
import random
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

try:
    from .jalali_helpers import (
        format_shamsi,
        get_today_shamsi,
        is_membership_active,
        is_valid_shamsi,
        utc_now_iso,
    )
except ImportError:
    from jalali_helpers import (
        format_shamsi,
        get_today_shamsi,
        is_membership_active,
        is_valid_shamsi,
        utc_now_iso,
    )

try:
    import psycopg
    from psycopg.rows import dict_row
    HAS_PSYCOPG = True
except ImportError:
    HAS_PSYCOPG = False

BASE_DIR = Path(__file__).resolve().parent
SEED_FILE = BASE_DIR / "assets" / "seed_data.json"
LOCAL_SQLITE = BASE_DIR / "local_fallback.db"


def to_shamsi(dt: datetime = None) -> str:
    if dt is None:
        # Iran time UTC+3:30
        from datetime import timedelta
        dt = datetime.now(timezone.utc) + timedelta(hours=3, minutes=30)
    g_y, g_m, g_d = dt.year, dt.month, dt.day
    g_days_in_month = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    if (g_y % 4 == 0 and g_y % 100 != 0) or (g_y % 400 == 0):
        g_days_in_month[1] = 29
    gy = g_y - 1600
    gm = g_m - 1
    gd = g_d - 1
    g_day_no = 365 * gy + (gy + 3) // 4 - (gy + 99) // 100 + (gy + 399) // 400
    for i in range(gm):
        g_day_no += g_days_in_month[i]
    g_day_no += gd
    j_day_no = g_day_no - 79
    j_np = j_day_no // 12053
    j_day_no %= 12053
    jy = 979 + 33 * j_np + 4 * (j_day_no // 1461)
    j_day_no %= 1461
    if j_day_no >= 366:
        jy += (j_day_no - 1) // 365
        j_day_no = (j_day_no - 1) % 365
    jm, jd = 0, 0
    for i in range(11):
        days = 31 if i < 6 else 30
        if j_day_no < days:
            jm = i + 1
            jd = j_day_no + 1
            break
        j_day_no -= days
    if jm == 0:
        jm = 12
        jd = j_day_no + 1
    return f"{jy}/{jm:02d}/{jd:02d} {dt.hour:02d}:{dt.minute:02d}"


class DatabaseManager:
    """Manages PostgreSQL (primary) or SQLite (local fallback) for SMS and backup metadata."""

    def __init__(self):
        self.db_url = os.environ.get("DATABASE_URL", "").strip()
        self.use_pg = bool(self.db_url and HAS_PSYCOPG and self.db_url.startswith("postgres"))
        self.sqlite_path = Path(os.environ.get("NEMOV_LOCAL_SQLITE", str(LOCAL_SQLITE)))
        self.last_error = ""
        self._rl_table_ready = False
        self._media_index_ready = False

    @contextmanager
    def _connect(self):
        if self.use_pg:
            conn = psycopg.connect(self.db_url, row_factory=dict_row, autocommit=True, connect_timeout=10)
            try:
                yield conn
            finally:
                conn.close()
        else:
            self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(str(self.sqlite_path))
            conn.row_factory = sqlite3.Row
            try:
                yield conn
            finally:
                conn.close()

    def _ensure_backup_schema(self, cur, conn):
        """Idempotently adds revision/history schema for existing PostgreSQL & SQLite deployments."""
        if self.use_pg:
            cur.execute("ALTER TABLE backup_metadata ADD COLUMN IF NOT EXISTS db_revision INTEGER NOT NULL DEFAULT 0;")
            cur.execute("ALTER TABLE backup_metadata ADD COLUMN IF NOT EXISTS sha256 VARCHAR(64) DEFAULT '';")
            cur.execute("ALTER TABLE backup_metadata ADD COLUMN IF NOT EXISTS updated_by_device VARCHAR(120) DEFAULT '';")
        else:
            cur.execute("PRAGMA table_info(backup_metadata)")
            cols = {row[1] if not isinstance(row, dict) else row["name"] for row in cur.fetchall()}
            if "db_revision" not in cols:
                cur.execute("ALTER TABLE backup_metadata ADD COLUMN db_revision INTEGER NOT NULL DEFAULT 0;")
            if "sha256" not in cols:
                cur.execute("ALTER TABLE backup_metadata ADD COLUMN sha256 VARCHAR(64) DEFAULT '';")
            if "updated_by_device" not in cols:
                cur.execute("ALTER TABLE backup_metadata ADD COLUMN updated_by_device VARCHAR(120) DEFAULT '';")
            conn.commit()

    def _ensure_sms_recharge_discount_columns(self, cur, conn):
        """Idempotently adds discount metadata columns to sms_recharge_payments."""
        if self.use_pg:
            cur.execute("ALTER TABLE sms_recharge_payments ADD COLUMN IF NOT EXISTS discount_code VARCHAR(64) DEFAULT '';")
            cur.execute("ALTER TABLE sms_recharge_payments ADD COLUMN IF NOT EXISTS original_amount_toman INTEGER;")
            cur.execute("ALTER TABLE sms_recharge_payments ADD COLUMN IF NOT EXISTS discount_amount_toman INTEGER NOT NULL DEFAULT 0;")
        else:
            cur.execute("PRAGMA table_info(sms_recharge_payments)")
            cols = {row[1] if not isinstance(row, dict) else row["name"] for row in cur.fetchall()}
            if "discount_code" not in cols:
                cur.execute("ALTER TABLE sms_recharge_payments ADD COLUMN discount_code VARCHAR(64) DEFAULT '';")
            if "original_amount_toman" not in cols:
                cur.execute("ALTER TABLE sms_recharge_payments ADD COLUMN original_amount_toman INTEGER;")
            if "discount_amount_toman" not in cols:
                cur.execute("ALTER TABLE sms_recharge_payments ADD COLUMN discount_amount_toman INTEGER NOT NULL DEFAULT 0;")
            conn.commit()

    def _ensure_rate_limits_table(self, cur, conn):
        if self._rl_table_ready:
            return
        cur.execute("""
            CREATE TABLE IF NOT EXISTS rate_limits (
                rl_key VARCHAR(180) PRIMARY KEY,
                count INTEGER NOT NULL DEFAULT 0,
                window_start DOUBLE PRECISION NOT NULL,
                blocked_until DOUBLE PRECISION NOT NULL DEFAULT 0
            );
        """)
        if not self.use_pg:
            conn.commit()
        self._rl_table_ready = True

    def _ensure_media_index_table(self, cur, conn):
        if self._media_index_ready:
            return
        cur.execute("""
            CREATE TABLE IF NOT EXISTS media_index (
                s3_key VARCHAR(512) PRIMARY KEY,
                filename VARCHAR(320) NOT NULL,
                media_type VARCHAR(16) NOT NULL DEFAULT 'video',
                title_fa VARCHAR(320) NOT NULL DEFAULT '',
                file_size_mb DOUBLE PRECISION NOT NULL DEFAULT 0,
                upload_date VARCHAR(64) NOT NULL DEFAULT '',
                upload_shamsi VARCHAR(64) NOT NULL DEFAULT '-',
                synced_at DOUBLE PRECISION NOT NULL DEFAULT 0
            );
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS idx_media_index_upload_date ON media_index (upload_date DESC);")
        if not self.use_pg:
            conn.commit()
        self._media_index_ready = True

    def safe_init_and_seed(self):
        import time
        if self.use_pg:
            for attempt in range(3):
                try:
                    self.init_and_seed()
                    print("[DB] PostgreSQL connected, initialized and seeded successfully.", flush=True)
                    return
                except Exception as exc:
                    self.last_error = f"Attempt {attempt+1}: {exc}"
                    print(f"[DB WARNING] PostgreSQL init attempt {attempt+1} failed: {exc}", flush=True)
                    time.sleep(2)
            print("[DB FALLBACK] Switching to local SQLite fallback due to PostgreSQL error.", flush=True)
            self.use_pg = False
        self.init_and_seed()
        print("[DB] SQLite fallback initialized successfully.", flush=True)

    def init_and_seed(self):
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute("""
                CREATE TABLE IF NOT EXISTS sms_accounts (
                    phone VARCHAR(32) PRIMARY KEY,
                    trainer_name VARCHAR(255) NOT NULL DEFAULT 'مربی',
                    gym_name VARCHAR(255) NOT NULL DEFAULT 'نرم‌افزار مدیریت ورزشی نِمُو',
                    remaining INTEGER NOT NULL DEFAULT 0,
                    total_credited INTEGER NOT NULL DEFAULT 0,
                    total_used INTEGER NOT NULL DEFAULT 0,
                    status VARCHAR(32) NOT NULL DEFAULT 'pending',
                    registered_at_shamsi VARCHAR(64) DEFAULT '-',
                    last_recharge_shamsi VARCHAR(64) DEFAULT '-',
                    updated_at VARCHAR(64) DEFAULT ''
                );
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS sms_logs (
                    id VARCHAR(64) PRIMARY KEY,
                    date_shamsi VARCHAR(64) NOT NULL,
                    trainer_name VARCHAR(255) DEFAULT 'مربی',
                    trainer_phone VARCHAR(32) NOT NULL,
                    recipient VARCHAR(32) NOT NULL,
                    member_name VARCHAR(255) DEFAULT 'ورزشکار',
                    msg_type VARCHAR(64) DEFAULT 'custom',
                    detail TEXT DEFAULT '',
                    created_at VARCHAR(64) DEFAULT ''
                );
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS backup_metadata (
                    phone VARCHAR(32) PRIMARY KEY,
                    trainer_name VARCHAR(255) NOT NULL DEFAULT 'مربی',
                    last_backup_iso VARCHAR(64) DEFAULT '',
                    last_backup_shamsi VARCHAR(64) DEFAULT '-',
                    file_size_mb DOUBLE PRECISION DEFAULT 0,
                    filename VARCHAR(128) DEFAULT 'nemov.db',
                    db_revision INTEGER NOT NULL DEFAULT 0,
                    sha256 VARCHAR(64) DEFAULT '',
                    updated_by_device VARCHAR(120) DEFAULT ''
                );
            """)
            pk_col = "SERIAL PRIMARY KEY" if self.use_pg else "INTEGER PRIMARY KEY AUTOINCREMENT"
            cur.execute(f"""
                CREATE TABLE IF NOT EXISTS backup_history (
                    id {pk_col},
                    phone VARCHAR(32) NOT NULL,
                    revision INTEGER NOT NULL,
                    sha256 VARCHAR(64) DEFAULT '',
                    file_size_mb DOUBLE PRECISION DEFAULT 0,
                    device_name VARCHAR(120) DEFAULT '',
                    created_at_iso VARCHAR(64) DEFAULT '',
                    created_at_shamsi VARCHAR(64) DEFAULT '-',
                    s3_key VARCHAR(255) NOT NULL
                );
            """)
            cur.execute("CREATE INDEX IF NOT EXISTS idx_backup_history_phone_rev ON backup_history (phone, revision DESC);")
            self._ensure_backup_schema(cur, conn)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS rate_limits (
                    rl_key VARCHAR(180) PRIMARY KEY,
                    count INTEGER NOT NULL DEFAULT 0,
                    window_start DOUBLE PRECISION NOT NULL,
                    blocked_until DOUBLE PRECISION NOT NULL DEFAULT 0
                );
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS sms_recharge_payments (
                    order_id VARCHAR(64) PRIMARY KEY,
                    phone VARCHAR(32) NOT NULL,
                    trainer_name VARCHAR(255) NOT NULL DEFAULT 'مربی',
                    sms_count INTEGER NOT NULL,
                    unit_price_toman INTEGER NOT NULL DEFAULT 300,
                    amount_toman INTEGER NOT NULL,
                    amount_rial INTEGER NOT NULL,
                    track_id VARCHAR(64) UNIQUE,
                    ref_id VARCHAR(64) DEFAULT '',
                    card_pan VARCHAR(64) DEFAULT '',
                    status VARCHAR(32) NOT NULL DEFAULT 'pending',
                    credited INTEGER NOT NULL DEFAULT 0,
                    created_at VARCHAR(64) DEFAULT '',
                    paid_at VARCHAR(64) DEFAULT '',
                    created_at_shamsi VARCHAR(64) DEFAULT '-',
                    paid_at_shamsi VARCHAR(64) DEFAULT '-'
                );
            """)
            cur.execute("CREATE INDEX IF NOT EXISTS idx_sms_recharge_phone ON sms_recharge_payments (phone);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_sms_recharge_created ON sms_recharge_payments (created_at DESC);")
            self._ensure_sms_recharge_discount_columns(cur, conn)
            bigint_type = "BIGINT" if self.use_pg else "INTEGER"
            cur.execute(f"""
                CREATE TABLE IF NOT EXISTS telegram_links (
                    chat_id {bigint_type} PRIMARY KEY,
                    phone VARCHAR(32) NOT NULL DEFAULT '',
                    telegram_username VARCHAR(128) DEFAULT '',
                    full_name VARCHAR(255) DEFAULT '',
                    role_mode VARCHAR(32) NOT NULL DEFAULT 'coach',
                    state_json TEXT NOT NULL DEFAULT '{{}}',
                    linked_at VARCHAR(64) DEFAULT '',
                    last_seen_at VARCHAR(64) DEFAULT ''
                );
            """)
            cur.execute("CREATE INDEX IF NOT EXISTS idx_telegram_links_phone ON telegram_links (phone);")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS telegram_link_tokens (
                    token VARCHAR(64) PRIMARY KEY,
                    phone VARCHAR(32) NOT NULL,
                    trainer_name VARCHAR(120) DEFAULT '',
                    expires_at VARCHAR(64) NOT NULL,
                    used_at VARCHAR(64) DEFAULT '',
                    created_at VARCHAR(64) NOT NULL
                );
            """)
            cur.execute("CREATE INDEX IF NOT EXISTS idx_tg_link_tokens_phone ON telegram_link_tokens (phone);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_tg_link_tokens_exp ON telegram_link_tokens (expires_at);")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS discount_codes (
                    code VARCHAR(64) PRIMARY KEY,
                    percent INTEGER NOT NULL,
                    scope VARCHAR(16) NOT NULL DEFAULT 'both',
                    max_uses INTEGER,
                    used_count INTEGER NOT NULL DEFAULT 0,
                    per_user_limit INTEGER NOT NULL DEFAULT 1,
                    expires_at VARCHAR(64),
                    is_active INTEGER NOT NULL DEFAULT 1,
                    created_by VARCHAR(64) DEFAULT '',
                    created_at VARCHAR(64) DEFAULT ''
                );
            """)
            cur.execute(f"""
                CREATE TABLE IF NOT EXISTS discount_redemptions (
                    id {pk_col},
                    code VARCHAR(64) NOT NULL,
                    phone VARCHAR(32) NOT NULL,
                    order_type VARCHAR(16) NOT NULL,
                    order_id VARCHAR(64) NOT NULL UNIQUE,
                    original_toman INTEGER NOT NULL,
                    discount_toman INTEGER NOT NULL,
                    final_toman INTEGER NOT NULL,
                    created_at VARCHAR(64) DEFAULT ''
                );
            """)
            cur.execute("CREATE INDEX IF NOT EXISTS idx_discount_redemptions_code_phone ON discount_redemptions (code, phone);")
            cur.execute(f"""
                CREATE TABLE IF NOT EXISTS telegram_support_tickets (
                    id {pk_col},
                    coach_chat_id {bigint_type} NOT NULL,
                    coach_phone VARCHAR(32) DEFAULT '',
                    coach_name VARCHAR(255) DEFAULT '',
                    admin_chat_id {bigint_type} NOT NULL,
                    admin_message_id {bigint_type} NOT NULL,
                    status VARCHAR(32) NOT NULL DEFAULT 'open',
                    created_at VARCHAR(64) DEFAULT ''
                );
            """)
            cur.execute("CREATE INDEX IF NOT EXISTS idx_tg_tickets_admin_msg ON telegram_support_tickets (admin_chat_id, admin_message_id);")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS telegram_reminder_logs (
                    reminder_key VARCHAR(180) PRIMARY KEY,
                    phone VARCHAR(32) NOT NULL DEFAULT '',
                    kind VARCHAR(64) NOT NULL DEFAULT '',
                    sent_at VARCHAR(64) DEFAULT ''
                );
            """)
            cur.execute(f"""
                CREATE TABLE IF NOT EXISTS wallet_accounts (
                    phone VARCHAR(32) PRIMARY KEY,
                    trainer_name VARCHAR(255) NOT NULL DEFAULT 'مربی',
                    balance_toman {bigint_type} NOT NULL DEFAULT 0,
                    total_deposited_toman {bigint_type} NOT NULL DEFAULT 0,
                    total_spent_toman {bigint_type} NOT NULL DEFAULT 0,
                    updated_at VARCHAR(64) DEFAULT ''
                );
            """)
            cur.execute(f"""
                CREATE TABLE IF NOT EXISTS wallet_transactions (
                    id {pk_col},
                    tx_id VARCHAR(64) UNIQUE NOT NULL,
                    phone VARCHAR(32) NOT NULL,
                    trainer_name VARCHAR(255) NOT NULL DEFAULT 'مربی',
                    tx_type VARCHAR(32) NOT NULL,
                    amount_toman INTEGER NOT NULL,
                    balance_after_toman {bigint_type} NOT NULL DEFAULT 0,
                    status VARCHAR(32) NOT NULL DEFAULT 'pending',
                    description TEXT DEFAULT '',
                    track_id VARCHAR(64) DEFAULT '',
                    ref_id VARCHAR(64) DEFAULT '',
                    card_pan VARCHAR(64) DEFAULT '',
                    sms_count INTEGER NOT NULL DEFAULT 0,
                    discount_code VARCHAR(64) DEFAULT '',
                    created_at VARCHAR(64) DEFAULT '',
                    created_at_shamsi VARCHAR(64) DEFAULT '-',
                    paid_at VARCHAR(64) DEFAULT '',
                    paid_at_shamsi VARCHAR(64) DEFAULT '-'
                );
            """)
            cur.execute("CREATE INDEX IF NOT EXISTS idx_wallet_tx_phone ON wallet_transactions (phone);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_wallet_tx_track ON wallet_transactions (track_id);")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS media_index (
                    s3_key VARCHAR(512) PRIMARY KEY,
                    filename VARCHAR(320) NOT NULL,
                    media_type VARCHAR(16) NOT NULL DEFAULT 'video',
                    title_fa VARCHAR(320) NOT NULL DEFAULT '',
                    file_size_mb DOUBLE PRECISION NOT NULL DEFAULT 0,
                    upload_date VARCHAR(64) NOT NULL DEFAULT '',
                    upload_shamsi VARCHAR(64) NOT NULL DEFAULT '-',
                    synced_at DOUBLE PRECISION NOT NULL DEFAULT 0
                );
            """)
            cur.execute("CREATE INDEX IF NOT EXISTS idx_media_index_upload_date ON media_index (upload_date DESC);")
            self._media_index_ready = True
            cur.execute("""
                CREATE TABLE IF NOT EXISTS coach_auto_sms_settings (
                    trainer_phone VARCHAR(32) PRIMARY KEY,
                    trainer_name VARCHAR(160) NOT NULL DEFAULT '',
                    gym_name VARCHAR(160) NOT NULL DEFAULT '',
                    welcome_enabled INTEGER NOT NULL DEFAULT 0,
                    birthday_enabled INTEGER NOT NULL DEFAULT 0,
                    tuition_enabled INTEGER NOT NULL DEFAULT 0,
                    tuition_days_ahead INTEGER NOT NULL DEFAULT 1,
                    send_hour_tehran INTEGER NOT NULL DEFAULT 9,
                    updated_at_utc VARCHAR(40) NOT NULL DEFAULT ''
                );
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS coach_members_sync (
                    sync_uid VARCHAR(64) PRIMARY KEY,
                    trainer_phone VARCHAR(32) NOT NULL,
                    first_name VARCHAR(120) NOT NULL DEFAULT '',
                    last_name VARCHAR(120) NOT NULL DEFAULT '',
                    phone VARCHAR(32) NOT NULL DEFAULT '',
                    gender VARCHAR(16) NOT NULL DEFAULT 'male',
                    birth_date_shamsi VARCHAR(16) NOT NULL DEFAULT '',
                    membership_type VARCHAR(40) NOT NULL DEFAULT '12_sessions',
                    membership_start_shamsi VARCHAR(16) NOT NULL DEFAULT '',
                    membership_expire_shamsi VARCHAR(16) NOT NULL DEFAULT '',
                    tuition_fee DOUBLE PRECISION DEFAULT NULL,
                    status VARCHAR(20) NOT NULL DEFAULT 'active',
                    notes TEXT NOT NULL DEFAULT '',
                    source VARCHAR(20) NOT NULL DEFAULT 'desktop',
                    updated_at_utc VARCHAR(40) NOT NULL DEFAULT '',
                    deleted_at_utc VARCHAR(40) NOT NULL DEFAULT ''
                );
            """)
            cur.execute("CREATE INDEX IF NOT EXISTS idx_coach_members_sync_trainer ON coach_members_sync (trainer_phone);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_coach_members_sync_phone ON coach_members_sync (phone);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_coach_members_sync_trainer_upd ON coach_members_sync (trainer_phone, updated_at_utc);")
            cur.execute(f"""
                CREATE TABLE IF NOT EXISTS auto_sms_dispatch_log (
                    id {pk_col},
                    dedup_key VARCHAR(200) NOT NULL UNIQUE,
                    trainer_phone VARCHAR(32) NOT NULL,
                    sync_uid VARCHAR(64) NOT NULL DEFAULT '',
                    member_name VARCHAR(200) NOT NULL DEFAULT '',
                    recipient_phone VARCHAR(32) NOT NULL DEFAULT '',
                    msg_type VARCHAR(32) NOT NULL DEFAULT '',
                    target_date_shamsi VARCHAR(16) NOT NULL DEFAULT '',
                    status VARCHAR(32) NOT NULL DEFAULT 'claimed',
                    detail TEXT NOT NULL DEFAULT '',
                    created_at_utc VARCHAR(40) NOT NULL DEFAULT ''
                );
            """)
            cur.execute("CREATE INDEX IF NOT EXISTS idx_auto_sms_dispatch_trainer_date ON auto_sms_dispatch_log (trainer_phone, target_date_shamsi, status);")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS auto_sms_daily_reports (
                    report_key VARCHAR(200) PRIMARY KEY,
                    sent_at_utc VARCHAR(40) NOT NULL DEFAULT ''
                );
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS pending_tuition_events (
                    event_id VARCHAR(64) PRIMARY KEY,
                    trainer_phone VARCHAR(32) NOT NULL,
                    sync_uid VARCHAR(64) NOT NULL,
                    member_name VARCHAR(200) NOT NULL DEFAULT '',
                    amount DOUBLE PRECISION NOT NULL DEFAULT 0,
                    payment_date_shamsi VARCHAR(16) NOT NULL,
                    new_expire_shamsi VARCHAR(16) NOT NULL,
                    notes TEXT NOT NULL DEFAULT '',
                    created_at_utc VARCHAR(40) NOT NULL,
                    acked_at_utc VARCHAR(40) NOT NULL DEFAULT ''
                );
            """)
            cur.execute("CREATE INDEX IF NOT EXISTS idx_pending_tuition_trainer_ack ON pending_tuition_events (trainer_phone, acked_at_utc, created_at_utc);")
            if not self.use_pg:
                conn.commit()

            # Check if seeding is needed
            cur.execute("SELECT COUNT(*) AS cnt FROM sms_accounts")
            row = cur.fetchone()
            sms_cnt = row["cnt"] if isinstance(row, dict) else row[0]

            cur.execute("SELECT COUNT(*) AS cnt FROM backup_metadata")
            row_b = cur.fetchone()
            bkp_cnt = row_b["cnt"] if isinstance(row_b, dict) else row_b[0]

            if SEED_FILE.exists() and (sms_cnt == 0 or bkp_cnt == 0):
                with open(SEED_FILE, "r", encoding="utf-8") as sf:
                    seed = json.load(sf)

                ph = "%s" if self.use_pg else "?"
                if sms_cnt == 0:
                    for acc in seed.get("sms_accounts", []):
                        cur.execute(
                            f"""
                            INSERT INTO sms_accounts (phone, trainer_name, remaining, total_credited, total_used, status, last_recharge_shamsi, registered_at_shamsi)
                            VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph})
                            ON CONFLICT (phone) DO NOTHING
                            """,
                            (
                                acc["phone"],
                                acc.get("trainer_name", "مربی"),
                                int(acc.get("remaining", 0)),
                                int(acc.get("total_credited", 0)),
                                int(acc.get("total_used", 0)),
                                acc.get("status", "pending"),
                                acc.get("last_recharge_shamsi", "-"),
                                acc.get("last_recharge_shamsi", "-"),
                            ),
                        )
                    for idx, log in enumerate(seed.get("sms_logs", [])):
                        cur.execute(
                            f"""
                            INSERT INTO sms_logs (id, date_shamsi, trainer_name, trainer_phone, recipient, member_name, msg_type, detail, created_at)
                            VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph})
                            ON CONFLICT (id) DO NOTHING
                            """,
                            (
                                log["id"],
                                log.get("date_shamsi", "-"),
                                log.get("trainer_name", "مربی"),
                                log.get("trainer_phone", ""),
                                log.get("recipient", ""),
                                log.get("member_name", "ورزشکار"),
                                log.get("type", "custom"),
                                log.get("detail", ""),
                                f"2026-11-01T00:00:{59-min(idx,59):02d}Z",
                            ),
                        )

                if bkp_cnt == 0:
                    for idx, b in enumerate(seed.get("backups", [])):
                        cur.execute(
                            f"""
                            INSERT INTO backup_metadata (phone, trainer_name, last_backup_iso, last_backup_shamsi, file_size_mb, filename)
                            VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph})
                            ON CONFLICT (phone) DO NOTHING
                            """,
                            (
                                b["phone"],
                                b.get("trainer_name", "مربی"),
                                f"2026-11-01T00:00:{50-min(idx,49):02d}Z",
                                b.get("last_backup_shamsi", "-"),
                                float(b.get("file_size_mb", 0)),
                                b.get("filename", "nemov.db"),
                            ),
                        )
                if not self.use_pg:
                    conn.commit()

    def _ph(self):
        return "%s" if self.use_pg else "?"

    def get_all_backups(self):
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute("SELECT * FROM backup_metadata ORDER BY last_backup_iso DESC")
            return [dict(r) for r in cur.fetchall()]

    def get_backup_meta(self, phone: str) -> dict | None:
        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(f"SELECT * FROM backup_metadata WHERE phone = {ph}", (phone,))
            r = cur.fetchone()
            return dict(r) if r else None

    def upsert_backup(
        self,
        phone: str,
        trainer_name: str,
        iso_dt: str,
        shamsi_dt: str,
        size_mb: float,
        db_revision: int | None = None,
        sha256: str = "",
        device_name: str = "",
    ) -> int:
        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            if db_revision is None:
                cur.execute(f"SELECT db_revision FROM backup_metadata WHERE phone = {ph}", (phone,))
                row = cur.fetchone()
                prev_rev = int((dict(row).get("db_revision") or 0)) if row else 0
                next_rev = prev_rev + 1
            else:
                next_rev = int(db_revision)

            cur.execute(
                f"""
                INSERT INTO backup_metadata (phone, trainer_name, last_backup_iso, last_backup_shamsi, file_size_mb, filename, db_revision, sha256, updated_by_device)
                VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, 'nemov.db', {ph}, {ph}, {ph})
                ON CONFLICT (phone) DO UPDATE SET
                    trainer_name = EXCLUDED.trainer_name,
                    last_backup_iso = EXCLUDED.last_backup_iso,
                    last_backup_shamsi = EXCLUDED.last_backup_shamsi,
                    file_size_mb = EXCLUDED.file_size_mb,
                    db_revision = EXCLUDED.db_revision,
                    sha256 = EXCLUDED.sha256,
                    updated_by_device = EXCLUDED.updated_by_device
                """,
                (phone, trainer_name, iso_dt, shamsi_dt, size_mb, next_rev, sha256 or "", device_name or ""),
            )
            if not self.use_pg:
                conn.commit()
            return next_rev

    def add_backup_history(
        self,
        phone: str,
        revision: int,
        sha256: str,
        size_mb: float,
        device_name: str,
        iso_dt: str,
        shamsi_dt: str,
        s3_key: str,
        max_keep: int = 10,
    ) -> list[str]:
        ph = self._ph()
        pruned_keys: list[str] = []
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                f"""
                INSERT INTO backup_history (phone, revision, sha256, file_size_mb, device_name, created_at_iso, created_at_shamsi, s3_key)
                VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph})
                """,
                (phone, int(revision), sha256 or "", float(size_mb), device_name or "", iso_dt, shamsi_dt, s3_key),
            )
            cur.execute(
                f"SELECT id, s3_key FROM backup_history WHERE phone = {ph} ORDER BY revision DESC, id DESC",
                (phone,),
            )
            rows = [dict(r) for r in cur.fetchall()]
            if len(rows) > max_keep:
                for stale in rows[max_keep:]:
                    cur.execute(f"DELETE FROM backup_history WHERE id = {ph}", (stale["id"],))
                    if stale.get("s3_key"):
                        pruned_keys.append(str(stale["s3_key"]))
            if not self.use_pg:
                conn.commit()
        return pruned_keys

    def list_backup_history(self, phone: str, limit: int = 10) -> list[dict]:
        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                f"""
                SELECT id, phone, revision, sha256, file_size_mb, device_name, created_at_iso, created_at_shamsi, s3_key
                FROM backup_history
                WHERE phone = {ph}
                ORDER BY revision DESC, id DESC
                LIMIT {ph}
                """,
                (phone, int(limit)),
            )
            return [dict(r) for r in cur.fetchall()]

    def get_backup_history_entry(self, phone: str, revision: int) -> dict | None:
        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                f"""
                SELECT id, phone, revision, sha256, file_size_mb, device_name, created_at_iso, created_at_shamsi, s3_key
                FROM backup_history
                WHERE phone = {ph} AND revision = {ph}
                ORDER BY id DESC
                LIMIT 1
                """,
                (phone, int(revision)),
            )
            r = cur.fetchone()
            return dict(r) if r else None

    def delete_backup(self, phone: str):
        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(f"DELETE FROM backup_metadata WHERE phone = {ph}", (phone,))
            cur.execute(f"DELETE FROM backup_history WHERE phone = {ph}", (phone,))
            if not self.use_pg:
                conn.commit()

    def get_all_sms_accounts(self):
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute("SELECT * FROM sms_accounts")
            rows = [dict(r) for r in cur.fetchall()]
            rows.sort(
                key=lambda a: (
                    0 if (a.get("remaining", 0) == 0 and a.get("total_credited", 0) == 0) else 1,
                    a.get("last_recharge_shamsi") or "",
                ),
                reverse=True,
            )
            return rows

    def get_sms_account(self, phone: str):
        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(f"SELECT * FROM sms_accounts WHERE phone = {ph}", (phone,))
            r = cur.fetchone()
            return dict(r) if r else None

    def upsert_sms_account(self, account: dict):
        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                f"""
                INSERT INTO sms_accounts (phone, trainer_name, gym_name, remaining, total_credited, total_used, status, registered_at_shamsi, last_recharge_shamsi, updated_at)
                VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph})
                ON CONFLICT (phone) DO UPDATE SET
                    trainer_name = EXCLUDED.trainer_name,
                    gym_name = EXCLUDED.gym_name,
                    remaining = EXCLUDED.remaining,
                    total_credited = EXCLUDED.total_credited,
                    total_used = EXCLUDED.total_used,
                    status = EXCLUDED.status,
                    last_recharge_shamsi = EXCLUDED.last_recharge_shamsi,
                    updated_at = EXCLUDED.updated_at
                """,
                (
                    account["phone"],
                    account.get("trainer_name", "مربی"),
                    account.get("gym_name", "نرم‌افزار مدیریت ورزشی نِمُو"),
                    int(account.get("remaining", 0)),
                    int(account.get("total_credited", 0)),
                    int(account.get("total_used", 0)),
                    account.get("status", "pending"),
                    account.get("registered_at_shamsi", "-"),
                    account.get("last_recharge_shamsi", "-"),
                    datetime.now(timezone.utc).isoformat(),
                ),
            )
            if not self.use_pg:
                conn.commit()

    def delete_sms_account(self, phone: str):
        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(f"DELETE FROM sms_accounts WHERE phone = {ph}", (phone,))
            if not self.use_pg:
                conn.commit()

    def add_sms_log(self, log: dict):
        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                f"""
                INSERT INTO sms_logs (id, date_shamsi, trainer_name, trainer_phone, recipient, member_name, msg_type, detail, created_at)
                VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph})
                """,
                (
                    log["id"],
                    log["date_shamsi"],
                    log.get("trainer_name", "مربی"),
                    log["trainer_phone"],
                    log["recipient"],
                    log.get("member_name", "ورزشکار"),
                    log.get("type", "custom"),
                    log.get("detail", ""),
                    datetime.now(timezone.utc).isoformat(),
                ),
            )
            if not self.use_pg:
                conn.commit()

    def get_sms_logs(self, phone: str = None, limit: int = 100):
        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            if phone:
                cur.execute(
                    f"SELECT id, date_shamsi, trainer_name, trainer_phone, recipient, member_name, msg_type AS type, detail FROM sms_logs WHERE trainer_phone = {ph} ORDER BY created_at DESC LIMIT {ph}",
                    (phone, limit),
                )
            else:
                cur.execute(
                    f"SELECT id, date_shamsi, trainer_name, trainer_phone, recipient, member_name, msg_type AS type, detail FROM sms_logs ORDER BY created_at DESC LIMIT {ph}",
                    (limit,),
                )
            return [dict(r) for r in cur.fetchall()]

    def get_sms_log_trainers(self) -> list[dict]:
        """Groups sms_logs by non-empty trainer_phone, merging name variants into one canonical entry."""
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute("SELECT phone, trainer_name FROM sms_accounts")
            account_names: dict[str, str] = {}
            for r in cur.fetchall():
                rd = dict(r)
                p = str(rd.get("phone") or "").strip()
                nm = str(rd.get("trainer_name") or "").strip()
                if p and nm:
                    account_names[p] = nm

            cur.execute(
                """
                SELECT trainer_phone, trainer_name
                FROM sms_logs
                WHERE trainer_phone IS NOT NULL AND TRIM(trainer_phone) <> ''
                ORDER BY created_at DESC, id DESC
                """
            )
            counts: dict[str, int] = {}
            latest_names: dict[str, str] = {}
            for r in cur.fetchall():
                rd = dict(r)
                p = str(rd.get("trainer_phone") or "").strip()
                if not p:
                    continue
                counts[p] = counts.get(p, 0) + 1
                if p not in latest_names:
                    nm = str(rd.get("trainer_name") or "").strip()
                    if nm:
                        latest_names[p] = nm

        result = []
        for p, cnt in counts.items():
            canonical_name = account_names.get(p) or latest_names.get(p) or "مربی"
            result.append(
                {
                    "trainer_phone": p,
                    "trainer_name": canonical_name,
                    "log_count": cnt,
                }
            )
        result.sort(key=lambda x: (-int(x["log_count"]), str(x["trainer_name"])))
        return result

    def query_sms_logs(
        self,
        trainer_phone: str = "",
        q: str = "",
        page: int = 1,
        per_page: int = 50,
    ) -> dict:
        """Server-side trainer-filtered, searchable, and paginated query over sms_logs."""
        safe_per_page = max(10, min(200, int(per_page or 50)))
        tp = str(trainer_phone or "").strip()
        q_norm = str(q or "").strip().lower()
        ph = self._ph()

        clauses: list[str] = []
        params: list = []
        if tp:
            clauses.append(f"trainer_phone = {ph}")
            params.append(tp)
        if q_norm:
            like_pat = f"%{q_norm}%"
            clauses.append(
                f"(LOWER(member_name) LIKE {ph} OR LOWER(recipient) LIKE {ph} "
                f"OR LOWER(trainer_name) LIKE {ph} OR LOWER(detail) LIKE {ph})"
            )
            params.extend([like_pat, like_pat, like_pat, like_pat])
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        where_params = tuple(params)

        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute("SELECT COUNT(*) AS cnt FROM sms_logs")
            trow = cur.fetchone()
            total_count = int((dict(trow).get("cnt") if isinstance(trow, dict) else trow[0]) or 0)

            if where_sql:
                cur.execute(f"SELECT COUNT(*) AS cnt FROM sms_logs {where_sql}", where_params)
                frow = cur.fetchone()
                filtered_count = int((dict(frow).get("cnt") if isinstance(frow, dict) else frow[0]) or 0)
            else:
                filtered_count = total_count

            total_pages = max(1, (filtered_count + safe_per_page - 1) // safe_per_page)
            safe_page = max(1, min(int(page or 1), total_pages))
            offset = (safe_page - 1) * safe_per_page

            cur.execute(
                f"""
                SELECT id, date_shamsi, trainer_name, trainer_phone, recipient, member_name, msg_type AS type, detail
                FROM sms_logs
                {where_sql}
                ORDER BY created_at DESC, id DESC
                LIMIT {ph} OFFSET {ph}
                """,
                where_params + (safe_per_page, offset),
            )
            rows = [dict(r) for r in cur.fetchall()]

        items = []
        for idx_off, r in enumerate(rows):
            items.append(
                {
                    "index": offset + idx_off + 1,
                    "id": str(r.get("id") or ""),
                    "date_shamsi": str(r.get("date_shamsi") or "-"),
                    "trainer_name": str(r.get("trainer_name") or "مربی"),
                    "trainer_phone": str(r.get("trainer_phone") or ""),
                    "recipient": str(r.get("recipient") or ""),
                    "member_name": str(r.get("member_name") or "-"),
                    "type": str(r.get("type") or "custom"),
                    "detail": str(r.get("detail") or "موفق"),
                }
            )

        return {
            "success": True,
            "total_count": total_count,
            "filtered_count": filtered_count,
            "page": safe_page,
            "per_page": safe_per_page,
            "total_pages": total_pages,
            "trainer_phone": tp,
            "items": items,
        }

    # ------------------------------------------------------------------
    # Shared Rate Limiting (PostgreSQL / SQLite atomic window counters)
    # ------------------------------------------------------------------
    def _prune_stale_rate_limits(self, cur, now: float):
        if random.random() < 0.02:
            ph = self._ph()
            cur.execute(
                f"DELETE FROM rate_limits WHERE window_start < {ph} AND blocked_until < {ph}",
                (now - 86400.0, now),
            )

    def check_rate_limit_status(self, key: str, limit: int, window_seconds: int) -> tuple[bool, int]:
        """Read-only check: returns (allowed, retry_after_seconds)."""
        now = time.time()
        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            self._ensure_rate_limits_table(cur, conn)
            cur.execute(
                f"SELECT count, window_start, blocked_until FROM rate_limits WHERE rl_key = {ph}",
                (key,),
            )
            row = cur.fetchone()
            if not row:
                return True, 0
            r = dict(row)
            blocked_until = float(r.get("blocked_until") or 0.0)
            if blocked_until > now:
                return False, max(1, int(blocked_until - now + 0.999))
            window_start = float(r.get("window_start") or 0.0)
            count = int(r.get("count") or 0)
            if (now - window_start) >= window_seconds:
                return True, 0
            if count >= limit:
                rem = window_start + window_seconds - now
                return False, max(1, int(rem + 0.999))
            return True, 0

    def record_rate_limit_hit(
        self,
        key: str,
        limit: int,
        window_seconds: int,
        block_seconds: int = 0,
    ) -> tuple[bool, int]:
        """Increments hit counter (used after verifying limit or for failed-attempt tracking)."""
        now = time.time()
        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            self._ensure_rate_limits_table(cur, conn)
            self._prune_stale_rate_limits(cur, now)
            cur.execute(
                f"SELECT count, window_start, blocked_until FROM rate_limits WHERE rl_key = {ph}",
                (key,),
            )
            row = cur.fetchone()
            if not row:
                new_count = 1
                new_start = now
                new_blocked = (now + block_seconds) if (block_seconds > 0 and new_count >= limit) else 0.0
                cur.execute(
                    f"""
                    INSERT INTO rate_limits (rl_key, count, window_start, blocked_until)
                    VALUES ({ph}, {ph}, {ph}, {ph})
                    ON CONFLICT (rl_key) DO UPDATE SET
                        count = rate_limits.count + 1,
                        window_start = rate_limits.window_start,
                        blocked_until = CASE WHEN rate_limits.blocked_until > {ph} THEN rate_limits.blocked_until ELSE {ph} END
                    """,
                    (key, new_count, new_start, new_blocked, now, new_blocked),
                )
            else:
                r = dict(row)
                blocked_until = float(r.get("blocked_until") or 0.0)
                if blocked_until > now:
                    return False, max(1, int(blocked_until - now + 0.999))
                window_start = float(r.get("window_start") or 0.0)
                count = int(r.get("count") or 0)
                if (now - window_start) >= window_seconds:
                    new_count = 1
                    new_start = now
                else:
                    new_count = count + 1
                    new_start = window_start
                new_blocked = (now + block_seconds) if (block_seconds > 0 and new_count >= limit) else 0.0
                cur.execute(
                    f"""
                    UPDATE rate_limits
                    SET count = {ph}, window_start = {ph}, blocked_until = {ph}
                    WHERE rl_key = {ph}
                    """,
                    (new_count, new_start, new_blocked, key),
                )
            if not self.use_pg:
                conn.commit()
            if new_blocked > now:
                return False, max(1, int(new_blocked - now + 0.999))
            return True, 0

    def check_and_hit_rate_limit(
        self,
        key: str,
        limit: int,
        window_seconds: int,
        block_seconds: int = 0,
    ) -> tuple[bool, int]:
        """Checks status and increments only if allowed."""
        allowed, retry_after = self.check_rate_limit_status(key, limit, window_seconds)
        if not allowed:
            return False, retry_after
        self.record_rate_limit_hit(key, limit, window_seconds, block_seconds=block_seconds)
        return True, 0

    def reset_rate_limit(self, key: str):
        """Resets a rate limit counter (e.g. after successful login)."""
        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            self._ensure_rate_limits_table(cur, conn)
            cur.execute(f"DELETE FROM rate_limits WHERE rl_key = {ph}", (key,))
            if not self.use_pg:
                conn.commit()

    # ------------------------------------------------------------------
    # Zibal SMS Package Recharge Payments (PostgreSQL / SQLite)
    # ------------------------------------------------------------------
    def create_sms_recharge_order(self, order: dict) -> dict:
        """Persists a new pending SMS recharge order and returns the normalized record."""
        ph = self._ph()
        now_iso = str(order.get("created_at") or datetime.now(timezone.utc).isoformat())
        now_shamsi = str(order.get("created_at_shamsi") or to_shamsi())
        record = {
            "order_id": str(order["order_id"]),
            "phone": str(order["phone"]),
            "trainer_name": str(order.get("trainer_name") or "مربی"),
            "sms_count": int(order["sms_count"]),
            "unit_price_toman": int(order.get("unit_price_toman", 300)),
            "amount_toman": int(order["amount_toman"]),
            "amount_rial": int(order["amount_rial"]),
            "track_id": str(order["track_id"]) if order.get("track_id") not in (None, "") else None,
            "ref_id": str(order.get("ref_id") or ""),
            "card_pan": str(order.get("card_pan") or ""),
            "status": str(order.get("status") or "pending"),
            "credited": int(order.get("credited") or 0),
            "created_at": now_iso,
            "paid_at": str(order.get("paid_at") or ""),
            "created_at_shamsi": now_shamsi,
            "paid_at_shamsi": str(order.get("paid_at_shamsi") or "-"),
            "discount_code": str(order.get("discount_code") or "").strip().upper(),
            "original_amount_toman": int(
                order["original_amount_toman"]
                if order.get("original_amount_toman") is not None
                else order["amount_toman"]
            ),
            "discount_amount_toman": int(order.get("discount_amount_toman") or 0),
        }
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                f"""
                INSERT INTO sms_recharge_payments (
                    order_id, phone, trainer_name, sms_count, unit_price_toman,
                    amount_toman, amount_rial, track_id, ref_id, card_pan,
                    status, credited, created_at, paid_at, created_at_shamsi, paid_at_shamsi,
                    discount_code, original_amount_toman, discount_amount_toman
                )
                VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph})
                """,
                (
                    record["order_id"],
                    record["phone"],
                    record["trainer_name"],
                    record["sms_count"],
                    record["unit_price_toman"],
                    record["amount_toman"],
                    record["amount_rial"],
                    record["track_id"],
                    record["ref_id"],
                    record["card_pan"],
                    record["status"],
                    record["credited"],
                    record["created_at"],
                    record["paid_at"],
                    record["created_at_shamsi"],
                    record["paid_at_shamsi"],
                    record["discount_code"],
                    record["original_amount_toman"],
                    record["discount_amount_toman"],
                ),
            )
            if not self.use_pg:
                conn.commit()
        return record

    def get_sms_recharge_order(self, order_id: str = "", track_id: str = "") -> dict | None:
        """Fetches a single SMS recharge order by `order_id` or `track_id`."""
        ph = self._ph()
        clean_order_id = str(order_id or "").strip()
        clean_track_id = str(track_id or "").strip()
        if not clean_order_id and not clean_track_id:
            return None
        with self._connect() as conn:
            cur = conn.cursor()
            if clean_order_id:
                cur.execute(
                    f"SELECT * FROM sms_recharge_payments WHERE order_id = {ph}",
                    (clean_order_id,),
                )
            else:
                cur.execute(
                    f"SELECT * FROM sms_recharge_payments WHERE track_id = {ph}",
                    (clean_track_id,),
                )
            r = cur.fetchone()
            return dict(r) if r else None

    def list_sms_recharge_orders(
        self,
        limit: int = 100,
        phone: str = "",
        status: str = "",
    ) -> list[dict]:
        """Lists SMS recharge orders newest first with optional phone/status filtering."""
        ph = self._ph()
        safe_limit = max(1, min(int(limit or 100), 1000))
        clauses: list[str] = []
        params: list = []
        clean_phone_val = str(phone or "").strip()
        clean_status_val = str(status or "").strip().lower()
        if clean_phone_val:
            clauses.append(f"phone = {ph}")
            params.append(clean_phone_val)
        if clean_status_val:
            clauses.append(f"status = {ph}")
            params.append(clean_status_val)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(safe_limit)
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                f"SELECT * FROM sms_recharge_payments {where_sql} ORDER BY created_at DESC, order_id DESC LIMIT {ph}",
                tuple(params),
            )
            return [dict(r) for r in cur.fetchall()]

    def mark_sms_recharge_paid_atomic(
        self,
        order_id: str,
        ref_id: str,
        card_pan: str,
        paid_at: str,
        paid_at_shamsi: str,
    ) -> tuple[bool, int, dict | None]:
        """Atomically marks an order paid and credits sms_accounts once within ONE DB transaction."""
        ph = self._ph()
        clean_order_id = str(order_id or "").strip()
        if not clean_order_id:
            return False, 0, None

        def _run_in_tx(cur) -> tuple[bool, int, dict | None]:
            cur.execute(
                f"SELECT * FROM sms_recharge_payments WHERE order_id = {ph}",
                (clean_order_id,),
            )
            existing_row = cur.fetchone()
            if not existing_row:
                return False, 0, None
            order = dict(existing_row)
            phone = str(order["phone"])
            sms_count = int(order["sms_count"])
            trainer_name = str(order.get("trainer_name") or "مربی")

            cur.execute(
                f"""
                UPDATE sms_recharge_payments
                SET status = 'paid',
                    credited = 1,
                    ref_id = {ph},
                    card_pan = {ph},
                    paid_at = {ph},
                    paid_at_shamsi = {ph}
                WHERE order_id = {ph} AND credited = 0
                """,
                (
                    str(ref_id or ""),
                    str(card_pan or ""),
                    str(paid_at or ""),
                    str(paid_at_shamsi or "-"),
                    clean_order_id,
                ),
            )
            if cur.rowcount == 1:
                cur.execute(
                    f"""
                    INSERT INTO sms_accounts (
                        phone, trainer_name, gym_name, remaining, total_credited, total_used,
                        status, registered_at_shamsi, last_recharge_shamsi, updated_at
                    )
                    VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, 0, 'active', {ph}, {ph}, {ph})
                    ON CONFLICT (phone) DO UPDATE SET
                        remaining = sms_accounts.remaining + EXCLUDED.remaining,
                        total_credited = sms_accounts.total_credited + EXCLUDED.total_credited,
                        status = 'active',
                        last_recharge_shamsi = EXCLUDED.last_recharge_shamsi,
                        updated_at = EXCLUDED.updated_at,
                        trainer_name = CASE
                            WHEN sms_accounts.trainer_name IN ('', 'مربی', 'مربی باشگاه')
                                 AND EXCLUDED.trainer_name NOT IN ('', 'مربی', 'مربی باشگاه')
                            THEN EXCLUDED.trainer_name
                            ELSE sms_accounts.trainer_name
                        END
                    """,
                    (
                        phone,
                        trainer_name,
                        "نرم‌افزار مدیریت ورزشی نِمُو",
                        sms_count,
                        sms_count,
                        str(paid_at_shamsi or "-"),
                        str(paid_at_shamsi or "-"),
                        str(paid_at or ""),
                    ),
                )
                cur.execute(f"SELECT remaining FROM sms_accounts WHERE phone = {ph}", (phone,))
                acc_row = cur.fetchone()
                new_remaining = int(acc_row["remaining"] if isinstance(acc_row, dict) else acc_row[0]) if acc_row else sms_count
                cur.execute(f"SELECT * FROM sms_recharge_payments WHERE order_id = {ph}", (clean_order_id,))
                updated_row = cur.fetchone()
                return True, new_remaining, dict(updated_row) if updated_row else order

            cur.execute(f"SELECT remaining FROM sms_accounts WHERE phone = {ph}", (phone,))
            acc_row = cur.fetchone()
            current_remaining = int(acc_row["remaining"] if isinstance(acc_row, dict) else acc_row[0]) if acc_row else 0
            cur.execute(f"SELECT * FROM sms_recharge_payments WHERE order_id = {ph}", (clean_order_id,))
            cur_order_row = cur.fetchone()
            return False, current_remaining, dict(cur_order_row) if cur_order_row else order

        with self._connect() as conn:
            if self.use_pg:
                with conn.transaction():
                    cur = conn.cursor()
                    return _run_in_tx(cur)
            else:
                cur = conn.cursor()
                try:
                    if not conn.in_transaction:
                        conn.execute("BEGIN IMMEDIATE")
                    result = _run_in_tx(cur)
                    conn.commit()
                    return result
                except Exception:
                    conn.rollback()
                    raise


    def mark_sms_recharge_failed(self, order_id: str, status: str = "failed") -> None:
        """Marks a pending, uncredited SMS recharge order as failed without affecting paid orders."""
        ph = self._ph()
        clean_order_id = str(order_id or "").strip()
        if not clean_order_id:
            return
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                f"""
                UPDATE sms_recharge_payments
                SET status = {ph}
                WHERE order_id = {ph} AND credited = 0 AND status = 'pending'
                """,
                (str(status or "failed"), clean_order_id),
            )
            if not self.use_pg:
                conn.commit()

    # ------------------------------------------------------------------
    # Normalization helpers (shared by Telegram links & Discount codes)
    # ------------------------------------------------------------------
    @staticmethod
    def _normalize_digits(raw) -> str:
        if raw is None:
            return ""
        return str(raw).translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))

    @classmethod
    def _normalize_discount_code(cls, raw: str) -> str:
        return cls._normalize_digits(raw).strip().upper()

    @classmethod
    def _normalize_phone_db(cls, raw: str) -> str:
        digits = "".join(ch for ch in cls._normalize_digits(raw) if ch.isdigit())
        if digits.startswith("0098") and len(digits) == 14:
            digits = "0" + digits[4:]
        elif digits.startswith("98") and len(digits) == 12:
            digits = "0" + digits[2:]
        elif digits.startswith("9") and len(digits) == 10:
            digits = "0" + digits
        if len(digits) == 11 and digits.startswith("09"):
            return digits
        return digits

    @staticmethod
    def _hydrate_telegram_link(row) -> dict | None:
        if not row:
            return None
        d = dict(row)
        raw_state = d.get("state_json") or "{}"
        try:
            parsed = json.loads(raw_state)
            d["state"] = parsed if isinstance(parsed, dict) else {}
        except (TypeError, json.JSONDecodeError):
            d["state"] = {}
        return d

    # ------------------------------------------------------------------
    # Telegram Account Links & Conversation State
    # ------------------------------------------------------------------
    def get_telegram_link(self, chat_id: int) -> dict | None:
        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(f"SELECT * FROM telegram_links WHERE chat_id = {ph}", (int(chat_id),))
            return self._hydrate_telegram_link(cur.fetchone())

    def get_telegram_links_by_phone(self, phone: str) -> list[dict]:
        clean_p = self._normalize_phone_db(phone)
        if not clean_p:
            return []
        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                f"SELECT * FROM telegram_links WHERE phone = {ph} ORDER BY last_seen_at DESC",
                (clean_p,),
            )
            return [self._hydrate_telegram_link(r) for r in cur.fetchall() if r]

    def list_telegram_links(self, linked_only: bool = False) -> list[dict]:
        with self._connect() as conn:
            cur = conn.cursor()
            if linked_only:
                cur.execute("SELECT * FROM telegram_links WHERE phone <> '' ORDER BY last_seen_at DESC")
            else:
                cur.execute("SELECT * FROM telegram_links ORDER BY last_seen_at DESC")
            return [self._hydrate_telegram_link(r) for r in cur.fetchall() if r]

    def upsert_telegram_link(
        self,
        chat_id: int,
        phone: str = "",
        telegram_username: str = "",
        full_name: str = "",
        role_mode: str = "coach",
        state_dict: dict | None = None,
        linked_at: str | None = None,
        last_seen_at: str | None = None,
    ) -> dict:
        ph = self._ph()
        now_iso = datetime.now(timezone.utc).isoformat()
        clean_p = self._normalize_phone_db(phone) if phone else ""
        state_json = json.dumps(state_dict or {}, ensure_ascii=False)
        lk_at = str(linked_at if linked_at is not None else (now_iso if clean_p else ""))
        seen_at = str(last_seen_at or now_iso)
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                f"""
                INSERT INTO telegram_links (
                    chat_id, phone, telegram_username, full_name, role_mode, state_json, linked_at, last_seen_at
                )
                VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph})
                ON CONFLICT (chat_id) DO UPDATE SET
                    phone = EXCLUDED.phone,
                    telegram_username = EXCLUDED.telegram_username,
                    full_name = EXCLUDED.full_name,
                    role_mode = EXCLUDED.role_mode,
                    state_json = EXCLUDED.state_json,
                    linked_at = CASE WHEN EXCLUDED.linked_at <> '' THEN EXCLUDED.linked_at ELSE telegram_links.linked_at END,
                    last_seen_at = EXCLUDED.last_seen_at
                """,
                (
                    int(chat_id),
                    clean_p,
                    str(telegram_username or ""),
                    str(full_name or ""),
                    str(role_mode or "coach"),
                    state_json,
                    lk_at,
                    seen_at,
                ),
            )
            if not self.use_pg:
                conn.commit()
            cur.execute(f"SELECT * FROM telegram_links WHERE chat_id = {ph}", (int(chat_id),))
            return self._hydrate_telegram_link(cur.fetchone()) or {}

    def set_telegram_state(self, chat_id: int, state_dict: dict) -> None:
        ph = self._ph()
        now_iso = datetime.now(timezone.utc).isoformat()
        state_json = json.dumps(state_dict or {}, ensure_ascii=False)
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                f"""
                INSERT INTO telegram_links (chat_id, phone, telegram_username, full_name, role_mode, state_json, linked_at, last_seen_at)
                VALUES ({ph}, '', '', '', 'coach', {ph}, '', {ph})
                ON CONFLICT (chat_id) DO UPDATE SET
                    state_json = EXCLUDED.state_json,
                    last_seen_at = EXCLUDED.last_seen_at
                """,
                (int(chat_id), state_json, now_iso),
            )
            if not self.use_pg:
                conn.commit()

    def set_telegram_role_mode(self, chat_id: int, role_mode: str) -> None:
        ph = self._ph()
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                f"""
                INSERT INTO telegram_links (chat_id, phone, telegram_username, full_name, role_mode, state_json, linked_at, last_seen_at)
                VALUES ({ph}, '', '', '', {ph}, '{{}}', '', {ph})
                ON CONFLICT (chat_id) DO UPDATE SET
                    role_mode = EXCLUDED.role_mode,
                    last_seen_at = EXCLUDED.last_seen_at
                """,
                (int(chat_id), str(role_mode or "coach"), now_iso),
            )
            if not self.use_pg:
                conn.commit()

    def delete_telegram_link(self, chat_id: int) -> None:
        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(f"DELETE FROM telegram_links WHERE chat_id = {ph}", (int(chat_id),))
            if not self.use_pg:
                conn.commit()

    def create_telegram_link_token(
        self,
        phone: str,
        trainer_name: str = "",
        ttl_seconds: int = 600,
    ) -> dict:
        """Creates a single-use URL-safe Telegram deep-link token (<=64 chars payload compliant)."""
        import secrets as _secrets
        from datetime import timedelta as _timedelta

        clean_p = self._normalize_phone_db(phone)
        if not clean_p:
            raise ValueError("Invalid phone number")
        safe_ttl = max(30, min(int(ttl_seconds or 600), 86400))
        now_dt = datetime.now(timezone.utc)
        now_iso = now_dt.isoformat()
        exp_iso = (now_dt + _timedelta(seconds=safe_ttl)).isoformat()
        # token_urlsafe(18) yields exactly 24 URL-safe [A-Za-z0-9_-] characters
        token = _secrets.token_urlsafe(18)
        clean_name = str(trainer_name or "").strip()[:120]

        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                f"DELETE FROM telegram_link_tokens WHERE expires_at < {ph}",
                (now_iso,),
            )
            cur.execute(
                f"""
                INSERT INTO telegram_link_tokens (token, phone, trainer_name, expires_at, used_at, created_at)
                VALUES ({ph}, {ph}, {ph}, {ph}, '', {ph})
                """,
                (token, clean_p, clean_name, exp_iso, now_iso),
            )
            if not self.use_pg:
                conn.commit()
        return {
            "token": token,
            "phone": clean_p,
            "trainer_name": clean_name,
            "expires_at": exp_iso,
            "expires_in": safe_ttl,
        }

    def consume_telegram_link_token(self, token: str) -> dict | None:
        """Atomically consumes a valid, unexpired, unused deep-link token once."""
        clean_tok = str(token or "").strip()
        if not clean_tok:
            return None
        now_iso = datetime.now(timezone.utc).isoformat()
        ph = self._ph()

        def _run_in_tx(cur) -> dict | None:
            cur.execute(
                f"""
                UPDATE telegram_link_tokens
                SET used_at = {ph}
                WHERE token = {ph} AND used_at = '' AND expires_at > {ph}
                """,
                (now_iso, clean_tok, now_iso),
            )
            if cur.rowcount != 1:
                return None
            cur.execute(
                f"SELECT token, phone, trainer_name FROM telegram_link_tokens WHERE token = {ph}",
                (clean_tok,),
            )
            row = cur.fetchone()
            return dict(row) if row else None

        with self._connect() as conn:
            if self.use_pg:
                with conn.transaction():
                    cur = conn.cursor()
                    return _run_in_tx(cur)
            else:
                cur = conn.cursor()
                try:
                    if not conn.in_transaction:
                        conn.execute("BEGIN IMMEDIATE")
                    res = _run_in_tx(cur)
                    conn.commit()
                    return res
                except Exception:
                    conn.rollback()
                    raise


    # ------------------------------------------------------------------
    # Discount Codes & Atomic Redemptions (PostgreSQL / SQLite)
    # ------------------------------------------------------------------
    def create_discount_code(
        self,
        code: str,
        percent: int,
        scope: str = "both",
        max_uses: int | None = None,
        per_user_limit: int = 1,
        expires_at: str | None = None,
        created_by: str = "",
        is_active: bool = True,
    ) -> dict:
        clean_code = self._normalize_discount_code(code)
        if not clean_code or len(clean_code) > 64:
            raise ValueError("کد تخفیف نامعتبر است.")
        pct = int(percent)
        if pct < 1 or pct > 90:
            raise ValueError("درصد تخفیف باید بین ۱ تا ۹۰ باشد.")
        clean_scope = str(scope or "both").strip().lower()
        if clean_scope not in ("license", "sms", "both"):
            raise ValueError("محدوده کد تخفیف باید license، sms یا both باشد.")
        safe_max = int(max_uses) if max_uses not in (None, "", 0) else None
        if safe_max is not None and safe_max < 1:
            safe_max = None
        safe_per_user = max(1, int(per_user_limit if per_user_limit is not None else 1))
        now_iso = datetime.now(timezone.utc).isoformat()
        exp_val = str(expires_at).strip() if expires_at else None

        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                f"""
                INSERT INTO discount_codes (
                    code, percent, scope, max_uses, used_count, per_user_limit,
                    expires_at, is_active, created_by, created_at
                )
                VALUES ({ph}, {ph}, {ph}, {ph}, 0, {ph}, {ph}, {ph}, {ph}, {ph})
                """,
                (
                    clean_code,
                    pct,
                    clean_scope,
                    safe_max,
                    safe_per_user,
                    exp_val,
                    1 if is_active else 0,
                    str(created_by or ""),
                    now_iso,
                ),
            )
            if not self.use_pg:
                conn.commit()
        return {
            "code": clean_code,
            "percent": pct,
            "scope": clean_scope,
            "max_uses": safe_max,
            "used_count": 0,
            "per_user_limit": safe_per_user,
            "expires_at": exp_val,
            "is_active": 1 if is_active else 0,
            "created_by": str(created_by or ""),
            "created_at": now_iso,
        }

    def list_discount_codes(self, active_only: bool = False) -> list[dict]:
        with self._connect() as conn:
            cur = conn.cursor()
            if active_only:
                cur.execute("SELECT * FROM discount_codes WHERE is_active = 1 ORDER BY created_at DESC, code ASC")
            else:
                cur.execute("SELECT * FROM discount_codes ORDER BY created_at DESC, code ASC")
            return [dict(r) for r in cur.fetchall()]

    def get_discount_code(self, code: str) -> dict | None:
        clean_code = self._normalize_discount_code(code)
        if not clean_code:
            return None
        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(f"SELECT * FROM discount_codes WHERE code = {ph}", (clean_code,))
            r = cur.fetchone()
            return dict(r) if r else None

    def set_discount_code_active(self, code: str, is_active: bool) -> bool:
        clean_code = self._normalize_discount_code(code)
        if not clean_code:
            return False
        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                f"UPDATE discount_codes SET is_active = {ph} WHERE code = {ph}",
                (1 if is_active else 0, clean_code),
            )
            changed = cur.rowcount > 0
            if not self.use_pg:
                conn.commit()
            return changed

    def validate_discount_code(
        self,
        code: str,
        phone: str,
        order_type: str,
        original_toman: int,
    ) -> dict:
        """Validates a discount code strictly server-side with min payable floor of 1,000 Toman."""
        clean_code = self._normalize_discount_code(code)
        clean_phone_val = self._normalize_phone_db(phone)
        clean_type = str(order_type or "").strip().lower()
        orig = max(0, int(original_toman or 0))

        def _fail(msg: str) -> dict:
            return {
                "valid": False,
                "code": clean_code,
                "percent": 0,
                "original_toman": orig,
                "discount_toman": 0,
                "final_toman": orig,
                "message": msg,
            }

        if not clean_code:
            return _fail("کد تخفیف وارد نشده است.")
        if clean_type not in ("license", "sms"):
            return _fail("نوع سفارش نامعتبر است.")

        row = self.get_discount_code(clean_code)
        if not row:
            return _fail("کد تخفیف واردشده یافت نشد.")
        if int(row.get("is_active") or 0) != 1:
            return _fail("این کد تخفیف غیرفعال شده است.")

        exp_raw = (row.get("expires_at") or "").strip()
        if exp_raw:
            try:
                exp_dt = datetime.fromisoformat(exp_raw.replace("Z", "+00:00"))
                if exp_dt.tzinfo is None:
                    exp_dt = exp_dt.replace(tzinfo=timezone.utc)
                if exp_dt <= datetime.now(timezone.utc):
                    return _fail("مهلت استفاده از این کد تخفیف به پایان رسیده است.")
            except ValueError:
                pass

        scope = str(row.get("scope") or "both").strip().lower()
        if scope != "both" and scope != clean_type:
            scope_fa = "اشتراک لایسنس" if scope == "license" else "بسته پیامکی"
            return _fail(f"این کد تخفیف فقط برای خرید {scope_fa} معتبر است.")

        max_uses = row.get("max_uses")
        used_count = int(row.get("used_count") or 0)
        if max_uses is not None and used_count >= int(max_uses):
            return _fail("ظرفیت استفاده از این کد تخفیف تکمیل شده است.")

        per_user_limit = int(row.get("per_user_limit") or 1)
        if clean_phone_val and per_user_limit > 0:
            ph = self._ph()
            with self._connect() as conn:
                cur = conn.cursor()
                cur.execute(
                    f"SELECT COUNT(*) AS cnt FROM discount_redemptions WHERE code = {ph} AND phone = {ph}",
                    (clean_code, clean_phone_val),
                )
                cnt_row = cur.fetchone()
                user_uses = int(cnt_row["cnt"] if isinstance(cnt_row, dict) else cnt_row[0]) if cnt_row else 0
            if user_uses >= per_user_limit:
                return _fail("شما قبلاً از این کد تخفیف استفاده کرده‌اید.")

        pct = max(0, min(90, int(row.get("percent") or 0)))
        raw_discount = (orig * pct) // 100
        min_payable = 1000 if orig >= 1000 else orig
        final_toman = max(min_payable, orig - raw_discount)
        discount_toman = max(0, orig - final_toman)
        return {
            "valid": True,
            "code": clean_code,
            "percent": pct,
            "original_toman": orig,
            "discount_toman": discount_toman,
            "final_toman": final_toman,
            "message": f"کد تخفیف {pct}٪ با موفقیت اعمال شد.",
        }

    def redeem_discount_code_atomic(
        self,
        code: str,
        phone: str,
        order_type: str,
        order_id: str,
        original_toman: int,
        discount_toman: int,
        final_toman: int,
    ) -> bool:
        """Atomically and idempotently redeems a discount code for `order_id` inside ONE DB transaction."""
        clean_code = self._normalize_discount_code(code)
        clean_order_id = str(order_id or "").strip()
        if not clean_code or not clean_order_id:
            return False
        clean_phone_val = self._normalize_phone_db(phone)
        clean_type = str(order_type or "").strip().lower()
        now_iso = datetime.now(timezone.utc).isoformat()
        ph = self._ph()

        def _run_in_tx(cur) -> bool:
            cur.execute(
                f"SELECT 1 FROM discount_redemptions WHERE order_id = {ph}",
                (clean_order_id,),
            )
            if cur.fetchone():
                return False

            cur.execute(
                f"""
                UPDATE discount_codes
                SET used_count = used_count + 1
                WHERE code = {ph} AND (max_uses IS NULL OR used_count < max_uses)
                """,
                (clean_code,),
            )
            if cur.rowcount != 1:
                return False

            cur.execute(
                f"""
                INSERT INTO discount_redemptions (
                    code, phone, order_type, order_id, original_toman, discount_toman, final_toman, created_at
                )
                VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph})
                """,
                (
                    clean_code,
                    clean_phone_val,
                    clean_type,
                    clean_order_id,
                    int(original_toman),
                    int(discount_toman),
                    int(final_toman),
                    now_iso,
                ),
            )
            return True

        with self._connect() as conn:
            if self.use_pg:
                with conn.transaction():
                    cur = conn.cursor()
                    return _run_in_tx(cur)
            else:
                cur = conn.cursor()
                try:
                    if not conn.in_transaction:
                        conn.execute("BEGIN IMMEDIATE")
                    ok = _run_in_tx(cur)
                    conn.commit()
                    return ok
                except sqlite3.IntegrityError:
                    conn.rollback()
                    return False
                except Exception:
                    conn.rollback()
                    raise


    # ------------------------------------------------------------------
    # Telegram Support Tickets
    # ------------------------------------------------------------------
    def create_support_ticket(
        self,
        coach_chat_id: int,
        coach_phone: str,
        coach_name: str,
        admin_chat_id: int,
        admin_message_id: int,
        status: str = "open",
    ) -> dict:
        ph = self._ph()
        now_iso = datetime.now(timezone.utc).isoformat()
        clean_p = self._normalize_phone_db(coach_phone) if coach_phone else ""
        with self._connect() as conn:
            cur = conn.cursor()
            if self.use_pg:
                cur.execute(
                    f"""
                    INSERT INTO telegram_support_tickets (
                        coach_chat_id, coach_phone, coach_name, admin_chat_id, admin_message_id, status, created_at
                    )
                    VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph})
                    RETURNING id
                    """,
                    (
                        int(coach_chat_id),
                        clean_p,
                        str(coach_name or ""),
                        int(admin_chat_id),
                        int(admin_message_id),
                        str(status or "open"),
                        now_iso,
                    ),
                )
                row = cur.fetchone()
                tid = int(row["id"] if isinstance(row, dict) else row[0])
            else:
                cur.execute(
                    f"""
                    INSERT INTO telegram_support_tickets (
                        coach_chat_id, coach_phone, coach_name, admin_chat_id, admin_message_id, status, created_at
                    )
                    VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph})
                    """,
                    (
                        int(coach_chat_id),
                        clean_p,
                        str(coach_name or ""),
                        int(admin_chat_id),
                        int(admin_message_id),
                        str(status or "open"),
                        now_iso,
                    ),
                )
                tid = int(cur.lastrowid)
                conn.commit()
        return {
            "id": tid,
            "coach_chat_id": int(coach_chat_id),
            "coach_phone": clean_p,
            "coach_name": str(coach_name or ""),
            "admin_chat_id": int(admin_chat_id),
            "admin_message_id": int(admin_message_id),
            "status": str(status or "open"),
            "created_at": now_iso,
        }

    def find_support_ticket_by_admin_msg(
        self,
        admin_chat_id: int,
        admin_message_id: int,
    ) -> dict | None:
        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                f"""
                SELECT * FROM telegram_support_tickets
                WHERE admin_chat_id = {ph} AND admin_message_id = {ph}
                ORDER BY id DESC
                LIMIT 1
                """,
                (int(admin_chat_id), int(admin_message_id)),
            )
            r = cur.fetchone()
            return dict(r) if r else None

    # ------------------------------------------------------------------
    # Telegram Auto-Reminder Deduplication Logs
    # ------------------------------------------------------------------
    def has_reminder_been_sent(self, reminder_key: str) -> bool:
        clean_key = str(reminder_key or "").strip()
        if not clean_key:
            return False
        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                f"SELECT 1 FROM telegram_reminder_logs WHERE reminder_key = {ph}",
                (clean_key,),
            )
            return cur.fetchone() is not None

    def mark_reminder_sent(self, reminder_key: str, phone: str, kind: str) -> None:
        clean_key = str(reminder_key or "").strip()
        if not clean_key:
            return
        ph = self._ph()
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                f"""
                INSERT INTO telegram_reminder_logs (reminder_key, phone, kind, sent_at)
                VALUES ({ph}, {ph}, {ph}, {ph})
                ON CONFLICT (reminder_key) DO NOTHING
                """,
                (clean_key, self._normalize_phone_db(phone), str(kind or ""), now_iso),
            )
            if not self.use_pg:
                conn.commit()

    def purge_coach_cloud_records(self, phone: str) -> dict[str, int]:
        """Permanently deletes cloud-side records associated with a normalized coach phone number."""
        clean_p = self._normalize_phone_db(phone)
        counts = {
            "sms_accounts": 0,
            "sms_recharge_payments": 0,
            "telegram_links": 0,
            "telegram_reminder_logs": 0,
            "discount_redemptions": 0,
            "wallet_accounts": 0,
            "wallet_transactions": 0,
        }
        if not clean_p:
            return counts
        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            for table_name in (
                "sms_accounts",
                "sms_recharge_payments",
                "telegram_links",
                "telegram_reminder_logs",
                "discount_redemptions",
                "wallet_accounts",
                "wallet_transactions",
            ):
                cur.execute(f"DELETE FROM {table_name} WHERE phone = {ph}", (clean_p,))
                counts[table_name] = int(cur.rowcount or 0) if (cur.rowcount or 0) > 0 else 0
            if not self.use_pg:
                conn.commit()
        return counts

    # ------------------------------------------------------------------
    # Coach Wallet Accounts & Atomic Transactions (PostgreSQL / SQLite)
    # ------------------------------------------------------------------
    def get_wallet_balance(self, phone: str) -> dict:
        clean_p = self._normalize_phone_db(phone)
        if not clean_p:
            return {
                "phone": "",
                "trainer_name": "مربی",
                "balance_toman": 0,
                "total_deposited_toman": 0,
                "total_spent_toman": 0,
                "updated_at": "",
            }
        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(f"SELECT * FROM wallet_accounts WHERE phone = {ph}", (clean_p,))
            r = cur.fetchone()
            if not r:
                return {
                    "phone": clean_p,
                    "trainer_name": "مربی",
                    "balance_toman": 0,
                    "total_deposited_toman": 0,
                    "total_spent_toman": 0,
                    "updated_at": "",
                }
            d = dict(r)
            d["balance_toman"] = max(0, int(d.get("balance_toman") or 0))
            d["total_deposited_toman"] = max(0, int(d.get("total_deposited_toman") or 0))
            d["total_spent_toman"] = max(0, int(d.get("total_spent_toman") or 0))
            return d

    def list_wallet_transactions(self, phone: str, limit: int = 50) -> list[dict]:
        clean_p = self._normalize_phone_db(phone)
        if not clean_p:
            return []
        safe_limit = max(1, min(int(limit or 50), 500))
        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                f"""
                SELECT * FROM wallet_transactions
                WHERE phone = {ph}
                ORDER BY created_at DESC, id DESC
                LIMIT {ph}
                """,
                (clean_p, safe_limit),
            )
            return [dict(r) for r in cur.fetchall()]

    def list_recent_wallet_topups(self, limit: int = 30) -> list[dict]:
        safe_limit = max(1, min(int(limit or 30), 500))
        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                f"""
                SELECT * FROM wallet_transactions
                WHERE tx_type = 'deposit'
                ORDER BY created_at DESC, id DESC
                LIMIT {ph}
                """,
                (safe_limit,),
            )
            return [dict(r) for r in cur.fetchall()]

    def create_wallet_topup_order(self, order: dict) -> dict:
        ph = self._ph()
        now_iso = str(order.get("created_at") or datetime.now(timezone.utc).isoformat())
        now_shamsi = str(order.get("created_at_shamsi") or to_shamsi())
        clean_p = self._normalize_phone_db(order.get("phone") or "")
        record = {
            "tx_id": str(order["tx_id"]),
            "phone": clean_p,
            "trainer_name": str(order.get("trainer_name") or "مربی"),
            "tx_type": "deposit",
            "amount_toman": int(order["amount_toman"]),
            "balance_after_toman": int(order.get("balance_after_toman") or 0),
            "status": str(order.get("status") or "pending"),
            "description": str(order.get("description") or "در انتظار تایید درگاه بانکی"),
            "track_id": str(order.get("track_id") or ""),
            "ref_id": str(order.get("ref_id") or ""),
            "card_pan": str(order.get("card_pan") or ""),
            "sms_count": 0,
            "discount_code": "",
            "created_at": now_iso,
            "created_at_shamsi": now_shamsi,
            "paid_at": str(order.get("paid_at") or ""),
            "paid_at_shamsi": str(order.get("paid_at_shamsi") or "-"),
        }
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                f"""
                INSERT INTO wallet_transactions (
                    tx_id, phone, trainer_name, tx_type, amount_toman, balance_after_toman,
                    status, description, track_id, ref_id, card_pan, sms_count, discount_code,
                    created_at, created_at_shamsi, paid_at, paid_at_shamsi
                )
                VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph})
                """,
                (
                    record["tx_id"],
                    record["phone"],
                    record["trainer_name"],
                    record["tx_type"],
                    record["amount_toman"],
                    record["balance_after_toman"],
                    record["status"],
                    record["description"],
                    record["track_id"],
                    record["ref_id"],
                    record["card_pan"],
                    record["sms_count"],
                    record["discount_code"],
                    record["created_at"],
                    record["created_at_shamsi"],
                    record["paid_at"],
                    record["paid_at_shamsi"],
                ),
            )
            if not self.use_pg:
                conn.commit()
        return record

    def get_wallet_transaction(self, tx_id: str = "", track_id: str = "") -> dict | None:
        clean_tx = str(tx_id or "").strip()
        clean_track = str(track_id or "").strip()
        if not clean_tx and not clean_track:
            return None
        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            if clean_tx:
                cur.execute(f"SELECT * FROM wallet_transactions WHERE tx_id = {ph}", (clean_tx,))
            else:
                cur.execute(f"SELECT * FROM wallet_transactions WHERE track_id = {ph}", (clean_track,))
            r = cur.fetchone()
            return dict(r) if r else None

    def mark_wallet_topup_paid_atomic(
        self,
        tx_id: str,
        ref_id: str,
        card_pan: str,
        paid_at: str,
        paid_at_shamsi: str,
    ) -> tuple[bool, int, dict | None]:
        """Atomically and idempotently credits wallet_accounts for a paid deposit tx."""
        clean_tx = str(tx_id or "").strip()
        if not clean_tx:
            return False, 0, None
        ph = self._ph()
        clean_ref = str(ref_id or "").strip()
        desc_text = f"شماره پیگیری: {clean_ref or '-'}"

        def _run_in_tx(cur) -> tuple[bool, int, dict | None]:
            cur.execute(f"SELECT * FROM wallet_transactions WHERE tx_id = {ph}", (clean_tx,))
            row = cur.fetchone()
            if not row:
                return False, 0, None
            tx = dict(row)
            phone = str(tx["phone"])
            trainer_name = str(tx.get("trainer_name") or "مربی")
            amount = max(0, int(tx["amount_toman"]))

            cur.execute(
                f"""
                UPDATE wallet_transactions
                SET status = 'paid',
                    ref_id = {ph},
                    card_pan = {ph},
                    description = {ph},
                    paid_at = {ph},
                    paid_at_shamsi = {ph}
                WHERE tx_id = {ph} AND status = 'pending' AND tx_type = 'deposit'
                """,
                (
                    clean_ref,
                    str(card_pan or ""),
                    desc_text,
                    str(paid_at or ""),
                    str(paid_at_shamsi or "-"),
                    clean_tx,
                ),
            )
            if cur.rowcount == 1:
                cur.execute(
                    f"""
                    INSERT INTO wallet_accounts (
                        phone, trainer_name, balance_toman, total_deposited_toman, total_spent_toman, updated_at
                    )
                    VALUES ({ph}, {ph}, {ph}, {ph}, 0, {ph})
                    ON CONFLICT (phone) DO UPDATE SET
                        balance_toman = wallet_accounts.balance_toman + EXCLUDED.balance_toman,
                        total_deposited_toman = wallet_accounts.total_deposited_toman + EXCLUDED.total_deposited_toman,
                        updated_at = EXCLUDED.updated_at,
                        trainer_name = CASE
                            WHEN wallet_accounts.trainer_name IN ('', 'مربی', 'مربی باشگاه')
                                 AND EXCLUDED.trainer_name NOT IN ('', 'مربی', 'مربی باشگاه')
                            THEN EXCLUDED.trainer_name
                            ELSE wallet_accounts.trainer_name
                        END
                    """,
                    (phone, trainer_name, amount, amount, str(paid_at or "")),
                )
                cur.execute(f"SELECT balance_toman FROM wallet_accounts WHERE phone = {ph}", (phone,))
                brow = cur.fetchone()
                new_bal = int(brow["balance_toman"] if isinstance(brow, dict) else brow[0]) if brow else amount
                cur.execute(
                    f"UPDATE wallet_transactions SET balance_after_toman = {ph} WHERE tx_id = {ph}",
                    (new_bal, clean_tx),
                )
                cur.execute(f"SELECT * FROM wallet_transactions WHERE tx_id = {ph}", (clean_tx,))
                updated_row = cur.fetchone()
                return True, new_bal, dict(updated_row) if updated_row else tx

            cur.execute(f"SELECT balance_toman FROM wallet_accounts WHERE phone = {ph}", (phone,))
            brow = cur.fetchone()
            cur_bal = int(brow["balance_toman"] if isinstance(brow, dict) else brow[0]) if brow else 0
            cur.execute(f"SELECT * FROM wallet_transactions WHERE tx_id = {ph}", (clean_tx,))
            cur_tx = cur.fetchone()
            return False, cur_bal, dict(cur_tx) if cur_tx else tx

        with self._connect() as conn:
            if self.use_pg:
                with conn.transaction():
                    cur = conn.cursor()
                    return _run_in_tx(cur)
            else:
                cur = conn.cursor()
                try:
                    if not conn.in_transaction:
                        conn.execute("BEGIN IMMEDIATE")
                    res = _run_in_tx(cur)
                    conn.commit()
                    return res
                except Exception:
                    conn.rollback()
                    raise


    def mark_wallet_topup_failed(self, tx_id: str, status: str = "failed") -> None:
        clean_tx = str(tx_id or "").strip()
        if not clean_tx:
            return
        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                f"""
                UPDATE wallet_transactions
                SET status = {ph}
                WHERE tx_id = {ph} AND status = 'pending' AND tx_type = 'deposit'
                """,
                (str(status or "failed"), clean_tx),
            )
            if not self.use_pg:
                conn.commit()

    def pay_sms_package_from_wallet_atomic(
        self,
        phone: str,
        trainer_name: str,
        sms_count: int,
        amount_toman: int,
        discount_code: str = "",
        original_amount_toman: int | None = None,
        discount_amount_toman: int = 0,
    ) -> dict:
        """Atomically deducts wallet balance, credits sms_accounts, logs wallet tx & paid sms order."""
        import uuid as _uuid

        clean_p = self._normalize_phone_db(phone)
        clean_name = str(trainer_name or "مربی").strip() or "مربی"
        cnt = int(sms_count)
        amt = max(0, int(amount_toman))
        orig_amt = int(original_amount_toman if original_amount_toman is not None else amt)
        disc_amt = max(0, int(discount_amount_toman or 0))
        disc_code = self._normalize_discount_code(discount_code) if discount_code else ""
        now_iso = datetime.now(timezone.utc).isoformat()
        now_shamsi = to_shamsi()
        tx_id = f"wtx_{_uuid.uuid4().hex[:12]}"
        order_id = f"smsw_{_uuid.uuid4().hex[:10]}"
        ph = self._ph()

        def _run_in_tx(cur) -> dict:
            cur.execute(f"SELECT balance_toman FROM wallet_accounts WHERE phone = {ph}", (clean_p,))
            brow = cur.fetchone()
            cur_bal = max(0, int(brow["balance_toman"] if isinstance(brow, dict) else brow[0])) if brow else 0

            cur.execute(
                f"""
                UPDATE wallet_accounts
                SET balance_toman = balance_toman - {ph},
                    total_spent_toman = total_spent_toman + {ph},
                    updated_at = {ph}
                WHERE phone = {ph} AND balance_toman >= {ph}
                """,
                (amt, amt, now_iso, clean_p, amt),
            )
            if cur.rowcount != 1:
                cur.execute(f"SELECT remaining FROM sms_accounts WHERE phone = {ph}", (clean_p,))
                srow = cur.fetchone()
                cur_sms = int(srow["remaining"] if isinstance(srow, dict) else srow[0]) if srow else 0
                return {
                    "ok": False,
                    "error_code": "INSUFFICIENT_WALLET_BALANCE",
                    "wallet_balance_toman": cur_bal,
                    "required_toman": amt,
                    "deficit_toman": max(0, amt - cur_bal),
                    "new_sms_balance": cur_sms,
                    "tx_id": "",
                    "order_id": "",
                    "paid_at_shamsi": "",
                }

            cur.execute(f"SELECT balance_toman FROM wallet_accounts WHERE phone = {ph}", (clean_p,))
            nbrow = cur.fetchone()
            new_wallet_bal = max(0, int(nbrow["balance_toman"] if isinstance(nbrow, dict) else nbrow[0])) if nbrow else 0

            cur.execute(
                f"""
                INSERT INTO sms_accounts (
                    phone, trainer_name, gym_name, remaining, total_credited, total_used,
                    status, registered_at_shamsi, last_recharge_shamsi, updated_at
                )
                VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, 0, 'active', {ph}, {ph}, {ph})
                ON CONFLICT (phone) DO UPDATE SET
                    remaining = sms_accounts.remaining + EXCLUDED.remaining,
                    total_credited = sms_accounts.total_credited + EXCLUDED.total_credited,
                    status = 'active',
                    last_recharge_shamsi = EXCLUDED.last_recharge_shamsi,
                    updated_at = EXCLUDED.updated_at,
                    trainer_name = CASE
                        WHEN sms_accounts.trainer_name IN ('', 'مربی', 'مربی باشگاه')
                             AND EXCLUDED.trainer_name NOT IN ('', 'مربی', 'مربی باشگاه')
                        THEN EXCLUDED.trainer_name
                        ELSE sms_accounts.trainer_name
                    END
                """,
                (clean_p, clean_name, "نرم‌افزار مدیریت ورزشی نِمُو", cnt, cnt, now_shamsi, now_shamsi, now_iso),
            )
            cur.execute(f"SELECT remaining FROM sms_accounts WHERE phone = {ph}", (clean_p,))
            srow = cur.fetchone()
            new_sms_bal = int(srow["remaining"] if isinstance(srow, dict) else srow[0]) if srow else cnt

            desc = f"بابت خرید {cnt} بسته پیامکی"
            cur.execute(
                f"""
                INSERT INTO wallet_transactions (
                    tx_id, phone, trainer_name, tx_type, amount_toman, balance_after_toman,
                    status, description, track_id, ref_id, card_pan, sms_count, discount_code,
                    created_at, created_at_shamsi, paid_at, paid_at_shamsi
                )
                VALUES ({ph}, {ph}, {ph}, 'withdraw', {ph}, {ph}, 'paid', {ph}, {ph}, 'WALLET', '', {ph}, {ph}, {ph}, {ph}, {ph}, {ph})
                """,
                (tx_id, clean_p, clean_name, amt, new_wallet_bal, desc, tx_id, cnt, disc_code, now_iso, now_shamsi, now_iso, now_shamsi),
            )

            unit_price = orig_amt // cnt if cnt > 0 else 300
            cur.execute(
                f"""
                INSERT INTO sms_recharge_payments (
                    order_id, phone, trainer_name, sms_count, unit_price_toman,
                    amount_toman, amount_rial, track_id, ref_id, card_pan,
                    status, credited, created_at, paid_at, created_at_shamsi, paid_at_shamsi,
                    discount_code, original_amount_toman, discount_amount_toman
                )
                VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, 'WALLET', '', 'paid', 1, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph})
                """,
                (
                    order_id, clean_p, clean_name, cnt, unit_price,
                    amt, amt * 10, tx_id,
                    now_iso, now_iso, now_shamsi, now_shamsi,
                    disc_code, orig_amt, disc_amt,
                ),
            )
            return {
                "ok": True,
                "error_code": "",
                "wallet_balance_toman": new_wallet_bal,
                "required_toman": amt,
                "deficit_toman": 0,
                "new_sms_balance": new_sms_bal,
                "tx_id": tx_id,
                "order_id": order_id,
                "paid_at_shamsi": now_shamsi,
            }

        with self._connect() as conn:
            if self.use_pg:
                with conn.transaction():
                    cur = conn.cursor()
                    return _run_in_tx(cur)
            else:
                cur = conn.cursor()
                try:
                    if not conn.in_transaction:
                        conn.execute("BEGIN IMMEDIATE")
                    res = _run_in_tx(cur)
                    conn.commit()
                    return res
                except Exception:
                    conn.rollback()
                    raise


    def admin_adjust_wallet_atomic(self, phone: str, delta_toman: int, note: str = "") -> dict:
        """Atomically adjusts a coach wallet balance (clamped at >= 0) and records an admin_adjust tx."""
        import uuid as _uuid

        clean_p = self._normalize_phone_db(phone)
        delta = int(delta_toman)
        now_iso = datetime.now(timezone.utc).isoformat()
        now_shamsi = to_shamsi()
        tx_id = f"wadj_{_uuid.uuid4().hex[:12]}"
        desc = (note or "").strip() or ("شارژ دستی مدیریت" if delta >= 0 else "کسر دستی مدیریت")
        ph = self._ph()

        def _run_in_tx(cur) -> dict:
            cur.execute(
                f"SELECT balance_toman, total_deposited_toman, total_spent_toman, trainer_name FROM wallet_accounts WHERE phone = {ph}",
                (clean_p,),
            )
            row = cur.fetchone()
            if row:
                d = dict(row) if isinstance(row, dict) else {
                    "balance_toman": row[0],
                    "total_deposited_toman": row[1],
                    "total_spent_toman": row[2],
                    "trainer_name": row[3],
                }
                prev_bal = max(0, int(d.get("balance_toman") or 0))
                prev_dep = max(0, int(d.get("total_deposited_toman") or 0))
                prev_spent = max(0, int(d.get("total_spent_toman") or 0))
                tname = str(d.get("trainer_name") or "مربی")
            else:
                prev_bal = 0
                prev_dep = 0
                prev_spent = 0
                tname = "مربی"

            new_bal = max(0, prev_bal + delta)
            actual_delta = new_bal - prev_bal
            new_dep = prev_dep + (actual_delta if actual_delta > 0 else 0)
            new_spent = prev_spent

            cur.execute(
                f"""
                INSERT INTO wallet_accounts (
                    phone, trainer_name, balance_toman, total_deposited_toman, total_spent_toman, updated_at
                )
                VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph})
                ON CONFLICT (phone) DO UPDATE SET
                    balance_toman = EXCLUDED.balance_toman,
                    total_deposited_toman = EXCLUDED.total_deposited_toman,
                    updated_at = EXCLUDED.updated_at
                """,
                (clean_p, tname, new_bal, new_dep, new_spent, now_iso),
            )
            cur.execute(
                f"""
                INSERT INTO wallet_transactions (
                    tx_id, phone, trainer_name, tx_type, amount_toman, balance_after_toman,
                    status, description, track_id, ref_id, card_pan, sms_count, discount_code,
                    created_at, created_at_shamsi, paid_at, paid_at_shamsi
                )
                VALUES ({ph}, {ph}, {ph}, 'admin_adjust', {ph}, {ph}, 'paid', {ph}, {ph}, 'ADMIN', '', 0, '', {ph}, {ph}, {ph}, {ph})
                """,
                (tx_id, clean_p, tname, abs(actual_delta), new_bal, desc, tx_id, now_iso, now_shamsi, now_iso, now_shamsi),
            )
            return {
                "ok": True,
                "phone": clean_p,
                "previous_balance_toman": prev_bal,
                "applied_delta_toman": actual_delta,
                "balance_toman": new_bal,
                "tx_id": tx_id,
            }

        with self._connect() as conn:
            if self.use_pg:
                with conn.transaction():
                    cur = conn.cursor()
                    return _run_in_tx(cur)
            else:
                cur = conn.cursor()
                try:
                    if not conn.in_transaction:
                        conn.execute("BEGIN IMMEDIATE")
                    res = _run_in_tx(cur)
                    conn.commit()
                    return res
                except Exception:
                    conn.rollback()
                    raise

    # ------------------------------------------------------------------
    # Lightweight Media Metadata Index (PostgreSQL / SQLite; NO binaries)
    # ------------------------------------------------------------------
    def upsert_media_index_item(
        self,
        filename: str,
        media_type: str,
        title_fa: str,
        file_size_mb: float,
        upload_date: str = "",
        upload_shamsi: str = "-",
    ) -> None:
        fn = str(filename or "").strip()
        if not fn:
            return
        mtype = "image" if str(media_type or "").strip().lower() == "image" else "video"
        s3_key = f"{mtype}/{fn}"
        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            self._ensure_media_index_table(cur, conn)
            cur.execute(
                f"""
                INSERT INTO media_index (
                    s3_key, filename, media_type, title_fa, file_size_mb, upload_date, upload_shamsi, synced_at
                )
                VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph})
                ON CONFLICT (s3_key) DO UPDATE SET
                    filename = EXCLUDED.filename,
                    media_type = EXCLUDED.media_type,
                    title_fa = EXCLUDED.title_fa,
                    file_size_mb = EXCLUDED.file_size_mb,
                    upload_date = EXCLUDED.upload_date,
                    upload_shamsi = EXCLUDED.upload_shamsi,
                    synced_at = EXCLUDED.synced_at
                """,
                (
                    s3_key,
                    fn,
                    mtype,
                    str(title_fa or fn),
                    float(file_size_mb or 0.0),
                    str(upload_date or ""),
                    str(upload_shamsi or "-"),
                    time.time(),
                ),
            )
            if not self.use_pg:
                conn.commit()

    def delete_media_index_item(self, filename: str, media_type: str | None = None) -> int:
        fn = str(filename or "").strip()
        if not fn:
            return 0
        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            self._ensure_media_index_table(cur, conn)
            mtype = str(media_type or "").strip().lower()
            if mtype in ("video", "image"):
                cur.execute(f"DELETE FROM media_index WHERE s3_key = {ph}", (f"{mtype}/{fn}",))
            else:
                cur.execute(f"DELETE FROM media_index WHERE filename = {ph}", (fn,))
            deleted = int(cur.rowcount or 0)
            if not self.use_pg:
                conn.commit()
            return deleted

    def replace_media_index(self, items: list[dict]) -> int:
        ph = self._ph()
        now_ts = time.time()
        deduped: dict[str, tuple] = {}
        for item in items or []:
            fn = str(item.get("filename") or "").strip()
            if not fn:
                continue
            mtype = "image" if str(item.get("type") or item.get("media_type") or "").strip().lower() == "image" else "video"
            s3_key = f"{mtype}/{fn}"
            deduped[s3_key] = (
                s3_key,
                fn,
                mtype,
                str(item.get("title_fa") or fn),
                float(item.get("file_size_mb") or 0.0),
                str(item.get("upload_date") or ""),
                str(item.get("upload_shamsi") or "-"),
                now_ts,
            )
        rows = list(deduped.values())
        insert_sql = f"""
            INSERT INTO media_index (
                s3_key, filename, media_type, title_fa, file_size_mb, upload_date, upload_shamsi, synced_at
            )
            VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph})
        """
        with self._connect() as conn:
            cur = conn.cursor()
            self._ensure_media_index_table(cur, conn)
            if self.use_pg:
                with conn.transaction():
                    cur.execute("DELETE FROM media_index")
                    if rows:
                        cur.executemany(insert_sql, rows)
            else:
                try:
                    if not conn.in_transaction:
                        conn.execute("BEGIN IMMEDIATE")
                    cur.execute("DELETE FROM media_index")
                    if rows:
                        cur.executemany(insert_sql, rows)
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise
        return len(rows)

    def get_media_index_stats(self) -> dict:
        with self._connect() as conn:
            cur = conn.cursor()
            self._ensure_media_index_table(cur, conn)
            cur.execute("""
                SELECT
                    COUNT(*) AS cnt,
                    COALESCE(SUM(file_size_mb), 0) AS total_mb,
                    (SELECT upload_shamsi FROM media_index ORDER BY upload_date DESC, filename ASC LIMIT 1) AS last_shamsi
                FROM media_index
            """)
            row = cur.fetchone()
            if not row:
                return {"total_count": 0, "total_size_mb": "0.00", "last_upload_shamsi": "هنوز رسانه‌ای آپلود نشده"}
            r = dict(row) if isinstance(row, dict) else {"cnt": row[0], "total_mb": row[1], "last_shamsi": row[2]}
            cnt = int(r.get("cnt") or 0)
            total_mb = float(r.get("total_mb") or 0.0)
            last_shamsi = str(r.get("last_shamsi") or "-") if cnt > 0 else "هنوز رسانه‌ای آپلود نشده"
            return {
                "total_count": cnt,
                "total_size_mb": f"{total_mb:.2f}",
                "last_upload_shamsi": last_shamsi,
            }

    def query_media_index(
        self,
        page: int = 1,
        per_page: int = 50,
        q: str = "",
        origin_url: str = "",
    ) -> dict:
        safe_per_page = max(10, min(200, int(per_page or 50)))
        q_norm = str(q or "").strip().lower()
        origin_clean = str(origin_url or "").rstrip("/")
        ph = self._ph()

        with self._connect() as conn:
            cur = conn.cursor()
            self._ensure_media_index_table(cur, conn)
            cur.execute("""
                SELECT
                    COUNT(*) AS cnt,
                    COALESCE(SUM(file_size_mb), 0) AS total_mb,
                    (SELECT upload_shamsi FROM media_index ORDER BY upload_date DESC, filename ASC LIMIT 1) AS last_shamsi
                FROM media_index
            """)
            srow = cur.fetchone()
            sr = dict(srow) if isinstance(srow, dict) else {"cnt": srow[0], "total_mb": srow[1], "last_shamsi": srow[2]}
            total_count = int(sr.get("cnt") or 0)
            total_mb = float(sr.get("total_mb") or 0.0)
            last_upload_shamsi = str(sr.get("last_shamsi") or "-") if total_count > 0 else "هنوز رسانه‌ای آپلود نشده"

            if q_norm:
                like_pat = f"%{q_norm}%"
                where_sql = f"WHERE LOWER(filename) LIKE {ph} OR LOWER(title_fa) LIKE {ph}"
                where_params: tuple = (like_pat, like_pat)
                cur.execute(f"SELECT COUNT(*) AS cnt FROM media_index {where_sql}", where_params)
                frow = cur.fetchone()
                filtered_count = int((dict(frow).get("cnt") if isinstance(frow, dict) else frow[0]) or 0)
            else:
                where_sql = ""
                where_params = ()
                filtered_count = total_count

            total_pages = max(1, (filtered_count + safe_per_page - 1) // safe_per_page)
            safe_page = max(1, min(int(page or 1), total_pages))
            offset = (safe_page - 1) * safe_per_page

            cur.execute(
                f"""
                SELECT filename, media_type, title_fa, file_size_mb, upload_shamsi
                FROM media_index
                {where_sql}
                ORDER BY upload_date DESC, filename ASC
                LIMIT {ph} OFFSET {ph}
                """,
                where_params + (safe_per_page, offset),
            )
            fetched = [dict(r) for r in cur.fetchall()]

        items = []
        for idx_off, row in enumerate(fetched):
            fn = str(row.get("filename") or "")
            mtype = str(row.get("media_type") or "video")
            url = f"{origin_clean}/{mtype}/{quote(fn)}" if origin_clean else f"/{mtype}/{quote(fn)}"
            items.append(
                {
                    "index": offset + idx_off + 1,
                    "filename": fn,
                    "title_fa": str(row.get("title_fa") or fn),
                    "type": mtype,
                    "file_size_mb": float(row.get("file_size_mb") or 0.0),
                    "upload_shamsi": str(row.get("upload_shamsi") or "-"),
                    "url": url,
                }
            )

        return {
            "success": True,
            "total_count": total_count,
            "filtered_count": filtered_count,
            "total_size_mb": f"{total_mb:.2f}",
            "last_upload_shamsi": last_upload_shamsi,
            "page": safe_page,
            "per_page": safe_per_page,
            "total_pages": total_pages,
            "items": items,
        }

    # ------------------------------------------------------------------
    # Atomic SMS Credit Helpers (PostgreSQL / SQLite)
    # ------------------------------------------------------------------
    def deduct_sms_credit_atomic(self, phone: str) -> tuple[bool, int]:
        """Atomically reserves 1 SMS credit if remaining > 0. Returns `(ok, remaining)`."""
        clean_p = self._normalize_phone_db(phone)
        if not clean_p:
            return False, 0
        ph = self._ph()
        now_iso = datetime.now(timezone.utc).isoformat()

        def _run_in_tx(cur) -> tuple[bool, int]:
            cur.execute(
                f"""
                UPDATE sms_accounts
                SET remaining = remaining - 1,
                    total_used = total_used + 1,
                    status = CASE WHEN remaining - 1 <= 0 THEN 'depleted' ELSE status END,
                    updated_at = {ph}
                WHERE phone = {ph} AND remaining > 0
                """,
                (now_iso, clean_p),
            )
            deducted = cur.rowcount == 1
            cur.execute(f"SELECT remaining FROM sms_accounts WHERE phone = {ph}", (clean_p,))
            row = cur.fetchone()
            rem = int(row["remaining"] if isinstance(row, dict) else row[0]) if row else 0
            return deducted, max(0, rem)

        with self._connect() as conn:
            if self.use_pg:
                with conn.transaction():
                    return _run_in_tx(conn.cursor())
            cur = conn.cursor()
            try:
                if not conn.in_transaction:
                    conn.execute("BEGIN IMMEDIATE")
                res = _run_in_tx(cur)
                conn.commit()
                return res
            except Exception:
                conn.rollback()
                raise

    def refund_sms_credit_atomic(self, phone: str) -> int:
        """Atomically refunds 1 SMS credit after a gateway failure and returns new remaining."""
        clean_p = self._normalize_phone_db(phone)
        if not clean_p:
            return 0
        ph = self._ph()
        now_iso = datetime.now(timezone.utc).isoformat()

        def _run_in_tx(cur) -> int:
            cur.execute(
                f"""
                UPDATE sms_accounts
                SET remaining = remaining + 1,
                    total_used = CASE WHEN total_used > 0 THEN total_used - 1 ELSE 0 END,
                    status = 'active',
                    updated_at = {ph}
                WHERE phone = {ph}
                """,
                (now_iso, clean_p),
            )
            cur.execute(f"SELECT remaining FROM sms_accounts WHERE phone = {ph}", (clean_p,))
            row = cur.fetchone()
            rem = int(row["remaining"] if isinstance(row, dict) else row[0]) if row else 0
            return max(0, rem)

        with self._connect() as conn:
            if self.use_pg:
                with conn.transaction():
                    return _run_in_tx(conn.cursor())
            cur = conn.cursor()
            try:
                if not conn.in_transaction:
                    conn.execute("BEGIN IMMEDIATE")
                rem = _run_in_tx(cur)
                conn.commit()
                return rem
            except Exception:
                conn.rollback()
                raise

    # ------------------------------------------------------------------
    # Cloud Auto-SMS Settings, Synced Members & Dispatch Logs
    # ------------------------------------------------------------------
    @staticmethod
    def _parse_iso_utc(raw) -> datetime | None:
        text = str(raw or "").strip()
        if not text:
            return None
        try:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except ValueError:
            return None

    @classmethod
    def _normalize_iso_utc(cls, raw, fallback: str = "") -> str:
        dt = cls._parse_iso_utc(raw)
        if dt is None:
            return fallback
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    @staticmethod
    def _to_bool_int(raw, default: int = 0) -> int:
        if raw is None:
            return default
        if isinstance(raw, bool):
            return 1 if raw else 0
        if isinstance(raw, (int, float)):
            return 1 if int(raw) != 0 else 0
        text = str(raw).strip().lower()
        if text in ("1", "true", "yes", "on"):
            return 1
        if text in ("0", "false", "no", "off", ""):
            return 0
        return default

    @staticmethod
    def _default_auto_sms_settings(trainer_phone: str) -> dict:
        return {
            "trainer_phone": trainer_phone,
            "trainer_name": "",
            "gym_name": "",
            "welcome_enabled": False,
            "birthday_enabled": False,
            "tuition_enabled": False,
            "tuition_days_ahead": 1,
            "send_hour_tehran": 9,
            "updated_at_utc": "",
        }

    @classmethod
    def _hydrate_auto_sms_settings(cls, row, trainer_phone: str) -> dict:
        if not row:
            return cls._default_auto_sms_settings(trainer_phone)
        d = dict(row)
        raw_days = d.get("tuition_days_ahead")
        raw_hour = d.get("send_hour_tehran")
        try:
            days = max(0, min(3, int(raw_days if raw_days is not None else 1)))
        except (ValueError, TypeError):
            days = 1
        try:
            hour = max(7, min(21, int(raw_hour if raw_hour is not None else 9)))
        except (ValueError, TypeError):
            hour = 9
        return {
            "trainer_phone": str(d.get("trainer_phone") or trainer_phone),
            "trainer_name": str(d.get("trainer_name") or ""),
            "gym_name": str(d.get("gym_name") or ""),
            "welcome_enabled": bool(int(d.get("welcome_enabled") or 0)),
            "birthday_enabled": bool(int(d.get("birthday_enabled") or 0)),
            "tuition_enabled": bool(int(d.get("tuition_enabled") or 0)),
            "tuition_days_ahead": days,
            "send_hour_tehran": hour,
            "updated_at_utc": str(d.get("updated_at_utc") or ""),
        }

    @classmethod
    def _normalize_member_phone(cls, raw) -> str:
        text = cls._normalize_digits(raw).strip()
        if not text or text == "-":
            return "-"
        digits = cls._normalize_phone_db(text)
        return digits if digits else "-"

    @staticmethod
    def _normalize_member_gender(raw) -> str:
        text = str(raw or "").strip().lower()
        if text in ("female", "f", "woman", "خانم", "زن"):
            return "female"
        return "male"

    @staticmethod
    def _normalize_member_fee(raw) -> float | None:
        if raw is None or isinstance(raw, bool):
            return None
        if isinstance(raw, (int, float)):
            return float(raw)
        text = DatabaseManager._normalize_digits(raw).replace(",", "").replace("،", "").strip()
        if not text:
            return None
        try:
            return float(text)
        except ValueError:
            return None

    @staticmethod
    def _compute_member_status(raw_status: str, expire_shamsi: str) -> str:
        st = str(raw_status or "").strip().lower()
        if st == "archived":
            return "archived"
        if expire_shamsi and is_valid_shamsi(expire_shamsi):
            return "active" if is_membership_active(expire_shamsi) else "expired"
        return "expired"

    @staticmethod
    def _hydrate_coach_member(row) -> dict:
        d = dict(row)
        fee = d.get("tuition_fee")
        return {
            "sync_uid": str(d.get("sync_uid") or ""),
            "trainer_phone": str(d.get("trainer_phone") or ""),
            "first_name": str(d.get("first_name") or ""),
            "last_name": str(d.get("last_name") or ""),
            "phone": str(d.get("phone") or ""),
            "gender": str(d.get("gender") or "male"),
            "birth_date_shamsi": str(d.get("birth_date_shamsi") or ""),
            "membership_type": str(d.get("membership_type") or "12_sessions"),
            "membership_start_shamsi": str(d.get("membership_start_shamsi") or ""),
            "membership_expire_shamsi": str(d.get("membership_expire_shamsi") or ""),
            "tuition_fee": float(fee) if fee is not None else None,
            "status": str(d.get("status") or "active"),
            "notes": str(d.get("notes") or ""),
            "source": str(d.get("source") or "desktop"),
            "updated_at_utc": str(d.get("updated_at_utc") or ""),
            "deleted_at_utc": str(d.get("deleted_at_utc") or ""),
        }

    def get_coach_auto_sms_settings(self, trainer_phone: str) -> dict:
        clean_p = self._normalize_phone_db(trainer_phone)
        if not clean_p:
            return self._default_auto_sms_settings("")
        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                f"SELECT * FROM coach_auto_sms_settings WHERE trainer_phone = {ph}",
                (clean_p,),
            )
            return self._hydrate_auto_sms_settings(cur.fetchone(), clean_p)

    def upsert_coach_auto_sms_settings(self, trainer_phone: str, data: dict, force: bool = False) -> dict:
        clean_p = self._normalize_phone_db(trainer_phone)
        if not clean_p:
            return self._default_auto_sms_settings("")
        payload = data if isinstance(data, dict) else {}
        ph = self._ph()

        def _run_in_tx(cur) -> dict:
            cur.execute(
                f"SELECT * FROM coach_auto_sms_settings WHERE trainer_phone = {ph}",
                (clean_p,),
            )
            existing_row = cur.fetchone()
            existing = self._hydrate_auto_sms_settings(existing_row, clean_p)

            incoming_dt = self._parse_iso_utc(payload.get("updated_at_utc"))
            existing_dt = self._parse_iso_utc(existing.get("updated_at_utc"))
            should_write = bool(force or existing_row is None)
            if not should_write:
                if incoming_dt is not None and existing_dt is not None:
                    should_write = incoming_dt >= existing_dt
                elif incoming_dt is not None and existing_dt is None:
                    should_write = True
                elif incoming_dt is None and existing_dt is None:
                    should_write = True
                else:
                    should_write = False

            if not should_write:
                # Preserve non-empty trainer_name/gym_name backfill even when skipping older toggles.
                in_tname = str(payload.get("trainer_name") or "").strip()[:160]
                in_gname = str(payload.get("gym_name") or "").strip()[:160]
                new_tname = existing["trainer_name"] or in_tname
                new_gname = existing["gym_name"] or in_gname
                if new_tname != existing["trainer_name"] or new_gname != existing["gym_name"]:
                    cur.execute(
                        f"UPDATE coach_auto_sms_settings SET trainer_name = {ph}, gym_name = {ph} WHERE trainer_phone = {ph}",
                        (new_tname, new_gname, clean_p),
                    )
                    existing["trainer_name"] = new_tname
                    existing["gym_name"] = new_gname
                return existing

            if force:
                stamp = utc_now_iso()
            else:
                stamp = self._normalize_iso_utc(payload.get("updated_at_utc"), fallback=utc_now_iso())

            in_tname = str(payload.get("trainer_name") or "").strip()[:160]
            in_gname = str(payload.get("gym_name") or "").strip()[:160]
            trainer_name = in_tname if in_tname else existing["trainer_name"]
            gym_name = in_gname if in_gname else existing["gym_name"]

            welcome = (
                self._to_bool_int(payload.get("welcome_enabled"), int(existing["welcome_enabled"]))
                if "welcome_enabled" in payload
                else int(existing["welcome_enabled"])
            )
            birthday = (
                self._to_bool_int(payload.get("birthday_enabled"), int(existing["birthday_enabled"]))
                if "birthday_enabled" in payload
                else int(existing["birthday_enabled"])
            )
            tuition = (
                self._to_bool_int(payload.get("tuition_enabled"), int(existing["tuition_enabled"]))
                if "tuition_enabled" in payload
                else int(existing["tuition_enabled"])
            )

            try:
                raw_days = payload.get("tuition_days_ahead", existing["tuition_days_ahead"])
                tuition_days = max(0, min(3, int(self._normalize_digits(raw_days))))
            except (ValueError, TypeError):
                tuition_days = int(existing["tuition_days_ahead"])

            try:
                raw_hour = payload.get("send_hour_tehran", existing["send_hour_tehran"])
                send_hour = max(7, min(21, int(self._normalize_digits(raw_hour))))
            except (ValueError, TypeError):
                send_hour = int(existing["send_hour_tehran"])

            cur.execute(
                f"""
                INSERT INTO coach_auto_sms_settings (
                    trainer_phone, trainer_name, gym_name,
                    welcome_enabled, birthday_enabled, tuition_enabled,
                    tuition_days_ahead, send_hour_tehran, updated_at_utc
                )
                VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph})
                ON CONFLICT (trainer_phone) DO UPDATE SET
                    trainer_name = EXCLUDED.trainer_name,
                    gym_name = EXCLUDED.gym_name,
                    welcome_enabled = EXCLUDED.welcome_enabled,
                    birthday_enabled = EXCLUDED.birthday_enabled,
                    tuition_enabled = EXCLUDED.tuition_enabled,
                    tuition_days_ahead = EXCLUDED.tuition_days_ahead,
                    send_hour_tehran = EXCLUDED.send_hour_tehran,
                    updated_at_utc = EXCLUDED.updated_at_utc
                """,
                (
                    clean_p,
                    trainer_name,
                    gym_name,
                    welcome,
                    birthday,
                    tuition,
                    tuition_days,
                    send_hour,
                    stamp,
                ),
            )
            cur.execute(
                f"SELECT * FROM coach_auto_sms_settings WHERE trainer_phone = {ph}",
                (clean_p,),
            )
            return self._hydrate_auto_sms_settings(cur.fetchone(), clean_p)

        with self._connect() as conn:
            if self.use_pg:
                with conn.transaction():
                    return _run_in_tx(conn.cursor())
            cur = conn.cursor()
            try:
                if not conn.in_transaction:
                    conn.execute("BEGIN IMMEDIATE")
                result = _run_in_tx(cur)
                conn.commit()
                return result
            except Exception:
                conn.rollback()
                raise

    def list_coaches_with_auto_sms_enabled(self) -> list[dict]:
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT * FROM coach_auto_sms_settings
                WHERE birthday_enabled = 1 OR tuition_enabled = 1
                ORDER BY trainer_phone ASC
                """
            )
            return [self._hydrate_auto_sms_settings(r, str(dict(r).get("trainer_phone") or "")) for r in cur.fetchall()]

    def list_coach_members(self, trainer_phone: str, include_deleted: bool = False, since_utc: str = "") -> list[dict]:
        clean_tp = self._normalize_phone_db(trainer_phone)
        if not clean_tp:
            return []
        ph = self._ph()
        clauses = [f"trainer_phone = {ph}"]
        params: list = [clean_tp]
        if not include_deleted:
            clauses.append("(deleted_at_utc IS NULL OR deleted_at_utc = '')")
        since_clean = str(since_utc or "").strip()
        if since_clean:
            since_norm = self._normalize_iso_utc(since_clean, fallback=since_clean)
            clauses.append(f"updated_at_utc > {ph}")
            params.append(since_norm)
        where_sql = " AND ".join(clauses)
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                f"SELECT * FROM coach_members_sync WHERE {where_sql} ORDER BY updated_at_utc DESC, sync_uid ASC",
                tuple(params),
            )
            return [self._hydrate_coach_member(r) for r in cur.fetchall()]

    def find_coach_member_by_phone(self, trainer_phone: str, phone: str) -> dict | None:
        clean_tp = self._normalize_phone_db(trainer_phone)
        clean_mp = self._normalize_member_phone(phone)
        if not clean_tp or not clean_mp or clean_mp == "-":
            return None
        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                f"""
                SELECT * FROM coach_members_sync
                WHERE trainer_phone = {ph}
                  AND phone = {ph}
                  AND (deleted_at_utc IS NULL OR deleted_at_utc = '')
                ORDER BY updated_at_utc DESC
                LIMIT 1
                """,
                (clean_tp, clean_mp),
            )
            row = cur.fetchone()
            return self._hydrate_coach_member(row) if row else None

    def create_coach_member_from_telegram(self, trainer_phone: str, data: dict) -> dict:
        clean_tp = self._normalize_phone_db(trainer_phone)
        if not clean_tp:
            raise ValueError("شماره موبایل مربی نامعتبر است.")
        payload = data if isinstance(data, dict) else {}
        sync_uid = uuid.uuid4().hex
        first_name = str(payload.get("first_name") or "").strip()[:120]
        last_name = str(payload.get("last_name") or "").strip()[:120]
        phone_val = self._normalize_member_phone(payload.get("phone"))
        gender = self._normalize_member_gender(payload.get("gender"))
        raw_bday = str(payload.get("birth_date_shamsi") or "").strip()
        birth_date = format_shamsi(raw_bday) if (raw_bday and is_valid_shamsi(raw_bday)) else ""
        membership_type = str(payload.get("membership_type") or "12_sessions").strip()[:40] or "12_sessions"
        raw_start = str(payload.get("membership_start_shamsi") or "").strip()
        start_date = format_shamsi(raw_start) if (raw_start and is_valid_shamsi(raw_start)) else get_today_shamsi()
        raw_exp = str(payload.get("membership_expire_shamsi") or "").strip()
        expire_date = format_shamsi(raw_exp) if (raw_exp and is_valid_shamsi(raw_exp)) else ""
        tuition_fee = self._normalize_member_fee(payload.get("tuition_fee"))
        status = self._compute_member_status(str(payload.get("status") or ""), expire_date)
        notes = str(payload.get("notes") or "").strip()
        now_utc = utc_now_iso()

        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                f"""
                INSERT INTO coach_members_sync (
                    sync_uid, trainer_phone, first_name, last_name, phone, gender,
                    birth_date_shamsi, membership_type, membership_start_shamsi, membership_expire_shamsi,
                    tuition_fee, status, notes, source, updated_at_utc, deleted_at_utc
                )
                VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, 'telegram', {ph}, '')
                """,
                (
                    sync_uid,
                    clean_tp,
                    first_name,
                    last_name,
                    phone_val,
                    gender,
                    birth_date,
                    membership_type,
                    start_date,
                    expire_date,
                    tuition_fee,
                    status,
                    notes,
                    now_utc,
                ),
            )
            if not self.use_pg:
                conn.commit()
        return {
            "sync_uid": sync_uid,
            "trainer_phone": clean_tp,
            "first_name": first_name,
            "last_name": last_name,
            "phone": phone_val,
            "gender": gender,
            "birth_date_shamsi": birth_date,
            "membership_type": membership_type,
            "membership_start_shamsi": start_date,
            "membership_expire_shamsi": expire_date,
            "tuition_fee": tuition_fee,
            "status": status,
            "notes": notes,
            "source": "telegram",
            "updated_at_utc": now_utc,
            "deleted_at_utc": "",
        }

    def sync_coach_members(self, trainer_phone: str, incoming_members: list[dict], since_utc: str = "") -> dict:
        clean_tp = self._normalize_phone_db(trainer_phone)
        if not clean_tp:
            return {
                "members": [],
                "uid_remaps": {},
                "stats": {"inserted": 0, "updated": 0, "skipped_older": 0},
            }

        ph = self._ph()
        uid_remaps: dict[str, str] = {}
        inserted = 0
        updated = 0
        skipped_older = 0

        def _phone_name_key(mp: str, fn: str, ln: str) -> tuple[str, str, str] | None:
            if not mp or mp == "-":
                return None
            return (mp, fn.strip().lower(), ln.strip().lower())

        def _run_in_tx(cur) -> None:
            nonlocal inserted, updated, skipped_older
            cur.execute(
                f"SELECT * FROM coach_members_sync WHERE trainer_phone = {ph}",
                (clean_tp,),
            )
            by_uid: dict[str, dict] = {}
            by_pn: dict[tuple[str, str, str], dict] = {}
            for r in cur.fetchall():
                m = self._hydrate_coach_member(r)
                by_uid[m["sync_uid"]] = m
                if not m["deleted_at_utc"]:
                    pkey = _phone_name_key(self._normalize_member_phone(m["phone"]), m["first_name"], m["last_name"])
                    if pkey is not None and pkey not in by_pn:
                        by_pn[pkey] = m

            for raw_item in (incoming_members or []):
                if not isinstance(raw_item, dict):
                    continue
                in_uid = str(raw_item.get("sync_uid") or "").strip()[:64]
                first_name = str(raw_item.get("first_name") or "").strip()[:120]
                last_name = str(raw_item.get("last_name") or "").strip()[:120]
                phone_val = self._normalize_member_phone(raw_item.get("phone"))
                gender = self._normalize_member_gender(raw_item.get("gender"))
                raw_bday = str(raw_item.get("birth_date_shamsi") or "").strip()
                birth_date = format_shamsi(raw_bday) if (raw_bday and is_valid_shamsi(raw_bday)) else ""
                membership_type = str(raw_item.get("membership_type") or "12_sessions").strip()[:40] or "12_sessions"
                raw_start = str(raw_item.get("membership_start_shamsi") or "").strip()
                start_date = format_shamsi(raw_start) if (raw_start and is_valid_shamsi(raw_start)) else ""
                raw_exp = str(raw_item.get("membership_expire_shamsi") or "").strip()
                expire_date = format_shamsi(raw_exp) if (raw_exp and is_valid_shamsi(raw_exp)) else ""
                tuition_fee = self._normalize_member_fee(raw_item.get("tuition_fee"))
                status = self._compute_member_status(str(raw_item.get("status") or ""), expire_date)
                notes = str(raw_item.get("notes") or "")
                in_source = str(raw_item.get("source") or "").strip()[:20]
                in_del_raw = str(raw_item.get("deleted_at_utc") or "").strip()
                deleted_at_utc = self._normalize_iso_utc(in_del_raw, fallback=in_del_raw[:40]) if in_del_raw else ""

                in_upd_raw = raw_item.get("updated_at_utc")
                in_upd_dt = self._parse_iso_utc(in_upd_raw)
                if deleted_at_utc and in_upd_dt is None:
                    in_upd_dt = self._parse_iso_utc(deleted_at_utc)

                # Match by sync_uid first, then non-empty phone + normalized full name on non-deleted rows
                target = by_uid.get(in_uid) if in_uid else None
                if target is None and not deleted_at_utc:
                    pkey = _phone_name_key(phone_val, first_name, last_name)
                    if pkey is not None and pkey in by_pn:
                        target = by_pn[pkey]
                        if in_uid and in_uid != target["sync_uid"]:
                            uid_remaps[in_uid] = target["sync_uid"]

                if target is None:
                    new_uid = in_uid or uuid.uuid4().hex
                    upd_iso = (
                        in_upd_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
                        if in_upd_dt is not None
                        else (deleted_at_utc if (deleted_at_utc and self._parse_iso_utc(deleted_at_utc)) else utc_now_iso())
                    )
                    src_val = in_source or "desktop"
                    cur.execute(
                        f"""
                        INSERT INTO coach_members_sync (
                            sync_uid, trainer_phone, first_name, last_name, phone, gender,
                            birth_date_shamsi, membership_type, membership_start_shamsi, membership_expire_shamsi,
                            tuition_fee, status, notes, source, updated_at_utc, deleted_at_utc
                        )
                        VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph})
                        """,
                        (
                            new_uid,
                            clean_tp,
                            first_name,
                            last_name,
                            phone_val,
                            gender,
                            birth_date,
                            membership_type,
                            start_date,
                            expire_date,
                            tuition_fee,
                            status,
                            notes,
                            src_val,
                            upd_iso,
                            deleted_at_utc,
                        ),
                    )
                    rec = {
                        "sync_uid": new_uid,
                        "trainer_phone": clean_tp,
                        "first_name": first_name,
                        "last_name": last_name,
                        "phone": phone_val,
                        "gender": gender,
                        "birth_date_shamsi": birth_date,
                        "membership_type": membership_type,
                        "membership_start_shamsi": start_date,
                        "membership_expire_shamsi": expire_date,
                        "tuition_fee": tuition_fee,
                        "status": status,
                        "notes": notes,
                        "source": src_val,
                        "updated_at_utc": upd_iso,
                        "deleted_at_utc": deleted_at_utc,
                    }
                    by_uid[new_uid] = rec
                    if not deleted_at_utc:
                        pkey = _phone_name_key(phone_val, first_name, last_name)
                        if pkey is not None:
                            by_pn[pkey] = rec
                    inserted += 1
                    continue

                # Existing row: prevent cross-trainer hijack via matching sync_uid.
                if target["trainer_phone"] != clean_tp:
                    skipped_older += 1
                    continue

                srv_dt = self._parse_iso_utc(target.get("updated_at_utc")) or datetime(1970, 1, 1, tzinfo=timezone.utc)
                eff_in_dt = in_upd_dt or datetime(1970, 1, 1, tzinfo=timezone.utc)
                target_uid = target["sync_uid"]

                should_update = False
                if eff_in_dt > srv_dt:
                    should_update = True
                elif eff_in_dt == srv_dt:
                    if target.get("deleted_at_utc") and not deleted_at_utc:
                        # Do not resurrect a soft-deleted row on equal timestamp.
                        should_update = False
                    else:
                        should_update = True

                if not should_update:
                    skipped_older += 1
                    continue

                # Keep old fields when tombstone-only payload omits member attributes.
                if deleted_at_utc and not first_name and not last_name:
                    first_name = target["first_name"]
                    last_name = target["last_name"]
                    phone_val = target["phone"]
                    gender = target["gender"]
                    birth_date = target["birth_date_shamsi"]
                    membership_type = target["membership_type"]
                    start_date = target["membership_start_shamsi"]
                    expire_date = target["membership_expire_shamsi"]
                    tuition_fee = target["tuition_fee"]
                    status = target["status"]
                    notes = target["notes"]

                upd_iso = eff_in_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
                src_val = in_source or target.get("source") or "desktop"

                # Remove stale phone/name index entry if changed or deleted
                old_pkey = _phone_name_key(self._normalize_member_phone(target["phone"]), target["first_name"], target["last_name"])
                if old_pkey is not None and by_pn.get(old_pkey, {}).get("sync_uid") == target_uid:
                    del by_pn[old_pkey]

                cur.execute(
                    f"""
                    UPDATE coach_members_sync
                    SET first_name = {ph},
                        last_name = {ph},
                        phone = {ph},
                        gender = {ph},
                        birth_date_shamsi = {ph},
                        membership_type = {ph},
                        membership_start_shamsi = {ph},
                        membership_expire_shamsi = {ph},
                        tuition_fee = {ph},
                        status = {ph},
                        notes = {ph},
                        source = {ph},
                        updated_at_utc = {ph},
                        deleted_at_utc = {ph}
                    WHERE sync_uid = {ph} AND trainer_phone = {ph}
                    """,
                    (
                        first_name,
                        last_name,
                        phone_val,
                        gender,
                        birth_date,
                        membership_type,
                        start_date,
                        expire_date,
                        tuition_fee,
                        status,
                        notes,
                        src_val,
                        upd_iso,
                        deleted_at_utc,
                        target_uid,
                        clean_tp,
                    ),
                )
                new_rec = {
                    "sync_uid": target_uid,
                    "trainer_phone": clean_tp,
                    "first_name": first_name,
                    "last_name": last_name,
                    "phone": phone_val,
                    "gender": gender,
                    "birth_date_shamsi": birth_date,
                    "membership_type": membership_type,
                    "membership_start_shamsi": start_date,
                    "membership_expire_shamsi": expire_date,
                    "tuition_fee": tuition_fee,
                    "status": status,
                    "notes": notes,
                    "source": src_val,
                    "updated_at_utc": upd_iso,
                    "deleted_at_utc": deleted_at_utc,
                }
                by_uid[target_uid] = new_rec
                if not deleted_at_utc:
                    new_pkey = _phone_name_key(phone_val, first_name, last_name)
                    if new_pkey is not None:
                        by_pn[new_pkey] = new_rec
                updated += 1

        with self._connect() as conn:
            if self.use_pg:
                with conn.transaction():
                    _run_in_tx(conn.cursor())
            else:
                cur = conn.cursor()
                try:
                    if not conn.in_transaction:
                        conn.execute("BEGIN IMMEDIATE")
                    _run_in_tx(cur)
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise

        return {
            "members": self.list_coach_members(clean_tp, include_deleted=True, since_utc=since_utc),
            "uid_remaps": uid_remaps,
            "stats": {
                "inserted": inserted,
                "updated": updated,
                "skipped_older": skipped_older,
            },
        }

    def try_claim_auto_sms_dispatch(self, dedup_key: str, meta: dict, retry_failed: bool = False) -> bool:
        clean_key = str(dedup_key or "").strip()[:200]
        if not clean_key:
            return False
        m = meta if isinstance(meta, dict) else {}
        trainer_phone = self._normalize_phone_db(m.get("trainer_phone") or "")
        sync_uid = str(m.get("sync_uid") or "").strip()[:64]
        member_name = str(m.get("member_name") or "").strip()[:200]
        recipient_phone = str(m.get("recipient_phone") or "").strip()[:32]
        msg_type = str(m.get("msg_type") or "").strip()[:32]
        raw_td = str(m.get("target_date_shamsi") or "").strip()
        target_date = format_shamsi(raw_td)[:16] if raw_td else ""
        detail = str(m.get("detail") or "")
        now_utc = utc_now_iso()
        ph = self._ph()

        def _run_in_tx(cur) -> bool:
            cur.execute(
                f"""
                INSERT INTO auto_sms_dispatch_log (
                    dedup_key, trainer_phone, sync_uid, member_name, recipient_phone,
                    msg_type, target_date_shamsi, status, detail, created_at_utc
                )
                VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, 'claimed', {ph}, {ph})
                ON CONFLICT (dedup_key) DO NOTHING
                """,
                (
                    clean_key,
                    trainer_phone,
                    sync_uid,
                    member_name,
                    recipient_phone,
                    msg_type,
                    target_date,
                    detail,
                    now_utc,
                ),
            )
            if cur.rowcount == 1:
                return True
            if retry_failed:
                cur.execute(
                    f"""
                    UPDATE auto_sms_dispatch_log
                    SET status = 'claimed', detail = '', created_at_utc = {ph}
                    WHERE dedup_key = {ph} AND status = 'failed_low_credit'
                    """,
                    (now_utc, clean_key),
                )
                return cur.rowcount == 1
            return False

        with self._connect() as conn:
            if self.use_pg:
                with conn.transaction():
                    return _run_in_tx(conn.cursor())
            cur = conn.cursor()
            try:
                if not conn.in_transaction:
                    conn.execute("BEGIN IMMEDIATE")
                claimed = _run_in_tx(cur)
                conn.commit()
                return claimed
            except sqlite3.IntegrityError:
                conn.rollback()
                return False
            except Exception:
                conn.rollback()
                raise

    def update_auto_sms_dispatch_status(self, dedup_key: str, status: str, detail: str = "") -> None:
        clean_key = str(dedup_key or "").strip()[:200]
        if not clean_key:
            return
        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                f"""
                UPDATE auto_sms_dispatch_log
                SET status = {ph}, detail = {ph}
                WHERE dedup_key = {ph}
                """,
                (str(status or "failed_error")[:32], str(detail or ""), clean_key),
            )
            if not self.use_pg:
                conn.commit()

    def list_failed_auto_sms_today(self, trainer_phone: str, today_shamsi: str) -> list[dict]:
        clean_tp = self._normalize_phone_db(trainer_phone)
        clean_td = format_shamsi(today_shamsi)
        if not clean_tp or not clean_td:
            return []
        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                f"""
                SELECT * FROM auto_sms_dispatch_log
                WHERE trainer_phone = {ph}
                  AND target_date_shamsi = {ph}
                  AND status = 'failed_low_credit'
                ORDER BY id ASC
                """,
                (clean_tp, clean_td),
            )
            return [dict(r) for r in cur.fetchall()]

    def has_daily_report_sent(self, report_key: str) -> bool:
        clean_key = str(report_key or "").strip()[:200]
        if not clean_key:
            return False
        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                f"SELECT 1 FROM auto_sms_daily_reports WHERE report_key = {ph}",
                (clean_key,),
            )
            return cur.fetchone() is not None

    def mark_daily_report_sent(self, report_key: str) -> None:
        clean_key = str(report_key or "").strip()[:200]
        if not clean_key:
            return
        ph = self._ph()
        now_utc = utc_now_iso()
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                f"""
                INSERT INTO auto_sms_daily_reports (report_key, sent_at_utc)
                VALUES ({ph}, {ph})
                ON CONFLICT (report_key) DO NOTHING
                """,
                (clean_key, now_utc),
            )
            if not self.use_pg:
                conn.commit()

    # ------------------------------------------------------------------
    # Phase 2: Telegram Member Search, Quick Management & Tuition Events
    # ------------------------------------------------------------------
    @classmethod
    def _normalize_search_text(cls, raw) -> str:
        text = cls._normalize_digits(raw).lower()
        text = text.translate(str.maketrans({
            "ي": "ی",
            "ى": "ی",
            "ئ": "ی",
            "ك": "ک",
            "آ": "ا",
            "أ": "ا",
            "إ": "ا",
            "ة": "ه",
            "\u200c": " ",
            "\u0640": "",
        }))
        text = re.sub(r"[\u064b-\u065f\u0670]", "", text)
        return " ".join(text.split())

    def _next_utc_iso(self, prev_iso: str = "") -> str:
        now_dt = datetime.now(timezone.utc).replace(microsecond=0)
        prev_dt = self._parse_iso_utc(prev_iso)
        if prev_dt is not None and now_dt <= prev_dt:
            now_dt = prev_dt + timedelta(seconds=1)
        return now_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    @staticmethod
    def _hydrate_pending_tuition_event(row) -> dict:
        d = dict(row)
        return {
            "event_id": str(d.get("event_id") or ""),
            "trainer_phone": str(d.get("trainer_phone") or ""),
            "sync_uid": str(d.get("sync_uid") or ""),
            "member_name": str(d.get("member_name") or ""),
            "amount": float(d.get("amount") or 0.0),
            "payment_date_shamsi": str(d.get("payment_date_shamsi") or ""),
            "new_expire_shamsi": str(d.get("new_expire_shamsi") or ""),
            "notes": str(d.get("notes") or ""),
            "created_at_utc": str(d.get("created_at_utc") or ""),
            "acked_at_utc": str(d.get("acked_at_utc") or ""),
        }

    def get_coach_member_by_uid(
        self,
        trainer_phone: str,
        sync_uid: str,
        include_deleted: bool = False,
    ) -> dict | None:
        clean_tp = self._normalize_phone_db(trainer_phone)
        clean_uid = str(sync_uid or "").strip()[:64]
        if not clean_tp or not clean_uid:
            return None
        ph = self._ph()
        del_clause = "" if include_deleted else " AND (deleted_at_utc IS NULL OR deleted_at_utc = '')"
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                f"""
                SELECT * FROM coach_members_sync
                WHERE trainer_phone = {ph} AND sync_uid = {ph}{del_clause}
                LIMIT 1
                """,
                (clean_tp, clean_uid),
            )
            row = cur.fetchone()
            return self._hydrate_coach_member(row) if row else None

    def search_coach_members(self, trainer_phone: str, query: str, limit: int = 15) -> list[dict]:
        clean_tp = self._normalize_phone_db(trainer_phone)
        norm_q = self._normalize_search_text(query)
        if not clean_tp or not norm_q:
            return []
        safe_limit = max(1, int(limit or 15))
        q_compact = norm_q.replace(" ", "")
        q_digits = re.sub(r"\D", "", self._normalize_digits(query))
        q_phone_alt = ""
        if q_digits.startswith("0098") and len(q_digits) >= 12:
            q_phone_alt = "0" + q_digits[4:]
        elif q_digits.startswith("98") and len(q_digits) >= 10:
            q_phone_alt = "0" + q_digits[2:]
        has_letters = bool(re.search(r"[^\d\s\-\+\(\)\u200c]", norm_q))

        members = self.list_coach_members(clean_tp, include_deleted=False)
        scored: list[tuple[int, str, dict]] = []
        for m in members:
            first_n = self._normalize_search_text(m.get("first_name") or "")
            raw_last = str(m.get("last_name") or "").strip()
            last_n = "" if raw_last == "-" else self._normalize_search_text(raw_last)
            full_n = " ".join(part for part in (first_n, last_n) if part)
            full_compact = full_n.replace(" ", "")

            rank: int | None = None
            if norm_q == full_n or (q_compact and q_compact == full_compact):
                rank = 0
            elif full_n.startswith(norm_q) or first_n.startswith(norm_q) or (last_n and last_n.startswith(norm_q)):
                rank = 1
            elif norm_q in full_n or norm_q in first_n or (last_n and norm_q in last_n) or (q_compact and q_compact in full_compact):
                rank = 2

            if q_digits and (not has_letters or len(q_digits) >= 3):
                raw_phone = str(m.get("phone") or "").strip()
                if raw_phone and raw_phone != "-":
                    m_digits = re.sub(r"\D", "", self._normalize_digits(raw_phone))
                    if q_digits in m_digits or (q_phone_alt and q_phone_alt in m_digits):
                        phone_rank = 0 if (m_digits == q_digits or (q_phone_alt and m_digits == q_phone_alt)) else 1
                        rank = phone_rank if rank is None else min(rank, phone_rank)

            if rank is not None:
                scored.append((rank, full_n, m))

        scored.sort(key=lambda item: (item[0], item[1], item[2].get("sync_uid", "")))
        return [item[2] for item in scored[:safe_limit]]

    def update_coach_member_from_telegram(
        self,
        trainer_phone: str,
        sync_uid: str,
        updates: dict,
    ) -> dict | None:
        clean_tp = self._normalize_phone_db(trainer_phone)
        clean_uid = str(sync_uid or "").strip()[:64]
        if not clean_tp or not clean_uid:
            return None
        upd = updates if isinstance(updates, dict) else {}
        ph = self._ph()

        def _run_in_tx(cur) -> dict | None:
            cur.execute(
                f"""
                SELECT * FROM coach_members_sync
                WHERE trainer_phone = {ph}
                  AND sync_uid = {ph}
                  AND (deleted_at_utc IS NULL OR deleted_at_utc = '')
                LIMIT 1
                """,
                (clean_tp, clean_uid),
            )
            row = cur.fetchone()
            if not row:
                return None
            existing = self._hydrate_coach_member(row)

            first_name = existing["first_name"]
            if "first_name" in upd:
                fn = str(upd.get("first_name") or "").strip()[:120]
                if not fn:
                    raise ValueError("نام شاگرد نمی‌تواند خالی باشد.")
                first_name = fn

            last_name = existing["last_name"]
            if "last_name" in upd:
                last_name = str(upd.get("last_name") or "").strip()[:120] or "-"

            phone_val = existing["phone"]
            if "phone" in upd:
                raw_p = self._normalize_digits(upd.get("phone")).strip()
                if raw_p in ("", "-", "—", "–"):
                    phone_val = "-"
                else:
                    compact_p = re.sub(r"[\s\-\u200c()]+", "", raw_p)
                    norm_p = self._normalize_phone_db(compact_p)
                    if not (len(norm_p) == 11 and norm_p.startswith("09")):
                        raise ValueError("شماره موبایل معتبر نیست.")
                    phone_val = norm_p

            gender = existing["gender"]
            if "gender" in upd:
                g_text = str(upd.get("gender") or "").strip().lower()
                if g_text in ("female", "f", "woman", "خانم", "زن"):
                    gender = "female"
                elif g_text in ("male", "m", "man", "آقا", "مرد"):
                    gender = "male"
                else:
                    raise ValueError("جنسیت نامعتبر است.")

            birth_date = existing["birth_date_shamsi"]
            if "birth_date_shamsi" in upd:
                raw_b = str(upd.get("birth_date_shamsi") or "").strip()
                if raw_b in ("", "-"):
                    birth_date = ""
                elif is_valid_shamsi(raw_b):
                    birth_date = format_shamsi(raw_b)
                else:
                    raise ValueError("تاریخ تولد شمسی نامعتبر است.")

            membership_type = existing["membership_type"]
            if "membership_type" in upd:
                mt = str(upd.get("membership_type") or "").strip()[:40]
                if mt:
                    membership_type = mt

            start_date = existing["membership_start_shamsi"]
            if "membership_start_shamsi" in upd:
                raw_s = str(upd.get("membership_start_shamsi") or "").strip()
                if raw_s in ("", "-"):
                    start_date = ""
                elif is_valid_shamsi(raw_s):
                    start_date = format_shamsi(raw_s)
                else:
                    raise ValueError("تاریخ شروع شمسی نامعتبر است.")

            expire_date = existing["membership_expire_shamsi"]
            if "membership_expire_shamsi" in upd:
                raw_e = str(upd.get("membership_expire_shamsi") or "").strip()
                if raw_e in ("", "-"):
                    expire_date = ""
                elif is_valid_shamsi(raw_e):
                    expire_date = format_shamsi(raw_e)
                else:
                    raise ValueError("تاریخ انقضای شمسی نامعتبر است.")

            tuition_fee = existing["tuition_fee"]
            if "tuition_fee" in upd:
                raw_fee = upd.get("tuition_fee")
                if raw_fee is None or str(raw_fee).strip() == "":
                    tuition_fee = None
                else:
                    parsed_fee = self._normalize_member_fee(raw_fee)
                    if parsed_fee is None or parsed_fee < 0 or parsed_fee > 500_000_000:
                        raise ValueError("مبلغ شهریه نامعتبر است.")
                    tuition_fee = float(parsed_fee)

            notes = existing["notes"]
            if "notes" in upd:
                notes = str(upd.get("notes") or "").strip()

            prev_status = str(existing.get("status") or "").strip().lower()
            if "status" in upd:
                req_status = str(upd.get("status") or "").strip().lower()
                if req_status not in ("archived", "active", "expired", ""):
                    raise ValueError("وضعیت عضویت نامعتبر است.")
                if req_status == "archived":
                    status = "archived"
                else:
                    status = self._compute_member_status(req_status, expire_date)
                    if (prev_status == "archived" or req_status == "active") and not str(start_date or "").strip():
                        start_date = get_today_shamsi()
            else:
                if prev_status == "archived":
                    status = "archived"
                else:
                    status = self._compute_member_status(prev_status, expire_date)

            now_utc = self._next_utc_iso(existing.get("updated_at_utc") or "")
            cur.execute(
                f"""
                UPDATE coach_members_sync
                SET first_name = {ph},
                    last_name = {ph},
                    phone = {ph},
                    gender = {ph},
                    birth_date_shamsi = {ph},
                    membership_type = {ph},
                    membership_start_shamsi = {ph},
                    membership_expire_shamsi = {ph},
                    tuition_fee = {ph},
                    status = {ph},
                    notes = {ph},
                    updated_at_utc = {ph}
                WHERE trainer_phone = {ph}
                  AND sync_uid = {ph}
                  AND (deleted_at_utc IS NULL OR deleted_at_utc = '')
                """,
                (
                    first_name,
                    last_name,
                    phone_val,
                    gender,
                    birth_date,
                    membership_type,
                    start_date,
                    expire_date,
                    tuition_fee,
                    status,
                    notes,
                    now_utc,
                    clean_tp,
                    clean_uid,
                ),
            )
            cur.execute(
                f"SELECT * FROM coach_members_sync WHERE trainer_phone = {ph} AND sync_uid = {ph} LIMIT 1",
                (clean_tp, clean_uid),
            )
            updated_row = cur.fetchone()
            return self._hydrate_coach_member(updated_row) if updated_row else None

        with self._connect() as conn:
            if self.use_pg:
                with conn.transaction():
                    return _run_in_tx(conn.cursor())
            cur = conn.cursor()
            try:
                if not conn.in_transaction:
                    conn.execute("BEGIN IMMEDIATE")
                updated = _run_in_tx(cur)
                conn.commit()
                return updated
            except Exception:
                conn.rollback()
                raise

    def create_pending_tuition_event(
        self,
        trainer_phone: str,
        sync_uid: str,
        *,
        member_name: str,
        amount: float,
        payment_date_shamsi: str,
        new_expire_shamsi: str,
        notes: str = "",
    ) -> dict:
        clean_tp = self._normalize_phone_db(trainer_phone)
        clean_uid = str(sync_uid or "").strip()[:64]
        if not clean_tp or not clean_uid:
            raise ValueError("شناسه مربی یا شاگرد نامعتبر است.")
        try:
            amount_val = float(amount)
        except (ValueError, TypeError) as exc:
            raise ValueError("مبلغ شهریه نامعتبر است.") from exc
        if amount_val <= 0:
            raise ValueError("مبلغ شهریه باید بیشتر از صفر باشد.")
        if not is_valid_shamsi(payment_date_shamsi):
            raise ValueError("تاریخ پرداخت شمسی نامعتبر است.")
        if not is_valid_shamsi(new_expire_shamsi):
            raise ValueError("تاریخ انقضای جدید شمسی نامعتبر است.")

        event_id = uuid.uuid4().hex
        clean_name = str(member_name or "").strip()[:200]
        clean_pay_date = format_shamsi(payment_date_shamsi)
        clean_exp_date = format_shamsi(new_expire_shamsi)
        clean_notes = str(notes or "").strip()
        created_at = utc_now_iso()
        ph = self._ph()

        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                f"""
                INSERT INTO pending_tuition_events (
                    event_id, trainer_phone, sync_uid, member_name, amount,
                    payment_date_shamsi, new_expire_shamsi, notes, created_at_utc, acked_at_utc
                )
                VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, '')
                """,
                (
                    event_id,
                    clean_tp,
                    clean_uid,
                    clean_name,
                    amount_val,
                    clean_pay_date,
                    clean_exp_date,
                    clean_notes,
                    created_at,
                ),
            )
            if not self.use_pg:
                conn.commit()
        return {
            "event_id": event_id,
            "trainer_phone": clean_tp,
            "sync_uid": clean_uid,
            "member_name": clean_name,
            "amount": amount_val,
            "payment_date_shamsi": clean_pay_date,
            "new_expire_shamsi": clean_exp_date,
            "notes": clean_notes,
            "created_at_utc": created_at,
            "acked_at_utc": "",
        }

    def list_pending_tuition_events(self, trainer_phone: str) -> list[dict]:
        clean_tp = self._normalize_phone_db(trainer_phone)
        if not clean_tp:
            return []
        ph = self._ph()
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                f"""
                SELECT event_id, trainer_phone, sync_uid, member_name, amount,
                       payment_date_shamsi, new_expire_shamsi, notes, created_at_utc, acked_at_utc
                FROM pending_tuition_events
                WHERE trainer_phone = {ph}
                  AND (acked_at_utc IS NULL OR acked_at_utc = '')
                ORDER BY created_at_utc ASC, event_id ASC
                """,
                (clean_tp,),
            )
            return [self._hydrate_pending_tuition_event(r) for r in cur.fetchall()]

    def ack_tuition_events(self, trainer_phone: str, event_ids: list[str]) -> int:
        clean_tp = self._normalize_phone_db(trainer_phone)
        if not clean_tp or not event_ids:
            return 0
        seen: set[str] = set()
        clean_ids: list[str] = []
        for raw_id in event_ids:
            eid = str(raw_id or "").strip()[:64]
            if eid and eid not in seen:
                seen.add(eid)
                clean_ids.append(eid)
        if not clean_ids:
            return 0
        ph = self._ph()
        now_utc = utc_now_iso()
        in_clause = ", ".join([ph] * len(clean_ids))
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                f"""
                UPDATE pending_tuition_events
                SET acked_at_utc = {ph}
                WHERE trainer_phone = {ph}
                  AND event_id IN ({in_clause})
                  AND (acked_at_utc IS NULL OR acked_at_utc = '')
                """,
                tuple([now_utc, clean_tp] + clean_ids),
            )
            affected = max(0, int(cur.rowcount or 0))
            if not self.use_pg:
                conn.commit()
            return affected
