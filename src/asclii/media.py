"""Les modèles spécialisés passent par leur propre point d'accès OpenAI."""

from __future__ import annotations

import base64
import io
import json
import ssl
import time
import uuid
import wave
from pathlib import Path
from urllib.parse import urlencode

import truststore
from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

from .common import Problem, atomic_write, json_string, redact, safe_text, timestamp
from .keyroute import KeyRoute
from .models import model_info, normalize


def make_wav(pcm: bytes) -> bytes:
    output = io.BytesIO()
    with wave.open(output, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(24000)
        file.writeframes(pcm)
    return output.getvalue()


def read_pcm(blob: bytes):
    try:
        with wave.open(io.BytesIO(blob), "rb") as file:
            if file.getsampwidth() == 2 and file.getframerate() == 24000 and file.getnchannels() == 1:
                return file.readframes(file.getnframes())
    except (wave.Error, EOFError):
        pass
    raise Problem(
        "En direct, utilise un WAV PCM 16 bits mono à 24 kHz. Sinon, lance /transcribe avec ton fichier."
    )


def record(ui) -> bytes:
    if not ui.interactive:
        raise Problem("Le microphone nécessite un terminal interactif.")
    import sounddevice as sd

    result = []

    def receive(indata, frames, clock, status):
        if len(result) < 3000:
            result.append(bytes(indata))

    try:
        with sd.RawInputStream(
            samplerate=24000, channels=1, dtype="int16", blocksize=960, callback=receive
        ):
            ui.ask("● Micro actif · Entrée pour arrêter et envoyer (120 s max.) · Ctrl+C pour annuler")
    except sd.PortAudioError as err:
        raise Problem(f"Microphone indisponible · {err}. Tu peux utiliser /voice fichier.wav.") from err
    if len(result) < 3:
        raise Problem("Enregistrement trop court.")
    return b"".join(result)


def save_output(a, ext: str, content: bytes):
    if not content:
        raise Problem("Données de sortie vides.")
    name = f"asclii-{uuid.uuid4().hex[:10]}.{ext}"
    target = a.ws.path(name) if a.permission != "read" else a.store.home / "exports" / name
    atomic_write(target, content, exclusive=True)
    return str(target)


def sound_file(a, value: str) -> Path:
    path = a.ws.path(value)
    if path.suffix.lower() not in (
        ".mp3",
        ".wav",
        ".m4a",
        ".mp4",
        ".webm",
        ".flac",
        ".ogg",
        ".mpga",
        ".mpeg",
    ):
        raise Problem("Donne un fichier audio du projet, par exemple /transcribe note.mp3.")
    if not path.is_file() or path.stat().st_size > 25_000_000:
        raise Problem("Enregistrement introuvable ou supérieur à 25 Mo.")
    return path


def transcribe(client, model, name, data):
    fields = {"model": model}
    if "diarize" in model:
        fields.update(chunking_strategy="auto", response_format="diarized_json")
    response = client.request("POST", "audio/transcriptions", data=fields, files={"file": (name, data)})
    if not response.get("text"):
        raise Problem("Aucune transcription reçue.")
    return response["text"], response.get("usage")


def exchange(client, model, *, text="", pcm=b"", voice=False, language="fr", on_text=None):
    """Une interaction Realtime, Live, transcription ou traduction (PCM 24 kHz)."""
    api = model_info(model)["api"]
    if api not in ("live", "realtime", "realtime_translation", "realtime_transcription"):
        raise Problem("Ce modèle ne propose pas de session WebSocket audio.")
    query = urlencode({"model": model})
    route = {
        "live": "live/sessions",
        "realtime": "realtime?" + query,
        "realtime_translation": "realtime/translations?" + query,
        "realtime_transcription": "realtime?intent=transcription",
    }[api]
    audio = []
    parts = []
    usage = None

    def send(kind, **payload):
        ws.send(json_string({"type": kind, **payload}))

    def receive(timeout=70):
        event = json.loads(ws.recv(timeout=timeout))
        if event.get("type") == "error" or event.get("error"):
            raise client._error(event.get("error") or event)
        return event

    def wait(kind):
        for _ in range(50):
            if receive()["type"] == kind:
                return
        raise Problem("Initialisation de la session audio incomplète.")

    try:
        with connect(
            "wss://api.openai.com/v1/" + route,
            additional_headers=client.headers,
            ssl=truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT),
            max_size=10_000_000,
            open_timeout=15,
            close_timeout=4,
        ) as ws:
            if api == "live":
                send(
                    "session.start",
                    session={
                        "model": model,
                        "instructions": "Réponds dans la langue de la personne, brièvement.",
                        "audio": {
                            "format": {"type": "audio/pcm", "rate": 24000},
                            "output": {"voice": "marin"},
                        },
                        "delegation": {"type": "responses", "responses": {"model": "gpt-6-luna"}},
                    },
                )
                wait("session.started")
            else:
                wait("session.created")
                if api == "realtime_translation":
                    send("session.update", session={"audio": {"output": {"language": language}}})
                else:
                    config = {"format": {"type": "audio/pcm", "rate": 24000}, "turn_detection": None}
                    if api == "realtime_transcription":
                        config["transcription"] = {"model": model}
                    send(
                        "session.update",
                        session={
                            "type": "transcription" if api == "realtime_transcription" else "realtime",
                            "audio": {"input": config},
                        },
                    )
                wait("session.updated")
            if pcm:
                action = {
                    "live": "session.input_audio.append",
                    "realtime_translation": "session.input_audio_buffer.append",
                }.get(api, "input_audio_buffer.append")
                for start in range(0, len(pcm), 24000):
                    send(action, audio=base64.b64encode(pcm[start : start + 24000]).decode())
                if api == "realtime_translation":
                    send("session.close")
                elif api == "live":
                    send(action, audio=base64.b64encode(b"\0" * 48000).decode())
                else:
                    send("input_audio_buffer.commit")
            elif api == "realtime" and text:
                send(
                    "conversation.item.create",
                    item={
                        "type": "message",
                        "role": "user",
                        "content": [{"type": "input_text", "text": text}],
                    },
                )
            else:
                raise Problem("Un enregistrement WAV est requis pour ce modèle.")
            if api == "realtime":
                send("response.create", response={"output_modalities": ["audio" if voice else "text"]})
            closing = False
            deadline = time.monotonic() + 180
            while time.monotonic() < deadline:
                try:
                    event = receive(3 if api == "live" and audio and not closing else 70)
                except TimeoutError:
                    if api == "live" and audio and not closing:
                        closing = True
                        send("session.close")
                        continue
                    raise
                kind = event.get("type", "")
                if kind in (
                    "response.output_text.delta",
                    "response.output_audio_transcript.delta",
                    "session.output_transcript.delta",
                    "response.text.delta",
                    "response.audio_transcript.delta",
                ):
                    parts.append(event.get("delta", ""))
                    if on_text:
                        on_text(parts[-1])
                if kind in (
                    "session.output_audio.delta",
                    "response.output_audio.delta",
                    "response.audio.delta",
                ):
                    audio.append(base64.b64decode(event["delta"]))
                if (
                    kind == "conversation.item.input_audio_transcription.completed"
                    and api == "realtime_transcription"
                ):
                    parts = [event.get("transcript", "")]
                    usage = event.get("usage")
                    break
                if kind == "response.done":
                    response = event["response"]
                    if response.get("status") != "completed":
                        raise Problem("Réponse audio interrompue · " + str(response.get("status")))
                    usage = response.get("usage")
                    break
                if kind == "session.closed":
                    usage = event.get("usage")
                    break
            else:
                raise Problem("Durée de traitement audio dépassée.")
    except (WebSocketException, OSError) as exc:
        raise Problem(f"Session vocale interrompue · {redact(str(exc), client.key)}") from exc
    if not (parts or audio):
        raise Problem("Aucun contenu reçu de la session audio.")
    return "".join(parts), b"".join(audio), usage


