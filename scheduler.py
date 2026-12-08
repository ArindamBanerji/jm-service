"""Hourly trial notifications and cancelled-tenant cleanup."""
from __future__ import annotations

import asyncio
import logging
import random
from email.utils import parsedate_to_datetime
import hashlib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from time import time
from uuid import UUID, uuid4

import httpx
from dakshineshwari_common.egress import no_egress
from fastapi import HTTPException
from sqlalchemy import case, and_, delete, exists, func, or_, select, text, update

from db.connection import AsyncSessionLocal, sanitize_database_error
from db.entitlement import effective_state, entitlement_decision
from db.models import (ApiKey, CheckoutIntent, LifecycleNotice, ProjectBillingOwner,
                       ProviderRepairQuarantine, TransitionLog, WebhookAttempt, WebhookDelivery,
                       WebhookEndpoint, WebhookEvent)
from db.webhook_store import prune_history
from db.tenant_lock import lock_tenant
from db.tenant_erasure import erase_project_data, record_terminal_cancellation
from email_service import send_email, trial_expired_email, trial_expiring_email
from webhook_security import DestinationResolutionError, decrypt_secret, matches_project, signature, validate_public_https

logger = logging.getLogger("dlj.scheduler")
TRIAL_DAYS = 14
RETENTION_DAYS = 30
WEBHOOK_LEASE_SECONDS = 30
WEBHOOK_SEND_LIMIT = 4
WEBHOOK_ENDPOINT_INTERVAL = timedelta(milliseconds=500)
WEBHOOK_ENDPOINT_BURST = 4
WEBHOOK_RETRY_SECONDS = (10, 60, 300)


@dataclass(frozen=True)
class ClaimedDelivery:
    delivery_id: UUID
    endpoint_id: UUID
    event_id: UUID
    lease_token: UUID


@dataclass(frozen=True)
class DeliveryResult:
    http_status: int | None
    error_class: str | None
    retry_after: float = 0

    @property
    def delivered(self) -> bool:
        return self.http_status is not None and 200 <= self.http_status < 300

    @property
    def retryable(self) -> bool:
        if self.http_status is not None:
            return self.http_status in (408, 429) or self.http_status >= 500
        return self.error_class in {"timeout", "network_error", "dns_error"}


