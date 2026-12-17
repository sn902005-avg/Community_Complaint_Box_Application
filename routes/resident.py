
import hashlib
import math
import os
import uuid
import sqlite3

from flask import (
    Blueprint,
    render_template,
    request,
    redirect,
    url_for,
    flash,
    session,
    current_app,
    send_from_directory,
    abort
)
from services.feedback_service import (
    submit_feedback,
    get_feedback_for_complaint
)

from werkzeug.utils import secure_filename

from database import get_db
from routes.auth import login_required
from services.complaint_service import create_complaint
from services.notification_service import (
    create_notification,
    get_user_notifications,
    get_unread_notification_count,
    mark_notification_as_read,
    mark_all_notifications_as_read
)
from PIL import ExifTags, Image
from services.audit_service import log_action
from services.rating_service import (
    get_officer_rating,
    get_ward_options,
    normalize_ward,
)


resident_bp = Blueprint("resident", __name__)


ALLOWED_CATEGORIES = {
    "Water",
    "Road",
    "Electricity",
    "Garbage",
    "Drainage",
    "Other"
}
GPS_TAGS_BY_NAME = {
    name: tag for tag, name in ExifTags.GPSTAGS.items()
}


def allowed_file(filename):
    """Check whether the uploaded file has an allowed extension."""

    if "." not in filename:
        return False

    extension = filename.rsplit(".", 1)[1].lower()

    return extension in current_app.config["ALLOWED_EXTENSIONS"]


def _extract_exif_gps(image):
    """Return valid GPS coordinates embedded in an image, if available."""

    try:
        gps_info = image.getexif().get_ifd(ExifTags.IFD.GPSInfo)
        latitude = _exif_coordinate(
            gps_info[GPS_TAGS_BY_NAME["GPSLatitude"]],
            gps_info[GPS_TAGS_BY_NAME["GPSLatitudeRef"]]
        )
        longitude = _exif_coordinate(
            gps_info[GPS_TAGS_BY_NAME["GPSLongitude"]],
            gps_info[GPS_TAGS_BY_NAME["GPSLongitudeRef"]]
        )
    except (
        AttributeError,
        IndexError,
        KeyError,
        TypeError,
        ValueError,
        ZeroDivisionError,
        OverflowError
    ):
        return None

    if latitude is None or longitude is None:
        return None

    if (
        not math.isfinite(latitude)
        or not math.isfinite(longitude)
        or not -90 <= latitude <= 90
        or not -180 <= longitude <= 180
    ):
        return None

    return latitude, longitude


def _exif_coordinate(parts, reference):
    if len(parts) != 3:
        return None

    if isinstance(reference, bytes):
        reference = reference.decode("ascii")
    reference = str(reference).upper()

    if reference not in {"N", "S", "E", "W"}:
        return None

    degrees, minutes, seconds = (float(part) for part in parts)
    coordinate = degrees + minutes / 60 + seconds / 3600

    if reference in {"S", "W"}:
        coordinate = -coordinate

    return coordinate


@resident_bp.route("/dashboard")
@login_required
def dashboard():

    user_id = session["user_id"]

    with get_db() as db:

        total = db.execute(
            """
            SELECT COUNT(*) AS total
            FROM complaints
            WHERE user_id = ?
            """,
            (user_id,)
        ).fetchone()["total"]

        pending = db.execute(
            """
            SELECT COUNT(*) AS total
            FROM complaints
            WHERE user_id = ? AND status = 'Pending'
            """,
            (user_id,)
        ).fetchone()["total"]

        in_progress = db.execute(
            """
            SELECT COUNT(*) AS total
            FROM complaints
            WHERE user_id = ? AND status = 'In Progress'
            """,
            (user_id,)
        ).fetchone()["total"]

        resolved = db.execute(
            """
            SELECT COUNT(*) AS total
            FROM complaints
            WHERE user_id = ? AND status = 'Resolved'
            """,
            (user_id,)
        ).fetchone()["total"]

        recent_complaints = db.execute(
            """
            SELECT *
            FROM complaints
            WHERE user_id = ?
            ORDER BY created_at DESC
            LIMIT 5
            """,
            (user_id,)
        ).fetchall()

    return render_template(
        "resident_dashboard.html",
        user_name=session.get("user_name"),
        user_role=session.get("user_role"),
        total=total,
        pending=pending,
        in_progress=in_progress,
        resolved=resolved,
        recent_complaints=recent_complaints
    )


