"""Production ATS snapshots and protected-feed precedence."""

import hashlib
import json
import time
from datetime import datetime
from pathlib import Path

import httpx

from ingest.ats_search import collect_search
from ingest.models import CanonicalJob
from pilot.ats_direct import board_jobs, match_url, norm, refresh, save, workable
from pilot.public_feeds import EXTRA_FEEDS, public_board
from pilot.schema import canonical
from pilot.search_discovery import posting_key

SOURCE = "ats-direct"
# Preserve the once-a-day allowance across the local pilot and the first hosted run.
WORKABLE_FIRST_ALLOWED = datetime.fromisoformat("2026-12-09T11:14:42+03:00").timestamp()


def repair_workable_checkpoint(cache: Path) -> None:
    # Run 48096758643 stored the Genesis board in the legacy global slot.
    # Identify that exact attempt so a legitimate global snapshot is preserved.
    legacy = cache / "60ad359f2fb59bb3.json"
    if not legacy.exists():
        return
    state = json.loads(legacy.read_text())
    if state.get("attempt_at") != 1796744575.6864305:
        return
    board = "genesis-analytics"
    key = hashlib.sha256(f"Workable:{board}".encode()).hexdigest()[:16]
    target = cache / f"{key}.json"
    if not target.exists():
        state.update(board=board, next=state["attempt_at"] + 21600)
        save(target, state)
    save(legacy, {})


def collect(state_dir: Path):
    cache = state_dir / SOURCE
    cache.mkdir(parents=True, exist_ok=True)
    repair_workable_checkpoint(cache)
    boards = json.loads(Path("pilot/boards.json").read_text())
    states = []
    start = time.time()
    with httpx.Client(timeout=60, follow_redirects=True) as client:
        for ats, entries in boards.items():
            for board in entries:
                states.append(
                    refresh(
                        ats,
                        board,
                        lambda: (
                            public_board if ats in EXTRA_FEEDS or ats == "Workable" else board_jobs
                        )(client, ats, board),
                        cache=cache,
                    )
                )
        states.append(
            refresh(
                "Workable",
                "global",
                lambda: workable(client),
                cache=cache,
                first_allowed=WORKABLE_FIRST_ALLOWED,
            )
        )
    attempted = [s for s in states if s.get("attempt_at", 0) >= start]
    accepted = any(s.get("status") == "complete" for s in attempted or states)
    failures = [
        f"{s['ats']}/{s['board']}: {s['status']}" for s in attempted if s["status"] != "complete"
    ]
    public_path = state_dir.parent / "public/jobs.json"
    baseline = json.loads(public_path.read_text())["jobs"] if public_path.exists() else []
    # Direct feed records and protected feeds take precedence. Previous search
    # results are reverified when they turn up in the next search.
    direct_rows = [row for state in states for row in state.get("rows", [])]
    direct_ids = {f"{SOURCE}:{row['id']}" for row in direct_rows}
    baseline = [
        job for job in baseline if SOURCE not in job["sources"] or job["job_id"] in direct_ids
    ]
    baseline.extend(
        canonical(row).model_dump(mode="json") for row in direct_rows if not row["review"]
    )
    with httpx.Client(timeout=10) as client:
        discovered = collect_search(state_dir, baseline, client)
    states.append({"rows": discovered})
    candidates = {}
    requisitions = {}
    for state in states:
        for row in state.get("rows", []):
            if row["review"]:
                continue
            posting = canonical(row)
            requisition = (norm(row["company"]), row.get("requisition"))
            key = (
                requisitions.get(requisition, posting.job_id) if requisition[1] else posting.job_id
            )
            if key in candidates:
                prior = candidates[key].ats_posting
                other = posting.ats_posting
                prior.kenya_eligible |= other.kenya_eligible
                prior.africa_remote_eligible |= other.africa_remote_eligible
                for attr in ("source_location", "eligible_geography"):
                    combined = "; ".join(
                        dict.fromkeys([getattr(prior, attr), getattr(other, attr)])
                    )
                    setattr(prior, attr, combined)
            else:
                candidates[key] = posting
            if requisition[1]:
                requisitions[requisition] = key
    return list(candidates.values()), accepted, failures, len(attempted)


def suppress_overlaps(jobs: list[CanonicalJob]) -> list[CanonicalJob]:
    """ATS never replaces a protected record or changes its fields."""

    def identity(job):
        return norm(job.hiring_company or job.posting_company or ""), norm(job.title)

    protected = [job for job in jobs if SOURCE not in job.sources]
    names = {identity(job) for job in protected}
    urls = {match_url(str(job.preferred_apply_url)) for job in protected}
    workable_keys = {
        key
        for job in protected
        if (key := posting_key(str(job.preferred_apply_url))) and key[0] == "Workable"
    }
    for job in jobs:
        if SOURCE not in job.sources or not job.ats_posting:
            continue
        links = {
            match_url(job.ats_posting.exact_apply_url),
            match_url(str(job.ats_posting.original_url)),
        }
        key = posting_key(str(job.ats_posting.original_url))
        if links & urls or identity(job) in names or key in workable_keys:
            continue
        if key and key[0] == "Workable":
            workable_keys.add(key)
        urls.update(links)
        protected.append(job)
    return protected
