"""Sending email. ``smtp`` for real, ``file`` writes to var/outbox (never logged), ``memory`` keeps messages for tests."""
from __future__ import annotations

import smtplib
import time
from email.message import EmailMessage
from pathlib import Path

from app.config import Settings


class MailError(Exception):
    pass


class Mailer:
    def __init__(self, s: Settings):
        self.s = s
        self.outbox: list[dict] = []  # memory backend

    def send(self, to: list[str], subject: str, text: str, html: str = "", reply_to: str = "") -> None:
        s = self.s
        if s.email_backend == "smtp":
            if not (s.smtp_host and s.smtp_from):
                raise MailError("Email is not configured on the service.")
            msg = EmailMessage()
            msg["From"], msg["To"], msg["Subject"] = s.smtp_from, ", ".join(to), subject
            if reply_to:
                msg["Reply-To"] = reply_to
            msg.set_content(text)
            if html:
                msg.add_alternative(html, subtype="html")
            try:
                with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=20) as c:
                    if s.smtp_use_tls:
                        c.starttls()
                    if s.smtp_user:
                        c.login(s.smtp_user, s.smtp_password)
                    c.send_message(msg)
            except (smtplib.SMTPException, OSError) as exc:
                raise MailError("The mail server did not accept the message.") from exc
            return
        if s.email_backend == "memory":
            self.outbox.append({"to": to, "subject": subject, "text": text, "html": html, "reply_to": reply_to})
            return
        out = Path("var/outbox")
        out.mkdir(parents=True, exist_ok=True)
        (out / f"{int(time.time() * 1000)}.txt").write_text(f"To: {', '.join(to)}\nSubject: {subject}\n\n{text}\n", encoding="utf-8")
