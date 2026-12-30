# Guide de déploiement — Mon Mini-Journal Web Personnalisé

Ce guide vous permet de déployer votre mini-journal **100 % stateless** sur le plan gratuit de **Render.com**, avec votre second cerveau sur **Google Drive** et génération automatique par **Gemini** chaque soir.

---

## Étape 1 — Préparer le dossier Google Drive

1. Créez un dossier racine sur votre Google Drive, par exemple **`MonMiniJournal`**.
2. À l'intérieur, créez :
   - Le fichier **`config.md`** (copiez [`drive_templates/config.md`](drive_templates/config.md)).
   - Un sous-dossier **`interets/`** contenant vos fichiers `.md` (exemples fournis : `stade-toulousain.md`, `seigneur-des-anneaux.md`).
   - *(Le sous-dossier **`archives/`** sera créé automatiquement lors de la première génération, mais vous pouvez aussi le créer dès maintenant.)*
3. Notez l'**ID du dossier racine** dans l'URL du navigateur :
   ```text
   https://drive.google.com/drive/folders/1AbCdEfGhIjKlMnOpQrStUvWxYz
                                          ^^^^^^^^^^^^^^^^^^^^^^^^^^^
                                          → GOOGLE_DRIVE_FOLDER_ID
   ```

> **Astuce** : déposez bien de vrais fichiers `.md` (texte brut) dans Drive, pas des Google Docs (même si l'application sait aussi lire des Google Docs exportés en texte).

---

## Étape 2 — Configurer Google Cloud (OAuth 2.0 + Drive API)

1. Allez sur [Google Cloud Console](https://console.cloud.google.com/) et créez un projet (ex. `mon-mini-journal`).
2. Activez **Google Drive API** (*APIs & Services > Library > Google Drive API > Enable*).

### A. Compte de service pour Google Drive (recommandé : sans expiration)
1. Allez dans *IAM & Admin > Service Accounts > Create Service Account*.
2. Donnez un nom (ex. `minijournal-drive`) et créez-le.
3. Ouvrez le compte de service > onglet *Keys > Add Key > Create new key > JSON*.
4. Un fichier `.json` est téléchargé. **Ne le committez jamais dans Git !**
5. Copiez son **adresse email** (`...iam.gserviceaccount.com`).
6. Dans **Google Drive**, faites un clic droit sur votre dossier **`MonMiniJournal` > Partager** et ajoutez l'email du compte de service avec le rôle **Éditeur**.

### B. Identifiants OAuth 2.0 pour la connexion privée au site
1. Allez dans *APIs & Services > OAuth consent screen*.
   - Choisissez **External** (ou Internal si Workspace), renseignez le nom de l'appli et votre email.
   - Ajoutez votre adresse Gmail dans **Test users** (ainsi personne d'autre ne peut s'y connecter).
2. Allez dans *APIs & Services > Credentials > Create Credentials > OAuth client ID*.
   - Type : **Web application**.
   - **Authorized redirect URIs** :
     - Pour le local : `http://localhost:8000/auth/callback`
     - Pour Render : `https://VOTRE-APP.onrender.com/auth/callback` *(vous pourrez ajouter l'URL exacte juste après le premier déploiement)*
3. Notez le **Client ID** (`GOOGLE_OAUTH_CLIENT_ID`) et le **Client Secret** (`GOOGLE_OAUTH_CLIENT_SECRET`).

---

## Étape 3 — Créer la clé API Gemini

1. Rendez-vous sur [Google AI Studio](https://aistudio.google.com/apikey).
2. Cliquez sur **Create API key** et notez la clé (`GEMINI_API_KEY`).
3. Le modèle par défaut est `gemini-2.5-flash` (rapide, excellent pour la synthèse structurée JSON et inclus dans l'offre gratuite généreuse de Google AI Studio). Vous pouvez le changer via `GEMINI_MODEL` si besoin.

---

## Étape 4 — Déployer sur Render.com (plan gratuit)

1. Poussez ce dépôt sur **GitHub** (dépôt privé recommandé).
2. Connectez-vous sur [Render.com](https://render.com/).
3. Cliquez sur **New > Blueprint** et sélectionnez votre dépôt GitHub (Render lira automatiquement `render.yaml`), **ou** créez un **Web Service** Python avec :
   - **Build Command** : `pip install -r requirements.txt`
   - **Start Command** : `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
   - **Health Check Path** : `/health`
   - **Plan** : `Free`
4. Renseignez les variables d'environnement dans **Environment** :

| Variable | Valeur |
|---|---|
| `ALLOWED_EMAIL` | Votre adresse Gmail exacte (liste blanche) |
| `GOOGLE_OAUTH_CLIENT_ID` | Client ID OAuth 2.0 |
| `GOOGLE_OAUTH_CLIENT_SECRET` | Client Secret OAuth 2.0 |
| `GOOGLE_DRIVE_FOLDER_ID` | ID du dossier racine `MonMiniJournal` |
| `GOOGLE_SERVICE_ACCOUNT_JSON` | Contenu complet du JSON du compte de service (sur 1 ligne, ou encodé en base64) |
| `GEMINI_API_KEY` | Votre clé Google AI Studio |
| `SESSION_SECRET` | Généré automatiquement par Render (ou chaîne aléatoire ≥ 32 car.) |
| `CRON_SECRET` | Généré automatiquement par Render (notez-le pour l'étape 5 !) |
| `TZ` | `Europe/Paris` |
| `DEMO_MODE` | `false` |

5. Une fois déployé, copiez l'URL `https://VOTRE-APP.onrender.com` et ajoutez `https://VOTRE-APP.onrender.com/auth/callback` dans les **Authorized redirect URIs** de votre client OAuth Google Cloud.
6. Ouvrez votre site, connectez-vous avec Google, puis cliquez sur **↻ Rafraîchir** pour lancer votre toute première édition !

> **Stateless & veille Render** : lorsque le service gratuit s'endort, aucune donnée n'est perdue. Au réveil, il relit immédiatement les JSON depuis Google Drive `/archives/`.

---

## Étape 5 — Automatiser la génération chaque soir (`POST /api/generate`)

### Option A — cron-job.org (le plus simple, gratuit)
1. Créez un compte gratuit sur [cron-job.org](https://cron-job.org/).
2. Cliquez sur **Create cronjob** :
   - **URL** : `https://VOTRE-APP.onrender.com/api/generate`
   - **Request method** : `POST`
   - **Schedule** : tous les jours à **19h00** (fuseau `Europe/Paris`).
   - **Headers** :
     - `Authorization` : `Bearer VOTRE_CRON_SECRET`
   - **Timeout** : mettez au moins `120` secondes (le réveil de Render + collecte + Gemini prend généralement 25 à 60 s).

### Option B — GitHub Actions (gratuit dans votre dépôt privé)
Créez `.github/workflows/daily-edition.yml` :

```yaml
name: Générer l'édition quotidienne

on:
  schedule:
    # 17:00 UTC = 19:00 heure d'été (Europe/Paris) / 18:00 heure d'hiver
    - cron: '0 17 * * *'
  workflow_dispatch:

jobs:
  generate:
    runs-on: ubuntu-latest
    steps:
      - name: Réveiller Render et déclencher la génération
        env:
          APP_URL: ${{ secrets.APP_URL }}
          CRON_SECRET: ${{ secrets.CRON_SECRET }}
        run: |
          curl -sf --max-time 60 "${APP_URL}/health" || true
          curl -sf --max-time 180 -X POST \
            -H "Authorization: Bearer ${CRON_SECRET}" \
            "${APP_URL}/api/generate"
```

Ajoutez `APP_URL` et `CRON_SECRET` dans *Settings > Secrets and variables > Actions* de votre dépôt GitHub.
