
from database import get_db


def create_notification(user_id, message):
    """
    Create a notification for a particular user.
    """

    with get_db() as db:
        db.execute(
            """
            INSERT INTO notifications (user_id, message)
            VALUES (?, ?)
            """,
            (user_id, message)
        )


def get_user_notifications(user_id):
    """
    Retrieve all notifications belonging to a user.
    """

    with get_db() as db:
        notifications = db.execute(
            """
            SELECT *
            FROM notifications
            WHERE user_id = ?
            ORDER BY created_at DESC, id DESC
            """,
            (user_id,)
        ).fetchall()

    return notifications


def get_unread_notification_count(user_id):
    """
    Count unread notifications.
    """

    with get_db() as db:
        result = db.execute(
            """
            SELECT COUNT(*) AS total
            FROM notifications
            WHERE user_id = ? AND is_read = 0
            """,
            (user_id,)
        ).fetchone()

    return result["total"]


def mark_notification_as_read(notification_id, user_id):
    """
    Mark a notification as read.
    """

    with get_db() as db:
        db.execute(
            """
            UPDATE notifications
            SET is_read = 1
            WHERE id = ? AND user_id = ?
            """,
            (notification_id, user_id)
        )


def mark_all_notifications_as_read(user_id):
    """
    Mark all notifications belonging to a user as read.
    """

    with get_db() as db:
        db.execute(
            """
            UPDATE notifications
            SET is_read = 1
            WHERE user_id = ?
            """,
            (user_id,)
        )
