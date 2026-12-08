"""Public employer feeds and structured posting verification."""

import json
import re
import time
from datetime import UTC, datetime
from urllib.parse import quote, urlsplit
from urllib.robotparser import RobotFileParser

import httpx
from lxml import etree, html

from pilot.ats_direct import candidate, nations

NS = {"tt": "https://teamtailor.com/locations"}
EXTRA_FEEDS = {"JazzHR", "Lever", "Teamtailor", "Breezy HR"}


class RobotsDenied(ValueError):
    pass


def checked_get(client, url):
    parts = urlsplit(url)
    origin = f"https://{parts.netloc}"
    if parts.scheme != "https" or not parts.hostname or parts.username is not None:
        raise ValueError("Invalid public posting URL")
    cache = getattr(client, "_ats_robots", {})
    client._ats_robots = cache
    if origin not in cache:
        response = client.get(origin + "/robots.txt", follow_redirects=False)
        parser = RobotFileParser()
        if response.status_code in (404, 410):
            parser.parse([])
        elif response.status_code == 200:
            parser.parse(response.text.splitlines())
        else:
            raise RobotsDenied("Robots policy could not be checked")
        cache[origin] = parser
    if not cache[origin].can_fetch("TechKazi", url):
        raise RobotsDenied("Robots policy disallows this URL")
    delay = cache[origin].crawl_delay("TechKazi") or 0
    request_times = getattr(client, "_ats_request_times", {})
    client._ats_request_times = request_times
    remaining = request_times.get(origin, 0) + delay - time.monotonic()
    if remaining > 0:
        time.sleep(remaining)
    request_times[origin] = time.monotonic()
    response = client.get(url, follow_redirects=False)
    response.raise_for_status()
    return response


def feed_urls(ats, board):
    token = quote(board, safe="")
    if ats == "JazzHR":
        return f"https://app.jazz.co/feeds/export/jobs/{token}"
    if ats == "Lever":
        hostname, tenant = board.split("/", 1) if "/" in board else ("api.lever.co", board)
        if hostname not in ("api.lever.co", "api.eu.lever.co"):
            raise ValueError("Unknown Lever region")
        return f"https://{hostname}/v0/postings/{quote(tenant, safe='')}?mode=json"
    if not re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+", board):
        raise ValueError("Invalid careers hostname")
    if ats == "Breezy HR" and board.endswith(".breezy.hr"):
        return f"https://{board}/json?verbose=true"
    if ats == "Teamtailor" and board.endswith(".teamtailor.com"):
        return f"https://{board}/jobs.rss"
    raise ValueError("Unknown public feed")


def xml(response, root):
    doc = etree.fromstring(
        response.content, parser=etree.XMLParser(resolve_entities=False, no_network=True)
    )
    if doc.tag != root:
        raise ValueError("Unexpected feed root")
    return doc


def join_parts(values):
    return "; ".join(dict.fromkeys(str(v) for v in values if v))


def public_board(client, ats, board):
    if ats == "Workable":
        return workable_board(client, board)
    endpoint = feed_urls(ats, board)
    response = checked_get(client, endpoint)
    rows = []
    if ats == "JazzHR":
        doc = xml(response, "jobs")
        company = doc.findtext("company") or board
        jobs = doc.findall("job")
        for j in jobs:
            if j.findtext("status") != "Open":
                continue
            url = j.findtext("url")
            location = join_parts(j.findtext(part) for part in ("city", "state", "country"))
            title = j.findtext("title")
            remote = "remote" if re.search(r"\bremote\b", location, re.I) else "unspecified"
            row = candidate(
                ats,
                board,
                j.findtext("id"),
                title,
                company,
                location,
                remote,
                j.findtext("description") or "",
                url,
            )
            if row:
                rows.append(row)
    elif ats == "Teamtailor":
        offset = 0
        while True:
            channel = xml(response, "rss").find("channel")
            if channel is None:
                raise ValueError("Missing RSS channel")
            items = channel.findall("item")
            for item in items:
                loc = join_parts(
                    join_parts(
                        spot.findtext("tt:" + part, namespaces=NS)
                        for part in ("city", "name", "country")
                    )
                    for spot in item.findall("tt:locations/tt:location", namespaces=NS)
                )
                mode = {
                    "fully": "remote",
                    "fully_remote": "remote",
                    "remote": "remote",
                    "hybrid": "hybrid",
                    "none": "onsite",
                }.get((item.findtext("remoteStatus") or "").casefold(), "unspecified")
                row = candidate(
                    ats,
                    board,
                    item.findtext("guid"),
                    item.findtext("title"),
                    channel.findtext("title") or board,
                    loc,
                    mode,
                    item.findtext("description") or "",
                    item.findtext("link"),
                    published=item.findtext("pubDate") or "",
                )
                if row:
                    rows.append(row)
            offset += len(items)
            if len(items) < 100:
                return offset, rows
            if offset >= 500:
                raise ValueError("Incomplete RSS feed")
            response = checked_get(client, f"{endpoint}?offset={offset}")
    else:
        jobs = response.json()
        if not isinstance(jobs, list):
            raise ValueError("Expected a list of postings")
        for j in jobs:
            if ats == "Lever":
                loc = j.get("categories") or {}
                locations = join_parts([loc.get("location"), *loc.get("allLocations", [])])
                created = j.get("createdAt")
                published = (
                    datetime.fromtimestamp(created / 1000, UTC).isoformat() if created else ""
                )
                row = candidate(
                    ats,
                    board.rsplit("/", 1)[-1],
                    j["id"],
                    j["text"],
                    board.rsplit("/", 1)[-1],
                    locations,
                    j.get("workplaceType") or "unspecified",
                    j.get("descriptionPlain") or "",
                    j["hostedUrl"],
                    j.get("applyUrl") or "",
                    published=published,
                )
                if row:
                    row["date_kind"] = "created"
            else:
                locs = j.get("locations") or [j.get("location") or {}]
                remote = any(location.get("is_remote") for location in locs)
                locations = join_parts(
                    join_parts(
                        [loc.get("city"), (loc.get("country") or {}).get("name"), loc.get("name")]
                    )
                    for loc in locs
                )
                row = candidate(
                    ats,
                    board,
                    j["id"],
                    j["name"],
                    j["company"]["name"],
                    locations,
                    "remote" if remote else "unspecified",
                    j.get("description") or "",
                    j["url"],
                    published=j.get("published_date") or "",
                )
            if row:
                rows.append(row)
    return len(jobs), rows


