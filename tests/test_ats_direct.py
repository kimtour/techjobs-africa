import json
from pathlib import Path

import pytest

from ingest import main
from ingest.models import CanonicalJob
from pilot.schema import canonical


def incoming(posting_id, title):
    url = f"https://apply.workable.com/j/{posting_id}?utm_source=feed"
    return canonical(
        dict(
            id=f"Workable:Example:{posting_id}",
            title=title,
            company="Example",
            category="Software Engineering",
            location="Nairobi, Kenya",
            workplace="remote",
            geography="Kenya only",
            evidence="Remote within Kenya",
            url=url,
            apply=url,
            ats="Workable",
            kenya=True,
            africa_remote=True,
            published="",
            updated="",
            first_seen="2026-12-08T09:00:00Z",
        )
    )


def test_cutover_preserves_protected_records_and_suppresses_future_duplicates(
    tmp_path, monkeypatch
):
    protected = incoming("duplicate", "Software Engineer").model_copy(
        update={"job_id": "hiringcafe:example", "sources": ["hiringcafe"], "ats_posting": None}
    )
    retired = protected.model_copy(update={"job_id": "jsearch:1", "sources": ["jsearch"]})
    new = incoming("new", "Platform Engineer")
    initial = [protected, retired]
    main._write_json(
        tmp_path / "canonical/jobs.json", {"jobs": [job.model_dump(mode="json") for job in initial]}
    )
    monkeypatch.setattr(
        main,
        "collect_ats",
        lambda _: ([incoming("duplicate", protected.title), new], True, ["Ashby: Timeout"], 2),
    )
    main.run_ingestion(tmp_path, source_ids=["ats-direct"])

    def read_jobs(path: Path):
        return {
            job["job_id"]: CanonicalJob.model_validate(job)
            for job in json.loads(path.read_text())["jobs"]
        }

    public = read_jobs(tmp_path / "public/jobs.json")
    assert public == {protected.job_id: protected, new.job_id: new}
    assert public[new.job_id].ats_posting.exact_apply_url.endswith("?utm_source=feed")
    assert not any("jsearch" in key for key in read_jobs(tmp_path / "canonical/jobs.json"))
    with pytest.raises(ValueError, match="retired"):
        main.run_ingestion(tmp_path, source_ids=["jsearch"])


def test_workable_employer_and_global_feed_have_independent_checkpoints(tmp_path):
    from pilot.ats_direct import refresh

    employer = refresh("Workable", "genesis-analytics", lambda: (2, []), cache=tmp_path)
    global_feed = refresh("Workable", "global", lambda: (3, []), cache=tmp_path)
    assert employer["count"] == 2 and global_feed["count"] == 3
    assert employer["next"] - employer["attempt_at"] == 21600
    assert global_feed["next"] - global_feed["attempt_at"] == 86400
