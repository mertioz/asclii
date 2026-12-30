"""Le catalogue en ligne fait foi. Les métadonnées locales ne filtrent jamais une clé."""

from __future__ import annotations

import json
import re
from importlib.resources import files
from pathlib import Path

from .common import ASTRA, Problem, fingerprint, load_json, redact, timestamp, write_json

CATALOG = json.loads(files("asclii").joinpath("catalog.json").read_text(encoding="utf-8"))
MODELS = CATALOG["models"]
SNAPSHOTS = CATALOG["snapshots"]
FLASH = "deepseek-flash"
PRO = "deepseek-v4-pro"
PROVIDERS = {"openai": "OpenAI", "deepseek": "DeepSeek", "vercel": "Vercel AI Gateway"}
VERCEL_FLASH = "vercel/deepseek-v4.1-flash"
VERCEL_PRO = "vercel/deepseek-v4-pro"
VERCEL = {
    VERCEL_FLASH: "DeepSeek V4.1 Flash",
    VERCEL_FLASH + "-1017": "DeepSeek V4.1 Flash · 1017",
    VERCEL_FLASH + "-1214": "DeepSeek V4.1 Flash · 1214",
    VERCEL_PRO: "DeepSeek V4 Pro",
    "vercel/deepseek-v4-flash": "DeepSeek V4 Flash",
}
DEEPSEEK = {
    FLASH: "DeepSeek V4.1 Flash · 1214",
    PRO: "DeepSeek V4 Pro · 0813",
}
EFFORTS = ("auto", "none", "minimal", "low", "medium", "high", "xhigh", "max")
ENDPOINTS = {
    "responses": "Agent",
    "chat_completions": "Chat",
    "completions": "Texte",
    "image_generation": "Image",
    "transcription": "Transcription",
    "speech_generation": "Voix",
    "embeddings": "Vecteurs",
    "moderation": "Modération",
    "live": "Live",
    "realtime": "Temps réel",
    "realtime_translation": "Traduction en direct",
    "realtime_transcription": "Dictée en direct",
}
ALIASES = {
    "astra": ASTRA,
    "6.3": ASTRA,
    "gpt-6.3": ASTRA,
    "astra-6.3": ASTRA,
    "sol": "gpt-6.2-sol",
    "terra": "gpt-6.1-terra",
    "luna": "gpt-6-luna",
    "codex": "gpt-5.3-codex",
    "flash": FLASH,
    "deepseek": FLASH,
    "deepseek-v4.1-flash": FLASH,
    "deepseek-v4.1-flash-1214": FLASH,
    "deepseek-v4-flash": FLASH,
    "deepseek-v4-flash-vision-exp": FLASH,
    "deepseek-pro": PRO,
    "deepseek-v4-pro-0813": PRO,
    "v4-pro": PRO,
}


def provider_for(name: str) -> str:
    """Les sessions antérieures à la prise en charge de DeepSeek restent compatibles."""
    if name.lower().startswith("vercel/"):
        return "vercel"
    return "deepseek" if name.lower().startswith("deepseek-") else "openai"


def preferred_model(provider: str, cfg) -> str:
    if provider not in PROVIDERS:
        raise Problem("Choisis un fournisseur · openai, deepseek ou vercel.")
    for model in (cfg.model, *cfg.recent_models):
        if provider_for(model) == provider:
            return model
    return {"deepseek": FLASH, "vercel": VERCEL_FLASH, "openai": ASTRA}[provider]


