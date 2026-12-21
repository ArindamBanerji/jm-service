from __future__ import annotations
from contextlib import chdir
from datetime import datetime, timezone
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from itertools import count
from email.utils import parsedate_to_datetime
from math import ceil
from pathlib import Path
from uuid import uuid4
from typing import Any, Literal, TypeVar
import os
import ssl
import sys
import time
import pytest
import httpx
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.engine import make_url
from jm_hosted.main import create_app
from tests.p3_helpers import api_environment, migrated_sqlite_template, migrated_url, db_client  # noqa: F401


@pytest.fixture(scope="package", autouse=True)
def hosted_working_directory() -> Iterator[None]:
    """Resolve hosted migration and subprocess paths from the package root."""
    with chdir(Path(__file__).resolve().parents[1]):
        yield


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("TB-1")
    group.addoption("--fast", action="store_true", help="Share compatible TB-1 spaces and pipeline independent decisions")
    group.addoption("--local", action="store_true", help="Run TB-1 on localhost:8000 without retry delays")


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if not config.getoption("--fast"):
        return
    # The free tier allows one live space. Finish isolated tests before creating
    # the session space, without changing the position of other modules' tests.
    slots = [i for i, item in enumerate(items) if item.path.name == "test_rl_deep.py"]
    selected = [items[i] for i in slots]
    selected.sort(key=lambda item: "shared_space" in getattr(item, "fixturenames", ()))
    for slot, item in zip(slots, selected):
        items[slot] = item


@pytest.fixture(scope="package", autouse=True)
def hosted_working_directory() -> Iterator[None]:
    """Resolve hosted migration and subprocess paths from the package root."""
    with chdir(Path(__file__).resolve().parents[1]):
        yield


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("TB-1")
    group.addoption("--fast", action="store_true", help="Share compatible TB-1 spaces and pipeline independent decisions")
    group.addoption("--local", action="store_true", help="Run TB-1 on localhost:8000 without retry delays")


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if not config.getoption("--fast"):
        return
    # The free tier allows one live space. Finish isolated tests before creating
    # the session space, without changing the position of other modules' tests.
    slots = [i for i, item in enumerate(items) if item.path.name == "test_rl_deep.py"]
    selected = [items[i] for i in slots]
    selected.sort(key=lambda item: "shared_space" in getattr(item, "fixturenames", ()))
    for slot, item in zip(slots, selected):
        items[slot] = item


def pytest_collection_finish(session: pytest.Session) -> None:
    """Gate remote TB-1 runs after selection and before any fixture or test runs."""
    if session.config.getoption("collectonly") or session.config.getoption("--local"):
        return
    suite = Path(__file__).with_name("test_rl_deep.py")
    if not any(item.path == suite for item in session.items):
        return
    base = os.getenv("JM_TEST_BASE_URL", "http://localhost:8000")
    host = httpx.URL(base).host
    if host in {"localhost", "127.0.0.1", "::1"}:
        return
    from tests.release_checks import CheckFailed, execute

    try:
        execute("preflight", base)
    except CheckFailed as exc:
        pytest.exit(f"TB-1 preflight failed: {exc}", returncode=1)


def pytest_configure(config: pytest.Config) -> None:
    """Register markers used by the live deep-learning suite."""
    config.addinivalue_line("markers", "slow: exercises a multi-decision live lifecycle")


DEEP_SPACE_CONFIG: dict[str, Any] = {
    "name": "rl-deep",
    "categories": ["routine", "monitor", "escalate"],
    "actions": ["a", "b", "c"],
    "factors": ["risk", "cost", "urgency", "history", "duration", "tenure"],
    "oracle_policy": "nearest",
}


_reference_ids = count(1)
_evidence_ids = count(1)
_space_ids = count(1)


def _next_evi() -> str:
    return f"evi-{next(_evidence_ids):06d}"


def _next_space_name() -> str:
    return f"rl-deep-space-{next(_space_ids):04d}"


def _deep_headers() -> dict[str, str]:
    key = os.environ.get("JM_TEST_API_KEY", "").strip()
    if key[:7].lower() == "bearer ":
        key = key[7:].strip()
    return {"Authorization": f"Bearer {key}"}


def _deep_idempotency() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid4())}