async def _claim_webhook_deliveries(limit: int = WEBHOOK_SEND_LIMIT) -> list[ClaimedDelivery]:
    """Atomically lease at most one due delivery per endpoint."""
    now = datetime.now(timezone.utc)
    lease_until = now + timedelta(seconds=WEBHOOK_LEASE_SECONDS)
    claimed: list[ClaimedDelivery] = []
    async with AsyncSessionLocal.begin() as session:
        if session.bind is not None and session.bind.dialect.name == "postgresql":
            await session.execute(text(
                "SELECT pg_advisory_xact_lock(hashtext('dlj-webhook-delivery-claim'))"))
        else:
            # Take the writer reservation before reading either lease.
            await session.execute(text("BEGIN IMMEDIATE"))
        # Endpoint leases fence actual network sends even when rotation has
        # already cancelled the corresponding delivery row.
        active_leases = await session.scalar(select(func.count()).select_from(WebhookEndpoint).where(
            WebhookEndpoint.lease_until >= now))
        available = min(limit, max(0, WEBHOOK_SEND_LIMIT - int(active_leases or 0)))
        if available == 0:
            return []
        # Only the first open item can run. A retry delays its own endpoint.
        head = select(WebhookDelivery).where(
            WebhookDelivery.endpoint_id == WebhookEndpoint.id,
            WebhookDelivery.destination_version == WebhookEndpoint.destination_version,
            WebhookDelivery.state.in_(("pending", "leased")),
        ).order_by(WebhookDelivery.created_at, WebhookDelivery.id).limit(1).correlate(WebhookEndpoint)
        due_time = head.with_only_columns(case(
            (WebhookDelivery.state == "leased", WebhookDelivery.lease_until),
            else_=func.coalesce(WebhookDelivery.next_attempt_at, WebhookDelivery.created_at),
        )).scalar_subquery()
        endpoint_query = select(WebhookEndpoint.id).where(
            WebhookEndpoint.active.is_(True), due_time <= now,
            or_(WebhookEndpoint.rate_cursor_at.is_(None), WebhookEndpoint.rate_cursor_at <=
                now + (WEBHOOK_ENDPOINT_BURST - 1) * WEBHOOK_ENDPOINT_INTERVAL),
            or_(WebhookEndpoint.lease_until.is_(None), WebhookEndpoint.lease_until < now),
            or_(WebhookEndpoint.cooldown_until.is_(None), WebhookEndpoint.cooldown_until <= now)
        ).order_by(func.coalesce(WebhookEndpoint.last_served_at, WebhookEndpoint.created_at),
                   WebhookEndpoint.id).limit(available)
        if session.bind is not None and session.bind.dialect.name == "postgresql":
            endpoint_query = endpoint_query.with_for_update(skip_locked=True)
        endpoint_ids = (await session.scalars(endpoint_query)).all()
        for endpoint_id in endpoint_ids:
            if len(claimed) >= available:
                break
            token = uuid4()
            locked = await session.execute(update(WebhookEndpoint).where(
                WebhookEndpoint.id == endpoint_id,
                WebhookEndpoint.active.is_(True),
                or_(WebhookEndpoint.lease_until.is_(None), WebhookEndpoint.lease_until < now),
            ).values(lease_token=token, lease_until=lease_until, last_served_at=now))
            if getattr(locked, "rowcount", 0) != 1:
                continue
            endpoint = await session.get(WebhookEndpoint, endpoint_id)
            if endpoint is None:
                continue
            delivery = await session.scalar(select(WebhookDelivery).where(
                WebhookDelivery.endpoint_id == endpoint_id,
                WebhookDelivery.destination_version == endpoint.destination_version,
                WebhookDelivery.state.in_(("pending", "leased"))
            ).order_by(WebhookDelivery.created_at, WebhookDelivery.id).limit(1))
            if delivery is None:
                endpoint.lease_token = None
                endpoint.lease_until = None
                continue
            previous_token = delivery.lease_token
            previous_state = delivery.state
            previous_until = delivery.lease_until
            claimed_row = await session.execute(update(WebhookDelivery).where(
                WebhookDelivery.id == delivery.id,
                WebhookDelivery.state == previous_state,
                WebhookDelivery.lease_token.is_(previous_token) if previous_token is None
                else WebhookDelivery.lease_token == previous_token,
                WebhookDelivery.lease_until.is_(previous_until) if previous_until is None
                else WebhookDelivery.lease_until == previous_until,
            ).values(state="leased", lease_token=token, lease_until=lease_until))
            if getattr(claimed_row, "rowcount", 0) != 1:
                endpoint.lease_token = None
                endpoint.lease_until = None
                continue
            # Charge a shared endpoint token in the same transaction as the lease.
            cursor = endpoint.rate_cursor_at
            base = max(now, cursor.replace(tzinfo=timezone.utc)) if cursor is not None else now
            endpoint.rate_cursor_at = base + WEBHOOK_ENDPOINT_INTERVAL
            claimed.append(ClaimedDelivery(delivery.id, endpoint_id, delivery.event_id, token))
    return claimed


def _retry_after(header: str | None, now: datetime) -> float:
    if not header:
        return 0
    try:
        seconds = float(int(header)) if header.isascii() and header.isdecimal() else (
            parsedate_to_datetime(header) - now).total_seconds()
    except (TypeError, ValueError, OverflowError):
        return 0
    return min(3600.0, max(0.0, seconds))


