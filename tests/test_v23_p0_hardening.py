"""v2.3.0 P0 Hardening Tests: Red-Team SSRF/Secrets, Zero alert/prompt UI, Browser-Only Demo, Parser Compare + Diff + Jobs UI, SEO Canonical/OG/Twitter, and Docker Packaging."""

from __future__ import annotations

import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from apps.server.main import create_app
from contextforge.security import SecurityViolationError, redact_secrets, validate_external_url


class TestV23P0Hardening(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(__file__).resolve().parent.parent

    def test_red_team_obfuscated_ip_ssrf_blocked(self) -> None:
        obfuscated = [
            "http://0177.0.0.1/admin",
            "http://2130706433/secret",
            "http://0x7f000001/internal",
            "http://127.1/loopback",
            "http://[::1]/ipv6-loopback",
            "http://169.254.169.254/latest/meta-data/",
        ]
        for u in obfuscated:
            with self.assertRaises(SecurityViolationError, msg=f"Failed to block obfuscated SSRF: {u}"):
                validate_external_url(u, resolve_dns=False)

    def test_red_team_jwt_db_uri_and_env_secret_redaction(self) -> None:
        sample = (
            "jwt=eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U\n"
            "db=postgres://admin:SuperSecretPass123@db.internal.corp:5432/prod\n"
            "DATABASE_PASSWORD=my_secret_pass_2026\n"
        )
        redacted, count = redact_secrets(sample)
        self.assertGreaterEqual(count, 3)
        self.assertNotIn("SuperSecretPass123", redacted)
        self.assertNotIn("my_secret_pass_2026", redacted)
        self.assertNotIn("dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U", redacted)
        self.assertIn("[REDACTED_JWT_TOKEN]", redacted)
        self.assertIn("[REDACTED_DB_PASSWORD]", redacted)
        self.assertIn("[REDACTED_ENV_SECRET]", redacted)

    def test_frontend_zero_alerts_and_killer_panels_wired(self) -> None:
        app_js = (self.root / "apps/web/app.js").read_text(encoding="utf-8")
        self.assertEqual(app_js.count("alert("), 0, "Browser alert() must not be used")
        self.assertEqual(app_js.count("prompt("), 0, "Browser prompt() must not be used")
        self.assertIn("showToast", app_js)
        self.assertIn("loadOfflineSamplePack", app_js)
        self.assertIn("/api/tools/compare-parsers", app_js)
        self.assertIn("/versions/diff", app_js)
        self.assertIn("/api/jobs/", app_js)

    def test_seo_canonical_og_and_twitter_tags_everywhere(self) -> None:
        client = TestClient(create_app(db_path=":memory:"))
        routes = [
            "/",
            "/pdf-to-markdown",
            "/pdf-to-text",
            "/url-to-markdown",
            "/website-to-markdown",
            "/youtube-transcript-generator",
            "/llm-token-counter",
            "/json-formatter",
            "/text-chunker",
            "/docx-to-markdown",
            "/markdown-to-pdf",
        ]
        for route in routes:
            r = client.get(route)
            self.assertEqual(r.status_code, 200)
            self.assertIn('rel="canonical"', r.text, f"Missing canonical on {route}")
            self.assertIn('property="og:title"', r.text, f"Missing og:title on {route}")
            self.assertIn('property="og:image"', r.text, f"Missing og:image on {route}")
            self.assertIn('name="twitter:card"', r.text, f"Missing twitter:card on {route}")

    def test_docker_and_visual_assets_present(self) -> None:
        self.assertTrue((self.root / "Dockerfile").exists())
        self.assertTrue((self.root / "docker-compose.yml").exists())
        self.assertTrue((self.root / "docs/architecture-diagram.svg").exists())
        self.assertTrue((self.root / "apps/web/og-preview.svg").exists())

    def test_us_market_locale_and_ssn_redaction(self) -> None:
        red, cnt = redact_secrets("Employee SSN: 123-45-6789 on file.")
        self.assertEqual(cnt, 1)
        self.assertIn("[REDACTED_US_SSN]", red)
        self.assertNotIn("123-45-6789", red)
        idx = (self.root / "apps/web/index.html").read_text(encoding="utf-8")
        self.assertIn('lang="en-US"', idx)
        self.assertIn('property="og:locale" content="en_US"', idx)


if __name__ == "__main__":
    unittest.main()
