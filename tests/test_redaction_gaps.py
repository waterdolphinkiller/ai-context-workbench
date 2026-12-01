"""Secrets that redact_secrets() used to let through, plus look-alikes it must leave alone."""

import unittest

from contextforge.security import redact_secrets

# Placeholders built at runtime; the card numbers are the networks' published test numbers.
FINE_GRAINED_PAT = "github_pat_" + "11ABCDEFG0" + "x" * 12 + "_" + "y" * 59


class TestRedactionGaps(unittest.TestCase):
    def assertRedacted(self, text: str, secret: str) -> None:
        out, n = redact_secrets(text)
        self.assertNotIn(secret, out, f"secret survived redaction: {out!r}")
        self.assertGreaterEqual(n, 1)

    def assertUntouched(self, text: str) -> None:
        out, _ = redact_secrets(text)
        self.assertEqual(out, text)

    def test_github_fine_grained_token(self) -> None:
        self.assertRedacted(f"GH_TOKEN {FINE_GRAINED_PAT} end", FINE_GRAINED_PAT)

    def test_payment_cards_in_common_formats(self) -> None:
        for card in ("4111 1111 1111 1111", "4111111111111111", "5555-5555-5555-4444", "3782 822463 10005", "6011111111111117"):
            with self.subTest(card=card):
                self.assertRedacted(f"paid with {card} yesterday", card)

    def test_number_look_alikes_are_left_alone(self) -> None:
        for text in (
            "order id 1234567812345678",  # 16 digits but fails the Luhn check
            "call +1 415 555 0100",
            "build 20261201083000 shipped",  # timestamp, not a card prefix
            "invoice 4111-1111",  # too short
        ):
            with self.subTest(text=text):
                self.assertUntouched(text)

    def test_existing_rules_still_apply(self) -> None:
        pw = "S3cr3t" + "Pass99"
        out, _ = redact_secrets(f"postgres://admin:{pw}@db:5432/app and ssn 123-45-6789")
        self.assertNotIn(pw, out)
        self.assertNotIn("123-45-6789", out)


if __name__ == "__main__":
    unittest.main()