def job_schema(client, url):
    response = checked_get(client, url)
    doc = html.fromstring(response.content)
    postings = []
    for script in doc.xpath('//script[@type="application/ld+json"]/text()'):
        try:
            data = json.loads(script)
        except ValueError:
            continue
        nodes = data if isinstance(data, list) else [data]
        for node in nodes:
            if not isinstance(node, dict):
                continue
            graph = [node, *node.get("@graph", [])]
            postings.extend(
                n
                for n in graph
                if isinstance(n, dict)
                and "JobPosting"
                in ([n["@type"]] if isinstance(n.get("@type"), str) else n.get("@type", []))
            )
    if len(postings) != 1:
        return None
    return postings[0]


def as_items(value):
    return value if isinstance(value, list) else [value] if isinstance(value, dict) else []


def structured_candidate(client, ats, identity, url, now):
    job = job_schema(client, url)
    if not job or not job.get("title") or not job.get("datePosted"):
        return None
    from pilot.schema import timestamp

    if job.get("validThrough"):
        deadline = timestamp(job["validThrough"])
        if deadline and deadline.date() < now.date():
            return None
    employer = job.get("hiringOrganization") or {}
    places = []
    for location in as_items(job.get("jobLocation")):
        address = location.get("address") or {}
        country = address.get("addressCountry")
        if isinstance(country, dict):
            country = country.get("name")
        if isinstance(country, str) and len(country) == 2:
            from pilot.ats_direct import NAMES

            country = NAMES.get(country.upper(), country)
        places.append(join_parts([address.get("addressLocality"), country]))
    remote = str(job.get("jobLocationType", "")).upper() == "TELECOMMUTE"
    if remote:
        eligible = [loc.get("name") for loc in as_items(job.get("applicantLocationRequirements"))]
        if not any(eligible):
            return None
        places = eligible
    return candidate(
        ats,
        urlsplit(url).hostname,
        identity,
        job["title"],
        employer.get("name") or urlsplit(url).hostname,
        join_parts(places),
        "remote" if remote else "unspecified",
        job.get("description") or "",
        url,
        published=job["datePosted"],
    )


def workable_board(client, board, *, shortcodes=None):
    """Read published jobs via Workable's public employer widget and job details."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", board):
        raise ValueError("Invalid Workable employer")
    host = "https://apply.workable.com"
    feed = checked_get(client, f"{host}/api/v1/widget/accounts/{board}?details=true").json()
    entries = feed["jobs"]
    if not isinstance(entries, list) or not feed.get("name"):
        raise ValueError("Invalid Workable employer feed")
    grouped = {}
    for entry in entries:
        code = entry["shortcode"]
        if re.fullmatch(r"[A-F0-9]{10}", code) and (shortcodes is None or code in shortcodes):
            grouped.setdefault(code, []).append(entry)
    rows = []
    for code, variants in grouped.items():
        main = variants[0]
        if re.search(r"talent (?:pool|community)|expression of interest", main["title"], re.I):
            continue
        if not any(j.get("telecommuting") or nations(j.get("country") or "") for j in variants):
            continue
        try:
            response = checked_get(client, f"{host}/api/v2/accounts/{board}/jobs/{code}")
        except httpx.HTTPStatusError as exc:
            if shortcodes is not None and exc.response.status_code in {404, 410}:
                continue
            raise
        detail = response.json()
        if (
            detail.get("shortcode") != code
            or detail.get("state") != "published"
            or detail.get("isInternal") is not False
        ):
            continue
        places = join_parts(
            join_parts([loc.get("city"), loc.get("country")])
            for loc in detail.get("locations", [])
            if not loc.get("hidden")
        )
        mode = {"on_site": "onsite", "hybrid": "hybrid", "remote": "remote"}.get(
            detail.get("workplace"), "remote" if detail.get("remote") else "unspecified"
        )
        description = join_parts(detail.get(field) for field in ("description", "requirements"))
        row = candidate(
            "Workable",
            feed["name"],
            code,
            detail["title"],
            feed["name"],
            places,
            mode,
            description,
            main["url"],
            main.get("application_url") or "",
            published=main.get("published_on") or detail.get("published") or "",
        )
        if row:
            rows.append(row)
    return len(grouped), rows
