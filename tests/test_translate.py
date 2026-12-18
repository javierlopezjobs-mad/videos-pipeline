from __future__ import annotations

import sys
import types
from pathlib import Path

import pytest

from video_pipeline.config import TranslateConfig
from video_pipeline.media import translate as translate_media


def test_translate_payload_preserves_timings_and_remaps_words() -> None:
    class FakeTranslator:
        def translate(self, text: str, source: str, target: str) -> str:
            assert (source, target) == ("es", "en")
            return {"hola": "hello", "mundo": "world"}[text]

    config = TranslateConfig(enabled=True, source_language="es", target_language="en")
    payload = {
        "language": "es",
        "duration": 2.0,
        "segments": [
            {
                "id": 1,
                "start": 0.0,
                "end": 1.0,
                "text": "hola",
                "words": [{"word": "hola", "start": 0.0, "end": 1.0}],
            }
        ],
    }
    result = translate_media.translate_payload(payload, config, FakeTranslator())
    assert result["language"] == "en"
    assert result["source_language"] == "es"
    assert result["backend"] == "argos"
    segment = result["segments"][0]
    assert (segment["start"], segment["end"]) == (0.0, 1.0)
    assert segment["text"] == "hello"
    assert segment["words"][0]["word"] == "hello"


def test_resolve_languages_auto_uses_payload_language() -> None:
    config = TranslateConfig(source_language="auto", target_language="fr")
    assert translate_media.resolve_languages({"language": "ES"}, config) == ("es", "fr")


def test_nllb_code_mapping() -> None:
    assert translate_media.nllb_code("es") == "spa_Latn"
    assert translate_media.nllb_code("en") == "eng_Latn"
    assert translate_media.nllb_code("xx") == "xx_Latn"


def test_argos_translator_installs_missing_package(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakePackage:
        def __init__(self, source: str, target: str) -> None:
            self.from_code = source
            self.to_code = target

        def download(self) -> Path:
            return Path("package.argosmodel")

    updates: list[bool] = []
    installs: list[Path] = []

    class FakeEngine:
        def translate(self, text: str) -> str:
            return "hello"

    fake_package = types.SimpleNamespace(
        update_package_index=lambda: updates.append(True),
        get_available_packages=lambda: [FakePackage("es", "en")],
        install_from_path=installs.append,
    )
    fake_translate = types.SimpleNamespace(
        get_installed_packages=lambda: [],
        get_translation=lambda source, target: FakeEngine(),
    )
    monkeypatch.setitem(
        sys.modules,
        "argostranslate",
        types.SimpleNamespace(package=fake_package, translate=fake_translate),
    )
    text = translate_media.ArgosTranslator().translate("hola", "es", "en")
    assert text == "hello"
    assert updates == [True]
    assert installs == [Path("package.argosmodel")]


def test_argos_missing_dependency_has_hint(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "argostranslate", None)
    with pytest.raises(translate_media.TranslateError, match=r"pip install"):
        translate_media.ArgosTranslator().translate("hola", "es", "en")


def test_resolve_translator_selects_backend() -> None:
    config = TranslateConfig(backend="argos")
    assert isinstance(translate_media.resolve_translator(config), translate_media.ArgosTranslator)
    config = TranslateConfig(backend="nllb")
    translator = translate_media.resolve_translator(config)
    assert isinstance(translator, translate_media.NLLBTranslator)
