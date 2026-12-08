"""Branch-only ATS Direct importer. Run from the repository root."""

import fcntl
import hashlib
import html
import json
import re
import time
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

import httpx
import yaml
from lxml import etree

from ingest.classify.tech import (
    category_from_technical_context,
    classify_technology_title,
    has_nontech_board_title,
    listing_technical_context,
)

CACHE = Path(".ats-pilot")
COUNTRIES = yaml.safe_load(Path("config/geography.yaml").read_text())["countries"]
NAMES = {x["code"]: x["name"] for x in COUNTRIES}
PATTERNS = [
    (
        x["name"],
        re.compile(
            r"\b(?:" + "|".join(map(re.escape, [x["name"], *x.get("cities", [])])) + r")\b", re.I
        ),
    )
    for x in COUNTRIES
]
WORKABLE = "https://www.workable.com/boards/workable.xml"


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def match_url(url):
    p = urlsplit(url)
    args = [
        (k, v)
        for k, v in parse_qsl(p.query)
        if not k.lower().startswith("utm_")
        and k.lower() not in {"source", "referrer", "gh_src", "ref"}
    ]
    return urlunsplit(
        ("", p.netloc.lower(), p.path.rstrip("/"), urlencode(sorted(args)), "")
    ).lstrip("/")


SCOPE = re.compile(
    r"\b(?:candidates? (?:must|should|need to) (?:currently )?"
    r"(?:live|reside|work|be based|be located)"
    r"|(?:must|required to|need to) (?:currently )?(?:reside|live|work|be based|be located)"
    r"|only (?:hiring|considering candidates)|remote (?:work )?(?:only )?(?:within|from)"
    r"|(?:can|may) work remotely from|(?:position|role) (?:must be|is only) based)"
    r"\s+(?:in\s+)?([^.;!\n]{2,100})",
    re.I,
)
GLOBAL = re.compile(
    r"\b(worldwide|anywhere in the world|(?:sub.saharan |east |west |"
    r"southern |north |central )?africa)\b",
    re.I,
)
EXCLUSION = re.compile(
    r"\b(except(?: for)?|excluding|not (?:hiring|eligible) in)\s+([^.;!\n]{2,100})", re.I
)
RESTRICTED = [
    phrase
    for group in yaml.safe_load(Path("config/geography.yaml").read_text())["restricted_regions"]
    for phrase in group["phrases"]
]


def nations(phrase):
    return [name for name, rx in PATTERNS if rx.search(phrase)]


def geo(location, mode, body):
    countries = nations(location)
    remote = mode == "remote"
    scope = SCOPE.search(body)
    broad = GLOBAL.search(location)
    if remote and broad:
        if re.search(r"\bworldwide\s*(?:[-/(]\s*)?(?:APAC|Asia Pacific)\b", location, re.I):
            return "review"
        duty_station = re.search(
            r"(?im)^\s*(?:job )?location\s*:\s*(?:remote\s*[-:,]\s*)?"
            r"(India|United States|Canada|United Kingdom|Australia|Portugal)\b",
            body,
        )
        if duty_station:
            return None
    if any(p in body.casefold() for p in RESTRICTED):
        return None
    if scope:
        allowed = nations(scope[1])
        wider = GLOBAL.search(scope[1])
        if allowed:
            if countries and not set(countries).intersection(allowed):
                return None
            countries = [c for c in countries if c in allowed] or allowed
            broad = None
        elif wider:
            broad = wider
        elif re.match(
            r"(?:the )?(?:Portugal|USA?|United States|UK|United Kingdom|Canada|European Union|"
            r"Australia|Germany|India)\b",
            scope[1],
            re.I,
        ):
            return None
        else:
            return "review"
    excluded = EXCLUSION.search(body)
    if excluded:
        blocked = nations(excluded[2])
        if not blocked or broad:
            return "review"
        countries = [c for c in countries if c not in blocked]
        if not countries:
            return None
    if re.search(
        r"\b(?:restricted to|residency required|work authori[sz]ation (?:for|required in))\b",
        body,
        re.I,
    ):
        return "review"
    if (
        remote
        and broad
        and (not countries or broad[1].lower() in {"worldwide", "anywhere in the world"})
    ):
        region = broad[0]
        kenya = region.lower() in {
            "africa",
            "worldwide",
            "anywhere in the world",
            "east africa",
            "sub-saharan africa",
            "sub saharan africa",
        }
        return kenya, True, region
    if countries and (remote or "Kenya" in countries):
        label = "Kenya only" if remote and countries == ["Kenya"] else " and ".join(countries)
        return "Kenya" in countries, remote, label
    if remote and (
        not location.strip()
        or re.search(r"\bEMEA\b", location, re.I)
        or location.strip().lower() == "remote"
    ):
        return "review"
    return None


