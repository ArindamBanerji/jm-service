"""Prepare private DU-34 spaces through the public EB-01 and EB-06 seed flows."""
from __future__ import annotations

import argparse
import json
import re
import sys

import httpx

from fixtures import seed_eb01, seed_eb06
from fixtures.common import Api, Data, DemoError, Scenario, arguments, require


def prepare(api: Api, part: str, slot: str = "seed", phase: str = "full") -> Data:
    require(bool(re.fullmatch(r"seed|[0-9]{2}", slot)), "Use seed or a two-digit simulation slot.")
    case = Scenario(api, "eb01" if part == "insurance" else "eb06")
    for role, config in case.data["spaces"].items():
        # Only these reserved names are eligible for replacement by Scenario.prepare.
        config["name"] = ("DU-34 " + config["name"] if part == "insurance" else "DU-34 Dispatch " + slot)
        config.pop("effective_from")
        config.pop("effective_until")
    if part == "dispatch":
        aliases = {uid: name for name, uid in case.data["agents"].items()}
        for row in case.data["decisions"]:
            row["tags"] = [row["phase"] + "-" + aliases[row["agent_id"]]]
        return seed_eb06.seed(case, phase)

    rows = case.data["decisions"]
    inspections = [r for r in rows if r["category"] == "inspect"]
    others = [r for r in rows if r["category"] != "inspect"]
    # The twentieth inspection is the 35th receipt. Preview measures that opening.
    case.data["decisions"] = inspections[:19] + others[:15] + inspections[19:] + others[15:]
    ids = seed_eb01.seed(case)
    by_category = [[r for r in rows if r["category"] == category]
                   for category in case.data["spaces"]["donor"]["categories"]]
    for i in range(150):
        # Keep every category within the API's 100-receipt provenance window.
        samples = by_category[i % len(by_category)]
        original = samples[(i // len(by_category)) % len(samples)]
        row = {**original, "reference_id": f"du34-claim-{51+i:04d}",
               "outcome": "override" if i % 25 == 0 else "confirm"}
        case.decide(row)
    stats = api.call("GET", case.path("donor", "transfer/readiness"))
    require(stats["verified_count"] == 200 and stats["accuracy"] == .92 and stats["transfer_ready"],
            "The insurance fixture did not reach 184 confirmations in 200 reviews.")
    return ids


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    arguments(parser)
    parser.add_argument("part", choices=["insurance", "dispatch"])
    parser.add_argument("--slot", default="seed", help="Immutable dispatch seed or two-digit simulation slot")
    parser.add_argument("--dispatch-phase", choices=["baseline", "recent", "full"], default="full")
    args = parser.parse_args()
    try:
        api = Api(args.base, args.api_key, args.email)
        try:
            print(json.dumps(prepare(api, args.part, args.slot, args.dispatch_phase)))
        finally:
            api.http.close()
    except (DemoError, httpx.HTTPError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
