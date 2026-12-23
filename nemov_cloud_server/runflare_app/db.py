import os
import json
import time
import random
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from datetime import datetime, timezone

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
        }
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                f"""
                INSERT INTO sms_recharge_payments (
                    order_id, phone, trainer_name, sms_count, unit_price_toman,
                    amount_toman, amount_rial, track_id, ref_id, card_pan,
                    status, credited, created_at, paid_at, created_at_shamsi, paid_at_shamsi
                )
                VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph})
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