def dispatch(a, model, text, *, pcm=None, voice=False, language="fr"):
    a.idle()
    a.client.require_key()
    route = KeyRoute(a.client, a.ui)
    from .meter import guard

    guard(a.s, model)
    model = normalize(model)
    if redact(text, a.client.key) != text:
        raise Problem("Retire les secrets de la demande.")
    api = model_info(model)["api"]
    if not text and not pcm:
        raise Problem("Fournis une demande ou un fichier.")
    answer = ""
    usage = None
    audio = b""
    a.ui.busy("OpenAI · " + model, phase="think")
    try:
        if api == "image_generation":
            body = {"model": model, "prompt": text}
            if model.startswith("dall-e"):
                body["response_format"] = "b64_json"
            res = route.request("POST", "images/generations", json=body)
            blob = base64.b64decode(res["data"][0]["b64_json"], validate=True)
            ext = "jpg" if blob.startswith(b"\xff\xd8") else "webp" if blob.startswith(b"RIFF") else "png"
            answer = "Image enregistrée · " + save_output(a, ext, blob)
            usage = res.get("usage")
        elif api == "speech_generation":
            raw = route.request(
                "POST",
                "audio/speech",
                binary=True,
                json={"model": model, "voice": "alloy", "input": text, "response_format": "wav"},
            )
            answer = "Voix de synthèse · " + save_output(a, "wav", raw)
        elif api == "transcription":
            if pcm:
                answer, usage = transcribe(route, model, "dictee.wav", make_wav(pcm))
            else:
                path = sound_file(a, text)
                answer, usage = transcribe(route, model, path.name, path.read_bytes())
        elif api == "embeddings":
            res = route.request(
                "POST", "embeddings", json={"model": model, "input": text, "encoding_format": "float"}
            )
            embedding = res["data"][0]["embedding"]
            answer = f"Vecteur de {len(embedding)} dimensions · " + save_output(
                a, "json", json_string(res).encode()
            )
            usage = res.get("usage")
        elif api == "moderation":
            res = route.request("POST", "moderations", json={"model": model, "input": text})
            answer = json.dumps(res["results"], ensure_ascii=False, indent=2)
        elif api == "completions":
            res = route.request(
                "POST", "completions", json={"model": model, "prompt": text, "max_tokens": 800}
            )
            answer = res["choices"][0]["text"]
            usage = res.get("usage")
        elif api.startswith("realtime") or api == "live":
            if not pcm and api != "realtime":
                pcm = read_pcm(sound_file(a, text).read_bytes())
            answer, audio, usage = exchange(
                a.client,
                model,
                text=text,
                pcm=pcm or b"",
                voice=voice,
                language=language,
                on_text=a.ui.delta if a.ui.interactive else None,
            )
            if audio:
                answer += "\nVoix de synthèse · " + save_output(a, "wav", make_wav(audio))
        else:
            raise Problem("Utilise un modèle adapté à cette commande. /model info")
    finally:
        a.ui.stop_busy()
    answer = redact(safe_text(answer), route.current.key)
    a.s.account(usage, model=model, key_id=route.current.usage_id)
    a.s.turns.append(
        {
            "user": text or "[Message vocal]",
            "assistant": answer,
            "steps": [],
            "changes": [],
            "date": timestamp(),
            "agent": api,
            "model": model,
        }
    )
    a.s.undone.clear()
    if a.s.name == "Nouvelle session":
        a.s.name = model + " · " + text[:45]
    a.saved()
    a.ui.responding()
    a.ui.answer(answer)
    a.ui.emit("done", session=a.s.id, model=model, usage=a.s.usage)
    if voice and audio and a.ui.interactive:
        import winsound

        a.ui.busy("Voix", phase="speak")
        try:
            if a.ui.activity:
                a.ui.activity.prepare_audio(audio)
            winsound.PlaySound(make_wav(audio), winsound.SND_MEMORY)
        finally:
            a.ui.stop_busy()
    return answer
