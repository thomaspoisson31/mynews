from __future__ import annotations

import base64
import io
import json
import logging
import re
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from google.oauth2 import credentials as oauth_credentials
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload, MediaIoBaseUpload

from app.config import Settings
from app.markdown_parser import parse_config_markdown, parse_interest_markdown
from app.models import Edition, EditionMeta, InterestProfile, JournalConfig

logger = logging.getLogger(__name__)

DRIVE_SCOPES = ["https://www.googleapis.com/auth/drive"]
FOLDER_MIME = "application/vnd.google-apps.folder"
EDITION_FILE_RE = re.compile(r"^edition-(\d{4}-\d{2}-\d{2})\.json$")


def _load_service_account_info(raw: str) -> dict[str, Any]:
    raw = raw.strip()
    if raw.startswith("{"):
        return json.loads(raw)
    # Allow base64-encoded JSON in env vars (convenient on Render)
    decoded = base64.b64decode(raw).decode("utf-8")
    return json.loads(decoded)


class DriveClient:
    """100% stateless Google Drive API v3 client. Never writes to local disk."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.root_folder_id = settings.google_drive_folder_id
        self._service = self._build_service()

    def _build_service(self):
        # Prefer OAuth refresh token over Service Account because personal Gmail
        # Drive rejects file creation by Service Accounts (storageQuotaExceeded).
        if (
            self.settings.google_refresh_token
            and self.settings.google_oauth_client_id
            and self.settings.google_oauth_client_secret
        ):
            logger.info("DriveClient : authentification via OAuth refresh token.")
            creds = oauth_credentials.Credentials(
                token=None,
                refresh_token=self.settings.google_refresh_token,
                token_uri="https://oauth2.googleapis.com/token",
                client_id=self.settings.google_oauth_client_id,
                client_secret=self.settings.google_oauth_client_secret,
                scopes=DRIVE_SCOPES,
            )
        elif self.settings.google_service_account_json:
            logger.info("DriveClient : authentification via compte de service.")
            info = _load_service_account_info(self.settings.google_service_account_json)
            creds = service_account.Credentials.from_service_account_info(
                info, scopes=DRIVE_SCOPES
            )
        else:
            raise RuntimeError(
                "Google Drive non configuré : renseignez GOOGLE_REFRESH_TOKEN (+ OAuth credentials) "
                "ou GOOGLE_SERVICE_ACCOUNT_JSON."
            )
        return build("drive", "v3", credentials=creds, cache_discovery=False)

    def _find_child(self, parent_id: str, name: str, mime_type: str | None = None) -> dict[str, Any] | None:
        safe_name = name.replace("'", "\\'")
        query = f"'{parent_id}' in parents and name = '{safe_name}' and trashed = false"
        if mime_type:
            query += f" and mimeType = '{mime_type}'"
        res = (
            self._service.files()
            .list(q=query, fields="files(id, name, mimeType, modifiedTime)", pageSize=10)
            .execute()
        )
        files = res.get("files", [])
        return files[0] if files else None

    def _list_children(self, parent_id: str, mime_type: str | None = None) -> list[dict[str, Any]]:
        query = f"'{parent_id}' in parents and trashed = false"
        if mime_type:
            query += f" and mimeType = '{mime_type}'"
        items: list[dict[str, Any]] = []
        page_token: str | None = None
        while True:
            res = (
                self._service.files()
                .list(
                    q=query,
                    fields="nextPageToken, files(id, name, mimeType, modifiedTime)",
                    pageSize=100,
                    pageToken=page_token,
                )
                .execute()
            )
            items.extend(res.get("files", []))
            page_token = res.get("nextPageToken")
            if not page_token:
                break
        return items

    def _ensure_subfolder(self, name: str) -> str:
        existing = self._find_child(self.root_folder_id, name, FOLDER_MIME)
        if existing:
            return existing["id"]
        created = (
            self._service.files()
            .create(
                body={
                    "name": name,
                    "mimeType": FOLDER_MIME,
                    "parents": [self.root_folder_id],
                },
                fields="id",
            )
            .execute()
        )
        return created["id"]

    def _download_text(self, file_id: str, mime_type: str | None = None) -> str:
        # Handle both raw Markdown/JSON files and Google Docs created accidentally in Drive
        if mime_type == "application/vnd.google-apps.document":
            request = self._service.files().export_media(fileId=file_id, mimeType="text/plain")
        else:
            request = self._service.files().get_media(fileId=file_id)
        buf = io.BytesIO()
        downloader = MediaIoBaseDownload(buf, request)
        done = False
        while not done:
            _, done = downloader.next_chunk()
        # Google Docs text/plain exports often prepend a UTF-8 BOM
        return buf.getvalue().decode("utf-8-sig", errors="replace")

    def _upsert_json_file(self, folder_id: str, filename: str, payload: dict[str, Any]) -> str:
        raw = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        media = MediaIoBaseUpload(io.BytesIO(raw), mimetype="application/json", resumable=False)
        existing = self._find_child(folder_id, filename)
        if existing:
            updated = (
                self._service.files()
                .update(fileId=existing["id"], media_body=media, fields="id")
                .execute()
            )
            return updated["id"]
        created = (
            self._service.files()
            .create(
                body={"name": filename, "parents": [folder_id], "mimeType": "application/json"},
                media_body=media,
                fields="id",
            )
            .execute()
        )
        return created["id"]

    # --- Public domain methods ---

    def read_config(self) -> JournalConfig:
        file_meta = (
            self._find_child(self.root_folder_id, "config.md")
            or self._find_child(self.root_folder_id, "config")
            or self._find_child(self.root_folder_id, "Config")
        )
        if not file_meta:
            logger.warning("config.md / config introuvable dans Drive — utilisation des réglages par défaut.")
            return JournalConfig()
        content = self._download_text(file_meta["id"], file_meta.get("mimeType"))
        return parse_config_markdown(content)

    def _collect_interest_files_recursive(
        self,
        folder_id: str,
        path_prefix: str = "",
        depth: int = 0,
        max_depth: int = 5,
        skip_root_names: set[str] | None = None,
    ) -> list[tuple[str, dict[str, Any]]]:
        """Recursively collect Markdown, text, and Google Docs files across subfolders."""
        if depth > max_depth:
            return []
        collected: list[tuple[str, dict[str, Any]]] = []
        children = self._list_children(folder_id)
        for item in sorted(children, key=lambda x: x["name"].lower()):
            name = item["name"]
            low = name.lower()
            mime = item.get("mimeType", "")
            if skip_root_names and depth == 0 and low in skip_root_names:
                continue
            if mime == FOLDER_MIME:
                sub_prefix = f"{path_prefix} / {name}" if path_prefix else name
                collected.extend(
                    self._collect_interest_files_recursive(
                        item["id"],
                        path_prefix=sub_prefix,
                        depth=depth + 1,
                        max_depth=max_depth,
                    )
                )
            elif (
                low.endswith(".md")
                or low.endswith(".txt")
                or mime == "application/vnd.google-apps.document"
            ):
                collected.append((path_prefix, item))
        return collected

    def read_interests(self) -> list[InterestProfile]:
        # Priority: explicit GOOGLE_DRIVE_INTERESTS_FOLDER_ID > /interets/ subfolder > root folder directly
        skip_names: set[str] = set()
        if self.settings.google_drive_interests_folder_id:
            start_folder_id = self.settings.google_drive_interests_folder_id
        else:
            interets_folder = self._find_child(self.root_folder_id, "interets", FOLDER_MIME)
            if interets_folder:
                start_folder_id = interets_folder["id"]
            else:
                start_folder_id = self.root_folder_id
                skip_names = {"archives", "config", "config.md"}

        entries = self._collect_interest_files_recursive(
            start_folder_id,
            skip_root_names=skip_names,
        )
        profiles: list[InterestProfile] = []
        for path_prefix, f in entries:
            name = f["name"]
            mime = f.get("mimeType", "")
            try:
                text = self._download_text(f["id"], mime)
                if not text.strip():
                    continue
                profile = parse_interest_markdown(name, text, category_prefix=path_prefix)
                profiles.append(profile)
            except Exception as exc:
                logger.exception("Impossible de lire %s : %s", name, exc)
        logger.info("Second cerveau chargé : %d documents trouvés.", len(profiles))
        return profiles

    def list_archives(self) -> list[EditionMeta]:
        folder = self._find_child(self.root_folder_id, "archives", FOLDER_MIME)
        if not folder:
            return []
        files = self._list_children(folder["id"])
        metas: list[EditionMeta] = []
        for f in files:
            m = EDITION_FILE_RE.match(f["name"])
            if not m:
                continue
            date_str = m.group(1)
            metas.append(
                EditionMeta(
                    date=date_str,
                    generated_at=f.get("modifiedTime", ""),
                    nb_articles=0,
                    file_name=f["name"],
                )
            )
        metas.sort(key=lambda x: x.date, reverse=True)
        return metas[: self.settings.archive_retention_days + 1]

    def read_edition(self, date_str: str | None = None) -> Edition | None:
        folder = self._find_child(self.root_folder_id, "archives", FOLDER_MIME)
        if not folder:
            return None
        archives = self.list_archives()
        if not archives:
            return None
        target_name = f"edition-{date_str}.json" if date_str else archives[0].file_name
        file_meta = self._find_child(folder["id"], target_name)
        if not file_meta:
            return None
        raw = self._download_text(file_meta["id"], file_meta.get("mimeType"))
        return Edition.model_validate_json(raw)

    def read_recent_editions(self, limit: int = 7) -> list[Edition]:
        """Load the most recent archived editions for 7-day anti-duplication memory."""
        folder = self._find_child(self.root_folder_id, "archives", FOLDER_MIME)
        if not folder:
            return []
        archives = self.list_archives()[:limit]
        editions: list[Edition] = []
        for meta in archives:
            try:
                file_meta = self._find_child(folder["id"], meta.file_name)
                if not file_meta:
                    continue
                raw = self._download_text(file_meta["id"], file_meta.get("mimeType"))
                editions.append(Edition.model_validate_json(raw))
            except Exception as exc:
                logger.warning("Impossible de charger l'archive %s pour mémoire éditoriale : %s", meta.file_name, exc)
        return editions

    def save_edition_and_prune(self, edition: Edition, retention_days: int = 7) -> dict[str, Any]:
        folder_id = self._ensure_subfolder("archives")
        filename = f"edition-{edition.edition_date}.json"
        file_id = self._upsert_json_file(folder_id, filename, edition.model_dump())

        # Prune files strictly older than retention window (keep today + retention_days-1 or exact N days)
        tz = ZoneInfo(self.settings.timezone)
        today = datetime.now(tz).date()
        cutoff = today - timedelta(days=retention_days)

        deleted: list[str] = []
        all_files = self._list_children(folder_id)
        for f in all_files:
            m = EDITION_FILE_RE.match(f["name"])
            if not m:
                continue
            try:
                f_date = datetime.strptime(m.group(1), "%Y-%m-%d").date()
            except ValueError:
                continue
            if f_date < cutoff:
                try:
                    self._service.files().delete(fileId=f["id"]).execute()
                    deleted.append(f["name"])
                except Exception as exc:
                    logger.warning("Suppression échouée pour %s : %s", f["name"], exc)

        return {"file_id": file_id, "file_name": filename, "pruned": deleted}

    # --- Stateless "À lire plus tard" bookmarks (stored as /archives/bookmarks.json) ---
    # Not matched by EDITION_FILE_RE, so never pruned by 7-day retention.

    def read_bookmarks(self) -> list[dict[str, Any]]:
        folder = self._find_child(self.root_folder_id, "archives", FOLDER_MIME)
        if not folder:
            return []
        file_meta = self._find_child(folder["id"], "bookmarks.json")
        if not file_meta:
            return []
        try:
            raw = self._download_text(file_meta["id"], file_meta.get("mimeType"))
            data = json.loads(raw)
            items = data.get("items", []) if isinstance(data, dict) else []
            return items if isinstance(items, list) else []
        except Exception as exc:
            logger.warning("Impossible de lire bookmarks.json : %s", exc)
            return []

    def save_bookmarks(self, items: list[dict[str, Any]]) -> str:
        folder_id = self._ensure_subfolder("archives")
        return self._upsert_json_file(folder_id, "bookmarks.json", {"items": items})

    def toggle_bookmark(self, item: dict[str, Any]) -> tuple[bool, list[dict[str, Any]]]:
        """Toggle bookmark ON/OFF by bookmark_key. Returns (is_saved_now, updated_list)."""
        key = str(item.get("bookmark_key") or "").strip()
        if not key:
            raise ValueError("bookmark_key manquant.")
        current = self.read_bookmarks()
        remaining = [b for b in current if str(b.get("bookmark_key") or "") != key]
        if len(remaining) < len(current):
            self.save_bookmarks(remaining)
            return False, remaining
        # Save newest bookmark at the top
        updated = [item, *current]
        self.save_bookmarks(updated)
        return True, updated