class DeepClient(httpx.Client):
    """Reuse HTTP connections and preserve request identity across bounded retries."""

    def __init__(self, *, fast: bool = False, local: bool = False, **kwargs: Any) -> None:
        if sys.platform == "win32" and "verify" not in kwargs:
            kwargs["verify"] = ssl.create_default_context()
        super().__init__(**kwargs)
        self.fast = fast
        self.local = local
        self.last_space: str | None = None

    def second_session(self) -> "DeepClient":
        return DeepClient(base_url=self.base_url, headers=self.headers, trust_env=False,
                          fast=self.fast, local=self.local)

    def send(self, request: httpx.Request, **kwargs: Any) -> httpx.Response:
        def transmit() -> httpx.Response:
            try:
                return super(DeepClient, self).send(request, **kwargs)
            except (httpx.ReadError, httpx.RemoteProtocolError):
                if (request.method != "POST" or not request.url.path.endswith("/score")
                        or "Idempotency-Key" not in request.headers
                        or request.extensions.get("tb1_score_replayed")):
                    raise
                # The server may have committed before the socket closed. Replay
                # exactly the same buffered score once, including its UUID.
                request.extensions["tb1_score_replayed"] = True
                return super(DeepClient, self).send(request, **kwargs)

        response = transmit()
        remaining_delay = 60
        retries = 1 if self.fast and request.url.path.endswith("/verify") else 3
        for _ in range(0 if self.local else retries):
            if response.status_code != 429:
                break
            response.read()
            try:
                body = response.json()
            except ValueError:
                body = None
            if isinstance(body, dict) and body.get("error") == "decision_limit_reached":
                return response
            fallback = body.get("retry_after", 5) if isinstance(body, dict) else 5
            delay = response.headers.get("Retry-After", str(fallback)).strip()
            if delay.isascii() and delay.isdigit():
                seconds = int(delay[:10])
            else:
                try:
                    until = parsedate_to_datetime(delay)
                    date_header = response.headers.get("Date")
                    now = parsedate_to_datetime(date_header) if date_header else datetime.now(timezone.utc)
                    seconds = max(0, ceil((until - now).total_seconds()))
                except (ValueError, TypeError, OverflowError):
                    seconds = 5
            if seconds > remaining_delay:
                return response
            remaining_delay -= seconds
            response.close()
            time.sleep(seconds)
            response = transmit()
        return response


@pytest.fixture(scope="session")
def jm_client(pytestconfig: pytest.Config) -> Iterator[DeepClient]:
    """HTTP client for the externally running JM test service."""
    if not os.environ.get("JM_TEST_API_KEY"):
        pytest.skip("JM_TEST_API_KEY is required for the live RL deep suite")
    with DeepClient(
        base_url=("http://localhost:8000" if pytestconfig.getoption("--local")
                  else os.environ.get("JM_TEST_BASE_URL", "http://localhost:8000")),
        fast=pytestconfig.getoption("--fast"),
        local=pytestconfig.getoption("--local"),
        limits=httpx.Limits(max_connections=12, max_keepalive_connections=12, keepalive_expiry=4),
        headers=_deep_headers(),
        timeout=60.0,
        trust_env=False,
    ) as client:
        _delete_all_spaces(client)
        yield client


def score_one(
    client: httpx.Client,
    space_id: str,
    factors: dict[str, float] | None = None,
    category: str = "routine",
) -> dict[str, Any]:
    """Score one decision with a unique reference and idempotency key."""
    reference_id = f"rl-deep-{next(_reference_ids):06d}"
    response = client.post(
        f"/v1/spaces/{space_id}/score",
        headers=_deep_idempotency(),
        json={
            "reference": {"reference_id": reference_id},
            "category": category,
            "factors": factors if factors is not None else {name: 0.5 for name in DEEP_SPACE_CONFIG["factors"]},
        },
    )
    replayed = response.request.extensions.get("tb1_score_replayed")
    assert response.status_code == 201 or (replayed and response.status_code == 200), response.text
    return response.json()


