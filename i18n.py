# SPDX-License-Identifier: GPL-3.0-only
"""Source-keyed UI messages. Saved identifiers and hardware data stay language neutral."""
import json
import os
from pathlib import Path
from string import Formatter

LANGUAGES = {
    "en": "English", "en_JM": "English (Jamaica)", "en_GB": "English (UK)",
    "en_AU": "English (Australia)", "es": "Español", "it": "Italiano",
    "ja": "日本語", "zh_CN": "简体中文", "ko": "한국어", "fr": "Français",
    "ta": "தமிழ்", "hi": "हिन्दी", "fa": "فارسی", "la": "Latina",
    "egy": "Egyptian hieroglyphs", "wingdings": "Wingdings",
    "al_bhed": "Al Bhed", "minionese": "Minionese",
}
DIRECTORY = Path(__file__).resolve().with_name("i18n")
STYLES = {"al_bhed", "minionese", "egy", "wingdings"}
_language = "en"
_messages = {}


def language():
    return _language


def mark(source):
    """Register display text for translation later, e.g. a choice stored as an ID."""
    return source


def fields(text):
    return sorted((key, spec, convert or "") for _, key, spec, convert in Formatter().parse(text)
                  if key is not None)


def read_catalog(locale):
    if locale not in LANGUAGES or locale == "en":
        return {}
    try:
        catalog = json.loads((DIRECTORY / f"{locale}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    messages = {}
    if isinstance(catalog, dict):
        for key, value in catalog.items():
            try:
                if isinstance(value, str) and value.strip() and fields(key) == fields(value):
                    messages[key] = value
            except ValueError:
                continue
    return messages


def set_language(locale):
    """Select the active catalog for subsequent translations."""
    global _language, _messages
    _language = locale if isinstance(locale, str) and locale in LANGUAGES else "en"
    _messages = {} if _language in STYLES else read_catalog(_language)


def load_fonts():
    """Register bundled fallback glyphs after creating the Qt application."""
    from PySide6.QtGui import QFontDatabase
    for path in sorted(DIRECTORY.glob("*.ttf")):
        QFontDatabase.addApplicationFont(str(path))


def tr(source, /, **values):
    if _language in STYLES and source not in _messages:
        from language_styles import render
        _messages[source] = render(_language, source)
    template = _messages.get(source, source)
    return template.format(**values) if values else template


def _startup_language():
    if "TRITON_LANGUAGE" in os.environ:
        return os.environ["TRITON_LANGUAGE"]
    try:
        from PySide6.QtCore import QSettings
    except ImportError:
        return "en"
    return QSettings("Triton", "Monitor").value("language", "en")


set_language(_startup_language())
