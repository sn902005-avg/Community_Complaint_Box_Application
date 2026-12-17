
from database import get_db


def get_complaint_report():

    with get_db() as db:

        # Overall complaint statistics
        total = db.execute("""
            SELECT COUNT(*) AS count
            FROM complaints
        """).fetchone()["count"]

        pending = db.execute("""
            SELECT COUNT(*) AS count
            FROM complaints
            WHERE status = 'Pending'
        """).fetchone()["count"]

        in_progress = db.execute("""
            SELECT COUNT(*) AS count
            FROM complaints
            WHERE status = 'In Progress'
        """).fetchone()["count"]

        resolved = db.execute("""
            SELECT COUNT(*) AS count
            FROM complaints
            WHERE status = 'Resolved'
        """).fetchone()["count"]

        rejected = db.execute("""
            SELECT COUNT(*) AS count
            FROM complaints
            WHERE status = 'Rejected'
        """).fetchone()["count"]

        # Priority statistics
        priority_counts = db.execute("""
            SELECT priority, COUNT(*) AS count
            FROM complaints
            GROUP BY priority
            ORDER BY priority
        """).fetchall()

        # Category statistics
        category_counts = db.execute("""
            SELECT category, COUNT(*) AS count
            FROM complaints
            GROUP BY category
            ORDER BY count DESC
        """).fetchall()

        # Ward statistics
        ward_counts = db.execute("""
            SELECT ward_area, COUNT(*) AS count
            FROM complaints
            GROUP BY ward_area
            ORDER BY count DESC
        """).fetchall()

    return {
        "total": total,
        "pending": pending,
        "in_progress": in_progress,
        "resolved": resolved,
        "rejected": rejected,
        "priority_counts": priority_counts,
        "category_counts": category_counts,
        "ward_counts": ward_counts
    }
