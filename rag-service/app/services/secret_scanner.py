
from __future__ import annotations

import tempfile
from pathlib import Path, PurePosixPath
from typing import Any

from detect_secrets import SecretsCollection
from detect_secrets.settings import default_settings


class SecretScanner:

    def scan_text(
        self,
        filename: str,
        content: str,
    ) -> dict[str, Any]:
        """
        Scan text for potential secrets.

        Secret values are never included in the returned report.
        """

        safe_filename = PurePosixPath(
            filename.replace("\\", "/")
        ).name

        if not safe_filename:
            raise ValueError("Invalid filename.")

        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir) / safe_filename
            temp_path.write_text(content, encoding="utf-8")

            secrets = SecretsCollection(root=temp_dir)

            with default_settings():
                secrets.scan_file(safe_filename)

            results = secrets.json().get("results", {})
            findings = results.get(safe_filename, [])

            sanitized_findings = [
                {
                    "type": finding.get("type", "Unknown"),
                    "line_number": finding.get("line_number"),
                }
                for finding in findings
            ]

        return {
            "contains_secrets": bool(sanitized_findings),
            "finding_count": len(sanitized_findings),
            "findings": sanitized_findings,
        }
