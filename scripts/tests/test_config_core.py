from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch


SCRIPTS = Path(__file__).resolve().parents[1]
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from config_core import resolve_codex_hook_layout


class ConfigCoreTests(unittest.TestCase):
    def test_explicit_hook_layout_wins(self) -> None:
        with patch("config_core.codex_desktop_app_available", return_value=True):
            self.assertEqual(resolve_codex_hook_layout("json"), "json")
        with patch("config_core.codex_desktop_app_available", return_value=False):
            self.assertEqual(resolve_codex_hook_layout("inline"), "inline")

    def test_auto_prefers_inline_when_desktop_app_is_available(self) -> None:
        with patch("config_core.codex_desktop_app_available", return_value=True):
            self.assertEqual(resolve_codex_hook_layout("auto"), "inline")
        with patch("config_core.codex_desktop_app_available", return_value=False):
            self.assertEqual(resolve_codex_hook_layout("auto"), "json")


if __name__ == "__main__":
    unittest.main()
