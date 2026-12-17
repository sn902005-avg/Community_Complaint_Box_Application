"""Aggregate resident feedback ratings for officers and areas (wards).

Ratings come from the 1-5 feedback residents submit on resolved
complaints. Officer attribution uses the officer_id snapshot stored
on the feedback row at submission time (falling back to the
complaint's current officer for any legacy rows without a snapshot).
Area attribution groups complaints by ward, normalized for
case/whitespace so free-text variants ("Ward 1" vs "ward 1") count
as one area.
"""

from database import get_db

MIN_RATINGS_FOR_CONFIDENCE = 5


def normalize_ward(name):
    """Return the canonical display form of a ward/area name.

    Trims and collapses whitespace and title-cases, so variants like
    "  ward   12,  gandhinagar " and "Ward 12, Gandhinagar" are one area.
    """

    return " ".join((name or "").split()).strip(" ,").title()


def _ward_key(name):
    return normalize_ward(name).lower()


def get_ward_options():
    """Return distinct canonical ward names already in use, sorted."""

    wards = set()

    with get_db() as db:
        for table in ("complaints", "officers"):
            for row in db.execute(
                f"SELECT DISTINCT ward_area FROM {table}"
            ).fetchall():
                ward = normalize_ward(row["ward_area"])
                if ward:
                    wards.add(ward)

    return sorted(wards)


def _global_mean(db):
    row = db.execute("SELECT AVG(rating) AS average FROM feedback").fetchone()
    return row["average"] if row and row["average"] is not None else 3.0


def _adjusted_score(average, count, global_mean):
    """Bayesian-shrunk score: sparse ratings are pulled toward the mean."""

    prior_weight = 5
    return round(
        (count * (average or 0) + prior_weight * global_mean)
        / (count + prior_weight),
        2,
    )


def _rating_dict(row, global_mean=3.0):
    if row is None or not row["count"]:
        return {
            "average": None,
            "count": 0,
            "confidence_low": False,
            "score": _adjusted_score(None, 0, global_mean),
        }
    return {
        "average": round(row["average"], 1),
        "count": row["count"],
        "confidence_low": row["count"] < MIN_RATINGS_FOR_CONFIDENCE,
        "score": _adjusted_score(row["average"], row["count"], global_mean),
    }


def get_officer_rating(officer_id):
    """Return {'average': float|None, 'count': int} for one officer."""

    if officer_id is None:
        return {
            "average": None, "count": 0, "confidence_low": False, "score": 3.0
        }

    with get_db() as db:
        row = db.execute("""
            SELECT COUNT(*) AS count, AVG(rating) AS average
            FROM feedback
            WHERE officer_id = ?
            OR (
                officer_id IS NULL
                AND complaint_id IN (
                    SELECT complaint_id
                    FROM complaints
                    WHERE officer_id = ?
                )
            )
        """, (officer_id, officer_id)).fetchone()
        global_mean = _global_mean(db)

    return _rating_dict(row, global_mean)


def get_officer_ratings():
    """Return {officer_id: {'average': float|None, 'count': int}}."""

    with get_db() as db:
        rows = db.execute("""
            SELECT
                COALESCE(feedback.officer_id, complaints.officer_id) AS officer_id,
                COUNT(*) AS count,
                AVG(feedback.rating) AS average
            FROM feedback
            JOIN complaints
                ON complaints.complaint_id = feedback.complaint_id
            WHERE COALESCE(feedback.officer_id, complaints.officer_id)
                  IS NOT NULL
            GROUP BY 1
        """).fetchall()
        global_mean = _global_mean(db)

    return {
        row["officer_id"]: _rating_dict(row, global_mean) for row in rows
    }


