"""Public JM pricing page and machine-readable tier catalog."""
from __future__ import annotations

import html
import os
try:
    from typing_extensions import TypedDict
except ImportError:  # pragma: no cover - Python 3.12+ provides the stdlib type
    from typing import TypedDict

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from jm_hosted.billing.tiers import TIERS, Plan


class TierDetails(TypedDict):
    """Public fields exposed for one pricing tier."""

    id: str
    name: str
    price: str
    price_cents: int | None
    decisions_per_month: int | None
    spaces: int | None
    scans_per_month: int | None
    features: list[str]
    cta: str
    href: str
    highlighted: bool


router = APIRouter()

_SALES_EMAIL = "mailto:banerji.arindam@gmail.com"


def _checkout_href(plan: str) -> str:
    """Use a configured hosted checkout URL, or a safe sales fallback."""
    key = f"PADDLE_{plan.upper()}_CHECKOUT_URL"
    configured = os.environ.get(key, "").strip()
    if configured.startswith(("https://", "http://")):
        return configured
    return f"{_SALES_EMAIL}?subject=JM%20{plan}%20subscription"


def _tier_catalog() -> tuple[TierDetails, ...]:
    features: dict[Plan, list[str]] = {
        "free": ["Score decisions", "Verify outcomes", "Learn from outcomes", "Conservation gate"],
        "starter": ["Everything in Free", "Decision chaining", "CSV export", "JE v1.0", "JE v2.0"],
        "pro": ["Everything in Starter", "Entity Memory", "Expert panel", "Policy routing", "Cohort monitoring (1 rule)"],
        "business": ["Everything in Pro", "Unlimited Entity Memory", "Drift detection", "Expertise transfer",
                     "Scavenging", "GLVQ", "Webhooks", "Unlimited cohort monitoring"],
        "enterprise": ["Everything in Business", "SSO", "Custom retention", "Dedicated support", "On-prem deployment"],
    }
    plans: list[TierDetails] = []
    for name, entitlement in TIERS.items():
        cents = entitlement.price_cents
        price = "Custom" if cents is None else "$0" if cents == 0 else f"${cents / 100:g}/mo"
        cta, href = ("Contact Us", _SALES_EMAIL) if name == "enterprise" else (
            ("Start Free", "/jm/brain/#onboarding") if name == "free" else ("Subscribe", _checkout_href(name))
        )
        plans.append(TierDetails(id=name, name=name.title(), price=price, price_cents=cents,
                                 decisions_per_month=entitlement.decision_limit, spaces=entitlement.max_spaces,
                                 scans_per_month=entitlement.scans_limit, features=features[name],
                                 cta=cta, href=href, highlighted=name == "pro"))
    return tuple(plans)


def _display(value: int | None, suffix: str = "") -> str:
    if value is None:
        return "Unlimited"
    return f"{value:,}{suffix}"


def _feature_list(features: list[str]) -> str:
    return "".join(f'<li><span aria-hidden="true">✓</span>{html.escape(item)}</li>' for item in features)