@resident_bp.route("/complaints/submit", methods=["GET", "POST"])
@login_required
def submit_complaint():

    if request.method == "POST":

        category = request.form.get("category", "").strip()
        description = request.form.get("description", "").strip()
        ward_area = normalize_ward(request.form.get("ward_area", ""))
        latitude = request.form.get("latitude", "").strip()
        longitude = request.form.get("longitude", "").strip()
        manual_address = request.form.get("address", "").strip()

        # Validate required fields.
        if not category or not description or not ward_area:
            flash("Please complete all required fields.", "danger")
            return redirect(url_for("resident.submit_complaint"))

        if category not in ALLOWED_CATEGORIES:
            flash("Please select a valid complaint category.", "danger")
            return redirect(url_for("resident.submit_complaint"))

        if len(description) < 10 or len(description) > 3000:
            flash(
                "Description must contain between 10 and 3000 characters.",
                "danger"
            )
            return redirect(url_for("resident.submit_complaint"))

        if len(ward_area) > 100:
            flash("Ward information is too long.", "danger")
            return redirect(url_for("resident.submit_complaint"))

        if len(manual_address) > 500:
            flash("Address is too long.", "danger")
            return redirect(url_for("resident.submit_complaint"))

        # Validate coordinates received from the browser.
        try:
            latitude_value = float(latitude) if latitude else None
            longitude_value = float(longitude) if longitude else None

            if latitude_value is not None and (
                not math.isfinite(latitude_value)
                or not -90 <= latitude_value <= 90
            ):
                raise ValueError

            if longitude_value is not None and (
                not math.isfinite(longitude_value)
                or not -180 <= longitude_value <= 180
            ):
                raise ValueError

            if (latitude_value is None) != (longitude_value is None):
                raise ValueError

        except ValueError:
            flash("Please provide valid location coordinates.", "danger")
            return redirect(url_for("resident.submit_complaint"))

        uploaded_file = request.files.get("photo")
        saved_filename = None
        saved_path = None

        if uploaded_file and uploaded_file.filename:

            if not allowed_file(uploaded_file.filename):
                flash(
                    "Only PNG, JPG, JPEG and WEBP images are allowed.",
                    "danger"
                )
                return redirect(url_for("resident.submit_complaint"))
            # Verify that the uploaded file is a genuine image.
            # Pillow requires verify() directly after open (it raises
            # RuntimeError for PNG otherwise), so verify first, then
            # reopen the stream to read EXIF GPS data.
            try:
                uploaded_file.seek(0)

                with Image.open(uploaded_file) as img:
                    if img.format not in ["PNG", "JPEG", "WEBP"]:
                        raise ValueError("Unsupported image format")

                    img.verify()

                uploaded_file.seek(0)

                with Image.open(uploaded_file) as img:
                    exif_coordinates = _extract_exif_gps(img)

                uploaded_file.seek(0)

            except Exception:
                flash(
                    "The uploaded file is not a valid image.",
                    "danger"
                )
                return redirect(url_for("resident.submit_complaint"))

            if exif_coordinates:
                latitude_value, longitude_value = exif_coordinates

        if latitude_value is None or longitude_value is None:
            if not manual_address:
                flash(
                    "Capture your location or enter your address before submitting the complaint.",
                    "danger"
                )
                return redirect(url_for("resident.submit_complaint"))

            address = manual_address
        else:
            address = (
                f"GPS coordinates: {latitude_value:.6f}, {longitude_value:.6f}"
            )

        # Duplicate detection: same owner/category/ward with a very
        # similar still-open complaint. The first identical submission
        # warns; resubmitting confirms it is intentional.
        dup_key = hashlib.sha256(
            f"{category}|{ward_area.lower()}|{description.lower()}".encode()
        ).hexdigest()

        if session.get("duplicate_confirmed") != dup_key:
            words = {
                word.strip(".,") for word in description.lower().split()
                if len(word) > 3
            }
            with get_db() as db:
                candidates = db.execute(
                    """
                    SELECT complaint_id, description
                    FROM complaints
                    WHERE user_id = ? AND category = ?
                    AND LOWER(TRIM(ward_area)) = ?
                    AND status NOT IN ('Resolved', 'Rejected')
                    """,
                    (session["user_id"], category, ward_area.lower())
                ).fetchall()

            for candidate in candidates:
                other_words = {
                    word.strip(".,")
                    for word in candidate["description"].lower().split()
                    if len(word) > 3
                }
                if words and other_words:
                    overlap = len(words & other_words) / min(
                        len(words), len(other_words)
                    )
                    if overlap >= 0.8:
                        session["duplicate_confirmed"] = dup_key
                        flash(
                            f"This looks similar to your open complaint "
                            f"{candidate['complaint_id']}. If it is a separate "
                            "issue, submit again to confirm.",
                            "warning"
                        )
                        return redirect(
                            url_for("resident.submit_complaint")
                        )

        if uploaded_file and uploaded_file.filename:
            original_name = secure_filename(uploaded_file.filename)

            if not original_name:
                flash("Invalid image filename.", "danger")
                return redirect(url_for("resident.submit_complaint"))

            extension = original_name.rsplit(".", 1)[1].lower()

            saved_filename = f"{uuid.uuid4().hex}.{extension}"

            upload_folder = current_app.config["UPLOAD_FOLDER"]
            os.makedirs(upload_folder, exist_ok=True)

            saved_path = os.path.join(
                str(upload_folder),
                saved_filename
            )

            uploaded_file.save(saved_path)

        try:

            complaint_id = create_complaint(
                user_id=session["user_id"],
                category=category,
                description=description,
                ward_area=ward_area,
                address=address,
                photo=saved_filename,
                latitude=latitude_value,
                longitude=longitude_value
            )
                        # Record the complaint submission in the audit log.
            log_action(
                user_id=session["user_id"],
                action="Complaint Submitted",
                target_type="Complaint",
                target_id=complaint_id,
                details=f"Category: {category}, Ward: {ward_area}"
            )

        except Exception:
            # Remove uploaded file if database insertion fails.
            if saved_path and os.path.exists(saved_path):
                os.remove(saved_path)

            raise

        flash(
            f"Complaint submitted successfully! Your Complaint ID is {complaint_id}",
            "success"
        )

        return redirect(url_for("resident.my_complaints"))

    return render_template("submit_complaint.html", wards=get_ward_options())


