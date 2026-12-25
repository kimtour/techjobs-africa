"""Read RemoWork's published Kenya engineering RSS snapshot."""

import re
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit
from xml.etree import ElementTree

import httpx
from lxml import html

from ingest.models import RawJob

FEED = "https://remowork.life/feeds/jobs/engineering-and-development?country=kenya"


class RemoWorkAdapter:
    def __init__(self, client: httpx.Client | None = None):
        self._client = client or httpx.Client(headers={"User-Agent": "TechKaziBot/0.1"})
        self.crawl_complete = False

    def fetch(self) -> list[RawJob]:
        self.crawl_complete = False
        response = self._client.get(FEED, timeout=25)
        response.raise_for_status()
        root = ElementTree.fromstring(response.content)
        channel = root.find("channel")
        if root.tag != "rss" or channel is None:
            raise ValueError("Invalid RemoWork RSS")
        channel_title = channel.findtext("title") or ""
        if not channel_title.endswith("jobs open to applicants in Kenya | RemoWork"):
            raise ValueError("Unexpected RemoWork feed scope")

        jobs = {}
        for item in channel.findall("item"):
            link = item.findtext("link") or ""
            guid = urlsplit(item.findtext("guid") or "")
            target = urlsplit(link)
            identity = re.fullmatch(r"/jobs/([a-f0-9]{24})/[a-z0-9-]+", guid.path)
            if (
                not identity
                or guid.path != target.path
                or any(
                    url.scheme != "https" or url.netloc != "remowork.life" for url in (guid, target)
                )
            ):
                raise ValueError("Invalid RemoWork listing URL")

            summary = html.fragment_fromstring(
                item.findtext("description") or "", create_parent=True
            )
            fields = {label.text: (label.tail or "").strip() for label in summary.xpath(".//b")}
            company, where = fields.get("Company:"), fields.get("Where:")
            title = (item.findtext("title") or "").strip()
            if not company or not where or not title:
                raise ValueError("Incomplete RemoWork listing metadata")
            title = title.removesuffix(f" at {company}").strip()
            if where == "Remote, anywhere":
                where = "Worldwide"
            elif "Kenya" in {piece.strip() for piece in where.split(",")}:
                where = "Kenya"
            else:
                where = where.replace("Europe, Middle East, Africa", "EMEA")
            job_id = identity[1]
            jobs[job_id] = RawJob(
                source_id="remowork",
                source_publisher="RemoWork",
                external_id=job_id,
                title=title,
                company=company,
                location=f"Remote · {where}",
                published_at=parsedate_to_datetime(item.findtext("pubDate") or ""),
                source_url=link,
                apply_url=link,
            )
        self.crawl_complete = True
        return list(jobs.values())
