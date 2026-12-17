
import sqlite3
from contextlib import contextmanager

from config import Config


@contextmanager
def get_db():
    """Open a database connection and manage its lifecycle."""

    connection = sqlite3.connect(
        str(Config.DATABASE),
        timeout=10
    )

    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")

    try:
        yield connection
        connection.commit()

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()


def init_db():
    """Create all required database tables."""

    with get_db() as db:

        # 1. Users table
        db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                phone TEXT,
                role TEXT NOT NULL DEFAULT 'resident'
                    CHECK(role IN ('resident', 'admin', 'officer')),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)        # Add account activation status if it doesn't exist.
        columns = db.execute(
            "PRAGMA table_info(users)"
        ).fetchall()

        column_names = [column["name"] for column in columns]

        if "is_active" not in column_names:
            db.execute(
                """
                ALTER TABLE users
                ADD COLUMN is_active INTEGER NOT NULL DEFAULT 1
                """
            )
        # 2. Officers table
        db.execute("""
            CREATE TABLE IF NOT EXISTS officers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL UNIQUE,
                department TEXT NOT NULL,
                ward_area TEXT,
                designation TEXT,
                FOREIGN KEY(user_id)
                    REFERENCES users(id) ON DELETE CASCADE
            )
        """)

        # 3. Complaints table
        db.execute("""
            CREATE TABLE IF NOT EXISTS complaints (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                complaint_id TEXT NOT NULL UNIQUE,
                user_id INTEGER NOT NULL,
                category TEXT NOT NULL,
                description TEXT NOT NULL,
                ward_area TEXT NOT NULL,
                address TEXT NOT NULL,
                latitude REAL,
                longitude REAL,
                photo TEXT,
                priority INTEGER NOT NULL DEFAULT 3
                    CHECK(priority BETWEEN 1 AND 3),
                status TEXT NOT NULL DEFAULT 'Pending'
                    CHECK(status IN (
                        'Pending',
                        'In Progress',
                        'Resolved',
                        'Rejected'
                    )),
                department TEXT,
                officer_id INTEGER,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                resolved_at TEXT,
                escalated INTEGER NOT NULL DEFAULT 0,
                FOREIGN KEY(user_id)
                    REFERENCES users(id),
                FOREIGN KEY(officer_id)
                    REFERENCES officers(id)
            )
        """)

        # 4. Complaint status history
        db.execute("""
            CREATE TABLE IF NOT EXISTS complaint_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                complaint_id TEXT NOT NULL,
                old_status TEXT,
                new_status TEXT NOT NULL,
                changed_by INTEGER,
                remarks TEXT,
                changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(complaint_id)
                    REFERENCES complaints(complaint_id),
                FOREIGN KEY(changed_by)
                    REFERENCES users(id)
            )
        """)

        # 5. Community voting
        db.execute("""
            CREATE TABLE IF NOT EXISTS votes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                complaint_id TEXT NOT NULL,
                user_id INTEGER NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(complaint_id, user_id),
                FOREIGN KEY(complaint_id)
                    REFERENCES complaints(complaint_id),
                FOREIGN KEY(user_id)
                    REFERENCES users(id)
            )
        """)

        # 6. Feedback
        db.execute("""
            CREATE TABLE IF NOT EXISTS feedback (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                complaint_id TEXT NOT NULL,
                user_id INTEGER NOT NULL,
                rating INTEGER NOT NULL
                    CHECK(rating BETWEEN 1 AND 5),
                comments TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(complaint_id)
                    REFERENCES complaints(complaint_id),
                FOREIGN KEY(user_id)
                    REFERENCES users(id)
            )
        """)

        # 7. In-app notifications
        db.execute("""
            CREATE TABLE IF NOT EXISTS notifications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                message TEXT NOT NULL,
                is_read INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(user_id)
                    REFERENCES users(id)
            )
        """)
        # 8. Audit logs
        db.execute("""
            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                action TEXT NOT NULL,
                target_type TEXT,
                target_id TEXT,
                details TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(user_id)
                    REFERENCES users(id) ON DELETE SET NULL
            )
        """)
                # 9. Login attempt tracking
        db.execute("""
            CREATE TABLE IF NOT EXISTS login_attempts (
                email TEXT PRIMARY KEY,
                failed_attempts INTEGER NOT NULL DEFAULT 0,
                locked_until TEXT,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        # 10. Password reset tokens (only the SHA-256 hash is stored)
        db.execute("""
            CREATE TABLE IF NOT EXISTS password_reset_tokens (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                token_hash TEXT NOT NULL UNIQUE,
                expires_at TEXT NOT NULL,
                used_at TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
            )
        """)
        # Useful indexes
        db.execute("""
            CREATE INDEX IF NOT EXISTS idx_complaints_user
            ON complaints(user_id)
        """)

        db.execute("""
            CREATE INDEX IF NOT EXISTS idx_complaints_status
            ON complaints(status)
        """)

        db.execute("""
            CREATE INDEX IF NOT EXISTS idx_complaints_priority
            ON complaints(priority)
        """)

        db.execute("""
            CREATE INDEX IF NOT EXISTS idx_history_complaint
            ON complaint_history(complaint_id)
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS feedback (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                complaint_id TEXT NOT NULL,
                user_id INTEGER NOT NULL,
                officer_id INTEGER,
                rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5),
                comments TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

                UNIQUE(complaint_id, user_id),

                FOREIGN KEY(complaint_id)
                    REFERENCES complaints(complaint_id),

                FOREIGN KEY(user_id)
                    REFERENCES users(id)
            )
        """)

        # Databases created before the UNIQUE constraint existed keep the
        # old feedback table (CREATE TABLE IF NOT EXISTS is a no-op), so
        # enforce one-feedback-per-user-per-complaint with a unique index.
        # If legacy duplicate rows exist, index creation fails safely and
        # the app-level check remains the guard until duplicates are removed.
        try:
            db.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS idx_feedback_complaint_user
                ON feedback(complaint_id, user_id)
            """)
        except sqlite3.Error as exc:
            print(f"Warning: could not create feedback unique index: {exc}")

        # Snapshot the rated officer onto each feedback row so ratings
        # stay attributed to the officer who resolved the complaint,
        # even if the complaint is later reassigned. Existing databases
        # created before this column existed get it via ALTER TABLE,
        # with historical rows backfilled from their complaint.
        try:
            feedback_columns = [
                row[1]
                for row in db.execute("PRAGMA table_info(feedback)").fetchall()
            ]

            if "officer_id" not in feedback_columns:
                db.execute(
                    "ALTER TABLE feedback ADD COLUMN officer_id INTEGER"
                )

            db.execute("""
                UPDATE feedback
                SET officer_id = (
                    SELECT officer_id
                    FROM complaints
                    WHERE complaints.complaint_id = feedback.complaint_id
                )
                WHERE officer_id IS NULL
            """)
        except sqlite3.Error as exc:
            print(f"Warning: could not migrate feedback.officer_id: {exc}")

        # Remove legacy officer rows whose user is missing or no longer
        # an officer (e.g. demoted accounts), detaching their complaints
        # first so attribution never points at a stale officer row again.
        try:
            db.execute("""
                UPDATE complaints SET officer_id = NULL
                WHERE officer_id IN (
                    SELECT officers.id FROM officers
                    LEFT JOIN users ON users.id = officers.user_id
                    WHERE users.id IS NULL OR users.role != 'officer'
                )
            """)
            db.execute("""
                DELETE FROM officers
                WHERE user_id NOT IN (
                    SELECT id FROM users WHERE role = 'officer'
                )
            """)
        except sqlite3.Error as exc:
            print(f"Warning: could not clean orphan officers: {exc}")

    print("Database initialized successfully.")
