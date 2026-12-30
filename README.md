# Mon Mini-Journal Web Personnalisé

Application web privée, **100 % stateless** (conçue pour le plan gratuit de Render.com), qui génère chaque soir un mini-journal personnalisé à partir de votre second cerveau hébergé sur **Google Drive** (fichiers Markdown) grâce à l'API **Gemini**.

## Fonctionnalités clés

- **100 % Stateless** : aucune base de données, aucun fichier de cache local. Tout est lu/écrit directement sur Google Drive (`config.md`, `/interets/*.md`, `/archives/edition-YYYY-MM-DD.json` avec purge automatique > 7 jours).
- **Collecte hybride** :
  - Sources explicites (flux RSS, chaînes YouTube converties en flux Atom, flux RSS de podcasts) définies dans vos `.md`.
  - Découverte autonome sur le web via vos mots-clés.
  - Contenus « froids » (*Le saviez-vous ?*, souvenirs, rappels culturels) générés par Gemini selon le ratio choisi dans `config.md`.
- **Authentification sécurisée** : Google OAuth 2.0 avec liste blanche stricte (`ALLOWED_EMAIL`).
- **Déclenchement automatisé** : route `POST /api/generate` protégée par `CRON_SECRET` (pour cron-job.org ou GitHub Actions) + bouton discret **↻ Rafraîchir** réservé à l'admin.
- **Interface éditoriale** : inspirée de *Numerama* / *Wired*, responsive (mobile-first), mode clair/sombre, sélecteur d'archives des 7 derniers jours, filtres par format (`Actualité`, `Souvenir / Le saviez-vous ?`, `Vidéo`, `Podcast`).

## Démarrage rapide en local (Mode Démo)

```bash
python -m venv .venv
# Windows PowerShell :
.venv\Scripts\Activate.ps1
# macOS / Linux :
# source .venv/bin/activate

pip install -r requirements.txt
Copy-Item .env.example .env   # DEMO_MODE=true par défaut
uvicorn app.main:app --reload
```

Ouvrez ensuite [http://localhost:8000](http://localhost:8000).

## Déploiement sur Render.com

Consultez le guide complet pas à pas : [`GUIDE_DEPLOIEMENT.md`](GUIDE_DEPLOIEMENT.md).
