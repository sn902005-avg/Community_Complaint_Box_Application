from database import get_db

with get_db() as db:

    user = db.execute("""
        SELECT id, email, role
        FROM users
        WHERE email = ?
    """, ("varunsaikottapalli3@gmail.com",)).fetchone()

    if user is None:
        print("User not found.")

    else:

        existing = db.execute("""
            SELECT id
            FROM officers
            WHERE user_id = ?
        """, (user["id"],)).fetchone()

        if existing:
            print("Officer profile already exists.")

        else:
            db.execute("""
                INSERT INTO officers
                (user_id, department, ward_area, designation)
                VALUES (?, ?, ?, ?)
            """, (
                user["id"],
                "Garbage",
                "Ward 5",
                "Sanitation Inspector"
            ))

            print("Officer profile created successfully.")