async def _send_webhook(url: str, ciphertext: bytes, canonical_body: str, key_version: int) -> DeliveryResult:
    """Send exact stored bytes with a signature; never expose response content."""
    try:
        async with asyncio.timeout(10):
            address = await validate_public_https(url)
            target = httpx.URL(url)
            timestamp = str(int(time()))
            digest = signature(decrypt_secret(ciphertext), timestamp, canonical_body)
            headers = {
                "Host": target.netloc.decode("ascii"),
                "Paddle-Signature": f"ts={timestamp};h1={digest}",
                "X-Webhook-Key-Version": str(key_version),
                "Content-Type": "application/json",
            }
            async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=10) as client:
                async with client.stream(
                    "POST", target.copy_with(host=address), headers=headers,
                    content=canonical_body.encode("utf-8"),
                    extensions={"sni_hostname": target.raw_host.decode("ascii")},
                ) as response:
                    status = response.status_code
                    delay = (_retry_after(response.headers.get("Retry-After"), datetime.now(timezone.utc))
                             if status in (429, 503) else 0)
            return DeliveryResult(status, None if 200 <= status < 300 else "http_error", delay)
    except DestinationResolutionError:
        return DeliveryResult(None, "dns_error")
    except HTTPException as exc:
        return DeliveryResult(None, "signing_unavailable" if exc.status_code == 503 else "unsafe_destination")
    except (TimeoutError, httpx.TimeoutException):
        return DeliveryResult(None, "timeout")
    except httpx.HTTPError:
        return DeliveryResult(None, "network_error")
    except Exception:
        return DeliveryResult(None, "delivery_error")


