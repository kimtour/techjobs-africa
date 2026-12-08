"""Build a local replacement preview using every server-rendered source card."""

import json
from collections import Counter, defaultdict
from copy import deepcopy
from pathlib import Path

from lxml import etree, html

from pilot.ats_direct import CACHE, match_url, norm
from pilot.schema import canonical

PROTECTED = {
    "corporate_staffing",
    "fuzu",
    "brightermonday",
    "himalayas",
    "wellfound",
    "myjobmag",
    "openedcareer",
    "elevolt",
    "hiringcafe",
}


def cards(section):
    for el in section.xpath(".//li[@data-job-id]"):
        link = el.xpath('.//a[@class="job-title"]')[0]
        yield (
            el.get("data-job-id"),
            link.get("href"),
            link.text_content().replace("↗", "").strip(),
            el.xpath('string(.//p[@class="company"])'),
            el.xpath('string(.//p[@class="meta"])'),
        )


def key(row):
    return norm(row[2]), norm(row[3])


def build(snapshot, states):
    doc = html.parse(str(snapshot))
    groups = {e.get("data-source"): e for e in doc.xpath("//section[@data-source]")}
    before = {s: list(cards(groups[s])) for s in PROTECTED}
    index = defaultdict(list)
    urls = defaultdict(list)
    outbound = (
        json.loads((CACHE / "outbound.json").read_text())
        if (CACHE / "outbound.json").exists()
        else {}
    )
    for source, records in before.items():
        for rec in records:
            index[key(rec)].append((source, rec))
            for link in [rec[1], *outbound.get(rec[0], [])]:
                urls[match_url(link)].append((source, rec))
    old = list(cards(groups["linkedin"]))
    seen = {}
    known_links = {}
    matches = []
    held = []
    counts = defaultdict(Counter)
    for state in sorted(states, key=lambda st: (st["ats"], st["board"])):
        ats = state["ats"]
        if state.get("count") is None:
            counts[ats]["fetched"] = None
        else:
            counts[ats]["fetched"] += state["count"]
        for r in state.get("rows", []):
            links = {match_url(r["url"]), match_url(r["apply"])}
            if r.get("requisition"):
                links.add("req:" + norm(r["company"]) + ":" + r["requisition"])
            named = index[norm(r["title"]), norm(r["company"])]
            exact = [m for link in links for m in urls.get(link, [])]
            probable = [m for m in named if "kenya" in m[1][4].lower() and r["kenya"]]
            # Similar titles are review candidates until posting identifiers agree.
            if exact:
                counts[ats]["protected"] += 1
                matches.append((r, sorted({s for s, _ in exact})))
            elif named or r["review"]:
                counts[ats]["review"] += 1
                held.append((r, sorted({s for s, _ in probable or named})))
            elif r["id"] in seen or links.intersection(known_links):
                other = (
                    seen.get(r["id"])
                    or seen[
                        known_links[next(link for link in sorted(links) if link in known_links)]
                    ]
                )
                for field in ["kenya", "africa_remote"]:
                    other[field] |= r[field]
                for field in ["location", "geography", "evidence"]:
                    if r[field] and r[field] not in other[field]:
                        other[field] += "; " + r[field]
                counts[ats]["internal"] += 1
            else:
                seen[r["id"]] = dict(r)
                known_links.update({link: r["id"] for link in links})
                counts[ats]["unique"] += 1
    all_group = groups["all"]
    old_ids = {r[0] for r in old}
    protected_ids = {r[0] for records in before.values() for r in records}
    removed = []
    for el in all_group.xpath(".//li[@data-job-id]"):
        if el.get("data-job-id") in old_ids - protected_ids:
            removed.append(el.get("data-job-id"))
            el.getparent().remove(el)
    section = groups["linkedin"]
    section.set("data-source", "ats-direct")
    heading = section.xpath('.//*[@id="source-linkedin"]')[0]
    heading.clear()
    heading.set("id", "source-ats-direct")
    heading.text = "ATS Direct"
    for el in section.xpath('.//*[@aria-labelledby="source-linkedin"]') + [section]:
        el.set("aria-labelledby", "source-ats-direct")
    source_credit = section.xpath('.//p[@class="source-provider"]')[0]
    source_credit.text = "Employer listings from Ashby, Greenhouse and "
    etree.SubElement(source_credit, "a", href="https://www.workable.com/").text = "Workable"
    ul = section.xpath(".//ul")[0]
    ul.clear()
    ul.set("class", "job-list")
    for i, r in enumerate(seen.values()):
        li = etree.SubElement(
            ul,
            "li",
            {
                "class": "job-card",
                "data-source-card": "",
                "data-job-id": r["id"],
                "data-category": r["category"],
                "data-index": str(i),
            },
        )
        li.set("data-published", r["published"] or r["updated"] or r["first_seen"])
        li.set(
            "data-search",
            " ".join(
                r[k] for k in ["title", "company", "location", "workplace", "geography", "category"]
            ),
        )
        h = etree.SubElement(li, "h4")
        etree.SubElement(h, "a", {"href": r["url"], "class": "job-title"}).text = r["title"]
        for cls, value in [
            ("company", r["company"]),
            ("meta", r["location"]),
            ("meta", r["workplace"]),
            ("meta", r["geography"]),
            ("source", "Source: " + r["ats"]),
        ]:
            etree.SubElement(li, "p", {"class": cls}).text = value
        all_group.xpath(".//ul")[0].append(deepcopy(li))
    for group in [section, all_group]:
        group.xpath(".//*[@data-source-count]")[0].text = f"{len(list(cards(group)))} listings"
    after = {s: list(cards(groups[s])) for s in PROTECTED}
    assert before == after
    # Embed the same local filters and stylesheet as the production page.
    for script in doc.xpath("//script[@src]"):
        script.attrib.pop("src")
        script.attrib.pop("type", None)
        script.set("defer", "")
        script.text = (
            "document.addEventListener('DOMContentLoaded', () => {"
            + Path("site/src/scripts/filters.js").read_text()
            + "});"
        )
    for link in doc.xpath('//link[@rel="stylesheet"]'):
        style = etree.Element("style")
        style.text = Path("site/src/styles/global.css").read_text()
        link.getparent().replace(link, style)
    for group in (all_group, section):
        listing = group.xpath(".//ul")[0]
        ordered = sorted(
            list(listing), key=lambda item: item.get("data-published", ""), reverse=True
        )
        for i, item in enumerate(ordered):
            listing.append(item)
            item.set("data-index", str(i))
            if i >= 10:
                item.set("hidden", "")
            else:
                item.attrib.pop("hidden", None)
    all_ids = [r[0] for r in cards(all_group)]
    assert len(set(all_ids)) == len(all_ids)
    for el in doc.xpath('//p[contains(text(),"active roles")]'):
        el.text = f"{len(all_ids)} active roles"
    for el in doc.xpath('//*[@aria-label="Other/Google/Linkedin listing period"]'):
        el.set("aria-label", "ATS Direct listing period")

    output = Path(".ats-pilot/preview.html")
    output.write_bytes(html.tostring(doc, encoding="utf-8", method="html"))
    overlap = {
        r["id"]
        for r in seen.values()
        if any(
            match_url(x[1]) in {match_url(r["apply"]), match_url(r["url"])}
            or key(x) == (norm(r["title"]), norm(r["company"]))
            for x in old
        )
    }
    return dict(
        counts=counts,
        protected={s: len(rows) for s, rows in before.items()},
        unique=list(seen.values()),
        canonical_jobs=[canonical(row).model_dump(mode="json") for row in seen.values()],
        held=held,
        duplicates=matches,
        old=len(old),
        removed=len(removed),
        possible_overlap=len(overlap),
        projected=len(all_ids),
    )


def run():
    states = [
        json.loads(p.read_text())
        for p in CACHE.glob("*.json")
        if p.stem.isalnum() and len(p.stem) == 16
    ]
    report = build(CACHE / "snapshot.html", states)
    (CACHE / "report.json").write_text(json.dumps(report, sort_keys=True))
    return report


if __name__ == "__main__":
    report = run()
    print(report["counts"], report["removed"], report["projected"], report["possible_overlap"])
