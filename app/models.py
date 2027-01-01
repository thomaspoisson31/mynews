from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field


ContentTag = Literal[
    "Actualité",
    "Souvenir / Le saviez-vous ?",
    "Vidéo",
    "Podcast",
]


class JournalConfig(BaseModel):
    """Settings parsed from Google Drive /config.md."""

    titre_journal: str = "Mon Mini-Journal"
    sous_titre: str = "Votre édition quotidienne sur mesure"
    nb_articles: int = Field(default=10, ge=3, le=25)
    ratio_actualite_vs_froid: str = "70/30"
    ratio_video_vs_web: str = "30/70"
    longueur_resumes: Literal["court", "moyen", "détaillé"] = "moyen"
    style_redactionnel: str = "journaliste tech & culture, ton posé, curieux et analytique"
    frequence_refresh: str = "tous les jours à 19h (Europe/Paris)"
    langue: str = "fr"
    nb_items_par_categorie: dict[str, int] = Field(default_factory=dict)
    formats_par_categorie: dict[str, str] = Field(default_factory=dict)
    charte_editoriale: str = ""

    @staticmethod
    def _split_ratio(ratio_str: str, total_items: int, default_first: float) -> tuple[int, int]:
        try:
            parts = ratio_str.replace("%", "").split("/")
            first_pct = float(parts[0].strip())
            second_pct = float(parts[1].strip())
            total = first_pct + second_pct
            if total <= 0:
                raise ValueError("Invalid ratio sum")
            nb_first = round(total_items * (first_pct / total))
            nb_first = max(0, min(total_items, nb_first))
            return nb_first, total_items - nb_first
        except Exception:
            nb_first = round(total_items * default_first)
            return nb_first, total_items - nb_first

    @property
    def news_cold_split(self) -> tuple[int, int]:
        """Return (nb_hot_news, nb_evergreen_cold) respecting ratio_actualite_vs_froid."""
        return self._split_ratio(self.ratio_actualite_vs_froid, self.nb_articles, 0.7)

    @property
    def video_web_split(self) -> tuple[int, int]:
        """Return (nb_video, nb_web) across sourced items respecting ratio_video_vs_web."""
        return self._split_ratio(self.ratio_video_vs_web, self.nb_articles, 0.3)


class InterestProfile(BaseModel):
    """Parsed from a single /interets/*.md file."""

    slug: str
    title: str
    keywords: list[str] = Field(default_factory=list)
    context: str = ""
    rss_urls: list[str] = Field(default_factory=list)
    youtube_urls: list[str] = Field(default_factory=list)
    podcast_urls: list[str] = Field(default_factory=list)
    preferred_format: str = ""
    nb_items: int | None = None
    raw_markdown: str = ""


class CandidateItem(BaseModel):
    """Raw content collected before AI curation."""

    id: str
    title: str
    url: str
    source_name: str
    source_type: Literal["Actualité", "Vidéo", "Podcast"]
    interest_slug: str
    interest_title: str
    published_at: str = ""
    excerpt: str = ""
    image_url: str = ""


class ArticleLink(BaseModel):
    label: str
    url: str


class Article(BaseModel):
    """Final curated item rendered in the mini-newspaper."""

    id: str
    title: str
    category: str
    tag: ContentTag
    summary: str
    why_it_matters: str = ""
    links: list[ArticleLink] = Field(default_factory=list)
    image_url: str = ""
    source_name: str = ""
    published_at: str = ""
    relevance_score: int = Field(default=80, ge=0, le=100)
    is_featured: bool = False
    reading_time_min: int = Field(default=2, ge=1, le=30)


class EditionMeta(BaseModel):
    date: str  # YYYY-MM-DD
    generated_at: str  # ISO 8601
    nb_articles: int
    file_name: str
    headline: str = ""


class Edition(BaseModel):
    """Full daily edition stored as /archives/edition-YYYY-MM-DD.json on Drive."""

    edition_date: str  # YYYY-MM-DD
    generated_at: str  # ISO 8601 with timezone
    journal_title: str = "Mon Mini-Journal"
    journal_subtitle: str = "Votre édition quotidienne sur mesure"
    editorial_note: str = ""
    style_used: str = ""
    ratio_used: str = ""
    sources_scanned: int = 0
    generation_duration_s: float = 0.0
    tokens_estimated: int = 0
    model_used: str = ""
    interests_used: list[str] = Field(default_factory=list)
    articles: list[Article] = Field(default_factory=list)
