"""Local transcript translation helpers."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from typing import Any, Protocol

from video_pipeline.config import TranslateConfig


class TranslateError(RuntimeError):
    """Raised when a translation backend is unavailable or fails."""


class Translator(Protocol):
    def translate(self, text: str, source: str, target: str) -> str: ...


NLLB_CODES = {
    "en": "eng_Latn",
    "es": "spa_Latn",
    "fr": "fra_Latn",
    "de": "deu_Latn",
    "it": "ita_Latn",
    "pt": "por_Latn",
}


def nllb_code(language: str) -> str:
    code = language.strip().lower().split("-")[0]
    return NLLB_CODES.get(code, f"{code}_Latn" if code else "eng_Latn")


def resolve_languages(payload: Mapping[str, Any], config: TranslateConfig) -> tuple[str, str]:
    source = config.source_language.strip().lower()
    if source in ("", "auto"):
        source = str(payload.get("language") or "en").strip().lower()
    if source in ("", "auto"):
        source = "en"
    target = config.target_language.strip().lower()
    if not target:
        raise TranslateError("translate.target_language must not be empty")
    return source, target


def _translated_words(words: Any, text: str) -> list[dict[str, Any]]:
    tokens = text.split()
    original = words if isinstance(words, Sequence) else []
    if not tokens or not original:
        return []
    result: list[dict[str, Any]] = []
    for index, token in enumerate(tokens):
        source = original[min(index, len(original) - 1)]
        item = dict(source) if isinstance(source, Mapping) else {}
        item["word"] = token
        result.append(item)
    return result


def translate_payload(
    payload: Mapping[str, Any], config: TranslateConfig, translator: Translator
) -> dict[str, Any]:
    segments = payload.get("segments")
    if not isinstance(segments, Sequence):
        raise TranslateError("transcript segments must be a list")
    source, target = resolve_languages(payload, config)
    translated: list[dict[str, Any]] = []
    for segment in segments:
        if not isinstance(segment, Mapping):
            raise TranslateError("transcript segments must be mappings")
        text = str(segment.get("text", "")).strip()
        try:
            rendered = translator.translate(text, source, target) if text else ""
        except Exception as exc:
            raise TranslateError(f"translation failed: {exc}") from exc
        item = dict(segment)
        item["text"] = rendered.strip()
        item["words"] = _translated_words(segment.get("words"), item["text"])
        translated.append(item)
    result = dict(payload)
    result.update(
        {
            "language": target,
            "source_language": source,
            "target_language": target,
            "backend": config.backend,
            "segments": translated,
        }
    )
    return result


@contextmanager
def _argos_torch_compat() -> Iterator[None]:
    try:
        import torch
    except ImportError:
        yield
        return
    original = torch.load

    def load(*args: Any, **kwargs: Any) -> Any:
        kwargs["weights_only"] = False
        try:
            return original(*args, **kwargs)
        except TypeError:
            kwargs.pop("weights_only", None)
            return original(*args, **kwargs)

    torch.load = load
    try:
        yield
    finally:
        torch.load = original


class ArgosTranslator:
    def translate(self, text: str, source: str, target: str) -> str:
        try:
            from argostranslate import package, translate
        except ImportError as exc:
            raise TranslateError(
                "argostranslate is not installed; run pip install -e '.[translate]'"
            ) from exc
        with _argos_torch_compat():
            installed = package.get_installed_packages()
            if not any(
                getattr(item, "from_code", None) == source
                and getattr(item, "to_code", None) == target
                for item in installed
            ):
                package.update_package_index()
                available = package.get_available_packages()
                match = next(
                    (
                        item
                        for item in available
                        if getattr(item, "from_code", None) == source
                        and getattr(item, "to_code", None) == target
                    ),
                    None,
                )
                if match is None:
                    raise TranslateError(f"no Argos package for {source} -> {target}")
                package.install_from_path(match.download())
            engine = translate.get_translation_from_codes(source, target)
            if engine is None:
                raise TranslateError(f"no Argos translation for {source} -> {target}")
            return str(engine.translate(text)).strip()


def nllb_forced_bos_id(tokenizer: Any, target_code: str) -> int:
    codes = getattr(tokenizer, "lang_code_to_id", None)
    if isinstance(codes, Mapping):
        token_id = codes.get(target_code)
        if token_id is not None:
            return int(token_id)
    converter = getattr(tokenizer, "convert_tokens_to_ids", None)
    token_id = converter(target_code) if callable(converter) else None
    if token_id is None or token_id == getattr(tokenizer, "unk_token_id", None):
        raise TranslateError(f"unsupported NLLB target language: {target_code}")
    return int(token_id)


class NLLBTranslator:
    def __init__(self, config: TranslateConfig) -> None:
        self.model = config.nllb_model
        self._cache: dict[tuple[str, str], tuple[Any, Any]] = {}

    def translate(self, text: str, source: str, target: str) -> str:
        try:
            from transformers import AutoModelForSeq2SeqLM, AutoTokenizer
        except ImportError as exc:
            raise TranslateError(
                "NLLB translation requires transformers and torch; run pip install -e '.[nllb]'"
            ) from exc
        source_code = nllb_code(source)
        target_code = nllb_code(target)
        key = (source_code, target_code)
        if key not in self._cache:
            tokenizer = AutoTokenizer.from_pretrained(self.model, src_lang=source_code)
            model = AutoModelForSeq2SeqLM.from_pretrained(self.model)
            self._cache[key] = (tokenizer, model)
        tokenizer, model = self._cache[key]
        inputs = tokenizer(text, return_tensors="pt")
        generated = model.generate(
            **inputs,
            forced_bos_token_id=nllb_forced_bos_id(tokenizer, target_code),
            max_new_tokens=512,
            max_length=None,
        )
        return str(tokenizer.batch_decode(generated, skip_special_tokens=True)[0]).strip()


def resolve_translator(config: TranslateConfig) -> Translator:
    if config.backend == "argos":
        return ArgosTranslator()
    return NLLBTranslator(config)
