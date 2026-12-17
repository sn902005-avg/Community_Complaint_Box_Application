import csv
import io
from flask import Response
from flask import (
    Blueprint,
    render_template,
    abort,
    current_app,
    send_from_directory,
    request,
    redirect,
    url_for,
    flash,
    session
)
from services.feedback_service import get_all_feedback
from services.rating_service import get_officer_ratings, normalize_ward
from database import get_db
from routes.auth import role_required
from services.notification_service import create_notification
from services.escalation_service import get_escalated_complaints
from services.report_service import get_complaint_report
from werkzeug.security import generate_password_hash
from flask import request
from services.email_service import send_email
from services.audit_service import log_action
from services.ai_service import analyze_complaint

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


def _csv_safe(value):
    """Neutralize spreadsheet formula injection in exported cells."""

    text = "" if value is None else str(value)
    if text[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


# --------------------------------------------------
# ADMIN DASHBOARD
# --------------------------------------------------

@admin_bp.route("/dashboard")
@role_required("admin")
def dashboard():

    with get_db() as db:

        # Total complaints
        total_complaints = db.execute("""
            SELECT COUNT(*) AS total
            FROM complaints
        """).fetchone()["total"]

        # Pending complaints
        pending_complaints = db.execute("""
            SELECT COUNT(*) AS total
            FROM complaints
            WHERE status = 'Pending'
        """).fetchone()["total"]

        # Complaints in progress
        in_progress_complaints = db.execute("""
            SELECT COUNT(*) AS total
            FROM complaints
            WHERE status = 'In Progress'
        """).fetchone()["total"]

        # Resolved complaints
        resolved_complaints = db.execute("""
            SELECT COUNT(*) AS total
            FROM complaints
            WHERE status = 'Resolved'
        """).fetchone()["total"]

        # High-priority complaints
        high_priority_complaints = db.execute("""
            SELECT COUNT(*) AS total
            FROM complaints
            WHERE priority = 1
        """).fetchone()["total"]

        # Recently submitted complaints
        recent_complaints = db.execute("""
            SELECT
                complaints.complaint_id,
                complaints.category,
                complaints.ward_area,
                complaints.priority,
                complaints.status,
                complaints.created_at,
                users.name AS resident_name
            FROM complaints
            JOIN users
                ON complaints.user_id = users.id
            ORDER BY complaints.created_at DESC,
                     complaints.id DESC
            LIMIT 10
        """).fetchall()
        escalated_complaints = get_escalated_complaints()

    return render_template(
        "admin_dashboard.html",
        total_complaints=total_complaints,
        pending_complaints=pending_complaints,
        in_progress_complaints=in_progress_complaints,
        resolved_complaints=resolved_complaints,
        high_priority_complaints=high_priority_complaints,
        recent_complaints=recent_complaints,
        escalated_complaints=escalated_complaints
    )
@admin_bp.route("/complaints")
@role_required("admin")
def all_complaints():

    complaint_id = request.args.get("complaint_id", "").strip()
    resident_name = request.args.get("resident_name", "").strip()
    category = request.args.get("category", "").strip()
    status = request.args.get("status", "").strip()
    priority = request.args.get("priority", "").strip()
    ward_area = request.args.get("ward_area", "").strip()

    try:
        page = max(1, int(request.args.get("page", "1")))
    except ValueError:
        page = 1
    per_page = 10
    offset = (page - 1) * per_page

    query = """
        SELECT
            complaints.id,
            complaints.complaint_id,
            complaints.category,
            complaints.description,
            complaints.ward_area,
            complaints.address,
            complaints.priority,
            complaints.status,
           complaints.department,
           complaints.officer_id,
           complaints.created_at,
            users.name AS resident_name,
            users.email AS resident_email,
            users.phone AS resident_phone
        FROM complaints
        JOIN users
            ON complaints.user_id = users.id
    """

    conditions = []
    parameters = []

    if complaint_id:
        conditions.append("complaints.complaint_id LIKE ?")
        parameters.append(f"%{complaint_id}%")

    if resident_name:
        conditions.append("users.name LIKE ?")
        parameters.append(f"%{resident_name}%")

    if category:
        conditions.append("complaints.category = ?")
        parameters.append(category)

    if status:
        conditions.append("complaints.status = ?")
        parameters.append(status)

    if priority:
        conditions.append("complaints.priority = ?")
        parameters.append(priority)

    if ward_area:
        conditions.append("complaints.ward_area LIKE ?")
        parameters.append(f"%{ward_area}%")

    if conditions:
        where_sql = " WHERE " + " AND ".join(conditions)
        query += where_sql
    else:
        where_sql = ""

    with get_db() as db:

        total = db.execute(
            "SELECT COUNT(*) AS c FROM complaints"
            " JOIN users ON complaints.user_id = users.id" + where_sql,
            parameters
        ).fetchone()["c"]

        complaints = db.execute(
            query + " ORDER BY complaints.created_at DESC LIMIT ? OFFSET ?",
            parameters + [per_page, offset]
        ).fetchall()

        officers = db.execute("""
            SELECT
                users.id AS id,
                users.name AS name,
                officers.department AS department,
                officers.ward_area AS ward_area
            FROM users
            JOIN officers
                ON officers.user_id = users.id
            WHERE users.role = 'officer'
              AND users.is_active = 1
            ORDER BY users.name
        """).fetchall()
    return render_template(
        "admin_complaints.html",
        complaints=complaints,
        complaint_id=complaint_id,
        resident_name=resident_name,
        category=category,
        status=status,
        priority=priority,
        ward_area=ward_area,
        officers=officers,
        page=page,
        total_pages=max(1, (total + per_page - 1) // per_page),
        total=total,
    )

# --------------------------------------------------
# VIEW INDIVIDUAL COMPLAINT DETAILS (ADMIN)
# --------------------------------------------------


@admin_bp.route("/complaints/export")
@role_required("admin")
def export_complaints():

    complaint_id = request.args.get("complaint_id", "").strip()
    resident_name = request.args.get("resident_name", "").strip()
    category = request.args.get("category", "").strip()
    status = request.args.get("status", "").strip()
    priority = request.args.get("priority", "").strip()
    ward_area = request.args.get("ward_area", "").strip()

    conditions = []
    parameters = []

    if complaint_id:
        conditions.append("complaints.complaint_id LIKE ?")
        parameters.append(f"%{complaint_id}%")
    if resident_name:
        conditions.append("users.name LIKE ?")
        parameters.append(f"%{resident_name}%")
    if category:
        conditions.append("complaints.category = ?")
        parameters.append(category)
    if status:
        conditions.append("complaints.status = ?")
        parameters.append(status)
    if priority:
        conditions.append("complaints.priority = ?")
        parameters.append(priority)
    if ward_area:
        conditions.append("complaints.ward_area LIKE ?")
        parameters.append(f"%{ward_area}%")

    query = """
        SELECT
            complaints.complaint_id,
            complaints.category,
            complaints.description,
            complaints.ward_area,
            complaints.address,
            complaints.priority,
            complaints.status,
            complaints.department,
            users.name AS resident_name,
            users.email AS resident_email,
            users.phone AS resident_phone,
            complaints.created_at,
            complaints.resolved_at
        FROM complaints
        JOIN users ON complaints.user_id = users.id
    """

    if conditions:
        query += " WHERE " + " AND ".join(conditions)

    query += " ORDER BY complaints.created_at DESC"

    with get_db() as db:
        rows = db.execute(query, parameters).fetchall()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Complaint ID", "Category", "Description", "Ward Area", "Address",
        "Priority", "Status", "Department", "Resident Name",
        "Resident Email", "Resident Phone", "Created At", "Resolved At",
    ])
    for row in rows:
        writer.writerow([_csv_safe(row[key]) for key in row.keys()])

    log_action(
        user_id=session["user_id"],
        action="Complaints Exported",
        target_type="Complaints",
        target_id="export",
        details=f"Exported {len(rows)} complaints to CSV."
    )

    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={
            "Content-Disposition": "attachment; filename=complaints.csv"
        }
    )


