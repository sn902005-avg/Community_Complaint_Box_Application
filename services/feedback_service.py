import sqlite3

from database import get_db


def submit_feedback(user_id, complaint_id, rating, comments=""):

    if not isinstance(rating, int) or not 1 <= rating <= 5:
        return False, "Rating must be between 1 and 5."

    comments = comments.strip()

    if len(comments) > 1000:
        return False, "Feedback comments cannot exceed 1000 characters."

    with get_db() as db:

        complaint = db.execute("""
            SELECT user_id, status, officer_id
            FROM complaints
            WHERE complaint_id = ?
        """, (complaint_id,)).fetchone()

        if complaint is None:
            return False, "Complaint not found."

        if complaint["user_id"] != user_id:
            return False, "You cannot submit feedback for another resident's complaint."

        if complaint["status"] != "Resolved":
            return False, "Feedback can only be submitted for resolved complaints."

        existing_feedback = db.execute("""
            SELECT id
            FROM feedback
            WHERE complaint_id = ?
            AND user_id = ?
        """, (complaint_id, user_id)).fetchone()

        if existing_feedback:
            return False, "Feedback has already been submitted for this complaint."

        try:
            db.execute("""
                INSERT INTO feedback
                (complaint_id, user_id, officer_id, rating, comments)
                VALUES (?, ?, ?, ?, ?)
            """, (
                complaint_id,
                user_id,
                complaint["officer_id"],
                rating,
                comments
            ))
        except sqlite3.IntegrityError:
            # Unique index backstop for concurrent duplicate submissions.
            return False, "Feedback has already been submitted for this complaint."

    return True, "Feedback submitted successfully."


def get_feedback_for_complaint(complaint_id, user_id):

    with get_db() as db:

        feedback = db.execute("""
            SELECT *
            FROM feedback
            WHERE complaint_id = ?
            AND user_id = ?
        """, (complaint_id, user_id)).fetchone()

    return feedback


def get_all_feedback():

    with get_db() as db:

        feedback_list = db.execute("""
            SELECT
                feedback.*,
                users.name AS resident_name,
                users.email AS resident_email,
                complaints.category,
                complaints.ward_area
            FROM feedback
            JOIN users ON feedback.user_id = users.id
            JOIN complaints
                ON feedback.complaint_id = complaints.complaint_id
            ORDER BY feedback.created_at DESC
        """).fetchall()

    return feedback_list