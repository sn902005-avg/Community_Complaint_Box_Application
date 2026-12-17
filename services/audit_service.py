from database import get_db


def log_action(
    user_id,
    action,
    target_type=None,
    target_id=None,
    details=None
):

    with get_db() as db:

        db.execute("""
            INSERT INTO audit_logs (
                user_id,
                action,
                target_type,
                target_id,
                details
            )
            VALUES (?, ?, ?, ?, ?)
        """, (
            user_id,
            action,
            target_type,
            str(target_id) if target_id is not None else None,
            details
        ))