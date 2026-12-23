"""Prüft „API-Keys“ in den Einstellungen: nur die Felder der gewählten Anbieter, der Rest eingeklappt.

    python -m unittest tests.test_api_keys
"""
from __future__ import annotations

import unittest

from tests.nova_harness import FakeConfig, app

app()

from PySide6.QtWidgets import QWidget  # noqa: E402

from core.nova.session import NOVA_KEY  # noqa: E402
from ui.api_keys import GEMINI_KEY, ApiKeys  # noqa: E402


class ApiKeysTest(unittest.TestCase):
    def build(self, search: str, nova: str, *keys: str) -> ApiKeys:
        self.config = FakeConfig()
        self.config.keys = dict.fromkeys(keys, "geheim")
        self.choose(search, nova)
        return ApiKeys(self.config, [("KI für PopWin", QWidget()), ("KI für Nova", QWidget())])

    def choose(self, search: str, nova: str) -> None:
        self.config.set("ai.search_provider", search)
        self.config.set("ai.nova_provider", nova)

    def test_same_provider_shows_one_card(self):
        self.assertEqual(list(self.build("openai", "openai").chosen()), ["openai_api_key"])

    def test_switching_changes_the_card_and_keeps_keys(self):
        keys = self.build("gemini", "xai", GEMINI_KEY, "xai_api_key")
        self.assertEqual(list(keys.chosen()), [GEMINI_KEY, "xai_api_key"])
        self.choose("mistral", "anthropic")
        keys.refresh()
        self.assertEqual(list(keys.chosen()), ["mistral_api_key", "anthropic_api_key"])
        self.assertTrue(keys.cards["deepseek_api_key"].isHidden())
        self.assertEqual(self.config.keys, {GEMINI_KEY: "geheim", "xai_api_key": "geheim"})

    def test_gemini_stays_reachable_for_voice(self):
        keys = self.build("openai", "anthropic")
        self.assertIn(GEMINI_KEY, keys.others())
        self.assertTrue(keys.extra_box.isHidden())
        keys.reveal(keys.cards[GEMINI_KEY].field)
        self.assertFalse(keys.extra_box.isHidden())

    def test_novas_own_gemini_key_is_the_one_shown(self):
        self.assertEqual(list(self.build("openai", "gemini", NOVA_KEY).chosen()), ["openai_api_key", NOVA_KEY])
        self.assertEqual(list(self.build("openai", "gemini").chosen()), ["openai_api_key", GEMINI_KEY])

    def test_save(self):
        keys = self.build("openai", "openai")
        keys.cards["openai_api_key"].field.setText(" neu ")
        keys.save("openai_api_key")
        self.assertEqual(self.config.keys["openai_api_key"], "neu")
        self.assertEqual(keys.cards["openai_api_key"].field.text(), "")


if __name__ == "__main__":
    unittest.main()
