"""
db.py — SQLite layer for Telegram BD CRM
"""

import sqlite3
import json
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path(__file__).parent / "crm.db"

CATEGORIES = [
    "DeFi", "DEX", "Exchange", "Ventures / VC", "NFT", "Gaming",
    "Infra / L1 / L2", "Wallet", "Media / KOL", "SocialFi", "RWA",
    "CEX", "Launchpad", "DAO", "Tech", "Finance / TradFi", "Unknown"
]

GROUP_CATEGORIES = [
    "Community", "Project Hub", "Alpha Group", "DeFi", "NFT / Gaming",
    "Infrastructure", "Trading / Alpha", "Media / News", "DAO / Governance",
    "VC / Fundraising", "Unknown"
]

STATUSES = [
    "New", "Contacted", "Replied", "In Conversation",
    "Warm Lead", "Follow-up Needed", "Not Interested", "Closed"
]

GROUP_STATUSES = [
    "New", "Joined", "Monitoring", "Targeted", "Not Interested", "Closed"
]


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    with get_conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS contacts (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                entity_id   INTEGER UNIQUE NOT NULL,
                name        TEXT    DEFAULT '',
                username    TEXT    DEFAULT '',
                bio         TEXT    DEFAULT '',
                description TEXT    DEFAULT '',
                role        TEXT    DEFAULT '',
                company     TEXT    DEFAULT '',

                -- CRM fields
                category        TEXT    DEFAULT 'Unknown',
                status          TEXT    DEFAULT 'New',
                next_followup   TEXT    DEFAULT NULL,
                conv_stage      TEXT    DEFAULT '',
                notes           TEXT    DEFAULT '',
                draft           TEXT    DEFAULT '',
                priority        INTEGER DEFAULT 0,

                -- Original scan data
                is_silent   INTEGER DEFAULT 1,
                sent_count  INTEGER DEFAULT 0,
                first_message TEXT   DEFAULT '',
                industry    TEXT    DEFAULT '',

                -- Timestamps
                created_at  TEXT,
                updated_at  TEXT
            )
        """)
        # Messages table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                entity_id INTEGER NOT NULL,
                msg_id    INTEGER NOT NULL,
                text      TEXT    DEFAULT '',
                sender_me INTEGER DEFAULT 0,
                date      TEXT,
                UNIQUE(entity_id, msg_id)
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_msg_eid ON messages(entity_id, date DESC)")
        # Full-text search virtual table
        conn.execute("""
            CREATE VIRTUAL TABLE IF NOT EXISTS contacts_fts
            USING fts5(
                entity_id UNINDEXED,
                name, username, bio, description,
                role, company, notes, conv_stage,
                content='contacts', content_rowid='id'
            )
        """)
        # Trigger to keep FTS in sync
        conn.execute("""
            CREATE TRIGGER IF NOT EXISTS contacts_ai AFTER INSERT ON contacts BEGIN
                INSERT INTO contacts_fts(rowid, entity_id, name, username, bio,
                    description, role, company, notes, conv_stage)
                VALUES (new.id, new.entity_id, new.name, new.username, new.bio,
                    new.description, new.role, new.company, new.notes, new.conv_stage);
            END
        """)
        conn.execute("""
            CREATE TRIGGER IF NOT EXISTS contacts_au AFTER UPDATE ON contacts BEGIN
                INSERT INTO contacts_fts(contacts_fts, rowid, entity_id, name, username, bio,
                    description, role, company, notes, conv_stage)
                VALUES ('delete', old.id, old.entity_id, old.name, old.username, old.bio,
                    old.description, old.role, old.company, old.notes, old.conv_stage);
                INSERT INTO contacts_fts(rowid, entity_id, name, username, bio,
                    description, role, company, notes, conv_stage)
                VALUES (new.id, new.entity_id, new.name, new.username, new.bio,
                    new.description, new.role, new.company, new.notes, new.conv_stage);
            END
        """)
        conn.execute("""
            CREATE TRIGGER IF NOT EXISTS contacts_ad AFTER DELETE ON contacts BEGIN
                INSERT INTO contacts_fts(contacts_fts, rowid, entity_id, name, username, bio,
                    description, role, company, notes, conv_stage)
                VALUES ('delete', old.id, old.entity_id, old.name, old.username, old.bio,
                    old.description, old.role, old.company, old.notes, old.conv_stage);
            END
        """)

        # Groups table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS groups (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                entity_id    INTEGER UNIQUE NOT NULL,
                name         TEXT    DEFAULT '',
                username     TEXT    DEFAULT '',
                description  TEXT    DEFAULT '',
                member_count INTEGER DEFAULT 0,
                type         TEXT    DEFAULT 'group', -- 'group' or 'channel'

                -- CRM fields
                category     TEXT    DEFAULT 'Unknown',
                status       TEXT    DEFAULT 'New',
                notes        TEXT    DEFAULT '',
                priority     INTEGER DEFAULT 0,

                -- Timestamps
                created_at   TEXT,
                updated_at   TEXT
            )
        """)
        # Groups FTS table
        conn.execute("""
            CREATE VIRTUAL TABLE IF NOT EXISTS groups_fts
            USING fts5(
                entity_id UNINDEXED,
                name, username, description, notes,
                content='groups', content_rowid='id'
            )
        """)
        # Triggers for groups_fts
        conn.execute("""
            CREATE TRIGGER IF NOT EXISTS groups_ai AFTER INSERT ON groups BEGIN
                INSERT INTO groups_fts(rowid, entity_id, name, username, description, notes)
                VALUES (new.id, new.entity_id, new.name, new.username, new.description, new.notes);
            END
        """)
        conn.execute("""
            CREATE TRIGGER IF NOT EXISTS groups_au AFTER UPDATE ON groups BEGIN
                INSERT INTO groups_fts(groups_fts, rowid, entity_id, name, username, description, notes)
                VALUES ('delete', old.id, old.entity_id, old.name, old.username, old.description, old.notes);
                INSERT INTO groups_fts(rowid, entity_id, name, username, description, notes)
                VALUES (new.id, new.entity_id, new.name, new.username, new.description, new.notes);
            END
        """)
        conn.execute("""
            CREATE TRIGGER IF NOT EXISTS groups_ad AFTER DELETE ON groups BEGIN
                INSERT INTO groups_fts(groups_fts, rowid, entity_id, name, username, description, notes)
                VALUES ('delete', old.id, old.entity_id, old.name, old.username, old.description, old.notes);
            END
        """)
        conn.commit()


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def upsert_contact(data: dict) -> int:
    ts = now_iso()
    with get_conn() as conn:
        existing = conn.execute(
            "SELECT id FROM contacts WHERE entity_id = ?", (data["entity_id"],)
        ).fetchone()
        if existing:
            conn.execute("""
                UPDATE contacts SET
                    name=COALESCE(NULLIF(?,''), name),
                    username=COALESCE(NULLIF(?,''), username),
                    bio=COALESCE(NULLIF(?,''), bio),
                    description=COALESCE(NULLIF(?,''), description),
                    role=COALESCE(NULLIF(?,''), role),
                    company=COALESCE(NULLIF(?,''), company),
                    industry=COALESCE(NULLIF(?,''), industry),
                    first_message=COALESCE(NULLIF(?,''), first_message),
                    is_silent=?, sent_count=?,
                    draft=COALESCE(NULLIF(?,''), draft),
                    updated_at=?
                WHERE entity_id=?
            """, (
                data.get("name",""), data.get("username",""),
                data.get("bio",""), data.get("description",""),
                data.get("role",""), data.get("company",""),
                data.get("industry",""), data.get("first_message",""),
                int(data.get("is_silent", True)),
                data.get("sent_count", 0),
                data.get("draft",""),
                ts, data["entity_id"]
            ))
            return existing["id"]
        else:
            cur = conn.execute("""
                INSERT INTO contacts
                    (entity_id, name, username, bio, description, role, company,
                     industry, first_message, is_silent, sent_count, draft,
                     created_at, updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (
                data["entity_id"],
                data.get("name",""), data.get("username",""),
                data.get("bio",""), data.get("description",""),
                data.get("role",""), data.get("company",""),
                data.get("industry",""), data.get("first_message",""),
                int(data.get("is_silent", True)),
                data.get("sent_count", 0),
                data.get("draft",""),
                ts, ts
            ))
            conn.commit()
            return cur.lastrowid


def update_contact(entity_id: int, fields: dict) -> bool:
    allowed = {
        "category", "status", "next_followup", "conv_stage",
        "notes", "draft", "priority", "role", "company",
        "bio", "description", "name", "username"
    }
    updates = {k: v for k, v in fields.items() if k in allowed}
    if not updates:
        return False
    updates["updated_at"] = now_iso()
    set_clause = ", ".join(f"{k}=?" for k in updates)
    vals = list(updates.values()) + [entity_id]
    with get_conn() as conn:
        conn.execute(
            f"UPDATE contacts SET {set_clause} WHERE entity_id=?", vals
        )
        conn.commit()
    return True


def upsert_group(data: dict) -> int:
    ts = now_iso()
    with get_conn() as conn:
        existing = conn.execute(
            "SELECT id FROM groups WHERE entity_id = ?", (data["entity_id"],)
        ).fetchone()
        if existing:
            conn.execute("""
                UPDATE groups SET
                    name=COALESCE(NULLIF(?,''), name),
                    username=COALESCE(NULLIF(?,''), username),
                    description=COALESCE(NULLIF(?,''), description),
                    member_count=COALESCE(?, member_count),
                    type=COALESCE(?, type),
                    updated_at=?
                WHERE entity_id=?
            """, (
                data.get("name",""), data.get("username",""),
                data.get("description",""), data.get("member_count"),
                data.get("type"), ts, data["entity_id"]
            ))
            return existing["id"]
        else:
            cur = conn.execute("""
                INSERT INTO groups
                    (entity_id, name, username, description, member_count, type,
                     created_at, updated_at)
                VALUES (?,?,?,?,?,?,?,?)
            """, (
                data["entity_id"],
                data.get("name",""), data.get("username",""),
                data.get("description",""), data.get("member_count", 0),
                data.get("type", "group"), ts, ts
            ))
            conn.commit()
            return cur.lastrowid


def update_group(entity_id: int, fields: dict) -> bool:
    allowed = {"category", "status", "notes", "priority", "name", "username", "description"}
    updates = {k: v for k, v in fields.items() if k in allowed}
    if not updates:
        return False
    updates["updated_at"] = now_iso()
    set_clause = ", ".join(f"{k}=?" for k in updates)
    vals = list(updates.values()) + [entity_id]
    with get_conn() as conn:
        conn.execute(
            f"UPDATE groups SET {set_clause} WHERE entity_id=?", vals
        )
        conn.commit()
    return True


def get_groups(
    search: str = "",
    category: str = "",
    status: str = "",
    sort_by: str = "updated_at",
    sort_dir: str = "DESC",
    page: int = 1,
    per_page: int = 50,
) -> dict:
    allowed_sorts = {"name", "updated_at", "created_at", "member_count", "status", "category", "priority"}
    if sort_by not in allowed_sorts:
        sort_by = "updated_at"
    sort_dir = "DESC" if sort_dir.upper() == "DESC" else "ASC"

    with get_conn() as conn:
        where = []
        params = []

        if search:
            fts_ids = conn.execute(
                "SELECT rowid FROM groups_fts WHERE groups_fts MATCH ?",
                (search + "*",)
            ).fetchall()
            if not fts_ids:
                return {"total": 0, "page": page, "per_page": per_page, "groups": []}
            id_list = ",".join(str(r["rowid"]) for r in fts_ids)
            where.append(f"id IN ({id_list})")

        if category:
            where.append("category = ?")
            params.append(category)
        if status:
            where.append("status = ?")
            params.append(status)

        where_sql = ("WHERE " + " AND ".join(where)) if where else ""

        total = conn.execute(
            f"SELECT COUNT(*) FROM groups {where_sql}", params
        ).fetchone()[0]

        offset = (page - 1) * per_page
        rows = conn.execute(
            f"""SELECT * FROM groups {where_sql}
                ORDER BY {sort_by} {sort_dir}
                LIMIT ? OFFSET ?""",
            params + [per_page, offset]
        ).fetchall()

        return {
            "total": total,
            "page": page,
            "per_page": per_page,
            "groups": [dict(r) for r in rows]
        }


def get_group(entity_id: int) -> dict | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM groups WHERE entity_id = ?", (entity_id,)
        ).fetchone()
        return dict(row) if row else None


def get_contacts(
    search: str = "",
    category: str = "",
    status: str = "",
    is_silent: str = "",
    sort_by: str = "updated_at",
    sort_dir: str = "DESC",
    page: int = 1,
    per_page: int = 50,
) -> dict:
    allowed_sorts = {
        "name", "updated_at", "created_at", "next_followup",
        "status", "category", "priority", "sent_count"
    }
    if sort_by not in allowed_sorts:
        sort_by = "updated_at"
    sort_dir = "DESC" if sort_dir.upper() == "DESC" else "ASC"

    with get_conn() as conn:
        where = []
        params = []

        if search:
            # FTS search
            fts_ids = conn.execute(
                "SELECT rowid FROM contacts_fts WHERE contacts_fts MATCH ?",
                (search + "*",)
            ).fetchall()
            if not fts_ids:
                return {"total": 0, "page": page, "per_page": per_page, "contacts": []}
            id_list = ",".join(str(r["rowid"]) for r in fts_ids)
            where.append(f"id IN ({id_list})")

        if category:
            where.append("category = ?")
            params.append(category)
        if status:
            where.append("status = ?")
            params.append(status)
        if is_silent == "1":
            where.append("is_silent = 1")
        elif is_silent == "0":
            where.append("is_silent = 0")

        where_sql = ("WHERE " + " AND ".join(where)) if where else ""

        total = conn.execute(
            f"SELECT COUNT(*) FROM contacts {where_sql}", params
        ).fetchone()[0]

        offset = (page - 1) * per_page
        rows = conn.execute(
            f"""SELECT * FROM contacts {where_sql}
                ORDER BY {sort_by} {sort_dir}
                LIMIT ? OFFSET ?""",
            params + [per_page, offset]
        ).fetchall()

        return {
            "total": total,
            "page": page,
            "per_page": per_page,
            "contacts": [dict(r) for r in rows]
        }


def get_contact(entity_id: int) -> dict | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM contacts WHERE entity_id = ?", (entity_id,)
        ).fetchone()
        return dict(row) if row else None


def get_stats() -> dict:
    with get_conn() as conn:
        total = conn.execute("SELECT COUNT(*) FROM contacts").fetchone()[0]
        silent = conn.execute("SELECT COUNT(*) FROM contacts WHERE is_silent=1").fetchone()[0]
        by_category = conn.execute("""
            SELECT category, COUNT(*) as cnt
            FROM contacts GROUP BY category ORDER BY cnt DESC
        """).fetchall()
        by_status = conn.execute("""
            SELECT status, COUNT(*) as cnt
            FROM contacts GROUP BY status ORDER BY cnt DESC
        """).fetchall()
        followup_due = conn.execute("""
            SELECT COUNT(*) FROM contacts
            WHERE next_followup IS NOT NULL
            AND next_followup <= date('now', '+3 days')
            AND status NOT IN ('Not Interested','Closed')
        """).fetchone()[0]

        groups_total = conn.execute("SELECT COUNT(*) FROM groups").fetchone()[0]
        groups_by_category = conn.execute("""
            SELECT category, COUNT(*) as cnt
            FROM groups GROUP BY category ORDER BY cnt DESC
        """).fetchall()

        return {
            "total": total,
            "silent": silent,
            "active": total - silent,
            "followup_due": followup_due,
            "by_category": [dict(r) for r in by_category],
            "by_status": [dict(r) for r in by_status],
            "groups": {
                "total": groups_total,
                "by_category": [dict(r) for r in groups_by_category]
            }
        }


def store_message(data: dict):
    with get_conn() as conn:
        conn.execute("""
            INSERT OR IGNORE INTO messages (entity_id, msg_id, text, sender_me, date)
            VALUES (?,?,?,?,?)
        """, (data["entity_id"], data["msg_id"],
              data.get("text",""), data.get("sender_me",0), data.get("date","")))
        conn.commit()


def get_messages(entity_id: int, limit: int = 50) -> list:
    with get_conn() as conn:
        rows = conn.execute("""
            SELECT msg_id, text, sender_me, date FROM messages
            WHERE entity_id=? ORDER BY date DESC LIMIT ?
        """, (entity_id, limit)).fetchall()
    return [dict(r) for r in reversed(rows)]
