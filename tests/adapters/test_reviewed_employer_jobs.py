from uuid import UUID

from ingest.adapters import reviewed_employer_jobs as source


def test_discovers_new_roles_and_excludes_unverified_candidates(monkeypatch):
    monkeypatch.setattr(source, "ASHBY_ROLES", (("sample", "reviewed", "", "", ""),))
    monkeypatch.setattr(source, "WORKABLE_ROLES", ())

    def record(number, location, **changes):
        identity = str(UUID(int=number))
        link = f"https://jobs.ashbyhq.com/sample/{identity}"
        return {
            "id": identity,
            "title": "Software Engineer",
            "location": location,
            "isListed": True,
            "workplaceType": "Remote",
            "employmentType": "FullTime",
            "jobUrl": link,
            "applyUrl": f"{link}/application",
            **changes,
        }

    records = [
        record(1, "Kenya"),
        record(2, "Remote - Global"),
        record(3, "EMEA"),
        record(4, "Kenya", workplaceType="Hybrid"),
        record(5, "Kenya", employmentType="Contract"),
        record(6, "Kenya", title="Software Engineer - Future Openings"),
        record(7, "Worldwide", descriptionPlain="Must be based in the United States."),
        record(8, "Worldwide", secondaryLocations=[{"location": "London"}]),
        record(9, "Kenya", isListed=False),
    ]
    adapter = source.ReviewedEmployerJobsAdapter()
    monkeypatch.setattr(adapter, "_board_jobs", lambda _: records)
    assert [(job.external_id, job.location) for job in adapter._discover(set())] == [
        (str(UUID(int=1)), "Remote · Kenya"),
        (str(UUID(int=2)), "Remote · Worldwide"),
    ]
