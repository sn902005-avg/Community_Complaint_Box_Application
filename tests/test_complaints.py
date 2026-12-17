from werkzeug.security import generate_password_hash

from app import create_app
from database import get_db


def _count_complaints(user_id):
    with get_db() as db:
        return db.execute(
            "SELECT COUNT(*) AS c FROM complaints WHERE user_id = ?",
            (user_id,)
        ).fetchone()["c"]


def test_duplicate_detection_and_reopen_flow():
    app = create_app()
    app.config["WTF_CSRF_ENABLED"] = False
    client = app.test_client()

    user_id = None
    complaint_ids = []

    payload = {
        "category": "Water",
        "description": "Duplicate probe complaint about leaking pipeline",
        "ward_area": "Ward 77 Test",
        "address": "77 Probe Street",
    }

    try:
        with get_db() as db:
            user_id = db.execute(
                """
                INSERT INTO users (name, email, password_hash, phone, role)
                VALUES ('Dup Tester', 'dup-tester@test.local', ?, '1',
                        'resident')
                """,
                (generate_password_hash("ProbePass123!"),)
            ).lastrowid

        client.post("/login", data={
            "email": "dup-tester@test.local",
            "password": "ProbePass123!",
        })

        # First submission creates the complaint.
        client.post("/complaints/submit", data=payload)
        assert _count_complaints(user_id) == 1

        # Identical resubmission warns instead of duplicating.
        client.post("/complaints/submit", data=payload)
        assert _count_complaints(user_id) == 1
        html = client.get("/complaints/submit").get_data(as_text=True)
        assert "similar to your open complaint" in html

        # Confirming the resubmission creates it intentionally.
        client.post("/complaints/submit", data=payload)
        assert _count_complaints(user_id) == 2

        with get_db() as db:
            complaint_ids = [
                row["complaint_id"] for row in db.execute(
                    "SELECT complaint_id FROM complaints WHERE user_id = ?"
                    " ORDER BY complaint_id",
                    (user_id,)
                ).fetchall()
            ]
            db.execute(
                "UPDATE complaints SET status = 'Resolved',"
                " resolved_at = CURRENT_TIMESTAMP WHERE complaint_id = ?",
                (complaint_ids[0],)
            )

        # Resident can reopen a resolved complaint.
        client.post(f"/complaints/{complaint_ids[0]}/reopen")
        with get_db() as db:
            row = db.execute(
                "SELECT status, resolved_at FROM complaints"
                " WHERE complaint_id = ?",
                (complaint_ids[0],)
            ).fetchone()
        assert row["status"] == "In Progress"
        assert row["resolved_at"] is None
    finally:
        with get_db() as db:
            for complaint_id in complaint_ids:
                db.execute(
                    "DELETE FROM complaint_history WHERE complaint_id = ?",
                    (complaint_id,)
                )
                db.execute(
                    "DELETE FROM votes WHERE complaint_id = ?",
                    (complaint_id,)
                )
                db.execute(
                    "DELETE FROM feedback WHERE complaint_id = ?",
                    (complaint_id,)
                )
                db.execute(
                    "DELETE FROM complaints WHERE complaint_id = ?",
                    (complaint_id,)
                )
            if user_id is not None:
                db.execute(
                    "DELETE FROM notifications WHERE user_id = ?", (user_id,)
                )
                db.execute(
                    "DELETE FROM audit_logs WHERE user_id = ?", (user_id,)
                )
                db.execute(
                    "DELETE FROM login_attempts WHERE email = ?",
                    ("dup-tester@test.local",)
                )
                db.execute("DELETE FROM users WHERE id = ?", (user_id,))
