import logging
import os
import smtplib
from email.message import EmailMessage

logger = logging.getLogger("abc_seafoods.services.email")


def send_password_reset_email(to_email: str, reset_token: str, user_name: str = "") -> bool:
    """
    Send password reset instructions to the requested email.
    If SMTP environment variables are configured, sends real email.
    Otherwise, logs the reset token securely for development use.
    """
    smtp_host = os.getenv("SMTP_HOST")
    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_user = os.getenv("SMTP_USER")
    smtp_pass = os.getenv("SMTP_PASSWORD")
    smtp_from = os.getenv("SMTP_FROM", smtp_user or "no-reply@aquafoods.com")
    smtp_use_tls = os.getenv("SMTP_USE_TLS", "true").lower() in {"true", "1", "yes"}

    frontend_url = os.getenv("FRONTEND_URL", "http://localhost:5173")
    reset_link = f"{frontend_url}/reset-password?token={reset_token}"

    subject = "Password Reset Request - AquaFoods"
    display_name = user_name or "Valued Team Member"
    body_text = f"""Hello {display_name},

We received a request to reset your password for your AquaFoods operations account.

Click the link below or paste it into your browser to reset your password:
{reset_link}

This reset link is valid for 1 hour and can only be used once.

If you did not request this password reset, please ignore this email. Your account remains secure.

Sincerely,
AquaFoods Operations Team
"""

    if smtp_host and smtp_user and smtp_pass:
        try:
            msg = EmailMessage()
            msg["Subject"] = subject
            msg["From"] = smtp_from
            msg["To"] = to_email
            msg.set_content(body_text)

            with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as server:
                if smtp_use_tls:
                    server.starttls()
                server.login(smtp_user, smtp_pass)
                server.send_message(msg)

            logger.info("Password reset email sent successfully to %s", to_email)
            return True
        except Exception as err:
            logger.error("Failed to send password reset email via SMTP: %s", err)
            # In development fallback, also print to logger
            logger.info("[DEV FALLBACK] Reset Link for %s: %s", to_email, reset_link)
            return False
    else:
        # Dev fallback: Log cleanly without failing
        logger.info(
            "[DEV MODE] SMTP not configured. Generated password reset link for %s:\n%s",
            to_email,
            reset_link,
        )
        return True