async def _deliver_claim(claim: ClaimedDelivery) -> None:
    """Record one durable attempt and finalize only the lease this worker owns."""
    started = datetime.now(timezone.utc)
    async with AsyncSessionLocal.begin() as session:
        endpoint = await session.get(WebhookEndpoint, claim.endpoint_id, with_for_update=True)
        delivery = await session.scalar(select(WebhookDelivery).where(
            WebhookDelivery.id == claim.delivery_id,
            WebhookDelivery.state == "leased",
            WebhookDelivery.lease_token == claim.lease_token).with_for_update())
        if delivery is None or endpoint is None:
            if endpoint is not None and endpoint.lease_token == claim.lease_token:
                endpoint.lease_token = None
                endpoint.lease_until = None
            return
        if (not endpoint.active or endpoint.destination_version != delivery.destination_version
                or endpoint.lease_token != claim.lease_token):
            delivery.state = "cancelled"
            delivery.terminal_at = started
            delivery.lease_token = None
            delivery.lease_until = None
            if endpoint.lease_token == claim.lease_token:
                endpoint.lease_token = None
                endpoint.lease_until = None
            return
        # A delayed worker must claim again once its fence has expired.
        now = datetime.now(timezone.utc)
        if endpoint.lease_until is None or endpoint.lease_until.replace(tzinfo=timezone.utc) <= now:
            return
        endpoint.lease_until = delivery.lease_until = now + timedelta(seconds=WEBHOOK_LEASE_SECONDS)
        event = await session.get(WebhookEvent, delivery.event_id)
        if event is None:
            delivery.state = "dead"
            delivery.terminal_at = started
            delivery.next_attempt_at = None
            delivery.error_class = "event_missing"
            delivery.lease_token = None
            delivery.lease_until = None
            endpoint.lease_token = None
            endpoint.lease_until = None
            return
        prior_attempt = await session.scalar(select(func.max(WebhookAttempt.attempt_no)).where(
            WebhookAttempt.delivery_id == delivery.id))
        attempt_no = max(delivery.attempts, int(prior_attempt or 0)) + 1
        if attempt_no > 4:
            delivery.state = "dead"
            delivery.terminal_at = started
            delivery.next_attempt_at = None
            delivery.error_class = "attempt_limit"
            delivery.attempts = 4
            delivery.lease_token = endpoint.lease_token = None
            delivery.lease_until = endpoint.lease_until = None
            last = await session.get(WebhookAttempt, (delivery.id, 4))
            if last is not None and last.finished_at is None:
                last.finished_at = started
                last.outcome = "lease_expired"
            return
        endpoint.latest_delivery_id = delivery.id
        session.add(WebhookAttempt(
            delivery_id=delivery.id, attempt_no=attempt_no, started_at=started,
            key_version=endpoint.key_version))
        url = endpoint.url
        ciphertext = endpoint.secret_ciphertext
        canonical_body = event.canonical_body
        key_version = endpoint.key_version
        project_id = endpoint.project_id
    if matches_project(ciphertext, project_id):
        result = await _send_webhook(url, ciphertext, canonical_body, key_version)
    else:
        result = DeliveryResult(None, "signing_unavailable")
    finished = datetime.now(timezone.utc)
    async with AsyncSessionLocal.begin() as session:
        endpoint = await session.get(WebhookEndpoint, claim.endpoint_id, with_for_update=True)
        delivery = await session.scalar(select(WebhookDelivery).where(
            WebhookDelivery.id == claim.delivery_id).with_for_update())
        attempt = await session.get(WebhookAttempt, (claim.delivery_id, attempt_no))
        if attempt is not None:
            attempt.finished_at = finished
            attempt.outcome = "delivered" if result.delivered else result.error_class
            attempt.http_status = result.http_status
        if delivery is not None and delivery.state == "leased" and delivery.lease_token == claim.lease_token:
            delivery.attempts = attempt_no
            delivery.last_status = result.http_status
            delivery.error_class = result.error_class
            delivery.lease_token = None
            delivery.lease_until = None
            if result.error_class == "signing_unavailable":
                # No HTTP request was sent. A deployment key outage consumes no receiver attempt.
                if attempt is not None:
                    await session.delete(attempt)
                delivery.attempts = attempt_no - 1
                delivery.state = "pending"
                delivery.next_attempt_at = finished + timedelta(seconds=60)
            elif result.delivered:
                delivery.terminal_at = finished
                delivery.state = "delivered"
                delivery.delivered_at = finished
                delivery.next_attempt_at = None
            elif attempt_no >= 4 or not result.retryable:
                delivery.state = "dead"
                delivery.terminal_at = finished
                delivery.next_attempt_at = None
            else:
                delivery.state = "pending"
                base = WEBHOOK_RETRY_SECONDS[attempt_no - 1]
                delay = max(result.retry_after, base) + random.uniform(0, base * .2)
                delivery.next_attempt_at = finished + timedelta(seconds=min(3600, delay))
            if endpoint is not None and endpoint.lease_token == claim.lease_token:
                endpoint.cooldown_until = delivery.next_attempt_at
                if delivery.state == "dead":
                    delay = max(result.retry_after, WEBHOOK_RETRY_SECONDS[-1])
                    endpoint.cooldown_until = finished + timedelta(seconds=delay)
        if endpoint is not None and endpoint.lease_token == claim.lease_token:
            endpoint.lease_token = None
            endpoint.lease_until = None
    logger.info(
        "Webhook delivery event=%s endpoint=%s attempt=%d status=%s error=%s finished_at=%s",
        claim.event_id, claim.endpoint_id, attempt_no, result.http_status,
        result.error_class, finished.isoformat())


async def dispatch_webhooks_once() -> int:
    """Claim and concurrently deliver one bounded batch."""
    if no_egress():
        return 0
    claims = await _claim_webhook_deliveries()
    if claims:
        await asyncio.gather(*(_deliver_claim(claim) for claim in claims))
    return len(claims)


