
import uuid

from database import get_db


# Priority levels
HIGH_PRIORITY = 1
MEDIUM_PRIORITY = 2
LOW_PRIORITY = 3


def calculate_priority(category, description=""):
    """
    Assign priority according to complaint category.

    1 = High
    2 = Medium
    3 = Low

    These are the initial project rules.
    """

    category = category.strip().lower()
    description = description.strip().lower()

    if category in ("water", "drainage", "electricity"):
        return HIGH_PRIORITY

    if category == "garbage":
        return MEDIUM_PRIORITY

    if category == "road":
        urgent_words = [
            "major accident",
            "accident",
            "dangerous",
            "road blocked",
            "completely damaged"
        ]

        if any(word in description for word in urgent_words):
            return HIGH_PRIORITY

        return LOW_PRIORITY

    return MEDIUM_PRIORITY


def generate_complaint_id():
    """
    Generate a unique complaint ID.

    Example: CC-A12B34CD
    """

    return "CC-" + uuid.uuid4().hex[:8].upper()


def create_complaint(
    user_id,
    category,
    description,
    ward_area,
    address,
    photo=None,
    latitude=None,
    longitude=None
):
    """
    Save a new complaint in SQLite and record
    its initial status in complaint history.
    """

    priority = calculate_priority(category, description)

    with get_db() as db:

        # Retry in the extremely unlikely event of an ID collision.
        for attempt in range(5):

            complaint_id = generate_complaint_id()

            existing = db.execute(
                """
                SELECT id
                FROM complaints
                WHERE complaint_id = ?
                """,
                (complaint_id,)
            ).fetchone()

            if existing is None:
                break

        else:
            raise RuntimeError(
                "Could not generate a unique Complaint ID."
            )

        db.execute(
            """
            INSERT INTO complaints (
                complaint_id,
                user_id,
                category,
                description,
                ward_area,
                address,
                latitude,
                longitude,
                photo,
                priority,
                status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Pending')
            """,
            (
                complaint_id,
                user_id,
                category,
                description,
                ward_area,
                address,
                latitude,
                longitude,
                photo,
                priority
            )
        )

        db.execute(
            """
            INSERT INTO complaint_history (
                complaint_id,
                old_status,
                new_status,
                changed_by,
                remarks
            )
            VALUES (?, NULL, 'Pending', ?, ?)
            """,
            (
                complaint_id,
                user_id,
                "Complaint submitted by resident"
            )
        )

    return complaint_id
