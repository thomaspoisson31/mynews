from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from app.config import Settings
from app.models import (
    Article,
    ArticleLink,
    CandidateItem,
    Edition,
    InterestProfile,
    JournalConfig,
)

logger = logging.getLogger(__name__)


def _length_instruction(length: str) -> str:
    if length == "court":
        return "2 à 3 phrases percutantes (40 à 60 mots maximum)."
    if length == "détaillé":
        return "1 à 2 paragraphes riches et structurés (130 à 190 mots)."
    return "1 paragraphe dense et agréable à lire (70 à 110 mots)."


class _GeminiLinkPayload(BaseModel):
    label: str
    url: str


class _GeminiArticlePayload(BaseModel):
    id: str
    title: str
    category: str
    tag: str
    summary: str
    why_it_matters: str = ""
    links: list[_GeminiLinkPayload] = Field(default_factory=list)
    image_url: str = ""
    source_name: str = ""
    published_at: str = ""
    relevance_score: int = 80
    is_featured: bool = False
    reading_time_min: int = 2


class _GeminiEditionPayload(BaseModel):
    editorial_note: str = ""
    articles: list[_GeminiArticlePayload] = Field(default_factory=list)


def _extract_json_block(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        cleaned = cleaned[start : end + 1]
    try:
        return json.loads(cleaned, strict=False)
    except json.JSONDecodeError:
        # Repair common LLM glitch: trailing commas before } or ]
        repaired = re.sub(r",\s*([}\]])", r"\1", cleaned)
        return json.loads(repaired, strict=False)


def _normalize_tag(raw: str) -> str:
    low = (raw or "").strip().lower()
    if "souvenir" in low or "saviez" in low or "froid" in low:
        return "Souvenir / Le saviez-vous ?"
    if "vid" in low or "youtube" in low:
        return "Vidéo"
    if "podcast" in low or "audio" in low:
        return "Podcast"
    return "Actualité"


def _lookup_override(mapping: dict[str, Any], profile: InterestProfile) -> Any:
    """Match category override by exact title, slug, or case-insensitive substring."""
    if not mapping:
        return None
    targets = [profile.title.lower(), profile.slug.lower(), profile.title.split("/")[-1].strip().lower()]
    for key, val in mapping.items():
        kl = key.strip().lower()
        if kl in targets or any(kl in t for t in targets):
            return val
    return None


_DEFAULT_EDITOR_CHARTER = """RÔLE : Rédacteur en chef exigeant d'un magazine quotidien privé (esprit Numerama / Wired / Courrier International).

1. RÈGLE D'OR : ZÉRO RÉPÉTITION (mémoire éditoriale sur 7 jours)
- Ne republie JAMAIS un article, une vidéo, un podcast ou un sujet « froid » dont l'URL, le titre ou l'angle principal est déjà apparu dans les éditions des 7 derniers jours (fournies en contexte).
- La « Une » doit obligatoirement mettre en avant un thème différent de la Une de la veille (sauf événement majeur véritablement nouveau avec une information inédite).
- Une même anecdote culturelle (« Le saviez-vous ? ») ne doit pas être recyclée sur la période archivée.

2. ÉQUILIBRE & DIVERSITÉ DE L'ÉDITION
- Alterne les registres : une édition réussie ne se contente pas d'empiler des actus tech ou sport. Fais dialoguer l'actualité immédiate, la culture de fond, la vidéo et le podcast.
- Privilégie la fraîcheur et l'angle inédit : entre deux articles sur un même événement, retiens celui qui apporte le plus d'analyse ou de mise en perspective plutôt qu'une simple dépêche.
- Respecte les quotas demandés (ratio actu chaude / fond, ratio vidéo / web, nombre d'items et format préféré par catégorie) comme un vrai chemin de fer éditorial.

3. EXIGENCE D'ÉCRITURE & TITRAGE
- Titres informatifs, précis et vivants (pas de piège à clic, pas de formulations génériques type « tout savoir sur… » ou « un tournant majeur »).
- Résumés incarnés, clairs et fluides : va droit à l'essentiel (faits clés, contexte, enjeu), évite les répétitions de formules entre cartes et les clichés IA (« force est de constater », « à l'ère de », « bouleverse le paysage »).
- Champ « Pourquoi ça compte » : apporte un vrai lien personnel avec le second cerveau du lecteur (pas une paraphrase du titre).
- Édito du jour : 2 phrases maximum qui tissent un fil rouge malin entre 2 ou 3 sujets marquants du numéro (sans lister platement le sommaire).

4. RIGUEUR FACTUELLE & SOURCES
- Ne réinvente jamais un fait, un chiffre ou une URL.
- Pour les contenus « froids » (Le saviez-vous ?, entretiens intemporels, rappels Top 100), choisis un angle précis, surprenant et vérifiable (date, anecdote concrète, coulisse de création).
- Évite d'ouvrir la Une avec un sujet trop large ou vague : choisis l'histoire la plus mémorable et spécifique de la journée."""


def _build_memory_section(recent_editions: list[Edition] | None) -> str:
    if not recent_editions:
        return ""

    last_featured = ""
    past_titles: list[str] = []
    for idx, ed in enumerate(recent_editions[:7]):
        for art in ed.articles:
            if idx == 0 and art.is_featured and not last_featured:
                last_featured = f"[{art.category}] {art.title} ({ed.edition_date})"
            past_titles.append(f"- ({ed.edition_date}) [{art.category}] {art.title}")

    lines: list[str] = ["\nMÉMOIRE ÉDITORIALE (7 DERNIERS JOURS — À NE PAS RÉPÉTER) :"]
    if last_featured:
        lines.append(f"- Dernière « Une » (thème à éviter pour la Une aujourd'hui) : {last_featured}")
    if past_titles:
        lines.append("- Sujets / titres déjà publiés récemment :")
        lines.extend(past_titles[:55])
    lines.append("")
    return "\n".join(lines)


def _build_prompt(
    config: JournalConfig,
    interests: list[InterestProfile],
    candidates: list[CandidateItem],
    today_label: str,
    recent_editions: list[Edition] | None = None,
) -> str:
    nb_news, nb_cold = config.news_cold_split
    nb_video, nb_web = config.video_web_split
    charter = (config.charte_editoriale or "").strip() or _DEFAULT_EDITOR_CHARTER
    memory_section = _build_memory_section(recent_editions)

    interest_blocks: list[str] = []
    category_rules: list[str] = []

    for p in interests:
        cat_nb = _lookup_override(config.nb_items_par_categorie, p)
        if cat_nb is None:
            cat_nb = p.nb_items
        cat_fmt = _lookup_override(config.formats_par_categorie, p) or p.preferred_format

        prefs: list[str] = []
        if cat_nb is not None:
            prefs.append(f"nombre d'items souhaité : {cat_nb}")
        if cat_fmt:
            prefs.append(f"format préféré : {cat_fmt}")

        pref_line = f"\n- Préférences éditoriales : {' | '.join(prefs)}" if prefs else ""
        if prefs:
            category_rules.append(f"- **{p.title}** : {', '.join(prefs)}")

        interest_blocks.append(
            f"### {p.title} (slug: {p.slug})\n"
            f"- Mots-clés : {', '.join(p.keywords) if p.keywords else '(aucun)'}\n"
            f"- Contexte : {p.context[:600] if p.context else '(libre)'}"
            f"{pref_line}"
        )

    interests_summary = "\n\n".join(interest_blocks)
    category_rules_text = (
        "\nCONSIGNES SPÉCIFIQUES PAR CATÉGORIE (prioritaires) :\n"
        + "\n".join(category_rules)
        + "\n"
        "Rappel des formats préférés :\n"
        "- `vidéo` : privilégie les candidats YouTube (tag `Vidéo`).\n"
        "- `résumé texte` : propose un résumé autonome et riche (la lecture suffit sans cliquer).\n"
        "- `lien site` : résumé concis orienté vers la découverte et le clic sur le lien source web.\n"
        "- `podcast` : privilégie les épisodes audio (tag `Podcast`).\n"
        if category_rules
        else ""
    )

    candidates_json = json.dumps(
        [
            {
                "id": c.id,
                "title": c.title,
                "url": c.url,
                "source_name": c.source_name,
                "source_type": c.source_type,
                "category": c.interest_title,
                "published_at": c.published_at,
                "excerpt": c.excerpt[:350],
                "image_url": c.image_url,
            }
            for c in candidates[:60]
        ],
        ensure_ascii=False,
        indent=2,
    )

    return f"""Tu es le rédacteur en chef de « {config.titre_journal} », un mini-journal web privé et ultra-personnalisé.
Nous sommes le {today_label}.

CHARTE DU RÉDACTEUR EN CHEF :
{charter}
{memory_section}
OBJECTIF & ÉQUILIBRES ÉDITORIAUX :
Construis l'édition du jour contenant EXACTEMENT {config.nb_articles} articles en respectant au plus près ces équilibres :
1. **Actualités « chaudes » vs contenus de fond / génériques** (ratio `{config.ratio_actualite_vs_froid}`) :
   - Environ **{nb_news}** contenus d'actualité récente (tag `Actualité`, `Vidéo` ou `Podcast`).
   - Environ **{nb_cold}** contenus génériques / de fond (tag EXACT : `"Souvenir / Le saviez-vous ?"` : entretiens intemporels, reportages de fond, rappels Top 100, anecdotes culturelles vérifiables).
2. **Ratio Vidéo vs Pages web** (ratio `{config.ratio_video_vs_web}`) :
   - Environ **{nb_video}** contenus vidéo (YouTube, tag `Vidéo`) si disponibles dans les candidats.
   - Environ **{nb_web}** contenus issus de pages web / articles / podcasts (tags `Actualité`, `Podcast` ou `Souvenir / Le saviez-vous ?`).
{category_rules_text}
STYLE ÉDITORIAL :
- Style rédactionnel demandé : {config.style_redactionnel}
- Longueur de chaque résumé : {_length_instruction(config.longueur_resumes)}
- Langue : français soigné, inspiré de la presse magazine tech & culture moderne (Numerama, Wired).

SECOND CERVEAU (centres d'intérêt de l'utilisateur) :
{interests_summary}

CANDIDATS COLLECTÉS (flux RSS, YouTube, podcasts, veille web) :
{candidates_json}

RÈGLES STRICTES :
1. Pour les articles issus des candidats, conserve EXACTEMENT leur URL originale et leur `image_url` si fournie.
2. Pour les contenus « froids » ("Souvenir / Le saviez-vous ?"), propose un sujet réellement passionnant et exact, et fournis si possible un lien fiable (ex: page Wikipedia française ou source de référence).
3. Ne fabrique jamais de fausse actualité. Si la liste de candidats est trop petite ou manque de vidéos pour atteindre le ratio exact, approche-toi au mieux sans inventer de lien.
4. Élis exactement UN article avec `"is_featured": true` (la « Une » la plus forte et pertinente de l'édition).
5. Attribue un score `relevance_score` entre 60 et 99 reflétant l'alignement avec le second cerveau.
6. Réponds UNIQUEMENT avec un objet JSON valide suivant exactement ce schéma :

{{
  "editorial_note": "1 à 2 phrases d'édito chaleureux et incisif résumant l'édition du soir",
  "articles": [
    {{
      "id": "art-1",
      "title": "Titre accrocheur et clair",
      "category": "Nom du thème (ex: Stade Toulousain)",
      "tag": "Actualité | Souvenir / Le saviez-vous ? | Vidéo | Podcast",
      "summary": "Résumé respectant la longueur et le style demandés.",
      "why_it_matters": "Une phrase courte expliquant pourquoi ça intéresse le lecteur.",
      "links": [
        {{"label": "Nom de la source", "url": "https://..."}}
      ],
      "image_url": "https://... ou chaîne vide",
      "source_name": "Nom de la source",
      "published_at": "Date ou chaîne vide",
      "relevance_score": 92,
      "is_featured": true,
      "reading_time_min": 2
    }}
  ]
}}
"""


_FALLBACK_MODELS = [
    "gemini-flash-latest",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-2.5-flash-lite",
    "gemini-2.5-flash",
]


def _is_retryable_gemini_error(exc: Exception) -> bool:
    msg = str(exc).upper()
    return any(
        token in msg
        for token in (
            "503",
            "UNAVAILABLE",
            "429",
            "RESOURCE_EXHAUSTED",
            "DEADLINE_EXCEEDED",
            "504",
            "500",
            "INTERNAL",
            "OVERLOADED",
        )
    )


def _is_model_unavailable_error(exc: Exception) -> bool:
    msg = str(exc).upper()
    return any(token in msg for token in ("404", "NOT_FOUND", "NOT FOUND", "DEPRECATED", "NO LONGER AVAILABLE"))


def _build_model_chain(primary: str) -> list[str]:
    ordered: list[str] = []
    for m in [primary.strip(), *_FALLBACK_MODELS]:
        if m and m not in ordered:
            ordered.append(m)
    return ordered


def generate_edition_with_gemini(
    settings: Settings,
    config: JournalConfig,
    interests: list[InterestProfile],
    candidates: list[CandidateItem],
    recent_editions: list[Edition] | None = None,
) -> Edition:
    if not settings.gemini_configured:
        raise RuntimeError("GEMINI_API_KEY manquante.")

    tz = ZoneInfo(settings.timezone)
    now = datetime.now(tz)
    edition_date = now.strftime("%Y-%m-%d")
    today_label = now.strftime("%d/%m/%Y à %H:%M")

    client = genai.Client(
        api_key=settings.gemini_api_key,
        http_options=types.HttpOptions(timeout=60_000),
    )
    prompt = _build_prompt(config, interests, candidates, today_label, recent_editions=recent_editions)
    model_chain = _build_model_chain(settings.gemini_model)

    logger.info(
        "Gemini : démarrage génération (modèle demandé='%s', chaîne=%s, "
        "intérêts=%d, candidats=%d, taille_prompt=%d car.)",
        settings.gemini_model,
        model_chain,
        len(interests),
        len(candidates),
        len(prompt),
    )

    response = None
    data: dict[str, Any] | None = None
    raw_text = ""
    model_used = settings.gemini_model
    errors: list[str] = []

    for model_name in model_chain:
        max_attempts = 2 if model_name == settings.gemini_model else 1
        for attempt in range(1, max_attempts + 1):
            t0 = time.monotonic()
            logger.info(
                "Gemini : appel modèle='%s' (tentative %d/%d)…",
                model_name,
                attempt,
                max_attempts,
            )
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        temperature=0.45,
                        response_mime_type="application/json",
                        response_schema=_GeminiEditionPayload,
                    ),
                )
                elapsed = time.monotonic() - t0
                raw_text = response.text or ""
                if not raw_text.strip():
                    raise ValueError(f"Réponse vide de {model_name}")
                # Parse & validate JSON INSIDE the loop so malformed JSON falls back to the next model
                data = _extract_json_block(raw_text)
                model_used = model_name
                logger.info(
                    "Gemini : succès avec modèle='%s' en %.2fs (réponse=%d car.)",
                    model_name,
                    elapsed,
                    len(raw_text),
                )
                break
            except Exception as exc:
                elapsed = time.monotonic() - t0
                err_summary = f"{model_name} (t{attempt}, {elapsed:.1f}s): {exc}"
                errors.append(err_summary)
                logger.warning("Gemini : échec %s", err_summary)
                response = None
                data = None

                # Malformed JSON or empty output -> try next model immediately
                if isinstance(exc, (json.JSONDecodeError, ValueError)):
                    logger.warning(
                        "Gemini : réponse invalide/vide sur '%s', passage au modèle suivant.",
                        model_name,
                    )
                    break
                if _is_model_unavailable_error(exc):
                    logger.warning(
                        "Gemini : modèle '%s' introuvable/indisponible, passage au suivant.",
                        model_name,
                    )
                    break
                if _is_retryable_gemini_error(exc):
                    if attempt < max_attempts:
                        wait_s = 4 * attempt
                        logger.info(
                            "Gemini : erreur temporaire (503/429), nouvelle tentative dans %ds…",
                            wait_s,
                        )
                        time.sleep(wait_s)
                        continue
                    logger.warning(
                        "Gemini : modèle '%s' surchargé, tentative sur le modèle de secours suivant.",
                        model_name,
                    )
                    break
                # Non-retryable error (e.g. invalid API key, bad request)
                raise RuntimeError(f"Erreur Gemini non récupérable ({model_name}) : {exc}") from exc
        if data is not None:
            break

    if response is None or data is None:
        detail = " | ".join(errors[-4:])
        raise RuntimeError(f"Tous les modèles Gemini ont échoué : {detail}")

    # Index candidates by URL to preserve verified image_url / published_at if Gemini drops them
    cand_by_url = {c.url: c for c in candidates}

    articles: list[Article] = []
    for idx, item in enumerate(data.get("articles", [])[: config.nb_articles], start=1):
        links = [
            ArticleLink(label=str(lk.get("label") or "Source"), url=str(lk.get("url") or ""))
            for lk in (item.get("links") or [])
            if isinstance(lk, dict) and str(lk.get("url") or "").startswith(("http://", "https://"))
        ]
        first_url = links[0].url if links else ""
        matched = cand_by_url.get(first_url)

        image_url = str(item.get("image_url") or "").strip()
        if not image_url and matched:
            image_url = matched.image_url

        published_at = str(item.get("published_at") or (matched.published_at if matched else "")).strip()
        source_name = str(item.get("source_name") or (matched.source_name if matched else "Rédaction IA")).strip()

        articles.append(
            Article(
                id=str(item.get("id") or f"art-{idx}"),
                title=str(item.get("title") or "Sans titre").strip(),
                category=str(item.get("category") or "Découverte").strip(),
                tag=_normalize_tag(str(item.get("tag") or "Actualité")),  # type: ignore[arg-type]
                summary=str(item.get("summary") or "").strip(),
                why_it_matters=str(item.get("why_it_matters") or "").strip(),
                links=links,
                image_url=image_url,
                source_name=source_name,
                published_at=published_at,
                relevance_score=max(0, min(100, int(item.get("relevance_score") or 80))),
                is_featured=bool(item.get("is_featured", False)),
                reading_time_min=max(1, min(30, int(item.get("reading_time_min") or 2))),
            )
        )

    # Guarantee exactly one featured article
    if articles and not any(a.is_featured for a in articles):
        best = max(articles, key=lambda a: a.relevance_score)
        best.is_featured = True
    elif sum(1 for a in articles if a.is_featured) > 1:
        kept = False
        for a in articles:
            if a.is_featured and not kept:
                kept = True
            else:
                a.is_featured = False

    # Use exact Gemini usage_metadata when returned; otherwise approximate ~4 chars/token
    tokens_estimated = 0
    usage = getattr(response, "usage_metadata", None)
    if usage is not None:
        total = getattr(usage, "total_token_count", None)
        if total:
            tokens_estimated = int(total)
        else:
            p_tok = int(getattr(usage, "prompt_token_count", 0) or 0)
            c_tok = int(getattr(usage, "candidates_token_count", 0) or 0)
            tokens_estimated = p_tok + c_tok
    if tokens_estimated <= 0:
        tokens_estimated = max(1, (len(prompt) + len(raw_text)) // 4)

    logger.info(
        "Gemini (%s) : tokens utilisés/estimés = %d",
        model_used,
        tokens_estimated,
    )

    return Edition(
        edition_date=edition_date,
        generated_at=now.isoformat(),
        journal_title=config.titre_journal,
        journal_subtitle=config.sous_titre,
        editorial_note=str(data.get("editorial_note") or "").strip(),
        style_used=config.style_redactionnel,
        ratio_used=config.ratio_actualite_vs_froid,
        sources_scanned=len(candidates),
        tokens_estimated=tokens_estimated,
        model_used=model_used,
        interests_used=[p.title for p in interests],
        articles=articles,
    )
