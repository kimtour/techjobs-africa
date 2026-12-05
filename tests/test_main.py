import json

import pytest

from ingest.main import approved_source_ids, build_jobs, run_ingestion
from ingest.models import RawJob, SourceHealthStatus


class _SuccessfulAdapter:
    crawl_complete = True

    def fetch(self) -> list[RawJob]:
        return [
            RawJob(
                source_id="elevolt",
                external_id="1",
                title="Product Manager",
                company="Example Technologies",
                location="Nairobi, Kenya",
                source_url="https://jobs.example.com/1",
                apply_url="https://jobs.example.com/1",
            )
        ]


class _FailingAdapter:
    def fetch(self) -> list[RawJob]:
        raise RuntimeError("temporary source outage")


def test_approved_sources_exclude_discovery_and_disabled_sources():
    assert approved_source_ids() == [
        "jsearch",
        "expertini",
        "myjobmag",
        "corporate_staffing",
        "brightermonday",
        "fuzu",
        "openedcareer",
        "elevolt",
        "camunda",
        "blacksmith",
        "sdg",
        "himalayas",
        "hiringcafe",
        "wellfound",
    ]


def test_run_isolates_a_failed_source_and_writes_static_output(tmp_path):
    health = run_ingestion(
        tmp_path,
        source_ids=["elevolt", "myjobmag"],
        adapters={"elevolt": _SuccessfulAdapter, "myjobmag": _FailingAdapter},
    )

    assert health["elevolt"].status == SourceHealthStatus.SUCCESS
    assert health["myjobmag"].status == SourceHealthStatus.FAILED
    public_jobs = json.loads((tmp_path / "public/jobs.json").read_text())
    assert public_jobs["jobs"][0]["category"] == "Technical Product"
    assert "description" not in public_jobs["jobs"][0]


@pytest.mark.parametrize("retired_source", ["employer_old", "ashby", "jobicy", "remoteok"])
def test_retired_sources_are_removed_from_saved_state_and_public_output(tmp_path, retired_source):
    from ingest.models import CanonicalJob

    original = build_jobs(_SuccessfulAdapter().fetch())[0].model_dump(mode="json")
    retired = {**original, "job_id": f"{retired_source}:1", "sources": [retired_source]}
    cross_listed = {
        **original,
        "sources": ["elevolt", retired_source],
        "employer_id": "old-company",
        "employer_sectors": ["Banks"],
        "direct_employer": True,
    }
    (tmp_path / "canonical").mkdir()
    (tmp_path / "canonical/jobs.json").write_text(json.dumps({"jobs": [retired, cross_listed]}))
    (tmp_path / "state").mkdir()
    (tmp_path / "state/health.json").write_text(
        json.dumps({"sources": {retired_source: {"status": "SUCCESS"}}})
    )
    (tmp_path / "state/source-baselines.json").write_text(json.dumps({retired_source: [100]}))

    run_ingestion(tmp_path, source_ids=["elevolt"], adapters={"elevolt": _SuccessfulAdapter})

    saved = json.loads((tmp_path / "canonical/jobs.json").read_text())["jobs"]
    assert [job["job_id"] for job in saved] == [original["job_id"]]
    assert saved[0]["sources"] == ["elevolt"]
    CanonicalJob.model_validate(saved[0])
    assert "direct_employer" not in saved[0]
    public = json.loads((tmp_path / "public/jobs.json").read_text())["jobs"]
    assert [job["job_id"] for job in public] == [original["job_id"]]
    assert retired_source not in (tmp_path / "state/health.json").read_text()
    assert retired_source not in (tmp_path / "state/source-baselines.json").read_text()


def test_build_jobs_rejects_unclassified_job_from_a_technical_source_page():
    raw = RawJob(
        source_id="corporate_staffing",
        external_id="source-scoped-1",
        title="Role without a known keyword",
        source_url="https://example.com/source-scoped-1",
        apply_url="https://example.com/source-scoped-1",
    )

    jobs = build_jobs([raw])

    assert jobs == []


def test_build_jobs_rejects_non_technical_brightermonday_listing():
    raw = RawJob(
        source_id="brightermonday",
        external_id="human-resources-business-partner",
        title="Human Resources Business Partner",
        source_url="https://example.com/human-resources-business-partner",
        apply_url="https://example.com/human-resources-business-partner",
    )

    assert build_jobs([raw]) == []


def test_build_jobs_rejects_technical_title_paired_with_non_technical_url():
    raw = RawJob(
        source_id="brightermonday",
        external_id="malformed-card",
        title="UI/UX Designer",
        source_url="https://example.com/listings/field-sales-representative",
        apply_url="https://example.com/listings/field-sales-representative",
    )

    assert build_jobs([raw]) == []


