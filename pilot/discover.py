"""Resolve protected OpenedCareer links for candidate title/company matches."""

import json
from urllib.parse import unquote, urlsplit

import httpx
from lxml import html

from pilot.ats_direct import CACHE, save


def identify(url):
    p = urlsplit(url)
    if p.scheme != "https":
        return None
    ats = {
        "jobs.ashbyhq.com": "Ashby",
        "job-boards.greenhouse.io": "Greenhouse",
        "boards.greenhouse.io": "Greenhouse",
    }.get(p.hostname)
    parts = p.path.strip("/").split("/")
    if ats and len(parts) > 1 and parts[0] not in {"embed", "v1"}:
        return ats, unquote(parts[0]).casefold()


def discover():
    from pilot.report import PROTECTED, cards, key

    doc = html.parse(str(CACHE / "snapshot.html"))
    from pilot.ats_direct import norm

    labels = {
        (norm(r["title"]), norm(r["company"]))
        for p in CACHE.glob("????????????????.json")
        for r in json.loads(p.read_text()).get("rows", [])
    }
    cache_path = CACHE / "outbound.json"
    links = json.loads(cache_path.read_text()) if cache_path.exists() else {}
    boards = set()
    for group in doc.xpath("//section[@data-source]"):
        if group.get("data-source") not in PROTECTED:
            continue
        for row in cards(group):
            urls = [row[1], *links.get(row[0], [])]
            if (
                urlsplit(row[1]).hostname == "openedcareer.com"
                and key(row) in labels
                and row[0] not in links
            ):
                try:
                    res = httpx.get(row[1], timeout=10)
                    if res.status_code == 200:
                        urls += html.fromstring(res.content).xpath("//a/@href")
                except httpx.HTTPError:
                    pass
            for url in urls:
                board = identify(url)
                if board:
                    boards.add(board)
                    if url not in links.setdefault(row[0], []):
                        links[row[0]].append(url)
    save(CACHE / "outbound.json", links)
    return boards
