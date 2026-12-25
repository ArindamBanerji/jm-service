from __future__ import annotations

import base64
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse


PAGE = Path(__file__).parents[2] / "experiments/cdk/cdk_landing_v10.html"


class LandingParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.images: list[dict[str, str]] = []
        self.links: list[str] = []
        self.headings: list[str] = []
        self._heading: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = {key: value or "" for key, value in attrs}
        if tag == "img":
            self.images.append(attributes)
        elif tag == "a" and attributes.get("href"):
            self.links.append(attributes["href"])
        elif tag in {"h1", "h2", "h3"}:
            self._heading = []

    def handle_endtag(self, tag: str) -> None:
        if tag in {"h1", "h2", "h3"} and self._heading is not None:
            self.headings.append(" ".join("".join(self._heading).split()))
            self._heading = None

    def handle_data(self, data: str) -> None:
        if self._heading is not None:
            self._heading.append(data)


def _page() -> tuple[str, LandingParser]:
    source = PAGE.read_text(encoding="utf-8")
    parser = LandingParser()
    parser.feed(source)
    return source, parser


def test_landing_page_is_valid_and_under_size_limit() -> None:
    source, parser = _page()
    assert source.startswith("<!doctype html>")
    assert PAGE.stat().st_size < 500_000
    assert source.count("</html>") == 1


def test_all_embedded_images_have_alt_text_and_valid_jpeg_payloads() -> None:
    _, parser = _page()
    assert len(parser.images) == 3
    for image in parser.images:
        assert image.get("alt", "").strip()
        src = image["src"]
        assert src.startswith("data:image/jpeg;base64,")
        payload = base64.b64decode(src.split(",", 1)[1])
        assert payload[:2] == b"\xff\xd8"


def test_required_sections_and_scenario_titles_are_present() -> None:
    source, parser = _page()
    for heading in (
        "RGI for CDK Fixed Operations",
        "Five layers, one accountable loop",
        "New stores can be productive from day one",
        "Every decision can reconcile to a ledger",
        "The system knows when to narrow itself",
    ):
        assert heading in parser.headings
    for title in (
        "The Store You Bought on Friday",
        "Reminders Stopped at 14%",
        "The Week the Recall Hit",
        "What the Month Owes You",
        "The Cabin Filter She Always Declines",
    ):
        assert title in source
    assert "$0.02" in source
    assert "Enterprise Brain" not in source


def test_external_links_are_absolute_http_urls() -> None:
    _, parser = _page()
    assert parser.links
    for href in parser.links:
        if href.startswith("#"):
            continue
        parsed = urlparse(href)
        assert parsed.scheme in {"http", "https"}
        assert parsed.netloc


def test_responsive_and_dark_theme_tokens_are_defined() -> None:
    source, _ = _page()
    assert "@media(prefers-color-scheme:dark)" in source
    assert "@media(max-width:600px)" in source
    assert ".wrap{width:calc(100% - 32px)}" in source
    assert "overflow-x:hidden" in source
    assert "--bg:" in source and "--fg:" in source
    assert re.search(r"\.hero\{background:#142e27", source)
