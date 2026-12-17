from flask import (
    Blueprint,
    render_template,
    session,
    abort,
    request,
    redirect,
    url_for,
    flash,
    current_app,
    send_from_directory
)

from database import get_db
from routes.auth import role_required
from services.email_service import send_email
from services.notification_service import create_notification
from services.audit_service import log_action
from services.rating_service import get_officer_rating


officer_bp = Blueprint("officer", __name__)


@officer_bp.route("/officer/dashboard")
@role_required("officer")
def dashboard():

    user_id = session["user_id"]

    with get_db() as db:

        officer = db.execute("""
            SELECT id, department, ward_area, designation
            FROM officers
            WHERE user_id = ?
        """, (user_id,)).fetchone()

        if officer is None:
            abort(403)
        complaints = db.execute("""
    SELECT
        complaints.*,
        users.name AS resident_name,
        users.email AS resident_email
    FROM complaints
    JOIN users
        ON complaints.user_id = users.id
    WHERE complaints.officer_id = ?
    AND complaints.status != 'Resolved'
    ORDER BY
        complaints.priority ASC,
        complaints.created_at ASC
""", (officer["id"],)).fetchall()

    return render_template(
        "officer_dashboard.html",
        officer=officer,
        officer_rating=get_officer_rating(officer["id"]),
        complaints=complaints
    )

@officer_bp.route("/officer/complaints/<complaint_id>")
@role_required("officer")
def complaint_details(complaint_id):

    user_id = session["user_id"]

    with get_db() as db:

        officer = db.execute("""
            SELECT id
            FROM officers
            WHERE user_id = ?
        """, (user_id,)).fetchone()

        if officer is None:
            abort(403)

        complaint = db.execute("""
            SELECT
                complaints.*,
                users.name AS resident_name,
                users.email AS resident_email,
                users.phone AS resident_phone
            FROM complaints
            JOIN users
                ON complaints.user_id = users.id
            WHERE complaints.complaint_id = ?
            AND complaints.officer_id = ?
        """, (complaint_id, officer["id"])).fetchone()
        if complaint is None:
            abort(404)

        history = db.execute("""
            SELECT
                complaint_history.*,
                users.name AS changed_by_name
            FROM complaint_history
            LEFT JOIN users
                ON complaint_history.changed_by = users.id
            WHERE complaint_history.complaint_id = ?
            ORDER BY complaint_history.changed_at ASC
        """, (complaint_id,)).fetchall()

    return render_template(
        "officer_complaint_details.html",
        complaint=complaint,
        history=history
    )

@officer_bp.route("/officer/complaints/<complaint_id>/photo")
@role_required("officer")
def complaint_photo(complaint_id):

    user_id = session["user_id"]

    with get_db() as db:

        officer = db.execute("""
            SELECT id
            FROM officers
            WHERE user_id = ?
        """, (user_id,)).fetchone()

        if officer is None:
            abort(403)

        complaint = db.execute("""
            SELECT photo
            FROM complaints
            WHERE complaint_id = ?
            AND officer_id = ?
        """, (complaint_id, officer["id"])).fetchone()

    if complaint is None or not complaint["photo"]:
        abort(404)

    return send_from_directory(
        current_app.config["UPLOAD_FOLDER"],
        complaint["photo"]
    )


@officer_bp.route("/officer/complaints/<complaint_id>/update", methods=["POST"])
@role_required("officer")
def update_complaint_status(complaint_id):

    user_id = session["user_id"]

    allowed_statuses = ["In Progress", "Resolved", "Rejected"]

    new_status = request.form.get("status", "").strip()
    remarks = request.form.get("remarks", "").strip()

    if new_status not in allowed_statuses:
        flash("Invalid complaint status.", "danger")
        return redirect(url_for(
            "officer.complaint_details",
            complaint_id=complaint_id
        ))

    if len(remarks) > 500:
        flash("Remarks cannot exceed 500 characters.", "danger")
        return redirect(url_for(
            "officer.complaint_details",
            complaint_id=complaint_id
        ))

    resident_id = None
    notification_message = None

    with get_db() as db:

        officer = db.execute("""
            SELECT id
            FROM officers
            WHERE user_id = ?
        """, (user_id,)).fetchone()

        if officer is None:
            abort(403)

        complaint = db.execute("""
            SELECT user_id, status
            FROM complaints
            WHERE complaint_id = ?
            AND officer_id = ?
        """, (complaint_id, officer["id"])).fetchone()

        if complaint is None:
            abort(404)

        old_status = complaint["status"]
        resident_id = complaint["user_id"]

        if old_status == "Resolved":
            flash("This complaint has already been resolved.", "warning")
            return redirect(url_for(
                "officer.complaint_details",
                complaint_id=complaint_id
            ))

        if old_status == new_status:
            flash("The complaint already has this status.", "warning")
            return redirect(url_for(
                "officer.complaint_details",
                complaint_id=complaint_id
            ))

        db.execute("""
            UPDATE complaints
            SET status = ?,
                updated_at = CURRENT_TIMESTAMP,
                resolved_at = CASE
                    WHEN ? = 'Resolved' THEN CURRENT_TIMESTAMP
                    ELSE NULL
                END
            WHERE complaint_id = ?
            AND officer_id = ?
        """, (
            new_status,
            new_status,
            complaint_id,
            officer["id"]
        ))

        db.execute("""
            INSERT INTO complaint_history
            (complaint_id, old_status, new_status, changed_by, remarks)
            VALUES (?, ?, ?, ?, ?)
        """, (
            complaint_id,
            old_status,
            new_status,
            user_id,
            remarks or "Status updated by assigned officer."
        ))

        notification_message = (
            f"Your complaint {complaint_id} status changed "
            f"from {old_status} to {new_status} by the assigned officer."
        )
    # Record officer status change in the audit log.
    log_action(
        user_id=user_id,
        action="Complaint Status Updated by Officer",
        target_type="Complaint",
        target_id=complaint_id,
        details=(
            f"Status changed from {old_status} to {new_status}. "
            f"Officer remarks: {remarks or 'No remarks provided.'}"
        )
    )
    if resident_id is not None:
        create_notification(resident_id, notification_message)
    # Send email notification to the resident
    with get_db() as db:

        resident = db.execute("""
            SELECT name, email
            FROM users
            WHERE id = ?
        """, (resident_id,)).fetchone()

    if resident:

        email_subject = (
            f"Complaint Status Update - {complaint_id}"
        )

        email_body = f"""
Dear {resident['name']},

Your complaint ({complaint_id}) has been updated by the assigned officer.

{notification_message}

Officer Remarks: {remarks or 'No additional remarks provided.'}

You can log in to the Community Complaint Management System
to view the complete details of your complaint.

Thank you,
Community Complaint Management System
"""

        send_email(
            resident["email"],
            email_subject,
            email_body
        )
    flash("Complaint status updated successfully.", "success")

    return redirect(url_for(
        "officer.complaint_details",
        complaint_id=complaint_id
    ))
