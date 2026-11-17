#!/usr/bin/env python3
"""Send a research notice (subject as argv[1], body on stdin) through the alert channels in deploy/.env.

Uses the same settings as the research alert service: RESEARCH_ALERT_SMTP_* /
RESEARCH_ALERT_EMAIL_FROM / RESEARCH_ALERT_EMAIL_TO for email and
RESEARCH_ALERT_WEBHOOK_URL / RESEARCH_ALERT_WEBHOOK_FORMAT for a webhook.
Exits non-zero if no channel is configured or any configured channel fails.
"""

from __future__ import annotations

import json
import os
import smtplib
import ssl
import sys
import urllib.request
from email.message import EmailMessage
from pathlib import Path


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip().strip('"')
    return values


def main() -> int:
    subject = sys.argv[1]
    body = sys.stdin.read()
    env_file = Path(os.environ.get("GREEN_AQI_ENV_FILE", Path(__file__).resolve().parent.parent / ".env"))
    env = read_env(env_file)
    sent, failed = [], []

    if env.get("RESEARCH_ALERT_SMTP_HOST") and env.get("RESEARCH_ALERT_EMAIL_TO"):
        try:
            message = EmailMessage()
            message["Subject"] = subject
            message["From"] = env.get("RESEARCH_ALERT_EMAIL_FROM") or env.get("RESEARCH_ALERT_SMTP_USER", "")
            message["To"] = env["RESEARCH_ALERT_EMAIL_TO"]
            message.set_content(body)
            port = int(env.get("RESEARCH_ALERT_SMTP_PORT") or 587)
            context = ssl.create_default_context()
            if env.get("RESEARCH_ALERT_SMTP_SECURE", "").lower() == "true":
                server = smtplib.SMTP_SSL(env["RESEARCH_ALERT_SMTP_HOST"], port, timeout=20, context=context)
            else:
                server = smtplib.SMTP(env["RESEARCH_ALERT_SMTP_HOST"], port, timeout=20)
                server.starttls(context=context)
            with server:
                if env.get("RESEARCH_ALERT_SMTP_USER"):
                    server.login(env["RESEARCH_ALERT_SMTP_USER"], env.get("RESEARCH_ALERT_SMTP_PASSWORD", ""))
                server.send_message(message)
            sent.append("email")
        except Exception as error:
            failed.append(f"email: {type(error).__name__}: {error}")

    if env.get("RESEARCH_ALERT_WEBHOOK_URL"):
        text = f"{subject}\n\n{body}"
        fmt = env.get("RESEARCH_ALERT_WEBHOOK_FORMAT") or "generic"
        payload = {"text": text} if fmt == "slack" else {"content": text[:1900]} if fmt == "discord" else {
            "source": "green-aqi-research", "subject": subject, "message": body}
        try:
            request = urllib.request.Request(env["RESEARCH_ALERT_WEBHOOK_URL"], data=json.dumps(payload).encode(),
                                             headers={"Content-Type": "application/json"}, method="POST")
            urllib.request.urlopen(request, timeout=15).close()
            sent.append("webhook")
        except Exception as error:
            failed.append(f"webhook: {type(error).__name__}")

    print(f"research_mail: sent={sent or 'none'} failed={failed or 'none'}", file=sys.stderr)
    return 1 if failed or not sent else 0


if __name__ == "__main__":
    raise SystemExit(main())
