"""HTTP client and receipt collection shared by the six standalone seeds."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from itertools import count
import json
import os
from pathlib import Path
import ssl
import sys
import time
from typing import Any, Callable
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

Data = dict[str, Any]
HERE = Path(__file__).resolve().parent
CODES = tuple(f"eb{i:02}" for i in range(1, 7))


class DemoError(Exception):
    """A failed API request or scenario invariant."""


def require(condition: object, message: str) -> None:
    if not condition:
        raise DemoError(message)


def fixture(code: str) -> Data:
    path, = HERE.glob(f"{code}_*.json")
    return json.loads(path.read_text(encoding="utf-8"))


class Api:
    def __init__(self, base: str, key: str | None, email: str | None = None):
        url = urlsplit(base)
        if url.scheme not in ("https", "http") or not url.hostname or url.username or url.password or url.query or url.fragment:
            raise DemoError("Provide an HTTP(S) base URL without credentials or query parameters.")
        self.origin = f"{url.scheme}://{url.netloc}"
        self.http = httpx.Client(timeout=30, verify=ssl.create_default_context())
        self.calendar = "server wall clock"
        self.key = key or ""
        try:
            mount = url.path.rstrip("/").removesuffix("/v1")
            if not mount and not url.path.rstrip("/").endswith("/v1"):
                headers: dict[str, str] = {"X-API-Key": self.key} if self.key else {}
                probe = self.http.get(self.origin + "/jm/health", headers=headers)
                if probe.is_success and "application/json" in probe.headers.get("content-type", ""):
                    mount = "/jm"
                    self.calendar = probe.headers.get("X-JM-Demo-Calendar", self.calendar)
                elif probe.status_code != 404:
                    raise DemoError(f"Could not identify JM mount (HTTP {probe.status_code}); supply the full /v1 base.")
            self.root = self.origin + mount
            self.v1 = self.root + "/v1"
            if not self.key:
                require(email, "Supply --api-key, JM_API_KEY, or --email to register a tenant.")
                self.key = self.call("POST", "/register", {"email": email}, registration=True)["api_key"]
        except Exception:
            self.http.close()
            raise

    def call(self, method: str, path: str, data: Data | None = None, *, registration: bool = False,
             params: Data | None = None) -> Any:
        headers = {} if registration else {"X-API-Key": self.key}
        if method == "POST":
            headers["Idempotency-Key"] = str(uuid4())
        url = (self.root if registration else self.v1) + path
        for attempt in range(7):
            try:
                response = self.http.request(method, url, headers=headers, json=data, params=params)
            except httpx.TransportError:
                # Replays retain the exact score idempotency key or verify evidence and timestamp.
                if attempt >= 2 or not (method == "GET" or path.endswith(("/score", "/verify"))):
                    raise
                time.sleep(0.1 * 2 ** attempt)
                continue
            if response.status_code != 429 or attempt == 6:
                break
            delay = 0.1 * 2 ** attempt
            retry = response.headers.get("Retry-After")
            if retry:
                try:
                    minimum = float(retry)
                except ValueError:
                    minimum = (parsedate_to_datetime(retry) - datetime.now(timezone.utc)).total_seconds()
                if minimum > 30:
                    raise DemoError(f"{method} {path}: HTTP 429; retry after {retry}")
                delay = max(delay, minimum)
            time.sleep(delay)
        if not response.is_success:
            detail = response.text[:400]
            if self.key:
                detail = detail.replace(self.key, "[redacted]")
            raise DemoError(f"{method} {path}: HTTP {response.status_code} {detail}")
        return response.json() if response.content else None

    def pages(self, path: str, **filters: Any) -> list[Data]:
        result: list[Data] = []
        cursor = None
        while True:
            query = {"limit": 100, **filters}
            if cursor:
                query["cursor"] = cursor
            page = self.call("GET", path, params=query)
            result.extend(page["items"])
            cursor = page.get("next_cursor")
            if not cursor:
                return result


class Scenario:
    def __init__(self, api: Api, code: str):
        self.api = api
        self.code = code
        self.data = fixture(code)
        self.spaces: dict[str, str] = {}
        self.entities: list[str] = []
        self.ids = count(1)
        self.report: Data = {"spaces": self.spaces, "gate_transitions": [], "conservation": [],
                             "gates": {}, "issued": {}, "verified": {}}
        self.last_status: dict[tuple[str, str], str] = {}

    def prepare(self, *, resume: bool = False) -> None:
        existing = {s["config"]["name"]: s for s in self.api.pages("/spaces")}
        for role, config in self.data["spaces"].items():
            prior = existing.get(config["name"])
            if resume:
                require(prior and all(prior["config"].get(k) == v for k, v in config.items()),
                        "Missing or incompatible dispatch baseline space.")
                self.spaces[role] = prior["id"]  # type: ignore[index]
                continue
            if prior:
                if self.code == "eb03" and role == "buyer":
                    for entity in self.api.pages("/entities", space_id=prior["id"]):
                        if entity.get("external_key") in {e["external_key"] for e in self.data["entities"]}:
                            self.api.call("DELETE", "/entities/" + entity["id"])
                self.api.call("DELETE", "/spaces/" + prior["id"])
            self.spaces[role] = self.api.call("POST", "/spaces", config)["id"]
        self.gates("initial")

    def path(self, role: str, suffix: str) -> str:
        return f"/spaces/{self.spaces[role]}/{suffix}"

    def seed_ids(self) -> Data:
        return {**{role + "_id": sid for role, sid in self.spaces.items()},
                **{key: self.report[key] for key in ("chain_ids", "baseline_ready_at") if key in self.report}}

    def gates(self, step: str) -> Data:
        values = {role: self.api.call("GET", self.path(role, "gate"))["categories"] for role in self.spaces}
        self.report["gates"][step] = values
        for role, gates in values.items():
            for gate in gates:
                self.last_status[role, gate["category"]] = gate["status"]
        return values

    def score(self, row: Data, *, role: str | None = None, as_of: str | None = None) -> Data:
        body = {"category": row["category"], "factors": row["factors"],
                "reference": {"reference_id": row["reference_id"],
                              "reference_tags": row.get("tags", [])}}
        if "agent_id" in row:
            body["agent_id"] = row["agent_id"]
        path = self.path(role or row["space"], "score")
        if as_of:
            body["as_of"] = as_of
            path = "/score"
        return self.api.call("POST", path, body)

    def probe(self, role: str, category: str | None = None) -> Data:
        row = next(r for r in self.data["decisions"] if r["space"] == role and
                   (category is None or r["category"] == category))
        return {**row, "reference_id": f"{self.code}-probe-{next(self.ids)}"}

    def decide(self, row: Data) -> tuple[Data, Data]:
        score = self.score(row)
        if row["outcome"] == "pending":
            return score, {}
        role = row["space"]
        actions = self.data["spaces"][role]["actions"]
        action = score["action"] if row["outcome"] == "confirm" else next(a for a in actions if a != score["action"])
        evidence = {"receipt_id": score["receipt_id"], "executed_action": action,
                    "evidence_id": f'{row["reference_id"]}-{role}-outcome',
                    "observed_at": datetime.now(timezone.utc).isoformat()}
        verified = self.api.call("POST", self.path(role, "verify"), evidence)
        require(verified["receipt_id"] == score["receipt_id"] and verified["verdict"] == row["outcome"].upper(),
                "Verification did not adjudicate the intended synthetic outcome.")
        return score, verified

    def record(self, row: Data, pair: tuple[Data, Data]) -> None:
        score, verified = pair
        self.report.setdefault("pre_score", score)
        self.report["post_score"] = score
        role = row["space"]
        issued = self.report["issued"]
        issued[role] = issued.get(role, 0) + 1
        if not verified:
            return
        totals = self.report["verified"]
        totals[role] = totals.get(role, 0) + 1
        gate = verified["gate"]
        key = role, gate["category"]
        old = self.last_status.get(key)
        if old != gate["status"]:
            self.report["gate_transitions"].append({"space": role, "from": old, "to": gate["status"],
                                                   "receipt_id": score["receipt_id"], "gate": gate})
            self.last_status[key] = gate["status"]
        self.report["conservation"].append({"space": role, "reference_id": row["reference_id"],
                                            **{k: gate[k] for k in ("category", "verified", "signal", "theta", "status")}})

    def seed_rows(self) -> None:
        for row in self.data["decisions"]:
            self.record(row, self.decide(row))

    def cleanup(self) -> None:
        errors = []
        for path in (["/entities/" + eid for eid in self.entities] +
                     ["/spaces/" + sid for sid in reversed(self.spaces.values())]):
            try:
                self.api.call("DELETE", path)
            except (DemoError, httpx.HTTPError) as exc:
                errors.append(str(exc))
        require(not errors, "Cleanup failed: " + "; ".join(errors))


def arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--base", required=True, help="JM origin, mount, or full /v1 base")
    parser.add_argument("--api-key", default=os.environ.get("JM_API_KEY"))
    parser.add_argument("--email", help="Register a new free tenant when no key is supplied")


def seed_cli(code: str, seed: Callable[[Scenario, str], Data]) -> int:
    parser = argparse.ArgumentParser()
    arguments(parser)
    if code == "eb06":
        parser.add_argument("--dispatch-phase", choices=["full", "baseline", "recent"], default="full")
    args = parser.parse_args()
    api = None
    try:
        api = Api(args.base, args.api_key, args.email)
        case = Scenario(api, code)
        print(json.dumps(seed(case, getattr(args, "dispatch_phase", "full"))))
        return 0
    except (DemoError, httpx.HTTPError, ValueError, KeyError) as exc:
        print(f"{code}: {exc}", file=sys.stderr)
        return 1
    finally:
        if api:
            api.http.close()
