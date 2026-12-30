from __future__ import annotations

import asyncio
import logging
from typing import Any

from app.collectors import (
    collect_all_candidates,
    fallback_image_for_category,
    fetch_og_image,
)
from app.config import Settings
from app.drive_client import DriveClient
from app.gemini_service import generate_edition_with_gemini
from app.models import Edition

logger = logging.getLogger(__name__)


async def _enrich_missing_images(edition: Edition) -> None:
    """Fetch OpenGraph images for articles that lack a thumbnail, with royalty-free fallback."""
    async def _resolve(article):
        if article.image_url and article.image_url.startswith(("http://", "https://")):
            return
        for link in article.links:
            og = await fetch_og_image(link.url)
            if og:
                article.image_url = og
                return
        article.image_url = fallback_image_for_category(article.category, article.id + article.title)

    await asyncio.gather(*(_resolve(a) for a in edition.articles), return_exceptions=True)


async def run_generation_pipeline(settings: Settings) -> dict[str, Any]:
    """
    Full stateless generation pipeline:
    1. Read config.md and /interets/*.md from Google Drive
    2. Collect candidates (RSS, YouTube, podcasts, keyword web discovery)
    3. Curate, score, summarize & add cold content via Gemini
    4. Enrich missing images (og:image / fallback)
    5. Save /archives/edition-YYYY-MM-DD.json to Drive & prune > 7 days
    """
    drive = DriveClient(settings)
    config = drive.read_config()
    interests = drive.read_interests()

    if not interests:
        raise RuntimeError(
            "Aucun fichier .md trouvé dans /interets/ sur Google Drive. "
            "Ajoutez au moins un centre d'intérêt avant de générer l'édition."
        )

    candidates = await collect_all_candidates(interests, lang=config.langue)
    edition = generate_edition_with_gemini(settings, config, interests, candidates)
    await _enrich_missing_images(edition)

    storage = drive.save_edition_and_prune(
        edition,
        retention_days=settings.archive_retention_days,
    )

    return {
        "status": "ok",
        "edition_date": edition.edition_date,
        "generated_at": edition.generated_at,
        "articles_count": len(edition.articles),
        "candidates_scanned": len(candidates),
        "interests_used": edition.interests_used,
        "drive_file": storage["file_name"],
        "pruned_files": storage["pruned"],
    }
