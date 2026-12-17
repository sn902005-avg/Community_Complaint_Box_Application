from database import get_db, init_db
from services.rating_service import (
    get_area_ratings,
    get_officer_rating,
    get_officer_rating_directory,
    get_officer_ratings,
    get_ward_options,
    normalize_ward,
)


def test_officer_and_area_ratings_aggregate():
    init_db()

    officer_user_id = resident_user_id = officer_id = None
    complaint_ids = ["CC-RATETEST1", "CC-RATETEST2"]

    try:
        with get_db() as db:
            officer_user_id = db.execute(
                """
                INSERT INTO users (name, email, password_hash, phone, role)
                VALUES ('Rating Officer', 'rating-officer@test.local', 'x', '1', 'officer')
                """
            ).lastrowid
            resident_user_id = db.execute(
                """
                INSERT INTO users (name, email, password_hash, phone, role)
                VALUES ('Rating Resident', 'rating-resident@test.local', 'x', '1', 'resident')
                """
            ).lastrowid
            officer_id = db.execute(
                """
                INSERT INTO officers (user_id, department, ward_area, designation)
                VALUES (?, 'Water Department', 'QA Rating Ward', 'JE')
                """,
                (officer_user_id,),
            ).lastrowid

            # Same ward written with different casing/spacing must
            # group as one area.
            for complaint_id, ward, rating in [
                ("CC-RATETEST1", "QA Rating Ward", 5),
                ("CC-RATETEST2", "qa  rating   ward", 4),
            ]:
                db.execute(
                    """
                    INSERT INTO complaints (
                        complaint_id, user_id, officer_id, category,
                        description, ward_area, address, latitude,
                        longitude, priority, status, department, resolved_at
                    ) VALUES (?, ?, ?, 'Water', 'rating test complaint',
                              ?, 'some address', 1.0, 2.0, 1,
                              'Resolved', 'Water Department', CURRENT_TIMESTAMP)
                    """,
                    (complaint_id, resident_user_id, officer_id, ward),
                )
                db.execute(
                    """
                    INSERT INTO feedback
                    (complaint_id, user_id, officer_id, rating, comments)
                    VALUES (?, ?, ?, ?, 'test')
                    """,
                    (complaint_id, resident_user_id, officer_id, rating),
                )

        officer_rating = get_officer_rating(officer_id)
        assert officer_rating["average"] == 4.5
        assert officer_rating["count"] == 2
        assert officer_rating["confidence_low"] is True
        assert 1 <= officer_rating["score"] <= 5
        mapped = get_officer_ratings()[officer_id]
        assert mapped["average"] == 4.5
        assert mapped["count"] == 2
        assert mapped["confidence_low"] is True

        areas = [
            a for a in get_area_ratings()
            if a["ward"].lower() == "qa rating ward"
        ]
        assert len(areas) == 1
        assert areas[0]["average"] == 4.5
        assert areas[0]["ratings_count"] == 2
        assert areas[0]["distribution"] == {5: 1, 4: 1, 3: 0, 2: 0, 1: 0}
        assert areas[0]["complaints_total"] == 2
        assert areas[0]["resolution_rate"] == 100
        assert areas[0]["confidence_low"] is True

        # Ward canonicalization collapses spacing/case variants.
        assert normalize_ward("  ward   12,  gandhinagar ") == (
            "Ward 12, Gandhinagar"
        )
        assert "Qa Rating Ward" in get_ward_options()

        # Area search filters by ward substring, case-insensitively.
        found = get_area_ratings("RATING WA")
        assert [a["ward"].lower() for a in found] == ["qa rating ward"]
        assert get_area_ratings("no such ward place") == []

        # Officer directory search finds the rated officer by name,
        # department and ward, and returns nothing for a miss.
        directory = get_officer_rating_directory("rating officer")
        assert len(directory) == 1
        assert directory[0]["officer_id"] == officer_id
        assert directory[0]["average"] == 4.5
        assert directory[0]["ratings_count"] == 2
        by_department = get_officer_rating_directory("WATER DEPART")
        assert [o["officer_id"] for o in by_department] == [officer_id]
        assert get_officer_rating_directory("no such officer") == []
    finally:
        with get_db() as db:
            for complaint_id in complaint_ids:
                db.execute(
                    "DELETE FROM feedback WHERE complaint_id = ?",
                    (complaint_id,),
                )
                db.execute(
                    "DELETE FROM complaints WHERE complaint_id = ?",
                    (complaint_id,),
                )
            if officer_id is not None:
                db.execute("DELETE FROM officers WHERE id = ?", (officer_id,))
            for user_id in (officer_user_id, resident_user_id):
                if user_id is not None:
                    db.execute("DELETE FROM users WHERE id = ?", (user_id,))
