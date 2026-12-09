"""Publish employer-verified search discoveries through ATS Direct."""

import hashlib
import json
import os
from datetime import UTC, datetime, timedelta

import httpx

from ingest.ats_apify import CAPS, QUERY_REVISION, discover
from pilot.ats_direct import save
from pilot.search_discovery import DiscoveryError, load_workable, posting_key, verify

SEARCH_INTERVAL = timedelta(days=7)


def collect_search(state_dir, baseline, client, now=None):
    """Reuse verified records during cooldown and retry Workable leads when available."""
    now = now or datetime.now(UTC)
    token = os.environ.get("APIFY_TOKEN", "").strip()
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
    attempt_due = state.get("discovery") != "apify" or now.timestamp() >= state.get(
        "next_attempt", 0
    )
    actors = tuple(CAPS) if attempt_due else ()
    if not actors and state.get("query_revision", 0) < QUERY_REVISION:
        # An HTTP 400 at launch did not start or charge the Actor. Only retry
        # those rejections when the query configuration has been corrected.
        actors = tuple(
            run["actor"]
            for run in state.get("usage", {}).get("actors", [])
            if run.get("http_status") == 400 and not run.get("run_id") and run.get("actor") in CAPS
        )
    workable_rows = load_workable(state_dir.parent, now)
    snapshot = None
    if workable_rows is not None:
        digest = hashlib.sha256(b"Workable:global").hexdigest()[:16]
        snapshot = json.loads((state_dir / "ats-direct" / f"{digest}.json").read_text())[
            "attempt_at"
        ]
    if token and actors and not leads:
        # Persist the retry gate before sending queries. Account limits also apply
        # if this workflow is interrupted before candidate state can be persisted.
        state.update(discovery="apify", query_revision=QUERY_REVISION)
        if attempt_due:
            state["next_attempt"] = (now + SEARCH_INTERVAL).timestamp()
        save(path, state)
        try:
            actor_hits, usage = discover(token, now, actors)
            print(f"ATS Direct Apify usage: {json.dumps(usage)}", flush=True)
            hits = sorted(set().union(*actor_hits.values()))
            if hits:
                workable_hits = [] if attempt_due else state.get("workable_hits", [])
                state["workable_hits"] = list(
                    dict.fromkeys(
                        [
                            *workable_hits,
                            *(
                                url
                                for url in hits
                                if (key := posting_key(url)) and key[0] == "Workable"
                            ),
                        ]
                    )
                )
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
                workable_snapshot=snapshot,
                usage=usage,
            )
            current_ids = {job["job_id"] for job in baseline}
            new = [
                job
                for job in report["jobs"]
                if f"ats-direct:{job['id']}" not in current_ids and job["id"] not in previous
            ]
            print(
                "ATS Direct Apify verification: "
                + json.dumps(
                    {
                        "window_start": report["window_start"],
                        "window_end": report["window_end"],
                        "verified": report["unique_verified"],
                        "by_provider": {k: v for k, v in report["by_provider"].items() if v},
                        "jobs": new,
                    }
                ),
                flush=True,
            )
        except DiscoveryError as exc:
            print(f"ATS Direct Apify skipped: {exc}", flush=True)
        except (httpx.HTTPError, ValueError, KeyError, TypeError, SyntaxError) as exc:
            print(f"ATS Direct Apify could not complete ({type(exc).__name__}).", flush=True)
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
