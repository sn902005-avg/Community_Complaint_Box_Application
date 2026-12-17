from app import app
from database import get_db


with app.app_context():

    with get_db() as db:

        logs = db.execute("""
            SELECT *
            FROM audit_logs
            WHERE action = 'Complaint Status Updated by Officer'
            ORDER BY id DESC
        """).fetchall()

        for log in logs:
            print(dict(log))