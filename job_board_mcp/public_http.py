"""Free, fixed-endpoint adapters for public catalog RSS and HTML listings."""

from __future__ import annotations

import json
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

from defusedxml import ElementTree

from .sources import SourceUnavailable, safe_get

PUBLIC_SOURCES = {
    "globaljobs": ("https://www.globaljobs.org/jobs/feed.rss", "GlobalJobs", "rss"),
    "builtin_jobs": ("https://builtin.com/jobs", "Built In", "html"),
}


class ListingHTML(HTMLParser):
    """Read server-rendered structured listings and visible card metadata."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.scripts = []
        self.script = None
        self.cards = {}
        self.card = None
        self.depth = 0
        self.card_depth = None
        self.capture = None
        self.capture_tag = None
        self.buffer = []
        self.location_pending = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "script" and attrs.get("type") == "application/ld+json":
            self.script = []
        if tag == "div":
            self.depth += 1
            if attrs.get("data-id") == "job-card":
                self.card = {}
                self.card_depth = self.depth
        if self.card is not None:
            if tag == "a" and attrs.get("data-id") in {"company-title", "job-card-title"}:
                self.capture = "company" if attrs["data-id"] == "company-title" else "title"
                self.capture_tag = "a"
                self.buffer = []
                if self.capture == "title":
                    self.card["url"] = urljoin("https://builtin.com", attrs.get("href", ""))
            if tag == "i" and "fa-location-dot" in attrs.get("class", ""):
                self.location_pending = True
            if tag == "span" and self.location_pending:
                self.capture = "location"
                self.capture_tag = "span"
                self.buffer = []
                self.location_pending = False

    def handle_data(self, data):
        if self.script is not None:
            self.script.append(data)
        if self.capture:
            self.buffer.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self.script is not None:
            self.scripts.append("".join(self.script))
            self.script = None
        if self.capture and tag == self.capture_tag:
            self.card[self.capture] = " ".join("".join(self.buffer).split())
            self.capture = None
            self.capture_tag = None
        if tag == "div":
            if self.card is not None and self.depth == self.card_depth:
                if self.card.get("url"):
                    self.cards[self.card["url"]] = self.card
                self.card = None
                self.capture = None
                self.location_pending = False
            self.depth = max(0, self.depth - 1)


def _structured_jobs(value):
    if isinstance(value, list):
        for item in value:
            yield from _structured_jobs(item)
    elif isinstance(value, dict):
        if (
            isinstance(value.get("@type"), str)
            and value["@type"] in {"ListItem", "JobPosting"}
            and value.get("url")
        ):
            yield value
        for field in ("@graph", "itemListElement", "item"):
            if field in value:
                yield from _structured_jobs(value[field])


def parse_builtin(text):
    page = ListingHTML()
    page.feed(text)
    jobs = []
    for script in page.scripts:
        try:
            entries = list(_structured_jobs(json.loads(script)))
        except (ValueError, RecursionError) as exc:
            raise SourceUnavailable("Built In returned invalid structured listings.") from exc
        for entry in entries:
            url = entry.get("url", "")
            if not isinstance(url, str):
                continue
            parsed = urlsplit(url)
            if (
                parsed.scheme != "https"
                or parsed.hostname != "builtin.com"
                or not parsed.path.startswith("/job/")
            ):
                continue
            card = page.cards.get(url, {})
            jobs.append(
                {
                    "title": card.get("title")
                    or entry.get("title")
                    or entry.get("name")
                    or "Unknown",
                    "company": card.get("company") or "Unknown",
                    "location": card.get("location") or "Unknown",
                    "url": url,
                    "description": entry.get("description") or "",
                    "posting_date": entry.get("datePosted") or "Unknown",
                }
            )
    if not jobs:
        raise SourceUnavailable(
            "Built In returned no recognizable job listings; its page may have changed."
        )
    return jobs


def parse_globaljobs(content):
    try:
        root = ElementTree.fromstring(content)
    except ElementTree.ParseError as exc:
        raise SourceUnavailable("GlobalJobs returned invalid RSS.") from exc
    channel = root.find("channel")
    if root.tag != "rss" or channel is None:
        raise SourceUnavailable("GlobalJobs returned an unexpected RSS document.")
    jobs = []
    for item in channel.findall("item"):
        title = item.findtext("title") or "Unknown"
        # The publisher explicitly separates title and location using this phrase.
        title, separator, location = title.rpartition(" job in ")
        if not separator:
            title = item.findtext("title") or "Unknown"
            location = "Unknown"
        url = (item.findtext("link") or "").strip()
        parsed = urlsplit(url)
        if (
            parsed.scheme != "https"
            or parsed.hostname not in {"www.globaljobs.org", "globaljobs.org"}
            or not parsed.path.startswith("/jobs/")
        ):
            continue
        jobs.append(
            {
                "title": title.strip(),
                "company": "Unknown",
                "location": location.strip(),
                "url": url,
                "description": item.findtext("description") or "",
                "posting_date": item.findtext("pubDate") or "Unknown",
            }
        )
    if channel.findall("item") and not jobs:
        raise SourceUnavailable("GlobalJobs returned no recognizable posting URLs.")
    return jobs


async def search_public_source(resource):
    source_id = str(resource.get("source_id") or resource.get("id") or "")
    if source_id not in PUBLIC_SOURCES:
        raise SourceUnavailable("This catalog source has no free HTTP adapter.")
    endpoint, _name, kind = PUBLIC_SOURCES[source_id]
    host = urlsplit(endpoint).hostname
    hosts = {host}
    robots_response = await safe_get(f"https://{host}/robots.txt", allowed_hosts=hosts)
    if robots_response.status_code == 200:
        robots = RobotFileParser()
        robots.parse(robots_response.text.splitlines())
        if not robots.can_fetch("job-board-mcp/0.1", endpoint):
            raise SourceUnavailable("The source robots rules do not permit this request.")
    elif robots_response.status_code not in {404, 410}:
        raise SourceUnavailable("The source robots rules could not be checked.")
    response = await safe_get(endpoint, allowed_hosts=hosts)
    if response.status_code != 200:
        raise SourceUnavailable(f"Public source returned HTTP {response.status_code}.")
    return parse_globaljobs(response.content) if kind == "rss" else parse_builtin(response.text)
