"""Static checks for the client-only frontend tools (copy, read-aloud, dictation, export)."""

from __future__ import annotations

import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestFrontendClientTools(unittest.TestCase):
    def setUp(self) -> None:
        self.html = (REPO_ROOT / "web" / "index.html").read_text(encoding="utf-8")
        self.js = (REPO_ROOT / "web" / "app.js").read_text(encoding="utf-8")
        self.css = (REPO_ROOT / "web" / "styles.css").read_text(encoding="utf-8")

    def test_buttons_exist_in_markup(self) -> None:
        for element_id in ("dictate-btn", "export-btn"):
            self.assertIn(f'id="{element_id}"', self.html)

    def test_client_only_features_are_wired(self) -> None:
        for symbol in (
            "makeCopyButton",
            "makeSpeakButton",
            "SpeechRecognition",
            "speechSynthesis",
            "exportTranscript",
            "autoGrowComposer",
        ):
            self.assertIn(symbol, self.js)

    def test_optional_apis_are_feature_detected(self) -> None:
        self.assertIn('window.SpeechRecognition || window.webkitSpeechRecognition', self.js)
        self.assertIn('"speechSynthesis" in window', self.js)
        self.assertIn("navigator.clipboard", self.js)

    def test_export_builds_a_markdown_download(self) -> None:
        self.assertIn("text/markdown", self.js)
        self.assertIn("URL.createObjectURL", self.js)

    def test_assets_are_relative_so_pages_subpath_works(self) -> None:
        self.assertIn('href="static/styles.css"', self.html)
        self.assertIn('src="static/app.js"', self.html)
        self.assertNotIn('"/static/', self.html)
        self.assertIn('from "./markdown.js"', self.js)

    def test_failed_send_offers_retry_and_auto_retry(self) -> None:
        for symbol in ("showSendFailure", "retrySend", "autoRetry", "retry-select"):
            self.assertIn(symbol, self.js + self.html)

    def test_pages_workflow_exists(self) -> None:
        pages = (REPO_ROOT / ".github" / "workflows" / "pages.yml").read_text(encoding="utf-8")
        self.assertIn("actions/deploy-pages", pages)
        self.assertIn("actions/upload-pages-artifact", pages)
        self.assertIn("cp web/app.js web/markdown.js web/styles.css _site/static/", pages)


if __name__ == "__main__":
    unittest.main()
