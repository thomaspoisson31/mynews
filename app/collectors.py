from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import time
from html import unescape
from typing import Any
from urllib.parse import quote_plus, urljoin, urlparse

import feedparser
import httpx
from bs4 import BeautifulSoup

from app.models import CandidateItem, InterestProfile

logger = logging.getLogger(__name__)

USER_AGENT = (
    "Mozilla/5.0 (compatible; MonMiniJournalBot/1.0; +https://render.com)"
)
HTTP_TIMEOUT = 12.0


def _stable_id(prefix: str, value: str) -> str:
    digest = hashlib.sha1(value.encode("utf-8", errors="ignore")).hexdigest()[:12]
    return f"{prefix}-{digest}"


def _clean_html(raw: str, max_len: int = 500) -> str:
    if not raw:
        return ""
    text = BeautifulSoup(raw, "html.parser").get_text(" ", strip=True)
    text = re.sub(r"\s+", " ", unescape(text)).strip()
    return text[:max_len]


def _extract_feed_image(entry: Any) -> str:
    # 1. media:thumbnail / media:content
    for attr in ("media_thumbnail", "media_content"):
        items = entry.get(attr) or []
        if isinstance(items, list) and items:
            url = items[0].get("url")
            if url:
                return str(url)
    # 2. itunes image
    img = entry.get("image")
    if isinstance(img, dict) and img.get("href"):
        return str(img["href"])
    # 3. enclosures
    for enc in entry.get("enclosures") or []:
        mime = str(enc.get("type", ""))
        href = str(enc.get("href") or enc.get("url") or "")
        if mime.startswith("image/") and href:
            return href
    # 4. first <img> in summary/content
    html = ""
    if entry.get("summary"):
        html = str(entry["summary"])
    elif entry.get("content"):
        html = str(entry["content"][0].get("value", ""))
    if "<img" in html:
        soup = BeautifulSoup(html, "html.parser")
        tag = soup.find("img")
        if tag and tag.get("src"):
            return str(tag["src"])
    return ""


def _youtube_channel_feed_url(url: str) -> str | None:
    """Convert YouTube channel/feed URLs into Atom RSS URL when possible."""
    if "youtube.com/feeds/videos.xml" in url:
        return url
    m = re.search(r"youtube\.com/channel/(UC[\w-]+)", url)
    if m:
        return f"https://www.youtube.com/feeds/videos.xml?channel_id={m.group(1)}"
    m = re.search(r"youtube\.com/playlist\?list=([\w-]+)", url)
    if m:
        return f"https://www.youtube.com/feeds/videos.xml?playlist_id={m.group(1)}"
    return None


def _youtube_thumbnail_from_url(url: str) -> str:
    m = re.search(r"(?:v=|youtu\.be/|shorts/)([\w-]{11})", url)
    if m:
        return f"https://i.ytimg.com/vi/{m.group(1)}/hqdefault.jpg"
    return ""


async def _resolve_youtube_handle_to_feed(client: httpx.AsyncClient, url: str) -> str | None:
    direct = _youtube_channel_feed_url(url)
    if direct:
        return direct
    if "youtube.com/@" not in url and "youtube.com/c/" not in url and "youtube.com/user/" not in url:
        return None
    try:
        resp = await client.get(url, follow_redirects=True)
        resp.raise_for_status()
        # Only inspect the first 500 KB to avoid high memory / slow regex on multi-MB YouTube HTML
        snippet = resp.text[:500_000]
        m = (
            re.search(r'"externalId":"(UC[\w-]+)"', snippet)
            or re.search(r'channel_id=(UC[\w-]+)', snippet)
            or re.search(r'<meta itemprop="identifier" content="(UC[\w-]+)"', snippet)
        )
        if m:
            return f"https://www.youtube.com/feeds/videos.xml?channel_id={m.group(1)}"
        # Fallback: scan tail if metadata appeared late in the page
        tail = resp.text[500_000:]
        if tail:
            m = re.search(r'"externalId":"(UC[\w-]+)"', tail) or re.search(r'channel_id=(UC[\w-]+)', tail)
            if m:
                return f"https://www.youtube.com/feeds/videos.xml?channel_id={m.group(1)}"
    except Exception as exc:
        logger.debug("Résolution chaîne YouTube échouée (%s): %s", url, exc)
    return None


