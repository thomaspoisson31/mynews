---
titre_journal: "Mon Mini-Journal"
sous_titre: "L'essentiel de mon second cerveau, chaque soir"
nb_articles: 10
ratio_actualite_vs_froid: "70/30"
ratio_video_vs_web: "30/70"
longueur_resumes: "moyen"
style_redactionnel: "journaliste tech & culture (esprit Numerama / Wired), ton posé, curieux, précis et agréable à lire le soir"
frequence_refresh: "tous les jours à 19h (Europe/Paris)"
langue: "fr"

# Optionnel — nombre d'items souhaité par catégorie (décommentez et adaptez) :
# nb_items_par_categorie:
#   Stade Toulousain: 2
#   IA Société: 2
#   Musique: 1

# Optionnel — format préféré par catégorie : vidéo | résumé texte | lien site | podcast | mixte
# formats_par_categorie:
#   Stade Toulousain: "résumé texte"
#   Musique: "vidéo"
#   Actualités: "lien site"
---

# Configuration de Mon Mini-Journal

Modifiez simplement les valeurs ci-dessus (entre les `---`) pour ajuster votre édition quotidienne sans toucher au code :

- **nb_articles** : nombre total de contenus par édition (entre 3 et 25).
- **ratio_actualite_vs_froid** : équilibre entre **actualités chaudes** et **contenus de fond / génériques** (*entretiens, reportages, « Le saviez-vous ? », rappels Top 100*). Exemples : `80/20` (très actu), `50/50` (équilibré), `30/70` (magazine de fond).
- **ratio_video_vs_web** : équilibre entre **vidéos YouTube** et **pages web / articles / podcasts**. Exemples : `20/80` (plutôt lecture), `50/50` (mixte).
- **nb_items_par_categorie** : fixe un nombre cible d'items par catégorie (configurable aussi dans chaque Google Doc via une ligne `nb_items: 2`).
- **formats_par_categorie** : fixe le format privilégié par catégorie (`vidéo`, `résumé texte`, `lien site`, `podcast`, `mixte`). Configurable aussi dans chaque Google Doc via une ligne `format_prefere: vidéo`.
- **longueur_resumes** : `court` (40–60 mots), `moyen` (70–110 mots) ou `détaillé` (130–190 mots).
- **style_redactionnel** : décrivez librement le ton souhaité (analytique, léger, direct, pédagogique, etc.).
- **frequence_refresh** : note indicative (la fréquence réelle se règle dans cron-job.org ou GitHub Actions).
