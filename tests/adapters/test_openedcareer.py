import httpx

from ingest.adapters.openedcareer import OpenedCareerAdapter, parse_listing_page
from ingest.main import build_jobs

CARD = """
<article data-testid="job-card">
  <h2><a href="/jobs/{job_id}/listing">{title}</a></h2>
  <p>Example Ltd</p>
  <ul><li data-tone="grey">Nairobi</li><li data-tone="blue">New today</li></ul>
</article>
"""


def test_public_job_cards_use_native_ids_and_kenya_pagination():
    urls = []

    def fetch(request):
        urls.append(str(request.url))
        if request.url.params["page"] == "1":
            return httpx.Response(
                200,
                text=CARD.format(job_id=17, title="Software Engineer")
                + '<nav aria-label="Pages"><a href="/jobs?page=2">Next →</a></nav>',
            )
        return httpx.Response(200, text=CARD.format(job_id=29, title="Human Resources Manager"))

    with httpx.Client(transport=httpx.MockTransport(fetch)) as client:
        adapter = OpenedCareerAdapter(client, request_delay_seconds=0)
        jobs = adapter.fetch()

    assert adapter.crawl_complete
    assert [job.external_id for job in jobs] == ["17", "29"]
    assert [job.job_id for job in build_jobs(jobs)] == ["openedcareer:17"]
    assert jobs[0].company == "Example Ltd"
    assert jobs[0].location == "Nairobi"
    assert jobs[0].published_date
    assert urls == [
        "https://openedcareer.com/jobs?country=KE&page=1",
        "https://openedcareer.com/jobs?country=KE&page=2",
    ]


def test_parser_ignores_non_listing_articles():
    jobs, next_page = parse_listing_page('<article><a href="/jobs/1/test">Engineer</a></article>')
    assert jobs == []
    assert next_page is None