def verify_one(
    client: httpx.Client,
    space_id: str,
    receipt_id: str,
    action: str,
) -> dict[str, Any]:
    """Verify one receipt using the skew-safe Z timestamp format."""
    response = client.post(
        f"/v1/spaces/{space_id}/verify",
        headers=_deep_idempotency(),
        json={
            "receipt_id": receipt_id,
            "executed_action": action,
            "observed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            "evidence_id": _next_evi(),
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def feedback_one(
    client: httpx.Client,
    space_id: str,
    receipt_id: str,
    correct_action: str,
) -> httpx.Response:
    """Submit one explicit expert correction."""
    return client.post(
        f"/v1/spaces/{space_id}/feedback",
        headers=_deep_idempotency(),
        json={"receipt_id": receipt_id, "correct_action": correct_action},
    )


def get_gate(client: httpx.Client, space_id: str) -> dict[str, Any]:
    """Fetch the conservation gate for a space."""
    response = client.get(f"/v1/spaces/{space_id}/gate")
    assert response.status_code == 200, response.text
    return response.json()


def _delete_all_spaces(client: httpx.Client) -> None:
    """Best-effort cleanup for the free-tier one-space tenant limit."""
    try:
        response = client.get("/v1/spaces")
        if response.status_code != 200:
            return
        spaces = response.json().get("items", [])
        for space in spaces:
            try:
                client.delete(f"/v1/spaces/{space['id']}")
            except httpx.HTTPError:
                pass
    except httpx.HTTPError:
        pass


T = TypeVar("T")
R = TypeVar("R")


def independent_calls(client: httpx.Client, fn: Callable[[T], R], inputs: Iterable[T]) -> list[R]:
    if isinstance(client, DeepClient) and client.fast:
        with ThreadPoolExecutor(max_workers=8) as pool:
            return list(pool.map(fn, inputs))
    return list(map(fn, inputs))


def _create_space(client: httpx.Client) -> str:
    def create() -> httpx.Response:
        return client.post("/v1/spaces", headers=_deep_idempotency(),
                           json={**DEEP_SPACE_CONFIG, "name": _next_space_name()})

    response = create()
    if response.status_code == 409:
        _delete_all_spaces(client)
        response = create()
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def _space_lifetime(client: DeepClient) -> Iterator[str]:
    if client.fast and client.last_space is not None:
        # Free the previous slot only when another test actually needs a new space.
        removed = client.delete(f"/v1/spaces/{client.last_space}")
        assert removed.status_code in {200, 204, 404}, removed.text
    space_id = _create_space(client)
    client.last_space = space_id
    try:
        yield space_id
    finally:
        if not client.fast:
            try:
                # A local-mode client performs a single DELETE even on a 429.
                with DeepClient(base_url=client.base_url, headers=client.headers,
                                timeout=10, trust_env=False, local=True) as cleanup:
                    cleanup.delete(f"/v1/spaces/{space_id}")
            except httpx.HTTPError:
                pass


def _shared_scope(fixture_name: str, config: pytest.Config) -> Literal["session", "function"]:
    return "session" if config.getoption("--fast") else "function"


@pytest.fixture
def fresh_space(jm_client: DeepClient) -> Iterator[str]:
    yield from _space_lifetime(jm_client)


@pytest.fixture(scope=_shared_scope)
def shared_space(jm_client: DeepClient) -> Iterator[str]:
    yield from _space_lifetime(jm_client)


def _warm_gate(client: httpx.Client, space_id: str) -> str:
    def confirm(_: int) -> None:
        scored = score_one(client, space_id)
        verify_one(client, space_id, str(scored["receipt_id"]), str(scored["action"]))

    independent_calls(client, confirm, range(30))
    gate = get_gate(client, space_id)
    routine = next(item for item in gate["categories"] if item["category"] == "routine")
    assert routine["status"] == "OPEN", gate
    return space_id


@pytest.fixture
def open_gate_space(jm_client: DeepClient, fresh_space: str) -> str:
    return _warm_gate(jm_client, fresh_space)


@pytest.fixture(scope=_shared_scope)
def shared_open_space(jm_client: DeepClient, shared_space: str) -> str:
    return _warm_gate(jm_client, shared_space)


@pytest.fixture(scope="session")
def recovery_postgres_url() -> str:
    """Prepare the explicitly authorized local PostgreSQL recovery database."""
    url = make_url("postgresql+asyncpg://postgres:postgres@localhost:5433/jm_test")
    if url.host not in {"localhost", "127.0.0.1"} or url.port != 5433 or url.database != "jm_test":
        pytest.fail("Recovery tests may only use the local jm_test database")
    maintenance = create_engine(url.set(drivername="postgresql+psycopg2", database="postgres"),
                                isolation_level="AUTOCOMMIT")
    try:
        try:
            with maintenance.connect() as connection:
                exists = connection.scalar(text("SELECT 1 FROM pg_database WHERE datname = :name"),
                                           {"name": "jm_test"})
                if not exists:
                    connection.exec_driver_sql("CREATE DATABASE jm_test")
        except SQLAlchemyError:
            pytest.skip("Recovery tests require local PostgreSQL at localhost:5433")
    finally:
        maintenance.dispose()
    return url.render_as_string(hide_password=False)

@pytest.fixture
def client(api_environment: None) -> Iterator[TestClient]:
    with TestClient(create_app(in_memory=True)) as client:
        yield client

@pytest.fixture
def headers() -> dict[str, str]:
    return {"X-API-Key": "demo-owner-a", **_deep_idempotency()}

@pytest.fixture
def sample_space_config() -> dict:
    return {"name": "scheduling", "categories": ["routine", "warranty", "recall", "body", "diagnostic"], "actions": ["schedule_am", "schedule_pm", "next_day", "waitlist", "refer"], "factors": ["vehicle_age", "history", "tenure", "day", "tech", "duration"], "oracle_policy": "show_rate_v1"}

@pytest.fixture
def sample_score_input() -> dict:
    return {"reference": {"reference_id": "svc-apt-2024-03-15-001", "reference_tags": ["dealer_15000", "routine"]}, "category": "routine", "factors": {"vehicle_age": .8, "history": .3, "tenure": .9, "day": .1, "tech": .6, "duration": .4}}

@pytest.fixture
def frozen_clock() -> datetime:
    return datetime(2026,12,3,tzinfo=timezone.utc)

@pytest.fixture
def created_space(client: TestClient, headers: dict, sample_space_config: dict) -> str:
    response=client.post('/v1/spaces',headers=headers,json=sample_space_config)
    assert response.status_code==201, response.text
    return response.json()['id']
