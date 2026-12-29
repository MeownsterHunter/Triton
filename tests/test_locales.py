# SPDX-License-Identifier: GPL-3.0-only
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QSettings
import Triton
import i18n
from tools.extract_i18n import messages


class LocaleTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(i18n.set_language, i18n.language())
        i18n.set_language("en")

    def test_catalogs_match_source_and_keep_format_fields(self):
        keys = set(messages())
        self.assertTrue({"Quit", "Rules", "Rule name", "Language"} <= keys)
        for locale in i18n.LANGUAGES.keys() - {"en"} - i18n.STYLES:
            with self.subTest(locale=locale):
                path = i18n.DIRECTORY / f"{locale}.json"
                catalog = json.loads(path.read_text(encoding="utf-8"))
                self.assertTrue(catalog)
                if locale.startswith("en_"):
                    self.assertFalse(catalog.keys() - keys, catalog.keys() - keys)
                else:
                    self.assertEqual(catalog.keys(), keys)
                self.assertEqual(catalog, i18n.read_catalog(locale))

    def test_display_alphabets_preserve_values_and_formats(self):
        from language_styles import render
        self.assertEqual(render("al_bhed", "Hello World"), "Rammu Funmt")
        self.assertEqual(render("wingdings", "Quit"), "✈◆♓⧫")
        self.assertEqual(render("egy", "sh"), "𓈙")
        self.assertEqual(render("minionese", "Quit"), "Poopaye!")
        keys = set(messages())
        for locale in i18n.STYLES:
            i18n.set_language(locale)
            self.assertIn("TEST_567", i18n.tr("Launch {app}", app="TEST_567"))
            for key in keys:
                self.assertEqual(i18n.fields(key), i18n.fields(i18n.tr(key)), key)

    def test_localized_modes_save_english_ids_and_preserve_user_text(self):
        from automation_ui import ModeSelector
        from triton_automation import Rule, decode, encode
        app = Triton.QApplication.instance() or Triton.QApplication([])
        i18n.set_language("es")
        menu = ModeSelector("Off")
        menu.options["Preview"].trigger()
        self.assertEqual(menu.text(), i18n.tr("Preview"))
        name = "بازی\u200cها"
        mode, rules = decode(encode(menu.currentText(), [Rule("dock", "show", name=name)]))
        self.assertEqual(mode, "Preview")
        self.assertEqual(rules[0].name, name)
        menu.close()
    def test_unavailable_and_invalid_messages_fall_back(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(i18n, "DIRECTORY", Path(folder)):
            for value in (None, [], "../es", "xx"):
                i18n.set_language(value)
                self.assertEqual(i18n.language(), "en")
            i18n.set_language("fr")
            self.assertEqual(i18n.tr("Quit"), "Quit")
            path = Path(folder, "fr.json")
            for damaged in ("[", "[]", "null"):
                path.write_text(damaged, encoding="utf-8")
                i18n.set_language("fr")
                self.assertEqual(i18n.tr("Quit"), "Quit")
            path.write_text(json.dumps({
                "A {n}": "B {missing}", "B {n}": "{n.__class__}", "C {n}": "{n:bad}",
                "D {n}": "D {", "E": "", "F": 123, "G {a} {b}": "G {b} {a}",
            }), encoding="utf-8")
            i18n.set_language("fr")
            for letter in "ABCD":
                self.assertEqual(i18n.tr(letter + " {n}", n=6), letter + " 6")
            self.assertEqual(i18n.tr("E"), "E")
            self.assertEqual(i18n.tr("F"), "F")
            self.assertEqual(i18n.tr("G {a} {b}", a=1, b=2), "G 2 1")

    def test_language_selection_persists_without_changing_theme(self):
        app = Triton.QApplication.instance() or Triton.QApplication([])
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ):
            os.environ.pop("TRITON_LANGUAGE", None)
            settings = QSettings(str(Path(folder, "test.ini")), QSettings.Format.IniFormat)
            with patch.object(Triton, "QSettings", return_value=settings), \
                    patch.object(Triton.Receiver, "scan"), patch.object(Triton, "login", return_value=False), \
                    patch.object(Triton.QMessageBox, "information") as notice:
                window = Triton.Monitor()
                try:
                    original = window.theme
                    window.theme_menu()
                    app.processEvents()
                    menu = window.findChild(Triton.ThemeMenu)
                    self.assertTrue(all(not a.menu() for a in menu.actions()))
                    menu.close()
                    window.language_button.click()
                    app.processEvents()
                    languages = window.findChild(Triton.QMenu, "languages")
                    self.assertTrue(languages.isVisible())
                    actions = {action.text(): action for action in languages.actions()}
                    self.assertEqual(set(actions), set(i18n.LANGUAGES.values()))
                    self.assertTrue(actions["English"].isChecked())
                    actions["Español"].trigger()
                    notice.assert_not_called()
                    self.assertEqual(settings.value("language"), "es")
                    self.assertIs(window.theme, original)
                    self.assertEqual(i18n.language(), "es")
                    self.assertEqual(window.quit_button.text(), i18n.tr("Quit"))
                    with patch("PySide6.QtCore.QSettings", return_value=settings):
                        self.assertEqual(i18n._startup_language(), "es")
                        os.environ["TRITON_LANGUAGE"] = "en"
                        self.assertEqual(i18n._startup_language(), "en")
                    languages.close()
                finally:
                    window.shutdown()
