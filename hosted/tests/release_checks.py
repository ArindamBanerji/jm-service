"""Railway release checks, each with a 25-second total I/O budget.

    python hosted/tests/release_checks.py preflight
    python hosted/tests/release_checks.py smoke

Set JM_TEST_API_KEY to the dedicated tenant key. JM_TEST_BASE_URL defaults
to the production JM endpoint for these commands. Preflight also needs a
project-scoped RAILWAY_TOKEN and compares against this checkout's HEAD unless
JM_EXPECTED_COMMIT_SHA explicitly names the intended full release SHA.
Smoke uses one free space slot. Run it separately from TB-1 on the same tenant.
"""
from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import secrets
import ssl
import string
import subprocess
import sys
from time import monotonic
from typing import Any
from uuid import UUID, uuid4

import httpx

RAILWAY_API = "https://backboard.railway.com/graphql/v2"
PRODUCTION = "https://dlj.dakshineshwari.net/jm"
BUDGET = 25.0
CLEANUP_RESERVE = 7.0
SERVICES = """
query($env:String!) {
  environment(id:$env) { serviceInstances { edges { node {
    domains { customDomains { domain } serviceDomains { domain } }
    activeDeployments { id status meta }
  } } } }
}
"""
SNAPSHOT = """
query($id:String!) {
  deploymentSnapshot(deploymentId:$id) { variables variablesRedacted }
}
"""


class CheckFailed(Exception):
    """Message suitable for CI logs, without response bodies or secrets."""


def expected_sha() -> str:
    sha = os.getenv("JM_EXPECTED_COMMIT_SHA")
    if sha is None:
        result = subprocess.run(["git", "rev-parse", "HEAD"], cwd=Path(__file__).resolve().parent,
                                capture_output=True, text=True, timeout=2)
        sha = result.stdout.strip()
    if not re.fullmatch(r"[a-fA-F0-9]{40}", sha):
        raise CheckFailed("Set JM_EXPECTED_COMMIT_SHA to the intended full Git SHA.")
    return sha.lower()


def dedicated_key() -> str:
    key = os.getenv("JM_TEST_API_KEY", "").strip()
    if key.lower().startswith("bearer "):
        key = key[7:].strip()
    if not key or any(ch.isspace() for ch in key):
        raise CheckFailed("A dedicated JM_TEST_API_KEY is required.")
    return key


def require(response: httpx.Response, status: int, step: str) -> None:
    if response.status_code != status:
        raise CheckFailed(f"{step} returned HTTP {response.status_code} (expected {status}).")


async def railway(client: httpx.AsyncClient, token: str, query: str, **variables: str) -> dict[str, Any]:
    response = await client.post(RAILWAY_API, headers={"Project-Access-Token": token},
                                 json={"query": query, "variables": variables})
    require(response, 200, "Railway API")
    body = response.json()
    if body.get("errors") or not isinstance(body.get("data"), dict):
        raise CheckFailed("Railway could not read the deployment with this project token.")
    return dict(body["data"])


async def preflight(client: httpx.AsyncClient, base: httpx.URL, key: str, token: str, sha: str) -> None:
    from jm_hosted.auth import is_exempt

    scope = await railway(client, token, "{ projectToken { environmentId } }")
    env = await railway(client, token, SERVICES, env=scope["projectToken"]["environmentId"])
    services = [edge["node"] for edge in env["environment"]["serviceInstances"]["edges"]]
    matches = [s for s in services if any(
        d["domain"].lower() == base.host
        for group in ("customDomains", "serviceDomains") for d in s["domains"][group]
    )]
    if len(matches) != 1:
        raise CheckFailed("JM_TEST_BASE_URL must identify one service in the token's environment.")
    active = matches[0]["activeDeployments"]
    if len(active) != 1 or active[0]["status"] != "SUCCESS":
        raise CheckFailed("Railway does not have one successful active deployment for JM.")
    actual = (active[0]["meta"] or {}).get("commitHash")
    if actual != sha:
        displayed = actual if isinstance(actual, str) and re.fullmatch(r"[a-f0-9]{40}", actual) else "unknown"
        raise CheckFailed(f"Stale JM deployment. Expected {sha}, active {displayed}.")
    data = await railway(client, token, SNAPSHOT, id=active[0]["id"])
    snapshot = data["deploymentSnapshot"]
    if not snapshot or snapshot["variablesRedacted"]:
        raise CheckFailed("The active deployment's exemption setting cannot be verified.")
    raw = snapshot["variables"].get("JM_RATE_LIMIT_EXEMPT_KEYS")
    if not isinstance(raw, str) or not is_exempt(key, set(raw.split(","))):
        raise CheckFailed("The dedicated key does not match the active deployment's exemption list.")
    # A matching prefix alone cannot establish that this is a valid JM credential.
    response = await client.get(base.join("v1/usage"), headers={"Authorization": f"Bearer {key}"})
    require(response, 200, "Authenticated JM usage")