def normalize(name: str, provider: str | None = None) -> str:
    name = name.strip()
    prefix, sep, target = name.partition("/")
    # Conserver le fournisseur dans la session, y compris pour les alias Flash et Pro.
    if prefix.lower() == "vercel" or provider == "vercel" and prefix.lower() != "openai":
        slug = (target if prefix.lower() == "vercel" else name).lower().removeprefix("deepseek/")
        if slug in ("", "flash", "deepseek", FLASH):
            return VERCEL_FLASH
        if slug in ("pro", "v4-pro", "deepseek-pro"):
            return VERCEL_PRO
        if re.fullmatch(r"deepseek-[a-z0-9][a-z0-9.-]{0,150}", slug) and redact(slug) == slug:
            return "vercel/" + slug
        if prefix.lower() == "vercel":
            raise Problem("Modèle Vercel inconnu. Consulte /models.")
    if sep and prefix.lower() in PROVIDERS:
        model = normalize(target)
        if provider_for(model) != prefix.lower():
            raise Problem("Le fournisseur et le modèle ne correspondent pas.")
        return model
    if redact(name) != name:
        raise Problem("Ce champ attend un identifiant de modèle. Utilise /connect pour la clé API.")
    short = re.sub(" +", "-", name.lower())
    if short in ALIASES:
        return ALIASES[short]
    if short in MODELS or short in SNAPSHOTS or short in DEEPSEEK:
        return short
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9:_./@-]{0,255}", name):
        raise Problem("Identifiant de modèle invalide. Consulte /models.")
    return name


def model_info(model: str) -> dict:
    if provider_for(model) in ("deepseek", "vercel"):
        caps = {"api": "responses", "tools": True, "reasoning": True, "stream": True}
        if model in VERCEL:
            caps.update(name=VERCEL[model], vision=model.startswith(VERCEL_FLASH), window=1048576)
        if model in DEEPSEEK:
            caps.update(window=1048576, output=393216, vision=model == FLASH, name=DEEPSEEK[model])
        return caps
    name = model.split(":")[1] if model.startswith("ft:") and ":" in model else model
    if name == "gpt-3.5-turbo-instruct":
        return {"api": "completions", "tools": False, "deprecated": True}
    name = SNAPSHOTS.get(name, name)
    other = re.sub(r"-20\d\d-\d\d-\d\d$", "", name)
    if name in MODELS or other in MODELS:
        return MODELS.get(name) or MODELS[other]
    for part, api in [
        ("embedding", "embeddings"),
        ("moderation", "moderation"),
        ("realtime-trans", "realtime_translation"),
        ("realtime", "realtime"),
        ("live-transcribe", "realtime_transcription"),
        ("gpt-live", "live"),
        ("transcribe", "transcription"),
        ("whisper", "transcription"),
        ("tts", "speech_generation"),
        ("image", "image_generation"),
        ("dall-e", "image_generation"),
        ("audio", "chat_completions"),
        ("gpt-3.5", "chat_completions"),
    ]:
        if part in name.lower():
            return {"api": api, "tools": api == "chat_completions"}
    return {"api": "responses", "tools": True}


def is_astra(name: str) -> bool:
    return bool(re.fullmatch(r"gpt-6\.3-astra(?:-\d{4}-\d\d-\d\d)?", name))


