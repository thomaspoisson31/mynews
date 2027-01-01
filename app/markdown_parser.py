from __future__ import annotations

import re
from typing import Any
import yaml

from app.models import InterestProfile, JournalConfig


_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", re.DOTALL)
_URL_RE = re.compile(r"https?://[^\s\)\]>\"']+")
_KEYVAL_RE = re.compile(r"^\s*[-*]?\s*([a-zA-Z0-9_àéèêëîïôùûçÀÉÈÊËÎÏÔÙÛÇ-]+)\s*:\s*(.+?)\s*$")


def _extract_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    match = _FRONTMATTER_RE.match(text.strip())
    if not match:
        return {}, text.strip()
    raw_yaml, body = match.group(1), match.group(2)
    try:
        data = yaml.safe_load(raw_yaml) or {}
        if not isinstance(data, dict):
            return {}, body.strip()
        return data, body.strip()
    except yaml.YAMLError:
        return {}, text.strip()


def _normalize_length(val: Any) -> str:
    if not val:
        return "moyen"
    s = str(val).strip().lower()
    if s in {"court", "short", "bref"}:
        return "court"
    if s in {"détaillé", "detaille", "long", "detailed"}:
        return "détaillé"
    return "moyen"


def _parse_int_map(raw: Any) -> dict[str, int]:
    out: dict[str, int] = {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            try:
                out[str(k).strip()] = max(0, min(10, int(str(v).strip())))
            except ValueError:
                continue
    elif isinstance(raw, str):
        for pair in re.split(r"[,;]", raw):
            if "=" in pair:
                k, v = pair.split("=", 1)
                try:
                    out[k.strip()] = max(0, min(10, int(v.strip())))
                except ValueError:
                    continue
    return out


def _parse_str_map(raw: Any) -> dict[str, str]:
    out: dict[str, str] = {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            ks, vs = str(k).strip(), str(v).strip()
            if ks and vs:
                out[ks] = vs
    elif isinstance(raw, str):
        for pair in re.split(r"[,;]", raw):
            if "=" in pair:
                k, v = pair.split("=", 1)
                ks, vs = k.strip(), v.strip()
                if ks and vs:
                    out[ks] = vs
    return out


def parse_config_markdown(text: str) -> JournalConfig:
    """Parse /config.md (or Google Doc 'config') supporting YAML frontmatter and plain key: value."""
    text = text.lstrip("\ufeff")
    fm, body = _extract_frontmatter(text)
    merged: dict[str, Any] = {}

    # Also allow plain Markdown / Google Docs key: value lines in body
    for line in body.splitlines():
        if line.strip().startswith("#"):
            continue
        m = _KEYVAL_RE.match(line)
        if m:
            key = m.group(1).strip().lower().replace("-", "_")
            val = m.group(2).strip().strip('"').strip("'")
            merged[key] = val

    for k, v in fm.items():
        merged[str(k).strip().lower().replace("-", "_")] = v

    kwargs: dict[str, Any] = {}
    if "titre_journal" in merged:
        kwargs["titre_journal"] = str(merged["titre_journal"])
    if "sous_titre" in merged:
        kwargs["sous_titre"] = str(merged["sous_titre"])
    if "nb_articles" in merged:
        try:
            kwargs["nb_articles"] = max(3, min(25, int(str(merged["nb_articles"]).split()[0])))
        except ValueError:
            pass
    if "ratio_actualite_vs_froid" in merged:
        kwargs["ratio_actualite_vs_froid"] = str(merged["ratio_actualite_vs_froid"])
    elif "focus_actu_chaude_vs_fond" in merged:
        kwargs["ratio_actualite_vs_froid"] = str(merged["focus_actu_chaude_vs_fond"])
    if "ratio_video_vs_web" in merged:
        kwargs["ratio_video_vs_web"] = str(merged["ratio_video_vs_web"])
    if "longueur_resumes" in merged:
        kwargs["longueur_resumes"] = _normalize_length(merged["longueur_resumes"])
    if "style_redactionnel" in merged:
        kwargs["style_redactionnel"] = str(merged["style_redactionnel"])
    if "frequence_refresh" in merged:
        kwargs["frequence_refresh"] = str(merged["frequence_refresh"])
    if "langue" in merged:
        kwargs["langue"] = str(merged["langue"])
    if "nb_items_par_categorie" in merged:
        kwargs["nb_items_par_categorie"] = _parse_int_map(merged["nb_items_par_categorie"])
    if "formats_par_categorie" in merged:
        kwargs["formats_par_categorie"] = _parse_str_map(merged["formats_par_categorie"])
    if "charte_editoriale" in merged:
        kwargs["charte_editoriale"] = str(merged["charte_editoriale"]).strip()

    # Optional dedicated section "# Charte éditoriale" inside config.md / Google Doc 'config'
    if not kwargs.get("charte_editoriale"):
        charte_lines: list[str] = []
        in_charte = False
        for raw_line in body.splitlines():
            stripped = raw_line.strip()
            if stripped.startswith("#"):
                heading = stripped.lstrip("#").strip().lower()
                if "charte" in heading or "rédacteur en chef" in heading or "redacteur en chef" in heading:
                    in_charte = True
                    continue
                if in_charte:
                    break
            elif in_charte:
                charte_lines.append(raw_line)
        charte_text = "\n".join(charte_lines).strip()
        if charte_text:
            kwargs["charte_editoriale"] = charte_text[:3000]

    return JournalConfig(**kwargs)


def _as_list(value: Any) -> list[str]:
    if not value:
        return []
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    return [part.strip() for part in str(value).split(",") if part.strip()]


def parse_interest_markdown(
    filename: str,
    text: str,
    category_prefix: str = "",
) -> InterestProfile:
    """Parse an /interets/*.md or exported Google Doc into an InterestProfile."""
    text = text.lstrip("\ufeff")
    slug = re.sub(r"\.(md|txt)$", "", filename, flags=re.IGNORECASE).strip()
    fm, body = _extract_frontmatter(text)

    # Title: frontmatter -> first H1 -> filename (without extension)
    title = str(fm.get("titre") or fm.get("title") or "").strip()
    if not title:
        for line in body.splitlines():
            if line.strip().startswith("# "):
                title = line.strip()[2:].strip()
                break
    if not title:
        title = slug.replace("-", " ").replace("_", " ").strip()
    display_title = f"{category_prefix} / {title}" if category_prefix else title

    keywords: list[str] = []
    keywords.extend(_as_list(fm.get("mots_cles") or fm.get("mots-cles") or fm.get("keywords")))

    rss_urls: list[str] = _as_list(fm.get("rss") or fm.get("flux_rss"))
    youtube_urls: list[str] = _as_list(fm.get("youtube") or fm.get("chaines_youtube"))
    podcast_urls: list[str] = _as_list(fm.get("podcasts") or fm.get("podcast"))
    preferred_format: str = str(fm.get("format_prefere") or fm.get("format") or "").strip()
    nb_items: int | None = None
    raw_nb = fm.get("nb_items") or fm.get("nb_articles")
    if raw_nb is not None:
        try:
            nb_items = max(0, min(10, int(str(raw_nb).strip().split()[0])))
        except ValueError:
            pass

    # Parse Markdown sections to extract bullets for keywords, URLs, and inline Google Doc settings
    current_section = ""
    context_lines: list[str] = []

    for raw_line in body.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        # Allow inline directives inside plain Google Docs (no YAML frontmatter needed)
        kv = _KEYVAL_RE.match(line)
        if kv:
            k_norm = kv.group(1).strip().lower().replace("-", "_")
            v_norm = kv.group(2).strip().strip('"').strip("'")
            if k_norm in {"format_prefere", "format"} and not preferred_format:
                preferred_format = v_norm
                continue
            if k_norm in {"nb_items", "nb_articles"} and nb_items is None:
                try:
                    nb_items = max(0, min(10, int(v_norm.split()[0])))
                    continue
                except ValueError:
                    pass
        if line.startswith("#"):
            heading = line.lstrip("#").strip().lower()
            if any(k in heading for k in ["mot-cl", "mots-cl", "mot cl", "mots cl", "keyword"]):
                current_section = "keywords"
            elif "rss" in heading or "flux" in heading or "blog" in heading or "site" in heading:
                current_section = "rss"
            elif "youtube" in heading or "vidéo" in heading or "video" in heading or "chaîne" in heading:
                current_section = "youtube"
            elif "podcast" in heading or "audio" in heading:
                current_section = "podcast"
            else:
                current_section = "context"
            continue

        urls = _URL_RE.findall(line)
        clean_line = re.sub(r"^[-*•]\s+", "", line)

        if current_section == "keywords":
            for part in re.split(r"[,;]", clean_line):
                token = part.strip(" `*_")
                if token and len(token) <= 80:
                    keywords.append(token)
        elif current_section == "rss" and urls:
            rss_urls.extend(urls)
        elif current_section == "youtube" and urls:
            youtube_urls.extend(urls)
        elif current_section == "podcast" and urls:
            podcast_urls.extend(urls)
        else:
            # Auto-classify stray URLs found in context
            for url in urls:
                low = url.lower()
                if "youtube.com" in low or "youtu.be" in low:
                    youtube_urls.append(url)
                elif any(p in low for p in ["podcast", "anchor.fm", "feedburner", "acast", "audioboom", "transistor.fm", "simplecast", "megaphone"]):
                    podcast_urls.append(url)
                elif any(r in low for r in ["rss", "feed", "atom", ".xml"]):
                    rss_urls.append(url)
            context_lines.append(clean_line)

    # Deduplicate preserving order
    def _dedup(items: list[str]) -> list[str]:
        seen: set[str] = set()
        out: list[str] = []
        for item in items:
            if item and item not in seen:
                seen.add(item)
                out.append(item)
        return out

    dedup_keywords = _dedup(keywords)
    # Google Docs without a "Mots-clés" section still get their title as discovery keyword
    if not dedup_keywords and title:
        dedup_keywords = [title]

    return InterestProfile(
        slug=slug,
        title=display_title,
        keywords=dedup_keywords,
        context="\n".join(context_lines).strip()[:2000],
        rss_urls=_dedup(rss_urls),
        youtube_urls=_dedup(youtube_urls),
        podcast_urls=_dedup(podcast_urls),
        preferred_format=preferred_format,
        nb_items=nb_items,
        raw_markdown=text[:4000],
    )
