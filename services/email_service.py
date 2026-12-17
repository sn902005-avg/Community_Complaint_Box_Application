import smtplib

from email.message import EmailMessage
from flask import current_app


def send_email(to_email, subject, body):

    try:

        mail_username = current_app.config.get("MAIL_USERNAME")
        mail_password = current_app.config.get("MAIL_PASSWORD")

        if not mail_username or not mail_password:
            print("Email credentials are not configured.")
            return False

        # Create the email message.
        message = EmailMessage()

        message["Subject"] = subject
        message["From"] = current_app.config["MAIL_DEFAULT_SENDER"]
        message["To"] = to_email

        message.set_content(body)

        # Connect to Gmail SMTP server.
        with smtplib.SMTP(
            current_app.config["MAIL_SERVER"],
            current_app.config["MAIL_PORT"],
            timeout=10
        ) as server:

            server.starttls()

            server.login(
                mail_username,
                mail_password
            )

            server.send_message(message)

        print(f"Email sent successfully to {to_email}")

        return True

    except Exception as e:

        print("Email sending failed:", e)

        return False