def test_failed_fetch_preserves_previous_source_and_audit(tmp_path):
    run_ingestion(tmp_path, source_ids=["elevolt"], adapters={"elevolt": _SuccessfulAdapter})
    previous = (tmp_path / "public/jobs.json").read_text()
    old_success = json.loads((tmp_path / "state/health.json").read_text())["sources"]["elevolt"][
        "last_success_at"
    ]
    health = run_ingestion(tmp_path, source_ids=["elevolt"], adapters={"elevolt": _FailingAdapter})
    assert (tmp_path / "public/jobs.json").read_text() == previous
    assert health["elevolt"].model_dump(mode="json")["last_success_at"] == old_success
    run = json.loads((tmp_path / "state/last-run.json").read_text())
    assert run["outcome"] == "BLOCKED"
    assert run["sources"]["elevolt"]["health"]["error_type"] == "RuntimeError"
    assert "temporary source outage" not in json.dumps(run)
    assert (
        len(next((tmp_path / "state/fetch-history").glob("*.jsonl")).read_text().splitlines()) == 2
    )


def test_empty_result_is_suspicious_and_does_not_erase_jobs(tmp_path):
    class Empty(_SuccessfulAdapter):
        def fetch(self):
            return []

    run_ingestion(tmp_path, source_ids=["elevolt"], adapters={"elevolt": _SuccessfulAdapter})
    health = run_ingestion(tmp_path, source_ids=["elevolt"], adapters={"elevolt": Empty})
    assert health["elevolt"].status == SourceHealthStatus.PARTIAL
    assert len(json.loads((tmp_path / "public/jobs.json").read_text())["jobs"]) == 1


def test_partial_fetch_retains_unseen_jobs(tmp_path):
    class Partial(_SuccessfulAdapter):
        crawl_complete = False

        def fetch(self):
            return [super().fetch()[0].model_copy(update={"external_id": "2"})]

    run_ingestion(tmp_path, source_ids=["elevolt"], adapters={"elevolt": _SuccessfulAdapter})

    # A second healthy source lets the mixed candidate publish safely.
    class MyJobMag(_SuccessfulAdapter):
        def fetch(self):
            return [super().fetch()[0].model_copy(update={"source_id": "myjobmag"})]

    health = run_ingestion(
        tmp_path,
        source_ids=["elevolt", "myjobmag"],
        adapters={"elevolt": Partial, "myjobmag": MyJobMag},
    )
    assert health["elevolt"].status == SourceHealthStatus.PARTIAL
    ids = {
        job["job_id"] for job in json.loads((tmp_path / "canonical/jobs.json").read_text())["jobs"]
    }
    assert {"elevolt:1", "elevolt:2"} <= ids
    assert not health["elevolt"].safe_to_process_absences


def test_unchanged_fetch_logs_without_requesting_deployment(tmp_path):
    for _ in range(2):
        run_ingestion(tmp_path, source_ids=["elevolt"], adapters={"elevolt": _SuccessfulAdapter})
    run = json.loads((tmp_path / "state/last-run.json").read_text())
    assert run["public_changed"] is False
    assert run["sources"]["elevolt"]["new_jobs"] == 0
    assert run["sources"]["elevolt"]["updated_jobs"] == 0


def test_cooldown_does_not_contact_source(tmp_path):
    from datetime import UTC, datetime, timedelta

    run_ingestion(tmp_path, source_ids=["elevolt"], adapters={"elevolt": _SuccessfulAdapter})
    path = tmp_path / "state/health.json"
    saved = json.loads(path.read_text())
    saved["sources"]["elevolt"]["next_allowed_at"] = (
        datetime.now(UTC) + timedelta(hours=2)
    ).isoformat()
    path.write_text(json.dumps(saved))

    def must_not_construct():
        raise AssertionError("cooldown contacted the source")

    health = run_ingestion(
        tmp_path, source_ids=["elevolt"], adapters={"elevolt": must_not_construct}
    )
    assert health["elevolt"].stop_reason == "retry_after_cooldown"
    assert health["elevolt"].error_type is None
    assert health["elevolt"].requests_made == 0