@admin_bp.route("/complaints/<complaint_id>")
@role_required("admin")
def complaint_details(complaint_id):

    with get_db() as db:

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
        """, (complaint_id,)).fetchone()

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
            ORDER BY
                complaint_history.changed_at ASC,
                complaint_history.id ASC
        """, (complaint_id,)).fetchall()

        officers = db.execute("""
            SELECT
                officers.id,
                users.name,
                officers.department,
                officers.ward_area,
                officers.designation
            FROM officers
            JOIN users
                ON officers.user_id = users.id
            WHERE officers.department = ?
            ORDER BY users.name
        """, (complaint["department"],)).fetchall()

    return render_template(
        "admin_complaint_details.html",
        complaint=complaint,
        history=history,
        officers=officers
    )

# --------------------------------------------------
# VIEW COMPLAINT PHOTO (ADMIN)
# --------------------------------------------------

@admin_bp.route("/complaints/<complaint_id>/photo")
@role_required("admin")
def complaint_photo(complaint_id):

    with get_db() as db:

        complaint = db.execute("""
            SELECT photo
            FROM complaints
            WHERE complaint_id = ?
        """, (complaint_id,)).fetchone()

    if complaint is None or not complaint["photo"]:
        abort(404)

    return send_from_directory(
        current_app.config["UPLOAD_FOLDER"],
        complaint["photo"]
    )