def efforts(model: str, client=None, *, local=False) -> tuple[str, ...]:
    """Une seule liste pour la saisie, le menu et l’envoi. auto omet le paramètre."""
    base = ("auto",)
    regular = ("low", "medium", "high")
    deep = ("none", "low", "high", "max")
    if provider_for(model) == "vercel":
        if client is not None and client.provider == "vercel" and client.key:
            access = client.access(local=local)
            return base + (access.levels.get(model, ()) if access else ())
        if model in (VERCEL_FLASH, VERCEL_FLASH + "-1017", VERCEL_FLASH + "-1214", VERCEL_PRO):
            return base + deep
        if model == "vercel/deepseek-v4-flash":
            return base + ("none", *regular)
        return base
    if provider_for(model) == "deepseek":
        return base + deep if model in DEEPSEEK else base

    # Les instantanés et les variantes personnalisées héritent du modèle de base.
    if model.startswith("ft:"):
        model = model.split(":")[1]
    model = SNAPSHOTS.get(model, re.sub(r"-20\d\d-\d\d-\d\d$", "", model))
    if model in MODELS and not MODELS[model].get("reasoning"):
        return base
    if model in ("gpt-6.3-astra", "gpt-6.2-astra", "gpt-6.2-sol", "gpt-6-astra", "gpt-6.1-sol"):
        return base + (*regular, "xhigh", "max")
    if model in (
        "gpt-6.1-terra",
        "gpt-6-luna",
        "gpt-6-sol",
        "gpt-5.6",
        "gpt-5.6-sol",
        "gpt-5.6-luna",
        "gpt-5.6-terra",
    ):
        return base + ("none", *regular, "xhigh", "max")
    if model in ("gpt-5.4-pro", "gpt-5.5-pro", "gpt-5.2-pro"):
        return base + ("medium", "high", "xhigh")
    if model == "gpt-5-pro":
        return base + ("high",)
    if model in ("gpt-5.2-codex", "gpt-5.3-codex", "gpt-5.1-codex-max"):
        return base + (*regular, "xhigh")
    if model in ("gpt-5.2", "gpt-5.4", "gpt-5.4-mini", "gpt-5.4-nano", "gpt-5.5"):
        return base + ("none", *regular, "xhigh")
    if model == "gpt-5.1":
        return base + ("none", *regular)
    if model in (
        "o1",
        "o1-pro",
        "o3",
        "o3-mini",
        "o3-pro",
        "o4-mini",
        "gpt-5-codex",
        "gpt-5.1-codex",
        "gpt-5.1-codex-mini",
        "gpt-oss-20b",
        "gpt-oss-120b",
    ):
        return base + regular
    if model in ("gpt-5", "gpt-5-mini", "gpt-5-nano"):
        return base + ("minimal", *regular)
    return base


def validate_effort(model: str, effort: str, client=None):
    levels = efforts(model, client)
    if effort not in levels:
        raise Problem(f"Effort incompatible avec {model}. Choisis parmi  ·  {'  '.join(levels)}")


def model_cache(home: Path, key: str, organization: str, project: str, provider="openai") -> Path:
    namespace = "" if provider == "openai" else provider + "\n"
    if provider == "vercel":
        namespace += "availability-v2\n"
    token = fingerprint(f"{namespace}{key}\n{organization}\n{project}".encode())[:24]
    return home / "models" / (token + ".json")


def catalog(
    client, home: Path, *, refresh: bool = True, all_models: bool = False, verify: bool = False
) -> tuple[list[str], str]:
    if client.provider == "vercel" and client.key:
        client.home = home
        access = client.access(refresh=refresh or verify)
        return list(access.ids), access.label
    if all_models or not client.key:
        if client.provider == "vercel":
            return list(VERCEL), "Référence DeepSeek via Vercel · accès à confirmer"
        if client.provider == "deepseek":
            return list(DEEPSEEK), "Référence DeepSeek du 15/12/2026 · accès à confirmer"
        return [*MODELS, *SNAPSHOTS], f"Référence OpenAI du {CATALOG['date']} · accès à confirmer"
    path = model_cache(home, client.key, client.organization, client.project, client.provider)
    if refresh or not path.is_file():
        try:
            ids = client.models()
            write_json(path, {"at": timestamp(), "ids": ids})
            return ids, f"{client.name} · catalogue de ta clé"
        except Problem as ex:
            if verify or getattr(ex, "status", 0) in (401, 403) or not path.is_file():
                raise
            notice = f"Actualisation impossible ({ex}) · "
    else:
        notice = ""
    saved = load_json(path, {})
    return saved.get("ids", []), notice + f"cache du {saved.get('at', '?')}"


def sort_models(ids: list[str], current: str, recent: list[str]) -> list[str]:
    pref = list(
        dict.fromkeys(
            [
                current,
                *recent,
                ASTRA,
                FLASH,
                PRO,
                "gpt-6.2-sol",
                "gpt-6.1-terra",
                "gpt-6-luna",
                "gpt-6.2-astra",
                "gpt-6-astra",
                "gpt-5.5",
                "gpt-5.4-mini",
                "gpt-5.3-codex",
            ]
        )
    )

    def weight(model):
        info = model_info(model)
        return (
            pref.index(model) if model in pref else len(pref),
            bool(info.get("deprecated")),
            not info.get("tools"),
            model in SNAPSHOTS,
            model,
        )

    return sorted(set(ids), key=weight)