@resident_bp.route("/complaints/my")
@login_required
def my_complaints():

    user_id = session["user_id"]

    try:
        page = max(1, int(request.args.get("page", "1")))
    except ValueError:
        page = 1
    per_page = 10
    offset = (page - 1) * per_page

    with get_db() as db:

        total = db.execute(
            "SELECT COUNT(*) AS c FROM complaints WHERE user_id = ?",
            (user_id,)
        ).fetchone()["c"]

        complaints = db.execute(
            """
            SELECT *
            FROM complaints
            WHERE user_id = ?
            ORDER BY created_at DESC
            LIMIT ? OFFSET ?
            """,
            (user_id, per_page, offset)
        ).fetchall()

    total_pages = max(1, (total + per_page - 1) // per_page)

    return render_template(
        "my_complaints.html",
        complaints=complaints,
        page=page,
        total_pages=total_pages,
        total=total
    )
# --------------------------------------------------
# PART 5: COMPLAINT TRACKING AND DETAILS
# --------------------------------------------------


@resident_bp.route("/complaints/track", methods=["GET", "POST"])
@login_required
def track_complaint():

    if request.method == "POST":

        complaint_id = request.form.get(
            "complaint_id", ""
        ).strip().upper()

        if not complaint_id:
            flash("Please enter your Complaint ID.", "danger")
            return redirect(url_for("resident.track_complaint"))

        with get_db() as db:
            found = db.execute(
                """
                SELECT user_id
                FROM complaints
                WHERE complaint_id = ?
                """,
                (complaint_id,)
            ).fetchone()

        if found is None:
            flash(
                f"No complaint found with ID {complaint_id}. "
                "Please check the ID and try again.",
                "danger"
            )
            return redirect(url_for("resident.track_complaint"))

        if found["user_id"] != session["user_id"]:
            flash(
                "This complaint was submitted from a different account. "
                "Please log in with that account to track it.",
                "danger"
            )
            return redirect(url_for("resident.track_complaint"))

        return redirect(
            url_for(
                "resident.complaint_details",
                complaint_id=complaint_id
            )
        )

    return render_template("track_complaint.html")

@resident_bp.route("/complaints/<complaint_id>")
@login_required
def complaint_details(complaint_id):

    complaint_id = complaint_id.upper()
    user_id = session["user_id"]

    with get_db() as db:

        existing = db.execute(
            """
            SELECT user_id
            FROM complaints
            WHERE complaint_id = ?
            """,
            (complaint_id,)
        ).fetchone()

        if existing is None:
            flash(
                f"No complaint found with ID {complaint_id}. "
                "Please check the ID and try again.",
                "danger"
            )
            return redirect(url_for("resident.track_complaint"))

        if existing["user_id"] != user_id:
            flash(
                "This complaint was submitted from a different account. "
                "Please log in with that account to track it.",
                "danger"
            )
            return redirect(url_for("resident.track_complaint"))

        # Retrieve only the complaint belonging to this resident.
        complaint = db.execute(
            """
            SELECT
                complaints.*,
                users.name AS officer_name
            FROM complaints
            LEFT JOIN officers
                ON officers.id = complaints.officer_id
            LEFT JOIN users
                ON users.id = officers.user_id
            WHERE complaints.complaint_id = ? AND complaints.user_id = ?
            """,
            (complaint_id, user_id)
        ).fetchone()

        if complaint is None:
            abort(404)

        # Retrieve the complete status history.
        history = db.execute(
            """
            SELECT
                complaint_history.*,
                users.name AS changed_by_name
            FROM complaint_history
            LEFT JOIN users
                ON complaint_history.changed_by = users.id
            WHERE complaint_history.complaint_id = ?
            ORDER BY complaint_history.changed_at ASC,
                     complaint_history.id ASC
            """,
            (complaint_id,)
        ).fetchall()

    # Retrieve feedback already submitted by this resident.
    existing_feedback = get_feedback_for_complaint(
        complaint_id, user_id
    )

    return render_template(
        "complaint_details.html",
        complaint=complaint,
        history=history,
        existing_feedback=existing_feedback,
        officer_rating=get_officer_rating(complaint["officer_id"])
    )
@resident_bp.route("/complaints/<complaint_id>/photo")
@login_required
def complaint_photo(complaint_id):

    user_id = session["user_id"]

    with get_db() as db:

        complaint = db.execute(
            """
            SELECT photo
            FROM complaints
            WHERE complaint_id = ? AND user_id = ?
            """,
            (complaint_id, user_id)
        ).fetchone()

    if complaint is None or not complaint["photo"]:
        abort(404)

    return send_from_directory(
        current_app.config["UPLOAD_FOLDER"],
        complaint["photo"]
    )

# --------------------------------------------------
# PART 7: COMMUNITY COMPLAINTS AND VOTING
# --------------------------------------------------

@resident_bp.route("/complaints/community")
@login_required
def community_complaints():

    user_id = session["user_id"]

    with get_db() as db:

        complaints = db.execute("""
            SELECT
                complaints.*,
                users.name AS resident_name,
                COUNT(votes.id) AS vote_count,
                EXISTS (
                    SELECT 1
                    FROM votes AS my_vote
                    WHERE my_vote.complaint_id =
                          complaints.complaint_id
                    AND my_vote.user_id = ?
                ) AS has_voted
            FROM complaints
            JOIN users
                ON complaints.user_id = users.id
            LEFT JOIN votes
                ON complaints.complaint_id = votes.complaint_id
            WHERE complaints.user_id != ?
            GROUP BY complaints.id
            ORDER BY vote_count DESC,
                     complaints.created_at DESC
        """, (user_id, user_id)).fetchall()

    return render_template(
        "community_complaints.html",
        complaints=complaints
    )


@resident_bp.route(
    "/complaints/<complaint_id>/vote",
    methods=["POST"]
)
@login_required
def vote_complaint(complaint_id):

    user_id = session["user_id"]

    with get_db() as db:

        complaint = db.execute("""
            SELECT user_id, status
            FROM complaints
            WHERE complaint_id = ?
        """, (complaint_id,)).fetchone()

        if complaint is None:
            abort(404)

        if complaint["status"] in ("Resolved", "Rejected"):
            flash(
                "This complaint is closed and can no longer be supported.",
                "warning"
            )
            return redirect(
                url_for("resident.community_complaints")
            )

        # Residents cannot vote for their own complaints.
        if complaint["user_id"] == user_id:
            flash(
                "You cannot vote for your own complaint.",
                "danger"
            )
            return redirect(
                url_for("resident.community_complaints")
            )

        try:

            db.execute("""
                INSERT INTO votes (
                    complaint_id,
                    user_id
                )
                VALUES (?, ?)
            """, (complaint_id, user_id))

            flash(
                "Your vote has been recorded successfully!",
                "success"
            )

        except sqlite3.IntegrityError:

            flash(
                "You have already voted for this complaint.",
                "warning"
            )

    return redirect(
        url_for("resident.community_complaints")
    )

# --------------------------------------------------
# PART 8: RESIDENT NOTIFICATIONS
# --------------------------------------------------

@resident_bp.route("/notifications")
@login_required
def notifications():

    user_id = session["user_id"]

    notification_list = get_user_notifications(user_id)

    unread_count = get_unread_notification_count(user_id)

    return render_template(
        "notifications.html",
        notifications=notification_list,
        unread_count=unread_count
    )


@resident_bp.route(
    "/notifications/<int:notification_id>/read",
    methods=["POST"]
)
@login_required
def mark_notification_read(notification_id):

    user_id = session["user_id"]

    mark_notification_as_read(notification_id, user_id)

    flash("Notification marked as read.", "success")

    return redirect(url_for("resident.notifications"))


@resident_bp.route(
    "/notifications/read-all",
    methods=["POST"]
)
@login_required
def mark_all_notifications_read():

    user_id = session["user_id"]

    mark_all_notifications_as_read(user_id)

    flash("All notifications marked as read.", "success")

    return redirect(url_for("resident.notifications"))
@resident_bp.route("/complaints/<complaint_id>/reopen", methods=["POST"])
@login_required
def reopen_complaint(complaint_id):

    complaint_id = complaint_id.upper()
    user_id = session["user_id"]

    with get_db() as db:
        complaint = db.execute(
            """
            SELECT user_id, status, officer_id
            FROM complaints
            WHERE complaint_id = ?
            """,
            (complaint_id,)
        ).fetchone()

        if complaint is None or complaint["user_id"] != user_id:
            flash(
                f"No complaint found with ID {complaint_id} for this account.",
                "danger"
            )
            return redirect(url_for("resident.track_complaint"))

        if complaint["status"] != "Resolved":
            flash("Only resolved complaints can be reopened.", "warning")
            return redirect(url_for(
                "resident.complaint_details",
                complaint_id=complaint_id
            ))

        db.execute(
            """
            UPDATE complaints
            SET status = 'In Progress', resolved_at = NULL,
                updated_at = CURRENT_TIMESTAMP
            WHERE complaint_id = ?
            """,
            (complaint_id,)
        )
        db.execute(
            """
            INSERT INTO complaint_history
            (complaint_id, old_status, new_status, changed_by, remarks)
            VALUES (?, 'Resolved', 'In Progress', ?, ?)
            """,
            (complaint_id, user_id, "Reopened by resident: issue still persists")
        )

        officer_id = complaint["officer_id"]

    if officer_id:
        with get_db() as db:
            officer_user = db.execute(
                """
                SELECT users.id AS user_id
                FROM officers
                JOIN users ON users.id = officers.user_id
                WHERE officers.id = ?
                """,
                (officer_id,)
            ).fetchone()
        if officer_user:
            create_notification(
                officer_user["user_id"],
                f"Complaint {complaint_id} was reopened by the resident."
            )

    log_action(
        user_id=user_id,
        action="Complaint Reopened",
        target_type="Complaint",
        target_id=complaint_id,
        details="Resident reopened a resolved complaint."
    )

    flash("Complaint reopened. It is now In Progress again.", "success")
    return redirect(url_for(
        "resident.complaint_details",
        complaint_id=complaint_id
    ))


@resident_bp.route("/complaints/<complaint_id>/feedback", methods=["GET", "POST"])
@login_required
def complaint_feedback(complaint_id):

    user_id = session["user_id"]

    with get_db() as db:
        complaint = db.execute("""
            SELECT complaint_id, category, status, user_id
            FROM complaints
            WHERE complaint_id = ?
        """, (complaint_id,)).fetchone()

    if complaint is None:
        abort(404)

    if complaint["user_id"] != user_id:
        abort(403)

    if complaint["status"] != "Resolved":
        flash("Feedback is available only for resolved complaints.", "warning")
        return redirect(url_for(
            "resident.complaint_details",
            complaint_id=complaint_id
        ))

    existing_feedback = get_feedback_for_complaint(
        complaint_id, user_id
    )

    if existing_feedback:
        flash("You have already submitted feedback.", "info")
        return redirect(url_for(
            "resident.complaint_details",
            complaint_id=complaint_id
        ))

    if request.method == "POST":

        rating_text = request.form.get("rating", "").strip()
        comments = request.form.get("comments", "").strip()

        try:
            rating = int(rating_text)
        except (TypeError, ValueError):
            flash("Please select a valid rating.", "danger")
            return redirect(url_for(
                "resident.complaint_feedback",
                complaint_id=complaint_id
            ))

        success, message = submit_feedback(
            user_id,
            complaint_id,
            rating,
            comments
        )

        flash(message, "success" if success else "danger")

        if success:
            return redirect(url_for(
                "resident.complaint_details",
                complaint_id=complaint_id
            ))

        return redirect(url_for(
            "resident.complaint_feedback",
            complaint_id=complaint_id
        ))

    return render_template(
        "feedback_form.html",
        complaint=complaint
    )