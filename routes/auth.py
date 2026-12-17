
import email
import hashlib
import secrets
from functools import wraps

from flask import (
    Blueprint,
    render_template,
    request,
    redirect,
    url_for,
    flash,
    session
)

from werkzeug.security import (
    generate_password_hash,
    check_password_hash
)

from database import get_db
from services.audit_service import log_action
from services.email_service import send_email
from datetime import datetime, timedelta


auth_bp = Blueprint("auth", __name__)


def _refresh_session_user():
    """Re-check the logged-in user against the database.

    Syncs the session role with the current DB role and rejects
    sessions whose account was deactivated or deleted, so role
    changes and deactivation take effect immediately instead of
    only at next login. Returns True when the session is valid.
    """

    user_id = session.get("user_id")

    if user_id is None:
        return False

    with get_db() as db:
        user = db.execute(
            "SELECT role, is_active FROM users WHERE id = ?",
            (user_id,)
        ).fetchone()

    if user is None or not user["is_active"]:
        session.clear()
        return False

    session["user_role"] = user["role"]
    return True


def validate_password(password):
    """Return an error message, or None when the password is acceptable."""

    if len(password or "") < 8:
        return "Password must contain at least 8 characters."

    if not any(char.isalpha() for char in password):
        return "Password must contain at least one letter."

    if not any(char.isdigit() for char in password):
        return "Password must contain at least one number."

    return None


def _hash_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


def login_required(view_function):
    """Allow access only to logged-in users."""

    @wraps(view_function)
    def wrapped_view(*args, **kwargs):

        had_session = "user_id" in session

        if not _refresh_session_user():
            if had_session:
                flash("Your session is no longer valid. Please log in again.", "warning")
            else:
                flash("Please log in to continue.", "warning")
            return redirect(url_for("auth.login"))

        return view_function(*args, **kwargs)

    return wrapped_view


def role_required(*allowed_roles):
    """Allow access only to users with specified roles."""

    def decorator(view_function):

        @wraps(view_function)
        def wrapped_view(*args, **kwargs):

            had_session = "user_id" in session

            if not _refresh_session_user():
                if had_session:
                    flash("Your session is no longer valid. Please log in again.", "warning")
                else:
                    flash("Please log in first.", "warning")
                return redirect(url_for("auth.login"))

            if session.get("user_role") not in allowed_roles:
                flash("You are not authorized to access this page.", "danger")
                return redirect(url_for("resident.dashboard"))

            return view_function(*args, **kwargs)

        return wrapped_view

    return decorator


