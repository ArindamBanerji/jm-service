"""Plain transactional JM mail through the existing Resend account."""
from __future__ import annotations

import os
import logging
import smtplib
import ssl
from email.message import EmailMessage
from html import escape
from urllib.parse import unquote, urlsplit

import httpx
from dakshineshwari_common.egress import no_egress


def send_welcome(email: str, api_key_masked: str, tenant_id: str) -> None:
    """Deliver a multipart welcome message after the registration transaction."""
    links = {
        "Quickstart": "https://dlj.dakshineshwari.net/jm/docs/quickstart",
        "Product UI": "https://dlj.dakshineshwari.net/jm/brain/",
        "Terms": "https://rgi.dakshineshwari.net/terms",
        "Privacy": "https://rgi.dakshineshwari.net/privacy",
    }
    body = f"Welcome to Judgment Memory!\nTenant {tenant_id}\nAPI key {api_key_masked}\n"
    message = EmailMessage()
    message["Subject"] = "Welcome to Judgment Memory"
    message["To"] = email
    message["From"] = os.getenv("JM_SMTP_FROM", "jm@dakshineshwari.net")
    plain = body + "\n".join(f"{label}: {url}" for label, url in links.items())
    message.set_content(plain)
    message.add_alternative("<pre>" + escape(body) + "</pre>" + "".join(
        f'<p><a href="{url}">{label}</a></p>' for label, url in links.items()), subtype="html")
    configured = os.getenv("JM_SMTP_URL")
    if not configured:
        logging.getLogger(__name__).info("%s", plain)
        return
    if no_egress():
        return
    server = urlsplit(configured)
    if server.scheme not in {"smtp", "smtps"} or not server.hostname:
        raise ValueError("Invalid JM_SMTP_URL")
    context = ssl.create_default_context()
    smtp = (smtplib.SMTP_SSL(server.hostname, server.port or 465, timeout=10, context=context)
            if server.scheme == "smtps" else smtplib.SMTP(server.hostname, server.port or 587, timeout=10))
    with smtp:
        if server.scheme == "smtp":
            smtp.starttls(context=context)
        if server.username:
            smtp.login(unquote(server.username), unquote(server.password or ""))
        smtp.send_message(message)


async def send_email(recipient: str, subject: str, body: str) -> bool:
    key = os.environ.get("RESEND_API_KEY", "")
    if not key or no_egress():
        return False
    try:
        async with httpx.AsyncClient(trust_env=False, timeout=10.0) as client:
            response = await client.post("https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {key}"},
                json={"from": os.environ.get("JM_RESEND_FROM", "jm-service <label@dakshineshwari.net>"),
                      "to": [recipient], "subject": subject, "text": body})
        return response.status_code in (200, 201)
    except httpx.HTTPError:
        return False


async def send_registration_key(recipient: str, key: str) -> bool:
    return await send_email(recipient, "Your jm-service API key",
        "Your jm-service API key:\n\n" + key +
        "\n\nCopy and store this key securely. It will not be shown again.")


async def send_recovery_token(recipient: str, token: str) -> bool:
    return await send_email(recipient, "Reset your jm-service API key",
        "Enter this one-time recovery token within 15 minutes:\n\n" + token +
        "\n\nIf you did not request a reset, ignore this message. Your existing key remains active.")
