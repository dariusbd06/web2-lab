import logging
from typing import Any, Dict, List, Optional

import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)


class GitHubService:
    """Service for interacting with GitHub REST API (C-005)."""

    def __init__(self, access_token: Optional[str] = None):
        self.access_token = access_token
        self.settings = get_settings()

    def _get_headers(self) -> Dict[str, str]:
        headers = {
            "Accept": "application/vnd.github.v3+json",
        }
        if self.access_token:
            headers["Authorization"] = f"Bearer {self.access_token}"
        return headers

    def _is_mock_env(self) -> bool:
        return self.settings.APP_ENV == "testing" or (
            bool(self.access_token and self.access_token.startswith("mock_"))
        )

    def list_user_repos(self) -> List[Dict[str, Any]]:
        """List repositories accessible to the user (C-005)."""
        if self._is_mock_env():
            return [
                {
                    "id": 12345,
                    "name": "sample-repo",
                    "full_name": "developer/sample-repo",
                    "clone_url": "https://github.com/developer/sample-repo.git",
                    "default_branch": "main",
                    "private": False,
                }
            ]

        url = "https://api.github.com/user/repos?per_page=100&sort=updated"
        with httpx.Client(timeout=10.0) as client:
            resp = client.get(url, headers=self._get_headers())
            if resp.status_code != 200:
                logger.error("Failed to list user repos: %s", resp.text)
                return []
            return resp.json()

    def create_repo_webhook(
        self,
        full_name: str,
        webhook_url: str,
        webhook_secret: str,
    ) -> Optional[int]:
        """Create a webhook on GitHub for push and pull_request events (C-005).

        Returns the GitHub webhook ID.
        """
        if self._is_mock_env():
            return 987654

        url = f"https://api.github.com/repos/{full_name}/hooks"
        payload = {
            "name": "web",
            "active": True,
            "events": ["push", "pull_request", "ping"],
            "config": {
                "url": webhook_url,
                "content_type": "json",
                "secret": webhook_secret,
                "insecure_ssl": "0",
            },
        }

        with httpx.Client(timeout=10.0) as client:
            resp = client.post(url, json=payload, headers=self._get_headers())
            if resp.status_code in (200, 201):
                data = resp.json()
                return data.get("id")
            logger.error("Failed to create webhook on %s: %s", full_name, resp.text)
            return None

    def delete_repo_webhook(self, full_name: str, hook_id: int) -> bool:
        """Delete a repository webhook on GitHub (C-005)."""
        if self._is_mock_env():
            return True

        url = f"https://api.github.com/repos/{full_name}/hooks/{hook_id}"
        with httpx.Client(timeout=10.0) as client:
            resp = client.delete(url, headers=self._get_headers())
            return resp.status_code in (200, 204)