async def fetch_rss_candidates(
    client: httpx.AsyncClient,
    url: str,
    interest: InterestProfile,
    source_type: str = "Actualité",
    limit: int = 5,
) -> list[CandidateItem]:
    try:
        resp = await client.get(url, follow_redirects=True)
        resp.raise_for_status()
        parsed = feedparser.parse(resp.content)
    except Exception as exc:
        logger.debug("Flux RSS inaccessible (%s): %s", url, exc)
        return []

    feed_title = str(parsed.feed.get("title") or urlparse(url).netloc).strip()
    feed_image = ""
    if isinstance(parsed.feed.get("image"), dict):
        feed_image = str(parsed.feed["image"].get("href") or parsed.feed["image"].get("url") or "")

    candidates: list[CandidateItem] = []
    for entry in (parsed.entries or [])[:limit]:
        link = str(entry.get("link") or "").strip()
        title = _clean_html(str(entry.get("title") or ""), 200)
        if not link or not title:
            continue

        excerpt = _clean_html(
            str(entry.get("summary") or entry.get("description") or ""),
            500,
        )
        img = _extract_feed_image(entry) or feed_image
        if img and is_generic_placeholder_image(img):
            img = ""
        if source_type == "Vidéo" and not img:
            img = _youtube_thumbnail_from_url(link)

        published = str(entry.get("published") or entry.get("updated") or "")
        candidates.append(
            CandidateItem(
                id=_stable_id("cand", link),
                title=title,
                url=link,
                source_name=feed_title,
                source_type=source_type,  # type: ignore[arg-type]
                interest_slug=interest.slug,
                interest_title=interest.title,
                published_at=published,
                excerpt=excerpt,
                image_url=img,
            )
        )
    return candidates


async def discover_news_for_interest(
    client: httpx.AsyncClient,
    interest: InterestProfile,
    lang: str = "fr",
    limit: int = 5,
) -> list[CandidateItem]:
    """Autonomous discovery using Google News RSS for open-web coverage of keywords."""
    if not interest.keywords:
        return []
    # Combine top 3 keywords for a focused query
    query_terms = interest.keywords[:3]
    query = " OR ".join(f'"{k}"' if " " in k else k for k in query_terms)
    hl = "fr" if lang.startswith("fr") else "en"
    gl = "FR" if lang.startswith("fr") else "US"
    ceid = f"{gl}:{hl}"
    rss_url = f"https://news.google.com/rss/search?q={quote_plus(query)}&hl={hl}&gl={gl}&ceid={ceid}"
    return await fetch_rss_candidates(
        client,
        rss_url,
        interest,
        source_type="Actualité",
        limit=limit,
    )


