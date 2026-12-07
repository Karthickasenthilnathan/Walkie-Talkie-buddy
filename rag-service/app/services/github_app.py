
from __future__ import annotations

import base64
import hashlib
import time

from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
import jwt

from app.core.config import settings


GITHUB_API_URL = "https://api.github.com"
GITHUB_API_VERSION = "2022-11-28"


class GitHubAppService:

    def __init__(self):
        self.app_id = settings.GITHUB_APP_ID

        self.private_key_path = Path(
            settings.GITHUB_PRIVATE_KEY_PATH
        )

        if not self.private_key_path.is_file():
            raise FileNotFoundError(
                "GitHub App private key file was not found."
            )

        self.private_key = self.private_key_path.read_text(
            encoding="utf-8"
        )

    # --------------------------------------------------
    # 1. Authentication
    # --------------------------------------------------

    def generate_jwt(self) -> str:
        """Generate a short-lived JWT for GitHub App authentication."""

        now = int(time.time())

        payload = {
            "iat": now - 60,
            "exp": now + (9 * 60),
            "iss": str(self.app_id),
        }

        return jwt.encode(
            payload,
            self.private_key,
            algorithm="RS256",
        )

    async def get_installation_token(
        self,
        installation_id: int,
    ) -> dict[str, Any]:
        """Exchange an App JWT for an installation access token."""

        app_jwt = self.generate_jwt()

        url = (
            f"{GITHUB_API_URL}/app/installations/"
            f"{installation_id}/access_tokens"
        )

        headers = {
            "Authorization": f"Bearer {app_jwt}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": GITHUB_API_VERSION,
        }

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                url,
                headers=headers,
            )

            response.raise_for_status()
            return response.json()

    # --------------------------------------------------
    # 2. Repository metadata
    # --------------------------------------------------

    async def get_repository(
        self,
        installation_token: str,
        full_name: str,
    ) -> dict[str, Any]:
        """Retrieve repository metadata."""

        owner, repo = self._parse_full_name(full_name)

        url = f"{GITHUB_API_URL}/repos/{owner}/{repo}"

        headers = self._installation_headers(
            installation_token
        )

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(
                url,
                headers=headers,
            )

            response.raise_for_status()
            return response.json()

    async def get_commit(
        self,
        installation_token: str,
        full_name: str,
        commit_sha: str,
    ) -> dict[str, Any]:
        """Retrieve metadata for a specific commit."""

        owner, repo = self._parse_full_name(full_name)

        url = (
            f"{GITHUB_API_URL}/repos/{owner}/{repo}"
            f"/commits/{commit_sha}"
        )

        headers = self._installation_headers(
            installation_token
        )

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(
                url,
                headers=headers,
            )

            response.raise_for_status()
            return response.json()

    # --------------------------------------------------
    # 3. Repository tree
    # --------------------------------------------------

    async def get_repository_tree(
        self,
        installation_token: str,
        full_name: str,
        tree_sha: str,
    ) -> dict[str, Any]:
        """Retrieve the recursive file tree for a Git tree SHA."""

        owner, repo = self._parse_full_name(full_name)

        url = (
            f"{GITHUB_API_URL}/repos/{owner}/{repo}"
            f"/git/trees/{tree_sha}"
        )

        headers = self._installation_headers(
            installation_token
        )

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(
                url,
                headers=headers,
                params={"recursive": "1"},
            )

            response.raise_for_status()
            return response.json()

    # --------------------------------------------------
    # 4. Fetch raw file bytes using Contents API
    # --------------------------------------------------

    async def get_file_content_bytes(
        self,
        installation_token: str,
        full_name: str,
        path: str,
        commit_sha: str,
    ) -> bytes:
        """
        Fetch raw file bytes pinned to an immutable commit SHA.

        Returns bytes without decoding so that the file validator
        can inspect binary content and UTF-8 validity first.
        """

        owner, repo = self._parse_full_name(full_name)

        encoded_path = quote(path, safe="/")

        url = (
            f"{GITHUB_API_URL}/repos/{owner}/{repo}"
            f"/contents/{encoded_path}"
        )

        headers = self._installation_headers(
            installation_token
        )

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(
                url,
                headers=headers,
                params={"ref": commit_sha},
            )

            response.raise_for_status()
            data = response.json()

        if data.get("type") != "file":
            raise ValueError(
                f"{path} is not a regular file."
            )

        if data.get("encoding") != "base64":
            raise ValueError(
                f"Unsupported content encoding for {path}. "
                "The file may exceed the GitHub Contents API limit."
            )

        encoded_content = "".join(
            data["content"].split()
        )

        try:
            return base64.b64decode(
                encoded_content,
                validate=True,
            )

        except (ValueError, TypeError) as exc:
            raise ValueError(
                f"Invalid Base64 content returned for {path}."
            ) from exc

    # --------------------------------------------------
    # 5. Fetch exact Git blob by SHA
    # --------------------------------------------------

    async def get_git_blob_content_bytes(
        self,
        installation_token: str,
        full_name: str,
        blob_sha: str,
    ) -> bytes:
        """
        Fetch an exact Git blob using its SHA from the repository tree.

        Verifies:
        1. Returned blob SHA matches requested SHA.
        2. Decoded content size matches GitHub metadata.
        3. Locally calculated Git object SHA matches the requested SHA.
        """

        owner, repo = self._parse_full_name(full_name)

        url = (
            f"{GITHUB_API_URL}/repos/{owner}/{repo}"
            f"/git/blobs/{blob_sha}"
        )

        headers = self._installation_headers(
            installation_token
        )

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(
                url,
                headers=headers,
            )

            response.raise_for_status()
            data = response.json()

        # Verify returned blob SHA.
        if data.get("sha") != blob_sha:
            raise ValueError(
                f"GitHub returned an unexpected blob SHA for {blob_sha}."
            )

        if data.get("encoding") != "base64":
            raise ValueError(
                f"Unsupported Git blob encoding for {blob_sha}."
            )

        # Decode Base64 content.
        try:
            encoded_content = "".join(
                data["content"].split()
            )

            raw_content = base64.b64decode(
                encoded_content,
                validate=True,
            )

        except (KeyError, ValueError, TypeError) as exc:
            raise ValueError(
                f"Could not decode Git blob {blob_sha}."
            ) from exc

        # Verify byte size.
        if len(raw_content) != data.get("size"):
            raise ValueError(
                f"Git blob size mismatch for {blob_sha}: "
                f"GitHub reported {data.get('size')}, "
                f"downloaded {len(raw_content)}."
            )

        # Independently verify the Git SHA-1 object identifier.
        git_object = (
            b"blob "
            + str(len(raw_content)).encode("ascii")
            + b"\x00"
            + raw_content
        )

        calculated_sha = hashlib.sha1(
            git_object
        ).hexdigest()

        if calculated_sha != blob_sha:
            raise ValueError(
                f"Git blob integrity check failed for {blob_sha}."
            )

        return raw_content

    # --------------------------------------------------
    # 6. Fetch decoded text
    # --------------------------------------------------

    async def get_file_content(
        self,
        installation_token: str,
        full_name: str,
        path: str,
        commit_sha: str,
    ) -> str:
        """Fetch a UTF-8 text file pinned to a specific commit."""

        raw_content = await self.get_file_content_bytes(
            installation_token=installation_token,
            full_name=full_name,
            path=path,
            commit_sha=commit_sha,
        )

        try:
            return raw_content.decode(
                "utf-8",
                errors="strict",
            )

        except UnicodeDecodeError as exc:
            raise ValueError(
                f"{path} is not valid UTF-8 text."
            ) from exc

    # --------------------------------------------------
    # 7. Shared helpers
    # --------------------------------------------------

    def _installation_headers(
        self,
        installation_token: str,
    ) -> dict[str, str]:
        """Build headers for GitHub installation API requests."""

        return {
            "Authorization": f"Bearer {installation_token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": GITHUB_API_VERSION,
        }

    @staticmethod
    def _parse_full_name(
        full_name: str,
    ) -> tuple[str, str]:
        """Split owner/repository into its components."""

        parts = full_name.strip().split("/")

        if len(parts) != 2 or not all(parts):
            raise ValueError(
                "Repository name must be in owner/repository format."
            )

        return parts[0], parts[1]