async def expire_trial_keys() -> int:
    """Record clock-driven trial expiry under the tenant billing lock."""
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=TRIAL_DAYS)
    async with AsyncSessionLocal() as session:
        candidates = (await session.execute(select(ApiKey.id, ApiKey.tenant_id).where(
            ApiKey.is_active.is_(True), ApiKey.subscription_state == "trial",
            ApiKey.created_at < cutoff))).all()
    expired = 0
    for key_id, tenant_id in candidates:
        async with AsyncSessionLocal.begin() as session:
            await lock_tenant(session, tenant_id)
            record = await session.get(ApiKey, key_id, with_for_update=True)
            if record is None or not record.is_active or record.subscription_state != "trial":
                continue
            created = record.created_at
            created = created.replace(tzinfo=timezone.utc) if created.tzinfo is None else created
            if created + timedelta(days=TRIAL_DAYS) > now:
                continue
            record.subscription_state = "trial_expired"
            record.state_version += 1
            session.add(TransitionLog(
                event_id=f"trial-expired:{record.id}", key_id=record.id,
                subscription_id=None, source="scheduler", occurred_at=now,
                old_state="trial", new_state="trial_expired", disposition="applied",
                reason_code="trial_period_elapsed",
                key_version=record.state_version))
            await session.flush()
            session.add(LifecycleNotice(event_id=f"trial-expired:{record.id}",
                                        kind="entitlement_changed"))
            expired += 1
    return expired


async def send_trial_expiry_emails() -> int:
    """Send each trial notice once when an address is available."""
    if no_egress():
        return 0
    sent = 0
    now = datetime.now(timezone.utc)
    created_day = (now - timedelta(days=TRIAL_DAYS - 2)).replace(hour=0, minute=0, second=0, microsecond=0)
    expiry = now - timedelta(days=TRIAL_DAYS)
    eligible = (ApiKey.tier == "trial", ApiKey.is_active.is_(True), ApiKey.contact_email.is_not(None),
                or_(ApiKey.subscription_state.is_(None), ApiKey.subscription_state.in_(("trial", "trial_expired"))),
                or_(ApiKey.trial_notice_until.is_(None), ApiKey.trial_notice_until <= now),
                or_(and_(ApiKey.created_at <= expiry, ApiKey.trial_expired_email_sent_at.is_(None)),
                    and_(ApiKey.created_at >= created_day, ApiKey.created_at < created_day + timedelta(days=1),
                         ApiKey.trial_expiring_email_sent_at.is_(None))))
    after: UUID | None = None
    while True:
        async with AsyncSessionLocal() as session:
            page = select(ApiKey.id).where(*eligible).order_by(ApiKey.id).limit(128)
            if after is not None:
                page = page.where(ApiKey.id > after)
            ids = (await session.scalars(page)).all()
        if not ids:
            break
        for key_id in ids:
            token = uuid4().hex
            async with AsyncSessionLocal.begin() as session:
                row = (await session.execute(update(ApiKey).where(ApiKey.id == key_id, *eligible)
                    .values(trial_notice_token=token, trial_notice_until=datetime.now(timezone.utc) + timedelta(minutes=2))
                    .returning(ApiKey.contact_email, ApiKey.created_at))).one_or_none()
            if row is None:
                continue
            expired = row.created_at.replace(tzinfo=timezone.utc) <= expiry
            kind = "expired" if expired else "expiring"
            subject, html = trial_expired_email() if expired else trial_expiring_email()
            delivered = await send_email(row.contact_email, subject, html,
                                         idempotency_key=f"dlj-trial-{key_id}-{kind}")
            if delivered:
                stamp = ApiKey.trial_expired_email_sent_at if expired else ApiKey.trial_expiring_email_sent_at
                async with AsyncSessionLocal.begin() as session:
                    completed = await session.scalar(update(ApiKey).where(ApiKey.id == key_id,
                        ApiKey.trial_notice_token == token).values({stamp: datetime.now(timezone.utc),
                        ApiKey.trial_notice_until: None, ApiKey.trial_notice_token: None}).returning(ApiKey.id))
                    sent += int(completed is not None)
        after = ids[-1]
    return sent


