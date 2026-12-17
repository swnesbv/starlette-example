import smtplib
import ssl
from email.message import EmailMessage

from starlette.concurrency import run_in_threadpool

from db_config.settings import settings


def _send(text: str, to: str) -> None:
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = settings.FROM, to, "Subscription"
    msg.set_content(text)
    with smtplib.SMTP("smtp.gmail.com", 587, timeout=15) as server:
        server.starttls(context=ssl.create_default_context())
        server.login(settings.FROM, settings.MAIL_PASSWORD)
        server.send_message(msg)


async def verify_mail(text, to) -> None:
    # smtplib блокирующий: выносим из event loop.
    await run_in_threadpool(_send, str(text), to)