def candidate(
    ats, board, id, title, company, loc, mode, body, url, apply="", published="", updated=""
):
    if not id or not title or not url.startswith("https://"):
        raise ValueError("missing identity, title or secure posting URL")
    body = html.unescape(re.sub("<[^>]+>", " ", html.unescape(body)))
    if re.search(r"listed on behalf of a partner company|why apply through jobgether", body, re.I):
        return

    deadline = re.search(r"application deadline\s*[:–-]?\s*(\d{1,2} [A-Za-z]+ \d{4})", body, re.I)
    if deadline:
        try:
            if datetime.strptime(deadline[1], "%d %B %Y").date() < datetime.now(UTC).date():
                return
        except ValueError:
            pass
    if mode == "unspecified":
        m = re.search(r"\b(hybrid|remote|on.site)\b", loc, re.I)
        if m:
            mode = m[1].lower().replace("-", "")
    evidence = loc
    scope = SCOPE.search(body)
    if scope:
        evidence = scope[0]
    flags = geo(loc, mode, body)
    if not flags:
        return
    cat = (
        classify_technology_title(title).category
        or category_from_technical_context(listing_technical_context(title, body)).category
    )
    if (
        not cat
        and re.search(r"workplace engineering|automation engineering", title, re.I)
        and re.search(r"lead our IT function|enterprise systems|software solutions", body, re.I)
    ):
        cat = (
            "Technology Leadership"
            if re.search("head|lead|director", title, re.I)
            else "IT Operations"
        )
    if (
        not cat
        and re.search(r"kernel engineer", title, re.I)
        and re.search(r"Linux|operating systems", body, re.I)
    ):
        cat = "Software Engineering"
    if (
        not cat
        and re.search(r"\b(GIS|health informatics)\b", title, re.I)
        and re.search(r"\b(database|spatial data|systems integration|data analysis)\b", body, re.I)
    ):
        cat = "Data Engineering"
    if not cat or has_nontech_board_title(title, category=cat):
        return
    return dict(
        id=f"{ats}:{board}:{id}",
        ats=ats,
        company=company,
        title=title,
        location=loc,
        workplace=mode,
        category=cat,
        url=url,
        apply=apply or url,
        published=published,
        updated=updated,
        review=flags == "review",
        kenya=False if flags == "review" else flags[0],
        africa_remote=False if flags == "review" else flags[1],
        geography="" if flags == "review" else flags[2],
        evidence=evidence,
    )


def workable(client):
    count = 0
    rows = []
    stop_at = time.monotonic() + 300
    parser = etree.XMLPullParser(
        events=("end",), tag="job", resolve_entities=False, no_network=True
    )
    with client.stream("GET", WORKABLE, headers={"Accept-Encoding": "gzip"}) as r:
        r.raise_for_status()
        for chunk in r.iter_bytes(chunk_size=256 * 1024):
            if time.monotonic() > stop_at:
                raise TimeoutError("Workable XML stream exceeded five minutes")
            parser.feed(chunk)
            for _, el in parser.read_events():
                count += 1
                d = {c.tag: (c.text or "").strip() for c in el}
                country = d.get("country", "")
                loc = ", ".join(filter(None, [d.get("city"), NAMES.get(country, country)]))
                remote = d.get("remote", "").lower() == "true"
                if remote or country in NAMES or not country or nations(loc):
                    row = candidate(
                        "Workable",
                        d["company"],
                        d["referencenumber"],
                        d["title"],
                        d["company"],
                        loc,
                        "remote" if remote else "unspecified",
                        d.get("description", ""),
                        d["url"],
                        published=d.get("date", ""),
                    )
                    if row:
                        rows.append(row)
                el.clear()
                while el.getprevious() is not None:
                    del el.getparent()[0]
    root = parser.close()
    if root.tag != "source" or not count:
        raise ValueError("incomplete Workable feed")
    return count, rows