async def cleanup_cancelled_tenants() -> int:
    """Delete only after locking and rechecking every key for the tenant."""
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=RETENTION_DAYS)
    # Seven days for backup/PITR expiry and one day for sweeps and retries.
    live_cutoff = cutoff + timedelta(days=8)
    # A later provider status notification can restamp cancelled_at. Only a
    # transition into cancellation starts the clock for this subscription.
    started = select(func.max(TransitionLog.occurred_at)).where(
        TransitionLog.key_id == ApiKey.id,
        TransitionLog.subscription_id == ApiKey.paddle_subscription_id,
        TransitionLog.source == "paddle", TransitionLog.disposition == "applied",
        TransitionLog.new_state == "cancelled",
        TransitionLog.old_state.is_distinct_from("cancelled")).correlate(ApiKey).scalar_subquery()
    cancelled_since = func.coalesce(started, ApiKey.cancelled_at)
    cleaned = 0
    async with AsyncSessionLocal() as session:
        candidates = (await session.execute(select(ApiKey.id, ApiKey.paddle_subscription_id, ApiKey.tenant_id).where(
            ApiKey.subscription_state.is_distinct_from("cleaned_up"),
            ApiKey.cancelled_at.is_not(None), cancelled_since <= live_cutoff))).all()
    cleaned_tenants: set[str] = set()
    for candidate_id, subscription_id, tenant_id in candidates:
        if tenant_id in cleaned_tenants:
            continue
        async with AsyncSessionLocal.begin() as session:
            await lock_tenant(session, tenant_id)
            # One ordered lock acquisition covers every key in this tenant.
            rows = (await session.execute(select(ApiKey, cancelled_since).where(
                ApiKey.tenant_id == tenant_id).order_by(ApiKey.id)
                .with_for_update().execution_options(populate_existing=True))).all()
            siblings = [sibling for sibling, _ in rows]
            stamps = {sibling.id: stamp.replace(tzinfo=timezone.utc) if stamp and stamp.tzinfo is None
                      else stamp for sibling, stamp in rows}
            key = next((sibling for sibling in siblings if sibling.id == candidate_id), None)
            if key is None:
                continue
            cancelled_at = stamps[key.id]
            if (key.cancelled_at is None or cancelled_at is None or cancelled_at > live_cutoff
                    or effective_state(key, now) != "cancelled"
                    or key.paddle_subscription_id != subscription_id):
                continue
            now = datetime.now(timezone.utc)
            pending_purchase = await session.scalar(select(CheckoutIntent.id).where(
                CheckoutIntent.tenant_id == tenant_id,
                CheckoutIntent.consumed_at.is_(None), CheckoutIntent.expires_at > now).limit(1))
            repair_hold = await session.scalar(select(ProviderRepairQuarantine.key_id).where(
                ProviderRepairQuarantine.tenant_id == tenant_id).limit(1))
            if pending_purchase is not None or repair_hold is not None:
                continue
            due = []
            expired = []
            for sibling in siblings:
                stamp = stamps[sibling.id] if sibling.cancelled_at is not None else None
                if effective_state(sibling, now) == "cancelled" and stamp is not None and stamp <= live_cutoff:
                    due.append(sibling)
                    if sibling.is_active and stamp <= cutoff:
                        expired.append(sibling)
            retained = any(entitlement_decision(sibling, now).protects_tenant
                           for sibling in siblings if sibling not in due)
            if not retained:
                expired = due
            if not expired:
                continue
            for sibling in expired:
                sibling.is_active = False
                sibling.subscription_state = "cleaned_up"
                sibling.state_version += 1
            for expired_key in expired:
                event_id = f"retention:{hashlib.sha256(tenant_id.encode()).hexdigest()}:{expired_key.id}"
                session.add(TransitionLog(
                    event_id=event_id, key_id=expired_key.id,
                    subscription_id=expired_key.paddle_subscription_id,
                    source="scheduler", occurred_at=datetime.now(timezone.utc),
                    old_state="cancelled", new_state="cleaned_up", disposition="applied",
                    reason_code="retention_elapsed", key_version=expired_key.state_version))
            await session.flush()
            for expired_key in expired:
                event_id = f"retention:{hashlib.sha256(tenant_id.encode()).hexdigest()}:{expired_key.id}"
                session.add(LifecycleNotice(event_id=event_id, kind="entitlement_changed"))
            cleaned += len(expired)
            cleaned_tenants.add(tenant_id)
            if retained:
                owner = await session.get(ProjectBillingOwner, tenant_id, with_for_update=True)
                if owner is not None and any(sibling.id == owner.billing_key_id for sibling in expired):
                    entitled_payers = [sibling for sibling in siblings
                                       if entitlement_decision(sibling, now).protects_tenant]
                    live_payers = [sibling for sibling in siblings if sibling.is_active]
                    replacement = (entitled_payers[0] if len(entitled_payers) == 1 else
                                   live_payers[0] if len(live_payers) == 1 else None)
                    if replacement is not None:
                        owner.billing_key_id = replacement.id
                        owner.trial_started_at = replacement.created_at
                logger.info("Expired %d cancelled keys for tenant %s; retained key keeps data", len(expired), tenant_id)
                continue
            # A deleted tenant has one terminal state across every sibling.
            # Revoked credentials cannot later make an emptied tenant look live.
            terminal_notices: list[str] = []
            for sibling in siblings:
                if sibling not in expired and sibling.subscription_state != "cleaned_up":
                    previous_state = effective_state(sibling, now)
                    sibling.is_active = False
                    sibling.subscription_state = "cleaned_up"
                    sibling.state_version += 1
                    event_id = f"retention:{hashlib.sha256(tenant_id.encode()).hexdigest()}:{sibling.id}"
                    session.add(TransitionLog(
                        event_id=event_id, key_id=sibling.id,
                        subscription_id=sibling.paddle_subscription_id,
                        source="scheduler", occurred_at=now,
                        old_state=previous_state, new_state="cleaned_up",
                        disposition="applied", reason_code="tenant_retention_elapsed",
                        key_version=sibling.state_version))
                    terminal_notices.append(event_id)
            await session.flush()
            for event_id in terminal_notices:
                session.add(LifecycleNotice(event_id=event_id, kind="entitlement_changed"))
            await erase_project_data(session, tenant_id)
            await session.flush()
            last_cancelled = max(expired, key=lambda item: (stamps[item.id], item.id))
            await record_terminal_cancellation(tenant_id, str(last_cancelled.id), stamps[last_cancelled.id])
            logger.info("Cleaned up cancelled tenant %s and %d keys", tenant_id, len(expired))
    return cleaned


