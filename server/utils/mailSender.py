import os
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from dotenv import load_dotenv

load_dotenv()


def send_mail_sync(email, title, body):
    """Send an HTML email synchronously via SMTP."""
    try:
        mail_host = os.environ.get("MAIL_HOST")
        mail_port = int(os.environ.get("MAIL_PORT", 587))
        mail_user = os.environ.get("MAIL_USER")
        mail_pass = os.environ.get("MAIL_PASS")

        msg = MIMEMultipart("alternative")
        msg["Subject"] = title
        msg["From"] = mail_user or "Confetti"
        msg["To"] = email

        html_part = MIMEText(body, "html")
        msg.attach(html_part)

        server = smtplib.SMTP(host=mail_host, port=mail_port)
        server.starttls()
        if mail_user and mail_pass:
            server.login(mail_user, mail_pass)

        info = server.sendmail(
            from_addr=mail_user or "Confetti",
            to_addrs=[email],
            msg=msg.as_string(),
        )
        server.quit()
        return info

    except Exception as err:
        print(str(err))
        raise err


async def send_mail(email, title, body):
    return send_mail_sync(email, title, body)