def board_jobs(client, ats, board):
    token = quote(board, safe="")
    ashby = ats == "Ashby"
    endpoint = (
        f"https://api.ashbyhq.com/posting-api/job-board/{token}"
        if ashby
        else f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true"
    )
    r = client.get(endpoint)
    r.raise_for_status()
    data = r.json()
    jobs = data["jobs"]
    if not isinstance(jobs, list) or data.get("meta", {}).get("total", len(jobs)) != len(jobs):
        raise ValueError("partial board")
    rows = []
    for j in jobs:
        if ashby:
            if not j["isListed"]:
                continue
            loc = "; ".join(
                filter(
                    None,
                    [
                        j["location"],
                        *(item["location"] for item in j.get("secondaryLocations", [])),
                    ],
                )
            )
            url = j["jobUrl"]
            row = candidate(
                ats,
                board,
                url.rstrip("/").split("/")[-1],
                j["title"],
                board,
                loc,
                (
                    j.get("workplaceType") or ("remote" if j.get("isRemote") else "unspecified")
                ).lower(),
                j.get("descriptionPlain", ""),
                url,
                j["applyUrl"],
                j.get("publishedAt", ""),
            )
        else:
            row = candidate(
                ats,
                board,
                str(j["id"]),
                j["title"],
                j.get("company_name") or board,
                j["location"]["name"],
                "remote"
                if re.search("home based|remote", j["location"]["name"], re.I)
                else "unspecified",
                j.get("content", ""),
                j["absolute_url"],
                published=j.get("first_published") or "",
                updated=j.get("updated_at", ""),
            )
        if row:
            req = j.get("requisitionId") if ashby else j.get("requisition_id")
            if req:
                row["requisition"] = str(req)
            rows.append(row)
    return len(jobs), rows


def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False))
    tmp.replace(path)


def refresh(ats, board, fetch, *, cache=None, first_allowed=0):
    cache = CACHE if cache is None else cache
    is_workable_xml = ats == "Workable" and board == "global"
    key = hashlib.sha256(f"{ats}:{board}".encode()).hexdigest()[:16]
    path = cache / f"{key}.json"
    with (cache / f"{key}.lock").open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = json.loads(path.read_text()) if path.exists() else {}
        now = time.time()
        if now < max(state.get("next", 0), first_allowed):
            return state or {"status": "waiting"}
        state["next"] = now + (86400 if is_workable_xml else 21600)
        state.update(ats=ats, board=board, status="interrupted", attempt_at=now)
        save(path, state)
        try:
            count, rows = fetch()
            first = {r["id"]: r["first_seen"] for r in state.get("rows", [])}
            for r in rows:
                r["first_seen"] = first.get(r["id"], datetime.now(UTC).isoformat())
            state.update(count=count, rows=rows, status="complete")
        except Exception as exc:
            state["status"] = type(exc).__name__
            if isinstance(exc, httpx.HTTPStatusError):
                state["status"] = f"HTTP {exc.response.status_code}"
                retry = exc.response.headers.get("Retry-After", "")
                if retry:
                    try:
                        deadline = (
                            now + int(retry)
                            if retry.isdigit()
                            else parsedate_to_datetime(retry).timestamp()
                        )
                        state["next"] = max(state["next"], deadline)
                    except (ValueError, TypeError, OverflowError):
                        pass
        save(path, state)
        return state


if __name__ == "__main__":
    import sys

    CACHE.mkdir(exist_ok=True)
    with httpx.Client(timeout=120, follow_redirects=True) as client:
        ats, board = sys.argv[1:]
        s = refresh(
            ats,
            "global" if ats == "Workable" else board,
            lambda: workable(client) if ats == "Workable" else board_jobs(client, ats, board),
        )
        print(ats, board, s["status"], s.get("count"), len(s.get("rows", [])))
