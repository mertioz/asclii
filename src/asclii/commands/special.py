from __future__ import annotations

from ..common import Problem, split_first
from ..keyroute import KeyRoute
from ..models import model_info, normalize
from . import command
from .verbs import DETAILS

GROUP = "Médias et données"


@command(
    "image",
    GROUP,
    "Générer une image dans un nouveau fichier",
    "",
    "[--model nom] description",
    detail=DETAILS["image"],
)
@command(
    "speak",
    GROUP,
    "Créer un fichier audio à partir d’un texte",
    "",
    "[--model nom] texte",
    detail=DETAILS["speak"],
)
@command(
    "transcribe",
    GROUP,
    "Transcrire un enregistrement du projet",
    "",
    "[--model nom] chemin",
    detail=DETAILS["transcribe"],
)
@command(
    "embed",
    GROUP,
    "Enregistrer un vecteur au format JSON",
    "",
    "[--model nom] texte",
    detail=DETAILS["embed"],
)
@command(
    "moderate",
    GROUP,
    "Afficher la classification du texte par OpenAI",
    "",
    "texte",
    detail=DETAILS["moderate"],
)
def special(a, arg, key):
    a.openai_only()
    from ..media import dispatch

    api, default = {
        "image": ("image_generation", "gpt-image-2.6-flare"),
        "speak": ("speech_generation", "gpt-4o-mini-tts"),
        "transcribe": ("transcription", "gpt-transcribe"),
        "embed": ("embeddings", "text-embedding-3-small"),
        "moderate": ("moderation", "omni-moderation-latest"),
    }[a.registry.canonical(key)]
    model = a.s.model if model_info(a.s.model)["api"] == api else default
    if arg.startswith("--model "):
        model, _, arg = arg[8:].strip().partition(" ")
        model = normalize(model)
    if model_info(model)["api"] != api:
        raise Problem(f"Choisis un modèle adapté, par exemple {default}.")
    if not arg:
        if api == "speech_generation" and a.s.last:
            arg = a.s.last
        else:
            raise Problem(f"Consulte /help {key}.")
    return dispatch(a, model, arg)


@command(
    "voice",
    GROUP,
    "Dicter le prochain message ou parler au modèle audio",
    "",
    "[chemin audio | chat | direct | translate fr fichier.wav]",
    detail=DETAILS["voice"],
)
def voice(a, arg, key):
    a.openai_only()
    from ..media import dispatch, make_wav, record, sound_file, transcribe

    a.idle()
    a.client.require_key()
    from ..meter import guard

    guard(a.s, "gpt-transcribe")
    mode, tail = split_first(arg)
    api = model_info(a.s.model)["api"]
    if mode == "translate":
        lang, path = split_first(tail)
        if not lang.isalpha() or len(lang) != 2 or not path:
            raise Problem("Exemple  /voice translate fr traduction.wav")
        return dispatch(a, "gpt-realtime-translate", path, voice=True, language=lang)
    if mode in ("chat", "direct"):
        model = a.s.model if api in ("live", "realtime") else "gpt-realtime-2.1-mini"
        if tail:
            from ..media import read_pcm

            pcm = read_pcm(sound_file(a, tail).read_bytes())
        else:
            pcm = record(a.ui)
        return dispatch(a, model, "", pcm=pcm, voice=True)
    if arg:
        path = sound_file(a, arg)
        name, data = path.name, path.read_bytes()
    else:
        name, data = "dictee.wav", make_wav(record(a.ui))
    a.ui.busy("Transcription de la dictée")
    try:
        route = KeyRoute(a.client, a.ui)
        text, usage = transcribe(route, "gpt-transcribe", name, data)
    finally:
        a.ui.stop_busy()
    a.s.account(usage, model="gpt-transcribe", key_id=route.current.usage_id)
    a.saved()
    if a.ui.interactive:
        a.draft = a.ui.clean(text)
        a.ui.ok("Dictée prête. Vérifie le texte puis appuie sur Entrée pour l’envoyer.")
    else:
        a.ui.answer(text)
    return text