async def _queue_metrics() -> None:
    now = datetime.now(timezone.utc)
    async with AsyncSessionLocal() as session:
        depth, oldest = (await session.execute(select(func.count(), func.min(WebhookDelivery.next_attempt_at))
            .where(WebhookDelivery.state == "pending", WebhookDelivery.next_attempt_at <= now))).one()
    age = (now - oldest.replace(tzinfo=timezone.utc)).total_seconds() if oldest else 0
    logger.info("Webhook queue due=%d oldest_due_seconds=%.1f", depth, age)


Job = Callable[[], Awaitable[object]]


def _jobs() -> list[tuple[str, Job, int]]:
    from db.retention_cleanup import maintenance
    from db.content_retention import run_purge
    return [
        ("content_ttl", run_purge, 3600),
        ("receipt_cleanup", lambda: maintenance(AsyncSessionLocal), 3600),
        ("webhook_retention", lambda: prune_history(AsyncSessionLocal), 3600),
        ("trial_expiry", expire_trial_keys, 3600),
        ("trial_notices", send_trial_expiry_emails, 3600),
        ("cancelled_tenants", cleanup_cancelled_tenants, 3600),
        ("webhook_queue_metrics", _queue_metrics, 60),
    ]


async def _renew_job(name: str, token: str) -> None:
    while True:
        await asyncio.sleep(30)
        now = datetime.now(timezone.utc)
        async with AsyncSessionLocal.begin() as session:
            renewed = await session.scalar(text("""UPDATE dlj_scheduler_job SET lease_until=:until
                WHERE name=:name AND lease_token=:token AND lease_until>:now RETURNING name"""),
                {"name": name, "token": token, "now": now, "until": now + timedelta(minutes=2)})
            if renewed is None:
                raise RuntimeError("Maintenance lease expired")


