"""Publish employer-verified search discoveries through ATS Direct."""

import hashlib
import json
import os
from datetime import UTC, datetime, timedelta

import httpx

from pilot.ats_direct import save
from pilot.search_discovery import DiscoveryError, load_workable, posting_key, search, verify

SEARCH_INTERVAL = timedelta(days=7)


def collect_search(state_dir, baseline, client, now=None):
    """Reuse verified records during cooldown and retry Workable leads when available."""
    now = now or datetime.now(UTC)
    token = os.environ.get("SERPAPI_API_KEY", "").strip()
    leads = os.environ.get("ATS_DIRECT_LEADS", "").split()
    if len(leads) > 50 or any(posting_key(url) is None for url in leads):
        raise ValueError("Supply up to 50 supported ATS posting URLs")
    path = state_dir / "ats-direct-search.json"
    state = json.loads(path.read_text()) if path.exists() else {}
    valid_after = now - SEARCH_INTERVAL
    previous = {
        row["id"]: row
        for row in state.get("rows", [])
        if datetime.fromisoformat(row["verified_at"]) > valid_after
    }
    rows = dict(previous)
    attempt_due = now.timestamp() >= state.get("next_attempt", 0)
    workable_rows = load_workable(state_dir.parent, now)
    snapshot = None
    if workable_rows is not None:
        digest = hashlib.sha256(b"Workable:global").hexdigest()[:16]
        snapshot = json.loads((state_dir / "ats-direct" / f"{digest}.json").read_text())[
            "attempt_at"
        ]
    if token and attempt_due and not leads:
        # Persist the retry gate before sending queries. Account limits also apply
        # if this workflow is interrupted before candidate state can be persisted.
        state["next_attempt"] = (now + timedelta(days=1)).timestamp()
        save(path, state)
        try:
            hits, usage = search(client, token)
            state["workable_hits"] = [
                url for url in hits if (key := posting_key(url)) and key[0] == "Workable"
            ]
            accepted = []
            report = verify(hits, baseline, client, workable_rows, now, accepted_rows=accepted)
            for row in accepted:
                old = previous.get(row["id"], {})
                rows[row["id"]] = {
                    **row,
                    "first_seen": old.get("first_seen", now.isoformat()),
                    "verified_at": now.isoformat(),
                }
            state.update(
                next_attempt=(now + SEARCH_INTERVAL).timestamp(),
                workable_snapshot=snapshot,
                usage=usage,
            )
            counts = {
                ats: counts["unique_verified"]
                for ats, counts in report["by_provider"].items()
                if counts["unique_verified"]
            }
            print(
                f"ATS Direct search: {usage['queries']} queries, "
                f"{usage['account_usage_delta']} free credits used, "
                f"{usage['free_searches_remaining']} remaining, verified {counts}",
                flush=True,
            )
        except (DiscoveryError, httpx.HTTPError, ValueError, KeyError, TypeError, SyntaxError):
            print(
                "ATS Direct search could not complete. Recent verified results retained.",
                flush=True,
            )
    elif not leads and workable_rows is not None and snapshot != state.get("workable_snapshot"):
        accepted = []
        verify(
            state.get("workable_hits", []),
            baseline,
            client,
            workable_rows,
            now,
            accepted_rows=accepted,
        )
        for row in accepted:
            old = previous.get(row["id"], {})
            rows[row["id"]] = {
                **row,
                "first_seen": old.get("first_seen", now.isoformat()),
                "verified_at": now.isoformat(),
            }
        state["workable_snapshot"] = snapshot
    if leads:
        accepted = []
        report = verify(leads, baseline, client, workable_rows, now, accepted_rows=accepted)
        for row in accepted:
            old = rows.get(row["id"], {})
            rows[row["id"]] = {
                **row,
                "first_seen": old.get("first_seen", now.isoformat()),
                "verified_at": now.isoformat(),
            }
        print(
            f"ATS Direct manual discovery: verified {report['unique_verified']}/{len(leads)} leads"
        )
    state["rows"] = list(rows.values())
    if leads or token or path.exists():
        save(path, state)
    return state["rows"]