def get_area_ratings(search=""):
    """Return per-ward rating and complaint statistics.

    Each entry: ward (display name), average rating (or None),
    ratings_count, distribution of 5..1 star counts, total
    complaints, resolved complaints and resolution rate.
    Sorted by average rating (unrated areas last), then volume.
    If search is given, only areas whose ward name contains it
    (case-insensitive) are returned.
    """

    with get_db() as db:
        complaint_rows = db.execute("""
            SELECT
                ward_area,
                COUNT(*) AS total,
                SUM(CASE WHEN status = 'Resolved' THEN 1 ELSE 0 END)
                    AS resolved
            FROM complaints
            GROUP BY ward_area
        """).fetchall()

        feedback_rows = db.execute("""
            SELECT
                complaints.ward_area AS ward_area,
                COUNT(*) AS ratings_count,
                SUM(feedback.rating) AS rating_sum,
                SUM(CASE WHEN feedback.rating = 5 THEN 1 ELSE 0 END) AS five,
                SUM(CASE WHEN feedback.rating = 4 THEN 1 ELSE 0 END) AS four,
                SUM(CASE WHEN feedback.rating = 3 THEN 1 ELSE 0 END) AS three,
                SUM(CASE WHEN feedback.rating = 2 THEN 1 ELSE 0 END) AS two,
                SUM(CASE WHEN feedback.rating = 1 THEN 1 ELSE 0 END) AS one
            FROM feedback
            JOIN complaints
                ON complaints.complaint_id = feedback.complaint_id
            GROUP BY complaints.ward_area
        """).fetchall()
        global_mean = _global_mean(db)

    areas = {}

    def new_area(ward):
        return {
            "ward": ward,
            "average": None,
            "ratings_count": 0,
            "rating_sum": 0,
            "distribution": {5: 0, 4: 0, 3: 0, 2: 0, 1: 0},
            "complaints_total": 0,
            "complaints_resolved": 0,
            "resolution_rate": 0,
            "confidence_low": True,
            "score": 3.0,
        }

    for row in complaint_rows:
        key = _ward_key(row["ward_area"])
        if not key:
            continue
        area = areas.setdefault(key, new_area(normalize_ward(row["ward_area"])))
        area["complaints_total"] += row["total"] or 0
        area["complaints_resolved"] += row["resolved"] or 0

    for row in feedback_rows:
        key = _ward_key(row["ward_area"])
        if not key:
            continue
        area = areas.setdefault(key, new_area(normalize_ward(row["ward_area"])))
        area["ratings_count"] += row["ratings_count"] or 0
        area["rating_sum"] += row["rating_sum"] or 0
        for stars, column in ((5, "five"), (4, "four"), (3, "three"),
                              (2, "two"), (1, "one")):
            area["distribution"][stars] += row[column] or 0

    for area in areas.values():
        total = area["complaints_total"]
        area["resolution_rate"] = (
            round(100 * area["complaints_resolved"] / total) if total else 0
        )
        if area["ratings_count"]:
            raw_average = area["rating_sum"] / area["ratings_count"]
            area["average"] = round(raw_average, 1)
            area["score"] = _adjusted_score(
                raw_average, area["ratings_count"], global_mean
            )
        else:
            area["score"] = _adjusted_score(None, 0, global_mean)
        area["confidence_low"] = (
            area["ratings_count"] < MIN_RATINGS_FOR_CONFIDENCE
        )
        del area["rating_sum"]

    term = (search or "").strip().lower()

    if term:
        areas = {
            key: area
            for key, area in areas.items()
            if term in key or term in (area["ward"] or "").lower()
        }

    return sorted(
        areas.values(),
        key=lambda a: (
            a["average"] is None,
            -a["score"],
            -(a["average"] or 0),
            -a["ratings_count"],
            -a["complaints_total"],
        ),
    )


def get_officer_rating_directory(search=""):
    """Return searchable officers with their rating aggregates.

    Each entry: officer_id, name, department, ward_area, designation,
    average rating (or None) and ratings count for an active officer
    account. If search is given, only officers whose name, department,
    ward or designation contains it (case-insensitive) are returned,
    sorted best average rating first (unrated last).
    """

    ratings = get_officer_ratings()

    with get_db() as db:
        rows = db.execute("""
            SELECT
                officers.id AS officer_id,
                users.name AS name,
                officers.department AS department,
                officers.ward_area AS ward_area,
                officers.designation AS designation
            FROM officers
            JOIN users ON users.id = officers.user_id
            WHERE users.role = 'officer' AND users.is_active = 1
        """).fetchall()

    officers = []
    for row in rows:
        rating = ratings.get(
            row["officer_id"],
            {
                "average": None, "count": 0,
                "confidence_low": False, "score": 3.0,
            },
        )
        officers.append({
            "officer_id": row["officer_id"],
            "name": row["name"],
            "department": row["department"] or "",
            "ward_area": row["ward_area"] or "",
            "designation": row["designation"] or "",
            "average": rating["average"],
            "ratings_count": rating["count"],
            "confidence_low": rating["confidence_low"],
            "score": rating["score"],
        })

    term = (search or "").strip().lower()
    if term:
        officers = [
            officer for officer in officers
            if term in officer["name"].lower()
            or term in officer["department"].lower()
            or term in officer["ward_area"].lower()
            or term in officer["designation"].lower()
        ]

    return sorted(
        officers,
        key=lambda o: (
            o["average"] is None,
            -o["score"],
            -(o["average"] or 0),
            -o["ratings_count"],
            o["name"].lower(),
        ),
    )