async def _run_due_job(name: str, job: Job, interval: int) -> None:
    token = uuid4().hex
    now = datetime.now(timezone.utc)
    try:
        async with AsyncSessionLocal.begin() as session:
            claimed = await session.scalar(text("""INSERT INTO dlj_scheduler_job(name,next_run_at,lease_token,lease_until)
                VALUES (:name,:now,:token,:until) ON CONFLICT (name) DO UPDATE SET
                lease_token=excluded.lease_token, lease_until=excluded.lease_until
                WHERE dlj_scheduler_job.next_run_at<=:now AND (dlj_scheduler_job.lease_until IS NULL
                OR dlj_scheduler_job.lease_until<=:now) RETURNING name"""),
                {"name": name, "now": now, "token": token, "until": now + timedelta(minutes=2)})
        if claimed is None:
            return
        work = asyncio.ensure_future(job())
        renewal = asyncio.create_task(_renew_job(name, token))
        try:
            done, _ = await asyncio.wait((work, renewal), return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        except Exception as exc:
            logger.error("Maintenance %s failed: %s", name, sanitize_database_error(exc))
            interval = min(interval, 60)
        finally:
            for task in (work, renewal):
                task.cancel()
            await asyncio.gather(work, renewal, return_exceptions=True)
        async with AsyncSessionLocal.begin() as session:
            await session.execute(text("""UPDATE dlj_scheduler_job SET next_run_at=:due, lease_token=NULL,
                lease_until=NULL WHERE name=:name AND lease_token=:token"""),
                {"name": name, "token": token, "due": datetime.now(timezone.utc) + timedelta(seconds=interval)})
    except Exception as exc:
        logger.error("Maintenance %s scheduling failed: %s", name, sanitize_database_error(exc))


async def run_scheduled_tasks() -> None:
    """Run each due job once, including when called directly by maintenance tooling."""
    await asyncio.gather(*(_run_due_job(*entry) for entry in _jobs()))


async def _dispatch_loop() -> None:
    """Refill available slots whenever an individual delivery finishes."""
    running: set[asyncio.Task[None]] = set()
    try:
        while True:
            try:
                if not no_egress() and len(running) < WEBHOOK_SEND_LIMIT:
                    claims = await _claim_webhook_deliveries(WEBHOOK_SEND_LIMIT - len(running))
                    running.update(asyncio.create_task(_deliver_claim(claim)) for claim in claims)
                if not running:
                    await asyncio.sleep(1)
                    continue
                done, running = await asyncio.wait(running, timeout=1, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    if not task.cancelled() and (error := task.exception()) is not None:
                        logger.error("Webhook worker failed: %s", type(error).__name__)
            except Exception as exc:
                logger.error("Webhook dispatcher failed: %s", sanitize_database_error(exc))
                await asyncio.sleep(1)
    finally:
        for task in running:
            task.cancel()
        await asyncio.gather(*running, return_exceptions=True)


async def _maintenance_loop() -> None:
    async def poll(name: str, job: Job, interval: int) -> None:
        while True:
            await _run_due_job(name, job, interval)
            await asyncio.sleep(60)

    async with asyncio.TaskGroup() as group:
        for entry in _jobs():
            group.create_task(poll(*entry))


async def scheduler_loop() -> None:
    """Run independent dispatch and maintenance tasks with coordinated shutdown."""
    async with asyncio.TaskGroup() as group:
        group.create_task(_dispatch_loop())
        group.create_task(_maintenance_loop())
