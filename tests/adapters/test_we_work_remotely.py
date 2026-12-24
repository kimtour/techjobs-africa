from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from xml.etree import ElementTree

import httpx

from ingest.adapters.we_work_remotely import FEED, WeWorkRemotelyAdapter


def test_fetch_requires_full_time_and_explicit_african_hiring_geography():
    rss = ElementTree.Element("rss")
    channel = ElementTree.SubElement(rss, "channel")
    ElementTree.SubElement(channel, "title").text = "We Work Remotely: Remote jobs"
    now = datetime.now(UTC)

    for slug, country, role_type, expired in (
        ("eligible", "🇰🇪 Kenya, and 🇿🇦 South Africa", "Full-Time", False),
        ("outside-africa", "🇺🇸 United States", "Full-Time", False),
        ("ambiguous-worldwide", "", "Full-Time", False),
        ("contract", "🇿🇦 South Africa", "Contract", False),
        ("expired", "🇿🇦 South Africa", "Full-Time", True),
    ):
        guid = f"https://weworkremotely.com/remote-jobs/{slug}"
        item = ElementTree.SubElement(channel, "item")
        for field, value in {
            "title": "Example: Software Engineer",
            "guid": guid,
            "link": f"{guid}?utm_source=rss",
            "type": role_type,
            "country": country,
            "region": "Anywhere in the World",
            "pubDate": format_datetime(now - timedelta(days=2)),
            "expires_at": format_datetime(now + timedelta(days=-1 if expired else 1)),
        }.items():
            ElementTree.SubElement(item, field).text = value

    def respond(request):
        assert str(request.url) == FEED
        return httpx.Response(200, content=ElementTree.tostring(rss))

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        adapter = WeWorkRemotelyAdapter(client)
        jobs = adapter.fetch()

    assert adapter.crawl_complete
    assert len(jobs) == 1
    job = jobs[0]
    assert job.external_id == "eligible"
    assert job.location == "Remote · Kenya"
    assert job.source_publisher == "We Work Remotely"
    assert str(job.apply_url).endswith("/eligible?utm_source=rss")
