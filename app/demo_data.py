from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.models import Article, ArticleLink, Edition, EditionMeta


def get_demo_archives() -> list[EditionMeta]:
    tz = ZoneInfo("Europe/Paris")
    today = datetime.now(tz)
    metas: list[EditionMeta] = []
    for offset in range(7):
        d = today - timedelta(days=offset)
        ds = d.strftime("%Y-%m-%d")
        metas.append(
            EditionMeta(
                date=ds,
                generated_at=d.replace(hour=19, minute=0, second=0).isoformat(),
                nb_articles=6 if offset == 0 else 4,
                file_name=f"edition-{ds}.json",
                headline="Édition de démonstration",
            )
        )
    return metas


def get_demo_edition(date_str: str | None = None) -> Edition:
    tz = ZoneInfo("Europe/Paris")
    now = datetime.now(tz)
    target_date = date_str or now.strftime("%Y-%m-%d")

    articles = [
        Article(
            id="demo-1",
            title="Stade Toulousain : comment la profondeur d'effectif redéfinit la gestion de la saison",
            category="Stade Toulousain",
            tag="Actualité",
            summary=(
                "Entre fenêtres internationales et doublons, le staff toulousain s'appuie sur "
                "une rotation rare entre jeunes issus du centre de formation et cadres expérimentés. "
                "L'analyse tactique montre une constance remarquable sur les rucks et la conquête, "
                "permettant d'aborder le printemps avec des jambes fraîches."
            ),
            why_it_matters="Clé pour suivre l'équilibre du groupe avant les phases finales.",
            links=[ArticleLink(label="Stade Toulousain", url="https://www.stadetoulousain.fr/")],
            image_url="https://picsum.photos/seed/rugby-toulouse/1200/675",
            source_name="La Dépêche / Rugbyrama",
            published_at=target_date,
            relevance_score=96,
            is_featured=True,
            reading_time_min=3,
        ),
        Article(
            id="demo-2",
            title="Le saviez-vous ? Comment Tolkien a inventé l'elfique avant même d'écrire Le Hobbit",
            category="Seigneur des Anneaux",
            tag="Souvenir / Le saviez-vous ?",
            summary=(
                "Avant la Terre du Milieu, il y avait la grammaire. Philologue passionné, "
                "J.R.R. Tolkien répétait que ses histoires existaient surtout pour donner un foyer "
                "à ses langues construites — le quenya et le sindarin. Une approche inversée qui "
                "explique encore la profondeur poétique de chaque nom propre dans l'œuvre."
            ),
            why_it_matters="Un rappel lumineux sur la genèse de votre univers fantasy favori.",
            links=[ArticleLink(label="Wikipédia — Langues de la Terre du Milieu", url="https://fr.wikipedia.org/wiki/Langues_de_la_Terre_du_Milieu")],
            image_url="https://picsum.photos/seed/middle-earth/960/540",
            source_name="Archives Culture",
            published_at=target_date,
            relevance_score=92,
            is_featured=False,
            reading_time_min=2,
        ),
        Article(
            id="demo-3",
            title="IA générative en 2026 : vers des assistants sobres, locaux et vraiment personnalisés",
            category="IA & Société",
            tag="Actualité",
            summary=(
                "L'engouement pour les modèles gigantesques laisse place à une vague plus pragmatique : "
                "des outils compacts, connectés à nos propres notes et capables de filtrer le bruit "
                "plutôt que d'en produire. Un tournant particulièrement visible dans les pratiques "
                "de veille personnelle et d'éducation."
            ),
            why_it_matters="Écho direct à votre démarche de second cerveau personnel.",
            links=[ArticleLink(label="Numerama", url="https://www.numerama.com/")],
            image_url="https://picsum.photos/seed/ai-society/960/540",
            source_name="Numerama",
            published_at=target_date,
            relevance_score=90,
            is_featured=False,
            reading_time_min=4,
        ),
        Article(
            id="demo-4",
            title="Vidéo : Décryptage tactique des lancements de jeu en touche dans le Top 14",
            category="Stade Toulousain",
            tag="Vidéo",
            summary=(
                "Une analyse visuelle claire de quinze minutes qui décortique les combinaisons "
                "à trois temps utilisées sur la ligne des 22 mètres. Idéal pour repérer en direct "
                "les appels leurres dès le prochain match."
            ),
            why_it_matters="Format court et pédagogique pour prolonger la lecture rugby.",
            links=[ArticleLink(label="YouTube", url="https://www.youtube.com/")],
            image_url="https://picsum.photos/seed/video-analysis/960/540",
            source_name="YouTube Rugby",
            published_at=target_date,
            relevance_score=87,
            is_featured=False,
            reading_time_min=15,
        ),
        Article(
            id="demo-5",
            title="Podcast : Redécouvrir la bande originale d'Howard Shore note après note",
            category="Seigneur des Anneaux",
            tag="Podcast",
            summary=(
                "Cet épisode passionnant explore l'utilisation des leitmotivs dans la trilogie "
                "cinématographique : comment le thème de la Comté se transforme subtilement au "
                "fil du voyage pour raconter l'usure du temps sans un seul mot de dialogue."
            ),
            why_it_matters="Croise votre amour de la Terre du Milieu et de votre Top 100 musique.",
            links=[ArticleLink(label="Écouter l'épisode", url="https://open.spotify.com/")],
            image_url="https://picsum.photos/seed/podcast-music/960/540",
            source_name="Radio Culture",
            published_at=target_date,
            relevance_score=89,
            is_featured=False,
            reading_time_min=28,
        ),
        Article(
            id="demo-6",
            title="Pyrénées : les stations misent sur la diversification quatre saisons",
            category="Ski Pyrénées",
            tag="Actualité",
            summary=(
                "Face aux hivers plus irréguliers, plusieurs domaines pyrénéens renforcent leurs "
                "itinéraires de randonnée hivernale, le ski de fond d'altitude et les équipements "
                "familiaux accessibles à la journée depuis Toulouse."
            ),
            why_it_matters="Utile pour anticiper vos prochaines sorties montagne.",
            links=[ArticleLink(label="Pyrénées Magazine", url="https://www.pyreneesmagazine.com/")],
            image_url="https://picsum.photos/seed/pyrenees-ski/960/540",
            source_name="Pyrénées Magazine",
            published_at=target_date,
            relevance_score=84,
            is_featured=False,
            reading_time_min=3,
        ),
    ]

    return Edition(
        edition_date=target_date,
        generated_at=now.isoformat(),
        journal_title="Mon Mini-Journal",
        journal_subtitle="Votre édition quotidienne sur mesure (Mode Démo)",
        editorial_note=(
            "Bonsoir ! Ce numéro de démonstration illustre la mise en page éditoriale et le "
            "mélange d'actualités, de vidéos, de podcasts et de contenus « froids ». "
            "Branchez Google Drive et Gemini pour recevoir votre vraie édition personnalisée."
        ),
        style_used="journaliste tech & culture, ton posé, curieux et analytique",
        ratio_used="70/30",
        sources_scanned=42,
        interests_used=[
            "Stade Toulousain",
            "Seigneur des Anneaux",
            "IA & Société",
            "Ski Pyrénées",
        ],
        articles=articles,
    )