def test_supported_absence_requires_three_complete_crawls_and_never_counts_failures(
    tmp_path, monkeypatch
):
    import yaml

    import ingest.main as main

    config = yaml.safe_load(main.CONFIG_PATH.read_text())
    for source in config["sources"]:
        if source["id"] == "myjobmag":
            source["supports_absence_expiry"] = True
    config_path = tmp_path / "sources.yaml"
    config_path.write_text(yaml.safe_dump(config))
    monkeypatch.setattr(main, "CONFIG_PATH", config_path)

    class MyJobMag(_SuccessfulAdapter):
        remaining = 10

        def fetch(self):
            return [
                RawJob(
                    source_id="myjobmag",
                    external_id=str(i),
                    title=f"Product Manager {i}",
                    company="Example Technologies",
                    location="Nairobi, Kenya",
                    source_url=f"https://jobs.example.com/{i}",
                    apply_url=f"https://jobs.example.com/{i}",
                )
                for i in range(self.remaining)
            ]

    run_ingestion(tmp_path, source_ids=["myjobmag"], adapters={"myjobmag": MyJobMag})
    MyJobMag.remaining = 9
    for _ in range(2):
        health = run_ingestion(tmp_path, source_ids=["myjobmag"], adapters={"myjobmag": MyJobMag})
        assert health["myjobmag"].safe_to_process_absences
        assert len(json.loads((tmp_path / "public/jobs.json").read_text())["jobs"]) == 10
    run_ingestion(tmp_path, source_ids=["myjobmag"], adapters={"myjobmag": _FailingAdapter})
    occurrence = next(
        x
        for x in json.loads((tmp_path / "state/occurrences.json").read_text())["occurrences"]
        if x["job_id"] == "myjobmag:9"
    )
    assert occurrence["missed_crawls"] == 2
    run_ingestion(tmp_path, source_ids=["myjobmag"], adapters={"myjobmag": MyJobMag})
    assert len(json.loads((tmp_path / "public/jobs.json").read_text())["jobs"]) == 9


def test_http_metrics_are_persisted_per_source_without_descriptions(tmp_path):
    import httpx

    from ingest.adapters.employer_boards import AshbyEmployerAdapter

    def handler(request):
        return httpx.Response(
            200,
            json={
                "jobs": [
                    {
                        "id": "x",
                        "isListed": True,
                        "title": "Software Engineer",
                        "location": "Remote · Kenya",
                        "isRemote": True,
                        "jobUrl": "https://jobs.ashbyhq.com/camunda/x",
                        "applyUrl": "https://jobs.ashbyhq.com/camunda/x",
                        "descriptionHtml": "private description",
                    }
                ]
            },
        )

    health = run_ingestion(
        tmp_path,
        source_ids=["camunda"],
        adapters={
            "camunda": lambda: AshbyEmployerAdapter(
                "camunda", httpx.Client(transport=httpx.MockTransport(handler))
            )
        },
    )
    assert health["camunda"].pages_fetched == health["camunda"].requests_made == 1
    assert health["camunda"].http_status_counts == {"200": 1}
    run = json.loads((tmp_path / "state/last-run.json").read_text())
    assert len(run["sources"]["camunda"]["requests"]) == 1
    request_log = next((tmp_path / "state/request-history").glob("*.jsonl"))
    assert json.loads(request_log.read_text())["source_id"] == "camunda"
    assert "private description" not in str(list(tmp_path.rglob("*")))
    for path in tmp_path.rglob("*.json*"):
        assert "private description" not in path.read_text()


def test_retired_bebee_removed_and_other_sources_preserved(tmp_path):
    from ingest.normalize.canonicalize import canonicalize_raw_job

    other = _SuccessfulAdapter().fetch()[0]
    retired = other.model_copy(update={"source_id": "bebee", "external_id": "retired"})
    kept = canonicalize_raw_job(other)
    kept.sources.append("bebee")
    rows = [canonicalize_raw_job(retired).model_dump(mode="json"), kept.model_dump(mode="json")]
    (tmp_path / "canonical").mkdir()
    (tmp_path / "canonical/jobs.json").write_text(json.dumps({"jobs": rows}))
    (tmp_path / "state").mkdir()
    (tmp_path / "state/health.json").write_text(json.dumps({"sources": {"bebee": {}}}))
    (tmp_path / "state/source-baselines.json").write_text(json.dumps({"bebee": [125]}))

    run_ingestion(tmp_path, source_ids=["elevolt"], adapters={"elevolt": _SuccessfulAdapter})
    jobs = json.loads((tmp_path / "public/jobs.json").read_text())["jobs"]
    assert {job["job_id"] for job in jobs} == {"elevolt:1"}
    assert jobs[0]["sources"] == ["elevolt"]
    assert "bebee" not in json.loads((tmp_path / "state/health.json").read_text())["sources"]
    assert "bebee" not in json.loads((tmp_path / "state/source-baselines.json").read_text())


