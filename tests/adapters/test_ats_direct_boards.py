import json

import httpx
import pytest

from pilot import ats_direct as ats


@pytest.mark.parametrize(
    "location,mode,body,expected",
    [
        ("Nairobi", "hybrid", "", (True, False, "Kenya")),
        ("Nairobi", "unspecified", "", (True, False, "Kenya")),
        ("Kenya", "remote", "", (True, True, "Kenya only")),
        ("Ghana and Nigeria", "remote", "", (False, True, "Ghana and Nigeria")),
        ("Worldwide", "remote", "", (True, True, "Worldwide")),
        ("Africa", "remote", "", (True, True, "Africa")),
        ("EMEA hours", "remote", "", "review"),
        ("Remote", "remote", "", "review"),
        ("Nairobi", "remote", "Must be based in Portugal", None),
        ("Ghana", "hybrid", "", None),
    ],
)
def test_eligibility(location, mode, body, expected):
    assert ats.geo(location, mode, body) == expected


def test_gh_identifiers():
    assert ats.match_url("https://example.org/jobs?utm_source=abc&gh_jid=7") != ats.match_url(
        "https://example.org/jobs?gh_jid=8"
    )


@pytest.mark.parametrize("source", ["Ashby", "Workable"])
def test_failed_read_preserves_accepted_rows(tmp_path, monkeypatch, source):
    monkeypatch.setattr(ats, "CACHE", tmp_path)
    board = "global" if source == "Workable" else "test"
    previous = ats.refresh(source, board, lambda: (1, [{"id": "stable"}]))
    path = next(tmp_path.glob("*.json"))
    previous["next"] = 0
    path.write_text(json.dumps(previous))

    def failure():
        if source == "Workable":
            stream = httpx.MockTransport(
                lambda request: httpx.Response(200, content=b"<source><job>")
            )
            with httpx.Client(transport=stream) as client:
                return ats.workable(client)
        raise httpx.ReadTimeout("timeout")

    result = ats.refresh(source, board, failure)
    assert result["rows"] == previous["rows"]
    assert result["status"] != "complete"
    assert ats.refresh(source, board, lambda: pytest.fail("unexpected retry")) == result


def test_elapsed_deadline_and_workable_url():
    args = ("Workable", "Example", "ref", "Software Engineer", "Example", "Kenya", "remote")
    url = "https://apply.workable.com/j/ref?utm_source=feed"
    assert ats.candidate(*args, "Application deadline 26 September 2020", url) is None
    assert ats.candidate(*args, "", url)["url"] == url


def test_remote_country_in_duties_and_conflicting_duty_station():
    args = ("Ashby", "Example", "123", "Software Engineer", "Example")
    r = ats.candidate(
        *args,
        "Remote",
        "remote",
        "Candidates must reside in Ghana and Nigeria.",
        "https://example.org/123",
    )
    assert r["africa_remote"] and not r["kenya"]
    assert r["evidence"] == "Candidates must reside in Ghana and Nigeria"
    assert ats.geo("Kenya", "hybrid", "You must work in Germany.") is None


def test_absence_after_complete_refresh_and_stable_first_seen(tmp_path, monkeypatch):
    monkeypatch.setattr(ats, "CACHE", tmp_path)
    first = ats.refresh("Greenhouse", "board", lambda: (2, [{"id": "keep"}, {"id": "absent"}]))
    path = next(tmp_path.glob("*.json"))
    first["next"] = 0
    path.write_text(json.dumps(first))
    updated = ats.refresh("Greenhouse", "board", lambda: (1, [{"id": "keep"}]))
    assert updated["rows"] == first["rows"][:1]


def test_workable_complete_compressed_feed_preserves_link():
    import gzip

    url = "https://apply.workable.com/j/ABC?utm_source=feed&amp;source_id=8"
    body = (
        "<source><job><title>Software Engineer</title><company>Example</company>"
        "<referencenumber>ABC</referencenumber><city>Nairobi</city><country>KE</country>"
        f"<url>{url}</url><remote>true</remote></job></source>"
    )

    def respond(request):
        assert request.headers["Accept-Encoding"] == "gzip"
        return httpx.Response(
            200, headers={"Content-Encoding": "gzip"}, content=gzip.compress(body.encode())
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        count, rows = ats.workable(client)
    assert count == 1
    assert rows[0]["url"] == url.replace("&amp;", "&")
    assert rows[0]["kenya"] and rows[0]["africa_remote"]
    assert "source_id=8" in ats.match_url(rows[0]["url"])