# --------------------------------------------------
# UPDATE COMPLAINT STATUS AND ASSIGN DEPARTMENT
# --------------------------------------------------


@admin_bp.route("/complaints/<complaint_id>/update", methods=["POST"])
@role_required("admin")
def update_complaint(complaint_id):

    allowed_statuses = [
        "Pending",
        "In Progress",
        "Resolved",
        "Rejected"
    ]

    allowed_departments = [
        "Water Department",
        "Roads and Public Works",
        "Electricity Department",
        "Sanitation Department",
        "Drainage Department",
        "Public Transport Department",
        "General Administration"
    ]

    new_status = request.form.get("status", "").strip()
    new_department = request.form.get("department", "").strip()
    remarks = request.form.get("remarks", "").strip()

    # Validate status
    if new_status not in allowed_statuses:
        flash("Invalid complaint status.", "danger")
        return redirect(
            url_for("admin.complaint_details",
                    complaint_id=complaint_id)
        )

    # Validate department
    if new_department not in allowed_departments:
        flash("Please select a valid department.", "danger")
        return redirect(
            url_for("admin.complaint_details",
                    complaint_id=complaint_id)
        )

    # Validate remarks length
    if len(remarks) > 500:
        flash("Remarks cannot exceed 500 characters.", "danger")
        return redirect(
            url_for("admin.complaint_details",
                    complaint_id=complaint_id)
        )

    with get_db() as db:

        complaint = db.execute("""
            SELECT user_id, status, department
            FROM complaints
            WHERE complaint_id = ?
        """, (complaint_id,)).fetchone()

        if complaint is None:
            abort(404)

        resident_id = complaint["user_id"]
        old_status = complaint["status"]
        old_department = complaint["department"]

        # Check whether anything has changed
        if (old_status == new_status and
                old_department == new_department):
            flash("No changes were made.", "info")
            return redirect(
                url_for("admin.complaint_details",
                        complaint_id=complaint_id)
            )

        # Update complaint
        db.execute("""
            UPDATE complaints
            SET
                status = ?,
                department = ?,
                updated_at = CURRENT_TIMESTAMP,
                resolved_at = CASE
                    WHEN ? = 'Resolved' THEN CURRENT_TIMESTAMP
                    WHEN ? = 'Rejected' THEN NULL
                    ELSE NULL
                END
            WHERE complaint_id = ?
        """, (
            new_status,
            new_department,
            new_status,
            new_status,
            complaint_id
        ))

        # Prepare history remarks
        history_remarks = remarks

        if old_department != new_department:
            department_note = (
                f"Department changed from "
                f"{old_department or 'Not Assigned'} "
                f"to {new_department}."
            )

            history_remarks = (
                f"{history_remarks} {department_note}"
                if history_remarks
                else department_note
            )

        # Record the change in complaint history
        db.execute("""
            INSERT INTO complaint_history (
                complaint_id,
                old_status,
                new_status,
                changed_by,
                remarks
            )
            VALUES (?, ?, ?, ?, ?)
        """, (
            complaint_id,
            old_status,
            new_status,
            session["user_id"],
            history_remarks or "Complaint details updated by admin."
        ))
    # Record complaint status and department changes in the audit log.
    audit_details = (
        f"Status changed from {old_status} to {new_status}. "
        f"Department changed from {old_department} to {new_department}. "
        f"Remarks: {remarks or 'No remarks provided.'}"
    )

    log_action(
        user_id=session["user_id"],
        action="Complaint Updated",
        target_type="Complaint",
        target_id=complaint_id,
        details=audit_details
    )
    # Create resident notification after the complaint update succeeds
    notification_parts = []

    if old_status != new_status:
        notification_parts.append(
            f"Status changed from {old_status} to {new_status}"
        )

    if old_department != new_department:
        notification_parts.append(
            f"Department: {new_department}"
        )

    notification_message = (
        f"Your complaint {complaint_id} has been updated. "
        + ". ".join(notification_parts)
        + "."
    )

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
            f"Complaint Update - {complaint_id}"
        )

        email_body = f"""
Dear {resident['name']},

Your complaint ({complaint_id}) has been updated.

{notification_message}

Admin Remarks: {remarks or 'No additional remarks provided.'}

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
    flash("Complaint updated successfully!", "success")

    return redirect(
        url_for(
            "admin.complaint_details",
            complaint_id=complaint_id
        )
    )
@admin_bp.route("/reports")
@role_required("admin")
def reports():

    report = get_complaint_report()

    return render_template(
        "admin_reports.html",
        report=report
    )
@admin_bp.route("/officers/add", methods=["GET", "POST"])
@role_required("admin")
def add_officer():

    if request.method == "POST":

        email = request.form.get("email", "").strip().lower()
        department = request.form.get("department", "").strip()
        ward_area = normalize_ward(request.form.get("ward_area", ""))
        designation = request.form.get("designation", "").strip()

        if not email or not department:
            flash("Email and department are required.", "danger")
            return redirect(url_for("admin.add_officer"))

        with get_db() as db:

            user = db.execute(
                "SELECT id, role FROM users WHERE email = ?",
                (email,)
            ).fetchone()

            if user is None:
                flash("No registered user found with this email.", "danger")

            elif user["role"] != "resident":
                flash("This user cannot be registered as an officer.", "danger")

            else:
                existing = db.execute(
                    "SELECT id FROM officers WHERE user_id = ?",
                    (user["id"],)
                ).fetchone()

                if existing:
                    flash("This user is already registered as an officer.", "warning")

                else:
                    db.execute(
                        """
                        INSERT INTO officers
                        (user_id, department, ward_area, designation)
                        VALUES (?, ?, ?, ?)
                        """,
                        (user["id"], department, ward_area, designation)
                    )

                    db.execute(
                        """
                        UPDATE users
                        SET role = 'officer'
                        WHERE id = ?
                        """,
                        (user["id"],)
                    )

                    flash("Officer registered successfully.", "success")

        return redirect(url_for("admin.add_officer"))

    return render_template("admin_add_officer.html")

@admin_bp.route("/officers")
@role_required("admin")
def view_officers():

    with get_db() as db:
        officers = db.execute("""
            SELECT
                officers.id,
                users.name,
                users.email,
                users.phone,
                officers.department,
                officers.ward_area,
                officers.designation
            FROM officers
            JOIN users
                ON officers.user_id = users.id
            ORDER BY officers.department, users.name
        """).fetchall()

    return render_template(
        "admin_officers.html",
        officers=officers,
        ratings=get_officer_ratings()
    )

@admin_bp.route(
    "/complaints/<complaint_id>/assign-officer",
    methods=["POST"]
)
@role_required("admin")
def assign_officer(complaint_id):

    officer_id = request.form.get("officer_id", type=int)

    if officer_id is None:
        flash("Please select an officer.", "danger")
        return redirect(
            url_for("admin.complaint_details",
                    complaint_id=complaint_id)
        )

    notification_message = None
    resident_id = None

    with get_db() as db:

        complaint = db.execute("""
            SELECT complaint_id, department, officer_id, user_id
            FROM complaints
            WHERE complaint_id = ?
        """, (complaint_id,)).fetchone()

        if complaint is None:
            abort(404)

        officer = db.execute("""
            SELECT
                officers.id,
                officers.department,
                users.name
            FROM officers
            JOIN users
                ON officers.user_id = users.id
            WHERE officers.id = ?
        """, (officer_id,)).fetchone()

        if officer is None:
            flash("Selected officer does not exist.", "danger")

        elif officer["department"] != complaint["department"]:
            flash(
                "Officer must belong to the complaint's department.",
                "danger"
            )

        elif complaint["officer_id"] == officer_id:
            flash("This officer is already assigned.", "warning")

        else:

            old_officer_id = complaint["officer_id"]
            resident_id = complaint["user_id"]

            old_name = "Not Assigned"

            if old_officer_id is not None:
                old_officer = db.execute("""
                    SELECT users.name
                    FROM officers
                    JOIN users
                        ON officers.user_id = users.id
                    WHERE officers.id = ?
                """, (old_officer_id,)).fetchone()

                if old_officer:
                    old_name = old_officer["name"]

            db.execute("""
                UPDATE complaints
                SET officer_id = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE complaint_id = ?
            """, (officer_id, complaint_id))

            db.execute("""
                INSERT INTO complaint_history
                (
                    complaint_id,
                    old_status,
                    new_status,
                    changed_by,
                    remarks
                )
                SELECT ?, status, status, ?, ?
                FROM complaints
                WHERE complaint_id = ?
            """, (
                complaint_id,
                session["user_id"],
                f"Officer assignment changed from {old_name} "
                f"to {officer['name']}.",
                complaint_id
            ))

            notification_message = (
                f"An officer ({officer['name']}) has been assigned "
                f"to your complaint {complaint_id}."
            )

    # The database transaction has now finished.
    # Create the notification using a separate connection.
    if notification_message is not None:

        create_notification(
            resident_id,
            notification_message
        )

        # Record officer assignment in the audit log.
        log_action(
            user_id=session["user_id"],
            action="Officer Assigned",
            target_type="Complaint",
            target_id=complaint_id,
            details=f"Officer changed from {old_name} "
                    f"to {officer['name']}."
        )

        flash("Officer assigned successfully.", "success")
    return redirect(
        url_for("admin.complaint_details",
                complaint_id=complaint_id)
    )
@admin_bp.route("/feedback")
@role_required("admin")
def view_feedback():

    feedback_list = get_all_feedback()

    return render_template(
        "admin_feedback.html",
        feedback_list=feedback_list
    )
@admin_bp.route("/audit-logs")
@role_required("admin")
def audit_logs():

    search = request.args.get("search", "").strip()
    action_filter = request.args.get("action", "").strip()

    query = """
        SELECT
            audit_logs.*,
            users.name AS user_name
        FROM audit_logs
        LEFT JOIN users
            ON audit_logs.user_id = users.id
        WHERE 1=1
    """

    params = []

    # Search by complaint ID or user name
    if search:

        query += """
            AND (
                audit_logs.target_id LIKE ?
                OR users.name LIKE ?
            )
        """

        params.extend([
            f"%{search}%",
            f"%{search}%"
        ])

    # Filter by action
    if action_filter:

        query += """
            AND audit_logs.action = ?
        """

        params.append(action_filter)

    query += """
        ORDER BY audit_logs.id DESC
    """

    with get_db() as db:

        logs = db.execute(
            query,
            params
        ).fetchall()

    return render_template(
        "admin/audit_logs.html",
        logs=logs,
        search=search,
        action_filter=action_filter
    )
@admin_bp.route("/audit-logs/delete", methods=["POST"])
@role_required("admin")
def delete_audit_logs():

    search = request.form.get("search", "").strip()
    action_filter = request.form.get("action", "").strip()

    query = "DELETE FROM audit_logs WHERE 1=1"
    params = []

    # Search by complaint ID or user name
    if search:

        query += """
            AND (
                audit_logs.target_id LIKE ?
                OR audit_logs.user_id IN (
                    SELECT users.id
                    FROM users
                    WHERE users.name LIKE ?
                )
            )
        """

        params.extend([
            f"%{search}%",
            f"%{search}%"
        ])

    # Filter by action
    if action_filter:

        query += """
            AND audit_logs.action = ?
        """

        params.append(action_filter)

    # Refuse to wipe the entire audit trail with an empty filter.
    if not search and not action_filter:
        flash(
            "Enter a search term or action filter - refusing to delete all audit logs.",
            "danger"
        )
        return redirect(url_for("admin.audit_logs"))

    with get_db() as db:

        deleted = db.execute(query, params).rowcount

    # Record the deletion itself so wiping logs never leaves no trace.
    log_action(
        session.get("user_id"),
        "Audit Logs Deleted",
        "Audit Log",
        "bulk",
        f"Deleted {deleted} audit log row(s) matching "
        f"search={search!r}, action={action_filter!r}."
    )

    flash("Audit logs deleted successfully.", "success")

    return redirect(url_for(
        "admin.audit_logs",
        search=search,
        action=action_filter
    ))
@admin_bp.route("/audit-logs/export")
@role_required("admin")
def export_audit_logs():

    search = request.args.get("search", "").strip()
    action_filter = request.args.get("action", "").strip()

    query = """
        SELECT
            audit_logs.id,
            users.name AS user_name,
            audit_logs.user_id,
            audit_logs.action,
            audit_logs.target_type,
            audit_logs.target_id,
            audit_logs.details,
            audit_logs.created_at
        FROM audit_logs
        LEFT JOIN users
            ON audit_logs.user_id = users.id
        WHERE 1=1
    """

    params = []

    # Search by complaint ID or user name
    if search:

        query += """
            AND (
                audit_logs.target_id LIKE ?
                OR users.name LIKE ?
            )
        """

        params.extend([
            f"%{search}%",
            f"%{search}%"
        ])

    # Filter by action
    if action_filter:

        query += """
            AND audit_logs.action = ?
        """

        params.append(action_filter)

    query += """
        ORDER BY audit_logs.id DESC
    """

    with get_db() as db:

        logs = db.execute(
            query,
            params
        ).fetchall()

    # Create CSV in memory
    output = io.StringIO()

    writer = csv.writer(output)

    # CSV column headers
    writer.writerow([
        "Log ID",
        "User Name",
        "User ID",
        "Action",
        "Target Type",
        "Target ID",
        "Details",
        "Created At"
    ])

    # Neutralize spreadsheet formula injection: cells starting with
    # =, +, -, @ or control whitespace are executed as formulas by
    # Excel/Sheets, and several columns are user-controlled.
    def csv_safe(value):
        text = "" if value is None else str(value)
        if text[:1] in ("=", "+", "-", "@", "\t", "\r"):
            return "'" + text
        return text

    # Write audit records
    for log in logs:

        writer.writerow([
            log["id"],
            csv_safe(log["user_name"] or "Deleted User"),
            log["user_id"],
            csv_safe(log["action"]),
            csv_safe(log["target_type"]),
            csv_safe(log["target_id"]),
            csv_safe(log["details"]),
            log["created_at"]
        ])

    csv_data = output.getvalue()
    output.close()

    return Response(
        csv_data,
        mimetype="text/csv",
        headers={
            "Content-Disposition":
                "attachment; filename=audit_logs.csv"
        }
    )


# --------------------------------------------------
# ADMIN USER MANAGEMENT
# --------------------------------------------------

@admin_bp.route("/users")
@role_required("admin")
def manage_users():

    search = request.args.get("search", "").strip()
    role_filter = request.args.get("role", "").strip()

    query = """
        SELECT
            id,
            name,
            email,
            phone,
            role,
            created_at,
            is_active
        FROM users
        WHERE 1=1
    """

    params = []

    # Search by name or email.
    if search:

        query += """
            AND (
                name LIKE ?
                OR email LIKE ?
            )
        """

        params.extend([
            f"%{search}%",
            f"%{search}%"
        ])

    # Filter by role.
    if role_filter:

        query += " AND role = ?"
        params.append(role_filter)

    query += " ORDER BY id DESC"

    with get_db() as db:

        users = db.execute(
            query,
            params
        ).fetchall()

    return render_template(
        "admin/manage_users.html",
        users=users,
        search=search,
        role_filter=role_filter
    )

@admin_bp.route("/users/<int:user_id>")
@role_required("admin")
def user_details(user_id):

    with get_db() as db:
        user = db.execute(
            """
            SELECT id, name, email, phone, role, created_at
            FROM users
            WHERE id = ?
            """,
            (user_id,)
        ).fetchone()

    if not user:
        flash("User not found.", "danger")
        return redirect(url_for("admin.manage_users"))

    return render_template(
        "admin/user_details.html",
        user=user
    )
# --------------------------------------------------
# CHANGE USER ROLE
# --------------------------------------------------

@admin_bp.route("/users/<int:user_id>/change-role", methods=["POST"])
@role_required("admin")
def change_user_role(user_id):

    new_role = request.form.get("role", "").strip().lower()

    allowed_roles = ["resident", "officer", "admin"]

    if new_role not in allowed_roles:
        flash("Invalid role selected.", "danger")
        return redirect(url_for("admin.manage_users"))

    # Prevent admin from changing their own role.
    if user_id == session.get("user_id"):
        flash("You cannot change your own role.", "danger")
        return redirect(url_for("admin.manage_users"))

    with get_db() as db:

        user = db.execute(
            "SELECT id, name, role FROM users WHERE id = ?",
            (user_id,)
        ).fetchone()

        if not user:
            flash("User not found.", "danger")
            return redirect(url_for("admin.manage_users"))

        old_role = user["role"]

        if old_role == new_role:
            flash("User already has this role.", "info")
            return redirect(url_for("admin.manage_users"))

        db.execute(
            "UPDATE users SET role = ? WHERE id = ?",
            (new_role, user_id)
        )

        # Keep the officers table in sync with the role so both admin
        # paths (Manage Users and Add Officer) leave a consistent state:
        # promoting to officer creates the officer record, and leaving
        # the officer role removes it (unassigning their complaints).
        if new_role == "officer":
            existing_officer = db.execute(
                "SELECT id FROM officers WHERE user_id = ?", (user_id,)
            ).fetchone()

            if existing_officer is None:
                db.execute(
                    """
                    INSERT INTO officers
                    (user_id, department, ward_area, designation)
                    VALUES (?, 'General Administration', '', '')
                    """,
                    (user_id,)
                )
        elif old_role == "officer":
            db.execute(
                """
                UPDATE complaints SET officer_id = NULL
                WHERE officer_id IN (
                    SELECT id FROM officers WHERE user_id = ?
                )
                """,
                (user_id,)
            )
            db.execute(
                "DELETE FROM officers WHERE user_id = ?", (user_id,)
            )

    log_action(
        session.get("user_id"),
        "User Role Changed",
        "User",
        user_id,
        f"Changed role from {old_role} to {new_role}"
    )

    flash("User role updated successfully.", "success")

    return redirect(url_for("admin.manage_users"))
# --------------------------------------------------
# TOGGLE USER ACCOUNT STATUS
# --------------------------------------------------

@admin_bp.route("/users/<int:user_id>/toggle-status", methods=["POST"])
@role_required("admin")
def toggle_user_status(user_id):

    # Prevent admin from deactivating their own account.
    if user_id == session.get("user_id"):
        flash("You cannot deactivate your own account.", "danger")
        return redirect(url_for("admin.manage_users"))

    with get_db() as db:

        user = db.execute(
            """
            SELECT id, name, is_active
            FROM users
            WHERE id = ?
            """,
            (user_id,)
        ).fetchone()

        if not user:
            flash("User not found.", "danger")
            return redirect(url_for("admin.manage_users"))

        new_status = 0 if user["is_active"] else 1

        db.execute(
            """
            UPDATE users
            SET is_active = ?
            WHERE id = ?
            """,
            (new_status, user_id)
        )

    action = "Account Deactivated" if new_status == 0 else "Account Reactivated"

    log_action(
        session.get("user_id"),
        action,
        "User",
        user_id,
        f"Account status changed to {'Inactive' if new_status == 0 else 'Active'}."
    )

    flash(
        f"User account {'deactivated' if new_status == 0 else 'reactivated'} successfully.",
        "success"
    )

    return redirect(url_for("admin.manage_users"))
@admin_bp.route(
    "/complaints/<complaint_id>/ai-analysis",
    methods=["POST"]
)
@admin_bp.route(
    "/complaints/<complaint_id>/ai-analysis",
    methods=["POST"]
)
@role_required("admin")
def ai_complaint_analysis(complaint_id):

    with get_db() as db:

        complaint = db.execute("""
            SELECT
                complaint_id,
                category,
                description,
                ward_area,
                address,
                priority,
                status,
                department
            FROM complaints
            WHERE complaint_id = ?
        """, (complaint_id,)).fetchone()

        if complaint is None:
            abort(404)

        current_votes = db.execute("""
            SELECT COUNT(*) AS vote_count
            FROM votes
            WHERE complaint_id = ?
        """, (complaint_id,)).fetchone()

        related_complaints = db.execute("""
            SELECT
                complaints.complaint_id,
                complaints.category,
                complaints.description,
                complaints.ward_area,
                complaints.address,
                complaints.priority,
                complaints.status,
                complaints.department,
                (
                    SELECT COUNT(*)
                    FROM votes
                    WHERE votes.complaint_id =
                          complaints.complaint_id
                ) AS vote_count
            FROM complaints
            WHERE complaints.complaint_id != ?
            AND (
                complaints.category = ?
                OR complaints.ward_area = ?
            )
            AND complaints.status != 'Rejected'
            ORDER BY complaints.created_at DESC
            LIMIT 5
        """, (
            complaint_id,
            complaint["category"],
            complaint["ward_area"]
        )).fetchall()

    context = f"""
    Complaint ID: {complaint['complaint_id']}
    Category: {complaint['category']}
    Ward: {complaint['ward_area']}
    Address: {complaint['address']}
    Current Priority: {complaint['priority']}
    Current Status: {complaint['status']}
    Current Department: {complaint['department']}
    Community Votes: {current_votes['vote_count']}

    OTHER COMPLAINTS FROM THE SAME CATEGORY
    OR WARD:

    """

    for item in related_complaints:

        context += f"""
        Complaint ID: {item['complaint_id']}
        Category: {item['category']}
        Description: {item['description']}
        Ward: {item['ward_area']}
        Address: {item['address']}
        Priority: {item['priority']}
        Status: {item['status']}
        Department: {item['department']}
        Community Votes: {item['vote_count']}
        ---
        """

    result = analyze_complaint(
        complaint["description"],
        context
    )

    flash(result, "info")

    return redirect(
        url_for(
            "admin.complaint_details",
            complaint_id=complaint_id
        )
    )