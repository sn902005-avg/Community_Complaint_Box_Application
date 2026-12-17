from app import app
from database import get_db

with app.app_context():

    with get_db() as db:

        print("--- OFFICER ACCOUNT ---")

        officers = db.execute("""
            SELECT
                o.id AS officer_id,
                u.id AS user_id,
                u.name,
                u.email,
                u.role,
                o.department
            FROM officers o
            JOIN users u ON o.user_id = u.id
        """).fetchall()

        for officer in officers:
            print(dict(officer))