async def ready(client: httpx.AsyncClient, base: httpx.URL) -> None:
    while True:
        try:
            response = await client.get(base.join("health"))
        except httpx.TransportError:
            pass
        else:
            if response.status_code not in (502, 503, 504):
                require(response, 200, "JM health")
                if response.json().get("status") != "ok":
                    raise CheckFailed("JM health did not report ok.")
                return
        await asyncio.sleep(0.25)


async def smoke(client: httpx.AsyncClient, base: httpx.URL, key: str) -> None:
    name = "release-smoke-" + "".join(secrets.choice(string.ascii_lowercase) for _ in range(20))
    auth = {"Authorization": f"Bearer {key}"}
    spaces = base.join("v1/spaces")
    space: UUID | None = None
    create_uncertain = False
    # Leave time for cleanup even when a create, score or verification times out.
    try:
        async with asyncio.timeout(BUDGET - CLEANUP_RESERVE):
            await ready(client, base)
            config = {"name": name, "categories": ["routine"], "actions": ["hold", "review"],
                      "factors": ["risk"], "oracle_policy": "nearest"}
            create_uncertain = True
            created = await client.post(spaces, headers={**auth, "Idempotency-Key": str(uuid4())}, json=config)
            if 400 <= created.status_code < 500:
                create_uncertain = False
            require(created, 201, "Create smoke space")
            space_data = created.json()
            if space_data["config"]["name"] != name:
                raise CheckFailed("Create returned a different space.")
            space = UUID(space_data["id"])
            scored = await client.post(f"{spaces}/{space}/score",
                headers={**auth, "Idempotency-Key": str(uuid4())},
                json={"reference": {"reference_id": name}, "category": "routine", "factors": {"risk": 0.5}})
            require(scored, 201, "Score smoke decision")
            decision = scored.json()
            receipt = str(UUID(decision["receipt_id"]))
            if decision["action"] not in config["actions"]:
                raise CheckFailed("Score returned an unknown action.")
            verified = await client.post(f"{spaces}/{space}/verify",
                headers={**auth, "Idempotency-Key": str(uuid4())},
                json={"receipt_id": receipt, "executed_action": decision["action"], "evidence_id": name,
                      "observed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")})
            require(verified, 200, "Verify smoke decision")
            outcome = verified.json()
            if outcome.get("receipt_id") != receipt or outcome.get("verdict") != "CONFIRM":
                raise CheckFailed("Verification did not confirm the scored receipt.")
    finally:
        if create_uncertain:
            try:
                async with asyncio.timeout(CLEANUP_RESERVE):
                    while space is None:
                        # A timed-out create may still be committing. Look up this
                        # run's name only, and report it if reconciliation expires.
                        listing = await client.get(spaces, headers=auth, params={"limit": 100})
                        require(listing, 200, "Locate smoke space for cleanup")
                        space = next((UUID(item["id"]) for item in listing.json()["items"]
                                      if item["config"]["name"] == name), None)
                        if space is None:
                            await asyncio.sleep(0.25)
                    deleted = await client.delete(f"{spaces}/{space}", headers=auth)
                    require(deleted, 204, "Delete smoke space")
                    listing = await client.get(spaces, headers=auth, params={"limit": 100})
                    require(listing, 200, "Confirm smoke cleanup")
                    if any(item["id"] == str(space) for item in listing.json()["items"]):
                        raise CheckFailed("The smoke space remains after deletion.")
            except (CheckFailed, httpx.HTTPError, ValueError, KeyError, TypeError, TimeoutError, asyncio.CancelledError) as exc:
                raise CheckFailed(f"Cleanup unconfirmed for smoke space {name}.") from exc


async def run(check: str, base_url: str) -> None:
    base = httpx.URL(base_url.rstrip("/") + "/")
    if base.scheme != "https" or not base.host or base.userinfo or base.query or base.fragment:
        raise CheckFailed("JM_TEST_BASE_URL must be an HTTPS service URL.")
    key = dedicated_key()
    async with asyncio.timeout(BUDGET):
        async with httpx.AsyncClient(verify=ssl.create_default_context(), trust_env=False,
                                     follow_redirects=False, timeout=5.0) as client:
            if check == "preflight":
                token = os.getenv("RAILWAY_TOKEN", "").strip()
                if not token:
                    raise CheckFailed("RAILWAY_TOKEN is required to verify the active deployment.")
                await preflight(client, base, key, token, expected_sha())
            else:
                await smoke(client, base, key)


def execute(check: str, base_url: str) -> None:
    try:
        asyncio.run(run(check, base_url))
    except (TimeoutError, subprocess.TimeoutExpired):
        raise CheckFailed(f"{check} exceeded its time budget.") from None
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, AttributeError, OSError) as exc:
        raise CheckFailed(f"{check} failed ({type(exc).__name__}).") from None


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("check", choices=("preflight", "smoke"))
    args = parser.parse_args()
    start = monotonic()
    try:
        execute(args.check, os.getenv("JM_TEST_BASE_URL", PRODUCTION))
    except CheckFailed as error:
        sys.exit(f"{args.check} FAILED after {monotonic() - start:.2f}s: {error}")
    print(f"{args.check} passed in {monotonic() - start:.2f}s")
