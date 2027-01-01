from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Any

from app.collectors import (
    collect_all_candidates,
    fallback_image_for_category,
    fetch_og_image,
    is_generic_placeholder_image,
)
from app.config import Settings
from app.drive_client import DriveClient
from app.gemini_service import generate_edition_with_gemini
from app.models import Edition

logger = logging.getLogger(__name__)


async def _enrich_missing_images(edition: Edition) -> None:
    """Fetch OpenGraph images for missing or generic aggregator logos (e.g. Google News 'G')."""
    async def _resolve(article):
        if (
            article.image_url
            and article.image_url.startswith(("http://", "https://"))
            and not is_generic_placeholder_image(article.image_url)
        ):
            return
        article.image_url = ""
        for link in article.links:
            og = await fetch_og_image(link.url)
            if og and not is_generic_placeholder_image(og):
                article.image_url = og
                return
        article.image_url = fallback_image_for_category(article.category, article.id + article.title)

    await asyncio.gather(*(_resolve(a) for a in edition.articles), return_exceptions=True)


async def run_generation_pipeline(
    settings: Settings,
    on_step: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """
    Full stateless generation pipeline (non-blocking: sync I/O runs in worker threads):
    1. Read config and interests (Google Docs / .md / .txt, recursive) from Google Drive
    2. Collect candidates (RSS, YouTube, podcasts, keyword web discovery)
    3. Curate, score, summarize & add cold content via Gemini
    4. Enrich missing images (og:image / fallback)
    5. Save /archives/edition-YYYY-MM-DD.json to Drive & prune > 7 days
    """
    def _notify(msg: str) -> None:
        logger.info("Pipeline : %s", msg)
        if on_step:
            on_step(msg)

    t_start = time.monotonic()
    _notify("Lecture de Google Drive…")
    drive = await asyncio.to_thread(DriveClient, settings)
    config = await asyncio.to_thread(drive.read_config)
    interests = await asyncio.to_thread(drive.read_interests)
    recent_editions = await asyncio.to_thread(drive.read_recent_editions, 7)

    if not interests:
        raise RuntimeError(
            "Aucun document (Google Doc, .md ou .txt) trouvé dans votre dossier Google Drive. "
            "Vérifiez le partage du dossier avec le compte de service."
        )

    # Build normalized URL exclusion set from last 7 editions to prevent repeat articles
    seen_urls: set[str] = set()
    for ed in recent_editions:
        for art in ed.articles:
            for lk in art.links:
                norm = lk.url.split("#")[0].strip().lower()
                if norm:
                    seen_urls.add(norm)

    _notify(f"Collecte des sources ({len(interests)} thèmes)…")
    raw_candidates = await collect_all_candidates(interests, lang=config.langue)
    candidates = [
        c for c in raw_candidates
        if c.url.split("#")[0].strip().lower() not in seen_urls
    ]
    skipped = len(raw_candidates) - len(candidates)
    if skipped > 0:
        logger.info("Anti-doublons : %d candidats déjà publiés sur 7 jours écartés.", skipped)
    # Keep a safety fallback if filtering removed almost everything
    if len(candidates) < 3 and raw_candidates:
        candidates = raw_candidates

    _notify("Rédaction de l'édition par Gemini…")
    edition = await asyncio.to_thread(
        generate_edition_with_gemini,
        settings,
        config,
        interests,
        candidates,
        recent_editions,
    )

    _notify("Recherche des illustrations…")
    await _enrich_missing_images(edition)

    edition.generation_duration_s = round(time.monotonic() - t_start, 1)

    _notify("Sauvegarde dans /archives/ sur Google Drive…")
    storage = await asyncio.to_thread(
        drive.save_edition_and_prune,
        edition,
        settings.archive_retention_days,
    )

    total_duration = round(time.monotonic() - t_start, 1)
    return {
        "status": "ok",
        "edition_date": edition.edition_date,
        "generated_at": edition.generated_at,
        "articles_count": len(edition.articles),
        "candidates_scanned": len(candidates),
        "duration_s": total_duration,
        "tokens_estimated": edition.tokens_estimated,
        "model_used": edition.model_used,
        "interests_used": edition.interests_used,
        "drive_file": storage["file_name"],
        "pruned_files": storage["pruned"],
    }
