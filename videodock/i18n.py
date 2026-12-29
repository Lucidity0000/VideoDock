"""Small source-based interface catalog with English fallback and format placeholders."""

import json
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QTranslator

LANGUAGES = {"en": "English", "zh-Hant": "繁體中文"}
_messages = {}
_translator = None
_language = None


class InterfaceTranslator(QTranslator):
    def translate(self, context, source, disambiguation=None, n=-1):
        return _messages.get(source, source)


def configure(language="en"):
    global _messages, _translator, _language
    application = QCoreApplication.instance()
    if language == _language and (not application or not _messages or _translator is not None):
        return
    path = Path(__file__).with_name("locales") / (language + ".json")
    _messages = json.loads(path.read_text(encoding="utf-8")) if language in LANGUAGES and path.is_file() else {}
    _language = language
    if application and _translator is not None:
        application.removeTranslator(_translator)
        _translator.deleteLater()
        _translator = None
    if application and _messages:
        _translator = InterfaceTranslator(application)
        application.installTranslator(_translator)


def tr(source, *values, **named):
    if not isinstance(source, str):
        return source
    message = _messages.get(source, source)
    return message.format(*values, **named) if values or named else message


def texts(values):
    return [tr(value) for value in values]