async def collect_all_candidates(
    interests: list[InterestProfile],
    lang: str = "fr",
) -> list[CandidateItem]:
    """Run hybrid collection concurrently with strict per-task and global deadlines."""
    if not interests:
        return []

    t0 = time.monotonic()
    headers = {"User-Agent": USER_AGENT, "Accept": "application/rss+xml, application/xml, text/xml, */*"}
    sem = asyncio.Semaphore(5)

    n_rss = sum(len(i.rss_urls) for i in interests)
    n_yt = sum(len(i.youtube_urls) for i in interests)
    n_pod = sum(len(i.podcast_urls) for i in interests)
    logger.info(
        "Collecte : démarrage (%d thèmes, %d RSS, %d YouTube, %d podcasts, %d découvertes web).",
        len(interests),
        n_rss,
        n_yt,
        n_pod,
        len(interests),
    )

    seen_urls: set[str] = set()
    candidates: list[CandidateItem] = []

    def _add_items(items: list[CandidateItem]) -> None:
        for item in items:
            norm = item.url.split("#")[0].strip()
            if norm not in seen_urls:
                seen_urls.add(norm)
                candidates.append(item)

    async def _bounded(coro):
        async with sem:
            try:
                res = await asyncio.wait_for(coro, timeout=15.0)
                if res:
                    _add_items(res)
            except Exception as exc:
                logger.debug("Tâche collecte ignorée : %s", exc)

    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT, headers=headers) as client:
        tasks = []
        for interest in interests:
            for url in interest.rss_urls:
                tasks.append(asyncio.create_task(_bounded(fetch_rss_candidates(client, url, interest, "Actualité", limit=5))))
            for url in interest.podcast_urls:
                tasks.append(asyncio.create_task(_bounded(fetch_rss_candidates(client, url, interest, "Podcast", limit=4))))
            for url in interest.youtube_urls:
                async def _yt_task(u=url, prof=interest):
                    feed_url = await _resolve_youtube_handle_to_feed(client, u)
                    if not feed_url:
                        return []
                    return await fetch_rss_candidates(client, feed_url, prof, "Vidéo", limit=4)
                tasks.append(asyncio.create_task(_bounded(_yt_task())))
            # Autonomous open-web discovery via keywords
            tasks.append(asyncio.create_task(_bounded(discover_news_for_interest(client, interest, lang=lang, limit=5))))

        # Hard global budget of 45 s so collection can never hang forever on Render
        done, pending = await asyncio.wait(tasks, timeout=45.0)
        if pending:
            logger.warning(
                "Collecte : budget de 45s atteint (%d terminées, %d annulées).",
                len(done),
                len(pending),
            )
            for p in pending:
                p.cancel()
            await asyncio.gather(*pending, return_exceptions=True)

    logger.info(
        "Collecte terminée en %.1fs : %d candidats uniques trouvés.",
        time.monotonic() - t0,
        len(candidates),
    )
    return candidates


async def fetch_og_image(url: str) -> str:
    """Best-effort OpenGraph / Twitter image extractor for articles missing a thumbnail."""
    if not url or not url.startswith(("http://", "https://")):
        return ""
    yt = _youtube_thumbnail_from_url(url)
    if yt:
        return yt
    try:
        async with httpx.AsyncClient(
            timeout=6.0,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT},
        ) as client:
            resp = await client.get(url)
            if resp.status_code >= 400 or "text/html" not in resp.headers.get("content-type", ""):
                return ""
            # Only inspect first 120 KB for speed & memory safety
            soup = BeautifulSoup(resp.text[:120000], "html.parser")
            for prop in ("og:image", "og:image:url", "twitter:image", "twitter:image:src"):
                tag = soup.find("meta", property=prop) or soup.find("meta", attrs={"name": prop})
                if tag and tag.get("content"):
                    img_url = str(tag["content"]).strip()
                    if img_url.startswith("//"):
                        img_url = f"https:{img_url}"
                    elif img_url.startswith("/"):
                        img_url = urljoin(str(resp.url), img_url)
                    if (
                        img_url.startswith(("http://", "https://"))
                        and not is_generic_placeholder_image(img_url)
                    ):
                        return img_url
    except Exception:
        return ""
    return ""


def is_generic_placeholder_image(url: str) -> bool:
    """Detect generic aggregator/Google logos (e.g. Google News blue 'G' icon)."""
    if not url:
        return True
    low = url.lower()
    generic_markers = (
        "news.google.com",
        "googleusercontent.com",
        "gstatic.com",
        "google.com/images",
        "google.com/favicon",
        "ggpht.com",
        "favicon.ico",
    )
    return any(m in low for m in generic_markers)


def fallback_image_for_category(category: str, seed: str) -> str:
    """Return a clean, royalty-free Unsplash/Picsum fallback URL."""
    safe_seed = re.sub(r"[^a-zA-Z0-9]", "", seed)[:24] or "journal"
    # Deterministic, always-available, no-API-key editorial photography fallback
    return f"https://picsum.photos/seed/{safe_seed}/960/540"
