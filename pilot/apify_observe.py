"""Inspect Apify benchmark runs without initiating searches."""

import json
import os
from collections import defaultdict

from pilot.apify_benchmark import CAPS, free_usage
from pilot.apify_preflight import get


def main():
    token = os.environ["APIFY_TOKEN"]
    cap, used = free_usage(token)
    actors = {get("acts/" + slug.replace("/", "~"), token)["id"]: slug for slug in CAPS}
    counts = defaultdict(list)
    fields = ("id", "status", "startedAt", "finishedAt", "usageTotalUsd", "chargedEventCounts")
    for run in get("actor-runs?limit=100&desc=true", token)["items"]:
        slug = actors.get(run["actId"])
        if slug and run["startedAt"] >= "2026-12-08T16:32:12":
            detail = get("actor-runs/" + run["id"], token)
            counts[slug].append({field: detail.get(field) for field in fields})
    print(json.dumps({"monthly_max": cap, "monthly_used": used, "actors": counts}, indent=2))


if __name__ == "__main__":
    main()