@auth_bp.route("/register", methods=["GET", "POST"])
def register():

    if request.method == "POST":

        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        phone = request.form.get("phone", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get(
            "confirm_password", ""
        )

        # Validate required fields
        if not name or not email or not password:
            flash("Please fill in all required fields.", "danger")
            return render_template("register.html")

        if len(name) > 100:
            flash("Name must not exceed 100 characters.", "danger")
            return render_template("register.html")

        if len(email) > 254 or "@" not in email:
            flash("Please enter a valid email address.", "danger")
            return render_template("register.html")

        password_error = validate_password(password)
        if password_error:
            flash(password_error, "danger")
            return render_template("register.html")

        if password != confirm_password:
            flash("Passwords do not match.", "danger")
            return render_template("register.html")

        if len(phone) > 20:
            flash("Phone number is too long.", "danger")
            return render_template("register.html")

        password_hash = generate_password_hash(password)

        try:
            with get_db() as db:

                db.execute(
                    """
                    INSERT INTO users
                    (name, email, password_hash, phone, role)
                    VALUES (?, ?, ?, ?, 'resident')
                    """,
                    (name, email, password_hash, phone)
                )

            flash(
                "Registration successful. You can now log in.",
                "success"
            )

            return redirect(url_for("auth.login"))

        except Exception as error:

            # Handle duplicate email separately.
            if "UNIQUE constraint failed: users.email" in str(error):
                flash(
                    "This email address is already registered.",
                    "danger"
                )
                return render_template("register.html")

            raise

    return render_template("register.html")

@auth_bp.route("/login", methods=["GET", "POST"])
def login():

    if request.method == "POST":

        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        ip_address = request.remote_addr or "unknown"

        # Per-IP rate limit: stop credential stuffing across accounts.
        # The window is computed by SQLite so it matches the UTC
        # timestamps CURRENT_TIMESTAMP writes into audit_logs.
        with get_db() as db:
            ip_failures = db.execute(
                """
                SELECT COUNT(*) AS c FROM audit_logs
                WHERE action = 'Failed Login'
                AND created_at >= datetime('now', '-15 minutes')
                AND details LIKE ?
                """,
                (f"%from {ip_address}%",),
            ).fetchone()["c"]

        if ip_failures >= 20:
            flash(
                "Too many failed login attempts. Try again later.",
                "danger"
            )
            return render_template("login.html")

        # Check whether the account is temporarily locked.
        with get_db() as db:
            attempt = db.execute(
                """
                SELECT locked_until
                FROM login_attempts
                WHERE email = ?
                """,
                (email,)
            ).fetchone()

        if attempt and attempt["locked_until"]:

            lock_time = datetime.fromisoformat(
                attempt["locked_until"]
            )

            if datetime.now() < lock_time:
                remaining = lock_time - datetime.now()

                flash(
                    f"Account temporarily locked. Try again in "
                    f"{int(remaining.total_seconds() // 60) + 1} minutes.",
                    "danger"
                )

                return render_template("login.html")
        if not email or not password:
            flash("Enter both email and password.", "danger")
            return render_template("login.html")

        with get_db() as db:

            user = db.execute(
                """
               SELECT id, name, email, password_hash, role, is_active
FROM users
WHERE email = ?
                """,
                (email,)
            ).fetchone()

        # Record failed login attempts. The deactivated-account message
        # is only shown after the password checks out, so account
        # status is not leaked to unauthenticated password guesses.
        if user is None or not check_password_hash(
            user["password_hash"], password
        ):
            # Update failed login attempt count.
            with get_db() as db:

                record = db.execute(
                    """
                    SELECT failed_attempts, locked_until
                    FROM login_attempts
                    WHERE email = ?
                    """,
                    (email,)
                ).fetchone()

                failed_count = (
                    record["failed_attempts"] if record else 0
                )

                # Reset the counter if the previous lock expired.
                if record and record["locked_until"]:
                    previous_lock = datetime.fromisoformat(
                        record["locked_until"]
                    )

                    if datetime.now() >= previous_lock:
                        failed_count = 0

                failed_count += 1

                locked_until = None

                # Lock the account after 5 failed attempts.
                if failed_count >= 5:
                    locked_until = (
                        datetime.now() + timedelta(minutes=15)
                    ).isoformat()

                db.execute(
                    """
                    INSERT INTO login_attempts (
                        email,
                        failed_attempts,
                        locked_until,
                        updated_at
                    )
                    VALUES (?, ?, ?, CURRENT_TIMESTAMP)
                    ON CONFLICT(email) DO UPDATE SET
                        failed_attempts = excluded.failed_attempts,
                        locked_until = excluded.locked_until,
                        updated_at = CURRENT_TIMESTAMP
                    """,
                    (
                        email,
                        failed_count,
                        locked_until
                    )
                )
                
            log_action(
                user_id=user["id"] if user else None,
                action="Failed Login",
                target_type="User",
                target_id=email,
                details=f"Failed login attempt from {ip_address}."
            )

            flash("Invalid email or password.", "danger")
            return render_template("login.html")

        if not user["is_active"]:
            flash("Your account has been deactivated.", "danger")
            return render_template("login.html")

        # Clear old session data.
        session.clear()

        # Store authenticated user details.
        session["user_id"] = user["id"]
        session["user_name"] = user["name"]
        session["user_email"] = user["email"]
        session["user_role"] = user["role"]
                # Reset failed login attempts after successful login.
        with get_db() as db:
            db.execute(
                """
                DELETE FROM login_attempts
                WHERE email = ?
                """,
                (email,)
            )
        log_action(
            user_id=user["id"],
            action="Successful Login",
            target_type="User",
            target_id=user["id"],
            details=f"User logged in with role {user['role']}."
        )
        flash(f"Welcome, {user['name']}!", "success")

        if user["role"] == "admin":
            return redirect(url_for("admin.dashboard"))

        elif user["role"] == "officer":
            return redirect(url_for("officer.dashboard"))

        else:
            return redirect(url_for("resident.dashboard"))

    # Display the login page for GET requests.
    return render_template("login.html")
@auth_bp.route("/change-password", methods=["GET", "POST"])
@login_required
def change_password():

    if request.method == "POST":

        current_password = request.form.get("current_password", "")
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        with get_db() as db:
            user = db.execute(
                "SELECT password_hash FROM users WHERE id = ?",
                (session["user_id"],)
            ).fetchone()

        if not check_password_hash(user["password_hash"], current_password):
            flash("Current password is incorrect.", "danger")
            return render_template("change_password.html")

        password_error = validate_password(new_password)
        if password_error:
            flash(password_error, "danger")
            return render_template("change_password.html")

        if new_password != confirm_password:
            flash("Passwords do not match.", "danger")
            return render_template("change_password.html")

        if check_password_hash(user["password_hash"], new_password):
            flash("New password must differ from the current password.", "danger")
            return render_template("change_password.html")

        with get_db() as db:
            db.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (generate_password_hash(new_password), session["user_id"])
            )

        log_action(
            user_id=session["user_id"],
            action="Password Changed",
            target_type="User",
            target_id=session["user_id"],
            details="User changed their password."
        )

        flash("Password changed successfully.", "success")
        return redirect(url_for("auth.change_password"))

    return render_template("change_password.html")