def test_paused_blocked_source_retains_records_without_requests_or_recurring_alert(tmp_path):
    from ingest.normalize.canonicalize import canonicalize_raw_job

    job = canonicalize_raw_job(
        RawJob(
            source_id="expertini",
            external_id="old",
            title="Software Engineer",
            location="Kenya",
            source_url="https://example.com/old",
            apply_url="https://example.com/old",
        )
    )
    (tmp_path / "canonical").mkdir()
    (tmp_path / "canonical/jobs.json").write_text(
        json.dumps({"jobs": [job.model_dump(mode="json")]})
    )

    def forbidden():
        raise AssertionError("Paused blocked source must not be contacted")

    health = run_ingestion(
        tmp_path,
        source_ids=["expertini", "elevolt"],
        adapters={"expertini": forbidden, "elevolt": _SuccessfulAdapter},
    )
    assert "expertini" not in health
    run = json.loads((tmp_path / "state/last-run.json").read_text())
    assert not run["needs_attention"]
    assert (
        run["sources"]["expertini"]["health"]["stop_reason"]
        == "access_blocked_pending_authorized_feed"
    )
    assert run["sources"]["expertini"]["retained_jobs"] == 1
    ids = {j["job_id"] for j in json.loads((tmp_path / "public/jobs.json").read_text())["jobs"]}
    assert "expertini:old" in ids


def test_myjobmag_shared_advert_keeps_explicit_it_vacancy_and_checks_url():
    raw = RawJob(
        source_id="myjobmag",
        external_id="shared-advert",
        title=(
            "Transport Manager, Accounts Clerk, Receptionist, "
            "IT Trainer and Cosmetology Trainer at Petanns Kenya"
        ),
        source_url="https://www.myjobmag.co.ke/job/transport-manager-accounts-clerk-receptionist-it-trainer-and-cosmetology-trainer-petanns-kenya",
        apply_url="https://www.myjobmag.co.ke/job/transport-manager-accounts-clerk-receptionist-it-trainer-and-cosmetology-trainer-petanns-kenya",
    )
    jobs = build_jobs([raw])
    assert len(jobs) == 1
    assert jobs[0].job_id == "myjobmag:shared-advert"
    assert jobs[0].category == "IT Operations"
    assert jobs[0].category_source == "mixed_title_rule"
    assert str(jobs[0].preferred_apply_url) == str(raw.apply_url)
    assert (
        build_jobs(
            [
                raw.model_copy(
                    update={
                        "source_url": "https://www.myjobmag.co.ke/job/receptionist-other-company"
                    }
                )
            ]
        )
        == []
    )


def test_fetch_audit_records_minimal_filter_reasons(tmp_path):
    class MixedAdapter(_SuccessfulAdapter):
        def fetch(self):
            technical = super().fetch()[0]
            return [
                technical,
                technical.model_copy(
                    update={"external_id": "unknown", "title": "Role without technical evidence"}
                ),
                technical.model_copy(
                    update={"external_id": "accounts", "title": "Accounts Assistant"}
                ),
            ]

    run_ingestion(tmp_path, source_ids=["elevolt"], adapters={"elevolt": MixedAdapter})
    run = json.loads((tmp_path / "state/last-run.json").read_text())
    assert run["sources"]["elevolt"]["filtered_jobs"] == 2
    rejected = json.loads((tmp_path / "state/classification/elevolt.json").read_text())[
        "filtered_jobs"
    ]
    assert rejected == [
        {
            "external_id": "unknown",
            "title": "Role without technical evidence",
            "reason": "unclassified_title_or_unverified_context",
        },
        {
            "external_id": "accounts",
            "title": "Accounts Assistant",
            "reason": "non_technical_function",
        },
    ]


def test_url_exclusions_do_not_mistake_the_explicit_employer_for_the_job_function():
    raw = RawJob(
        source_id="openedcareer",
        external_id="agency-1",
        title="Software Architect at Human Resources Partners",
        company="Human Resources Partners",
        source_url="https://example.com/software-architect-human-resources-partners",
        apply_url="https://example.com/software-architect-human-resources-partners",
    )
    assert len(build_jobs([raw])) == 1
    assert (
        build_jobs(
            [
                raw.model_copy(
                    update={
                        "source_url": "https://example.com/field-sales-representative-human-resources-partners"
                    }
                )
            ]
        )
        == []
    )


def test_shared_technical_adverts_are_not_limited_to_one_publisher():
    for source in ("corporate_staffing", "openedcareer", "brightermonday", "fuzu", "elevolt"):
        raw = RawJob(
            source_id=source,
            external_id="bundle",
            title="Receptionist, IT Trainer and Driver",
            source_url="https://example.com/receptionist-it-trainer-and-driver",
            apply_url="https://example.com/receptionist-it-trainer-and-driver",
        )
        assert build_jobs([raw])[0].category == "IT Operations"