def _render_page(tiers: tuple[TierDetails, ...]) -> str:
    cards = []
    for tier in tiers:
        featured = " tier-card--featured" if tier["highlighted"] else ""
        badge = '<span class="tier-badge">Most popular</span>' if tier["highlighted"] else ""
        cards.append(
            f'<article class="tier-card{featured}">{badge}'
            f'<p class="eyebrow">{html.escape(tier["name"])}</p>'
            f'<h2>{html.escape(tier["price"])}</h2>'
            f'<p class="tier-limit">{_display(tier["decisions_per_month"])} decisions / month</p>'
            f'<p class="tier-limit">{_display(tier["spaces"])} {"space" if tier["spaces"] == 1 else "spaces"}</p>'
            f'<p class="tier-limit">{_display(tier["scans_per_month"])} expertise scans / month</p>'
            f'<ul class="feature-list">{_feature_list(tier["features"])}</ul>'
            f'<a class="cta" href="{html.escape(tier["href"], quote=True)}">{html.escape(tier["cta"])}</a>'
            "</article>"
        )
    comparison_rows = "".join(
        f'<tr><th scope="row">{html.escape(label)}</th>'
        + "".join(f'<td>{html.escape(value)}</td>' for value in values)
        + "</tr>"
        for label, values in (
            ("Decisions / month", tuple(_display(tier["decisions_per_month"]) for tier in tiers)),
            ("Spaces", tuple(_display(tier["spaces"]) for tier in tiers)),
            ("Entity Memory per space", ("—", "—", "100 entities", "Unlimited", "Unlimited")),
            ("Decision chaining", ("—", "Included", "Included", "Included", "Included")),
            ("Policy routing", ("—", "—", "Included", "Included", "Included")),
            ("Cohort monitoring", ("—", "—", "1 rule", "Unlimited", "Unlimited")),
            ("Drift detection", ("—", "—", "—", "Included", "Included")),
            ("Expertise transfer", ("—", "—", "—", "Included", "Included")),
            ("Scavenging", ("—", "—", "—", "Included", "Included")),
            ("GLVQ", ("—", "—", "—", "Included", "Included")),
            ("Expertise scans / month", tuple(_display(tier["scans_per_month"]) for tier in tiers)),
            ("Data export", ("—", "CSV", "CSV", "CSV", "CSV")),
            ("Webhooks", ("—", "—", "—", "Included", "Included")),
            ("Support", ("Community", "Community", "Community", "Community", "Dedicated")),
        )
    )
    faqs = (
        ("What counts as a decision?", "Each score request counts as one decision. Verification and read-only queries do not consume your monthly decision allowance."),
        ("Can I export my data?", "Starter and higher plans include CSV exports of decisions and outcomes."),
        ("What happens if I exceed my limit?", "Scoring pauses at your monthly limit and your existing data stays available. Upgrade before the next billing period to keep scoring."),
        ("Do you offer annual pricing?", "Yes. Contact us for annual Starter, Pro or Enterprise pricing and a plan matched to your volume."),
    )
    faq_markup = "".join(f'<details><summary>{html.escape(question)}</summary><p>{html.escape(answer)}</p></details>' for question, answer in faqs)
    return f'''<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="description" content="Simple, predictable pricing for Judgment Memory decision intelligence.">
  <title>JM pricing · Judgment Memory</title>
  <style>
    :root {{ color-scheme: light dark; --navy:#071a2d; --ink:#10243a; --muted:#607086; --teal:#14b8a6; --teal-dark:#0d8f86; --line:#d9e4ec; --surface:#ffffff; --wash:#f3f8fa; }}
    @media (prefers-color-scheme: dark) {{ :root {{ --ink:#e7f3f5; --muted:#a7bbc5; --line:#294452; --surface:#102534; --wash:#0b1d2b; }} }}
    * {{ box-sizing:border-box; }} body {{ margin:0; color:var(--ink); background:var(--wash); font:16px/1.55 Inter,ui-sans-serif,system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; }}
    a {{ color:inherit; }} .shell {{ max-width:1180px; margin:0 auto; padding:28px 22px 72px; }}
    .nav {{ display:flex; align-items:center; justify-content:space-between; margin-bottom:72px; }} .brand {{ color:var(--navy); font-weight:800; letter-spacing:-.03em; text-decoration:none; font-size:1.15rem; }}
    @media (prefers-color-scheme: dark) {{ .brand {{ color:#d8ffff; }} }} .brand-mark {{ display:inline-grid; place-items:center; width:32px; height:32px; margin-right:9px; border-radius:10px; color:white; background:var(--teal-dark); font-size:.75rem; letter-spacing:0; }}
    .nav-link {{ color:var(--muted); text-decoration:none; font-weight:650; }} .hero {{ max-width:700px; margin:0 auto 52px; text-align:center; }}
    .eyebrow {{ margin:0 0 10px; color:var(--teal-dark); text-transform:uppercase; letter-spacing:.14em; font-size:.73rem; font-weight:800; }} h1 {{ margin:0; color:var(--navy); font-size:clamp(2.4rem,6vw,4.8rem); line-height:1.02; letter-spacing:-.07em; }}
    @media (prefers-color-scheme: dark) {{ h1 {{ color:#f1ffff; }} }} .hero p:last-child {{ margin:20px auto 0; color:var(--muted); font-size:1.15rem; max-width:580px; }}
    .tiers {{ display:grid; grid-template-columns:repeat(5,minmax(0,1fr)); gap:16px; align-items:stretch; }} .tier-card {{ position:relative; display:flex; flex-direction:column; padding:28px 24px 24px; border:1px solid var(--line); border-radius:18px; background:var(--surface); box-shadow:0 12px 30px rgba(7,26,45,.06); }}
    .tier-card--featured {{ border:2px solid var(--teal); transform:translateY(-8px); }} .tier-badge {{ position:absolute; top:-14px; right:18px; padding:3px 10px; border-radius:999px; color:#062522; background:var(--teal); font-size:.72rem; font-weight:800; }}
    h2 {{ margin:4px 0 7px; color:var(--navy); font-size:2.15rem; letter-spacing:-.06em; }} @media (prefers-color-scheme: dark) {{ h2 {{ color:#f1ffff; }} }} .tier-limit {{ margin:0; color:var(--muted); font-size:.9rem; }}
    .feature-list {{ display:grid; gap:9px; min-height:154px; margin:24px 0; padding:0; list-style:none; color:var(--muted); font-size:.91rem; }} .feature-list li {{ display:flex; gap:8px; }} .feature-list span {{ color:var(--teal-dark); font-weight:900; }}
    .cta {{ display:block; margin-top:auto; padding:11px 14px; border-radius:10px; color:#fff; background:var(--navy); text-align:center; text-decoration:none; font-weight:750; }} .tier-card--featured .cta, .cta:hover {{ background:var(--teal-dark); }}
    .section {{ margin-top:88px; }} .section h2 {{ margin-bottom:22px; font-size:2rem; text-align:center; }} .table-wrap {{ overflow-x:auto; border:1px solid var(--line); border-radius:16px; background:var(--surface); }} table {{ width:100%; border-collapse:collapse; min-width:720px; }} th,td {{ padding:15px 18px; border-bottom:1px solid var(--line); text-align:center; }} th[scope="row"] {{ color:var(--muted); text-align:left; font-weight:650; }} thead th {{ color:var(--navy); font-size:.86rem; }} @media (prefers-color-scheme: dark) {{ thead th {{ color:#eaffff; }} }} tbody tr:last-child th,tbody tr:last-child td {{ border-bottom:0; }}
    .faq {{ max-width:800px; margin:0 auto; }} details {{ padding:18px 0; border-bottom:1px solid var(--line); }} summary {{ cursor:pointer; color:var(--ink); font-weight:750; }} details p {{ margin:12px 28px 0 0; color:var(--muted); }} .footer-cta {{ margin-top:72px; padding:35px; border-radius:18px; color:#eaffff; background:var(--navy); text-align:center; }} .footer-cta h2 {{ color:#eaffff; margin-top:0; }} .footer-cta a {{ color:#8ff8e9; font-weight:800; }}
    @media (max-width:980px) {{ .tiers {{ grid-template-columns:repeat(2,minmax(0,1fr)); }} .tier-card--featured {{ transform:none; }} }} @media (max-width:560px) {{ .shell {{ padding:20px 16px 52px; }} .nav {{ margin-bottom:52px; }} .tiers {{ grid-template-columns:1fr; }} .feature-list {{ min-height:0; }} h1 {{ font-size:3rem; }} .section {{ margin-top:62px; }} }}
  </style>
</head>
<body><div class="shell">
  <nav class="nav" aria-label="Primary"><a class="brand" href="/jm/pricing"><span class="brand-mark">JM</span>Judgment Memory</a><a class="nav-link" href="/jm/docs">Developer docs →</a></nav>
  <header class="hero"><p class="eyebrow">Pricing that scales with judgment</p><h1>Keep the memory.<br>Grow the practice.</h1><p>Start free, add feedback when you are ready, and bring the whole team along when the work compounds.</p></header>
  <main><section class="tiers" aria-label="Pricing tiers">{"".join(cards)}</section>
  <section class="section" aria-labelledby="compare-heading"><h2 id="compare-heading">Compare plans</h2><div class="table-wrap"><table><thead><tr><th scope="col">Capability</th>{"".join(f'<th scope="col">{html.escape(t["name"])}</th>' for t in tiers)}</tr></thead><tbody>{comparison_rows}</tbody></table></div></section>
  <section class="section faq" aria-labelledby="faq-heading"><h2 id="faq-heading">Questions, answered.</h2>{faq_markup}</section>
  <section class="footer-cta"><h2>Ready to make decisions compound?</h2><p>Bring your team’s judgment into the loop.</p><a href="{_SALES_EMAIL}">Talk to us →</a></section></main>
</div></body></html>'''


@router.get("/jm/pricing", response_class=HTMLResponse, include_in_schema=False)
async def pricing_page() -> HTMLResponse:
    """Render the public, unauthenticated pricing page."""
    return HTMLResponse(_render_page(_tier_catalog()))


@router.get("/jm/pricing/api")
@router.get("/jm/pricing/catalog")
@router.get("/pricing/catalog")
async def pricing_api() -> dict[str, list[TierDetails]]:
    """Return the current public pricing catalog for integrations."""
    return {"tiers": list(_tier_catalog())}