@auth_bp.route("/reset-password", methods=["GET", "POST"])
def reset_password_request():

    if request.method == "POST":

        email = request.form.get("email", "").strip().lower()

        with get_db() as db:
            user = db.execute(
                "SELECT id, name, is_active FROM users WHERE email = ?",
                (email,)
            ).fetchone()

        # Always respond the same way so account existence is not leaked.
        if user is not None and user["is_active"]:

            token = secrets.token_urlsafe(32)
            expires_at = (
                datetime.now() + timedelta(hours=1)
            ).isoformat()

            with get_db() as db:
                db.execute(
                    """
                    UPDATE password_reset_tokens SET used_at = CURRENT_TIMESTAMP
                    WHERE user_id = ? AND used_at IS NULL
                    """,
                    (user["id"],)
                )
                db.execute(
                    """
                    INSERT INTO password_reset_tokens
                    (user_id, token_hash, expires_at)
                    VALUES (?, ?, ?)
                    """,
                    (user["id"], _hash_token(token), expires_at)
                )

            try:
                reset_link = url_for(
                    "auth.reset_password_confirm",
                    token=token,
                    _external=True
                )
            except RuntimeError:
                reset_link = f"/reset-password/{token}"

            send_email(
                email,
                "Password reset - Community Complaint Box",
                f"Hello {user['name']},\n\n"
                "Use the following link within 1 hour to reset your password:\n"
                f"{reset_link}\n\n"
                "If you did not request this, ignore this email."
            )

            log_action(
                user_id=user["id"],
                action="Password Reset Requested",
                target_type="User",
                target_id=user["id"],
                details="Password reset link issued."
            )

        flash(
            "If an account exists for that email, a password reset link has been sent.",
            "success"
        )
        return redirect(url_for("auth.login"))

    return render_template("reset_password.html")


@auth_bp.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password_confirm(token):

    token_hash = _hash_token(token or "")

    with get_db() as db:
        row = db.execute(
            """
            SELECT user_id, expires_at, used_at
            FROM password_reset_tokens
            WHERE token_hash = ?
            """,
            (token_hash,)
        ).fetchone()

    valid = (
        row is not None
        and row["used_at"] is None
        and datetime.fromisoformat(row["expires_at"]) > datetime.now()
    )

    if not valid:
        flash(
            "This reset link is invalid or has expired. Request a new one.",
            "danger"
        )
        return redirect(url_for("auth.reset_password_request"))

    if request.method == "POST":

        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        password_error = validate_password(new_password)
        if password_error:
            flash(password_error, "danger")
            return render_template("reset_password_confirm.html")

        if new_password != confirm_password:
            flash("Passwords do not match.", "danger")
            return render_template("reset_password_confirm.html")

        with get_db() as db:
            db.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (generate_password_hash(new_password), row["user_id"])
            )
            db.execute(
                """
                UPDATE password_reset_tokens
                SET used_at = CURRENT_TIMESTAMP
                WHERE token_hash = ?
                """,
                (token_hash,)
            )
            user_email = db.execute(
                "SELECT email FROM users WHERE id = ?",
                (row["user_id"],)
            ).fetchone()["email"]
            db.execute(
                "DELETE FROM login_attempts WHERE email = ?",
                (user_email,)
            )

        log_action(
            user_id=row["user_id"],
            action="Password Reset",
            target_type="User",
            target_id=row["user_id"],
            details="Password reset via email link."
        )

        session.clear()
        flash("Password reset successful. Please log in.", "success")
        return redirect(url_for("auth.login"))

    return render_template("reset_password_confirm.html")


@auth_bp.route("/logout")
@login_required
def logout():

    user_id = session.get("user_id")
    user_name = session.get("user_name")

    # Record logout event.
    log_action(
        user_id=user_id,
        action="Logout",
        target_type="User",
        target_id=user_id,
        details=f"{user_name} logged out."
    )

    session.clear()

    flash("You have been logged out.", "success")

    return redirect(url_for("auth.login"))