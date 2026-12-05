"""Plain transactional JM mail through the existing Resend account."""
from __future__ import annotations

import os

import httpx
from dakshineshwari_common.egress import no_egress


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
