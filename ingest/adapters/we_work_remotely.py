"""Read explicitly Africa-eligible full-time jobs from We Work Remotely RSS."""

import re
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit
from xml.etree import ElementTree

import httpx
import yaml

from ingest.models import RawJob
from ingest.normalize.location import CONFIG_PATH

FEED = "https://weworkremotely.com/remote-jobs.rss"
SOURCE = "we_work_remotely"
PUBLISHER = "We Work Remotely"
FLAG = re.compile("[🇦-🇿]{2}")


class WeWorkRemotelyAdapter:
    def __init__(self, client: httpx.Client | None = None):
        self._client = client or httpx.Client(headers={"User-Agent": "TechKaziBot/0.1"})
        countries = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))["countries"]
        self.african_countries = {
            country["code"]: country["name"]
            for country in countries
            if country["code"] not in {"US", "GB", "CA", "EU"}
        }
        self.crawl_complete = False

    def fetch(self) -> list[RawJob]:
        self.crawl_complete = False
        response = self._client.get(FEED, timeout=25)
        response.raise_for_status()
        root = ElementTree.fromstring(response.content)
        channel = root.find("channel")
        if (
            root.tag != "rss"
            or channel is None
            or not (channel.findtext("title") or "").startswith(PUBLISHER)
        ):
            raise ValueError("Unexpected We Work Remotely RSS channel")
        now = datetime.now(UTC)
        jobs = {}
        for item in channel.findall("item"):
            if item.findtext("type") != "Full-Time":
                continue
            countries = item.findtext("country") or ""
            codes = {
                "".join(chr(ord(letter) - ord("🇦") + ord("A")) for letter in flag)
                for flag in FLAG.findall(countries)
            }
            matches = codes & self.african_countries.keys()
            region = item.findtext("region")
            if matches:
                country = "KE" if "KE" in matches else min(matches)
                location = self.african_countries[country]
            elif not countries.strip() and region in {
                "Africa",
                "Africa Only",
                "Sub-Saharan Africa",
            }:
                location = region.removesuffix(" Only")
            else:
                continue

            guid, link = (item.findtext(field) or "" for field in ("guid", "link"))
            parsed_guid, parsed_link = urlsplit(guid), urlsplit(link)
            if any(
                url.scheme != "https" or url.netloc != "weworkremotely.com" or url.fragment
                for url in (parsed_guid, parsed_link)
            ) or not re.fullmatch(r"/remote-jobs/[a-z0-9-]+", parsed_guid.path):
                raise ValueError("Invalid We Work Remotely listing URL")
            if parsed_guid.path != parsed_link.path:
                raise ValueError("We Work Remotely link does not match its GUID")

            company, separator, title = (item.findtext("title") or "").partition(":")
            if not separator or not company.strip() or not title.strip():
                raise ValueError("Missing We Work Remotely title metadata")
            posted, expires = (
                parsedate_to_datetime(item.findtext(field) or "")
                for field in ("pubDate", "expires_at")
            )
            if posted.utcoffset() is None or expires.utcoffset() is None or expires < posted:
                raise ValueError("Invalid We Work Remotely listing dates")
            if expires <= now:
                continue
            slug = parsed_guid.path.rsplit("/", 1)[-1]
            jobs[slug] = RawJob(
                source_id=SOURCE,
                external_id=slug,
                source_publisher=PUBLISHER,
                title=title.strip(),
                company=company.strip(),
                location=f"Remote · {location}",
                employment_type="Full-time",
                published_at=posted,
                deadline_at=expires,
                source_url=link,
                apply_url=link,
            )
        self.crawl_complete = True
        return list(jobs.values())
