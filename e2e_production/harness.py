"""Shared HTTP and reporting helpers for live JM and DLJ smoke suites."""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from typing import Any

import httpx


@dataclass
class TestResult:
    name: str
    status: str
    detail: str = ""


class E2EHarness:
    def __init__(self, suite_name: str, base_url: str | None = None,
                 client: httpx.Client | None = None) -> None:
        if sys.platform == "win32":
            try:
                import truststore
                truststore.inject_into_ssl()
            except ImportError:
                pass
        self.suite_name = suite_name
        self.base_url = (base_url or os.environ.get("PROD_BASE_URL") or
                         "https://dlj.dakshineshwari.net").rstrip("/")
        self.results: list[TestResult] = []
        self._client = client or httpx.Client(timeout=30)

    @property
    def jm_url(self) -> str:
        return f"{self.base_url}/jm"

    @property
    def dlj_url(self) -> str:
        return self.base_url

    @staticmethod
    def _headers(key: str | None) -> dict[str, str]:
        return {"Authorization": f"Bearer {key}"} if key else {}

    def jm_get(self, path: str, api_key: str | None = None) -> httpx.Response:
        return self._client.get(f"{self.jm_url}{path}",
                                headers=self._headers(api_key or os.environ.get("JM_API_KEY")))

    def jm_post(self, path: str, body: dict[str, Any],
                api_key: str | None = None) -> httpx.Response:
        return self._client.post(f"{self.jm_url}{path}", json=body,
                                 headers=self._headers(api_key or os.environ.get("JM_API_KEY")))

    def jm_operator_post(self, path: str, body: dict[str, Any]) -> httpx.Response:
        token = os.environ.get("OPERATOR_TOKEN")
        return self._client.post(f"{self.jm_url}{path}", json=body,
                                 headers=self._headers(token))

    def jm_delete(self, path: str, api_key: str | None = None) -> httpx.Response:
        return self._client.delete(f"{self.jm_url}{path}",
                                   headers=self._headers(api_key or os.environ.get("JM_API_KEY")))

    def dlj_get(self, path: str, api_key: str | None = None) -> httpx.Response:
        return self._client.get(f"{self.dlj_url}{path}",
                                headers=self._headers(api_key or os.environ.get("DLJ_ADMIN_KEY")))

    def dlj_post(self, path: str, body: dict[str, Any],
                 api_key: str | None = None) -> httpx.Response:
        return self._client.post(f"{self.dlj_url}{path}", json=body,
                                 headers=self._headers(api_key or os.environ.get("DLJ_ADMIN_KEY")))

    def log(self, name: str, status: str, detail: str = "") -> None:
        icon = {"PASS": "+", "FAIL": "!", "SKIP": "-"}[status]
        print(f"  {icon} {name}{' - ' + detail if detail else ''}")
        self.results.append(TestResult(name, status, detail))

    def assert_status(self, name: str, response: httpx.Response,
                      expected: int | set[int], detail: str = "") -> bool:
        values = {expected} if isinstance(expected, int) else expected
        good = response.status_code in values
        # Production response bodies can contain tenant data; never print them.
        self.log(name, "PASS" if good else "FAIL",
                 detail or (f"HTTP {response.status_code}" if good else
                            f"expected {sorted(values)}, got HTTP {response.status_code}"))
        return good

    def assert_field(self, name: str, data: dict[str, Any], field: str,
                     expected: Any) -> bool:
        good = data.get(field) == expected
        self.log(name, "PASS" if good else "FAIL",
                 f"{field} matched" if good else f"unexpected {field}")
        return good

    def run_header(self) -> None:
        print(f"\n{'=' * 60}\nE2E Production: {self.suite_name}\nTarget: {self.base_url}\n{'=' * 60}")

    def run_section(self, title: str) -> None:
        print(f"\n=== {title} ===")

    def summary(self) -> tuple[int, int, int]:
        counts = (sum(r.status == "PASS" for r in self.results),
                  sum(r.status == "FAIL" for r in self.results),
                  sum(r.status == "SKIP" for r in self.results))
        print(f"\nPASS: {counts[0]}  FAIL: {counts[1]}  SKIP: {counts[2]}")
        return counts

    def close(self) -> None:
        self._client.close()

    def exit_code(self) -> int:
        return int(any(r.status == "FAIL" for r in self.results))
