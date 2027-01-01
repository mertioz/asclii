"""Transports Responses. Les hôtes et les routes sont fixes, les clés ne suivent aucune redirection."""

from __future__ import annotations

import json
import re
import ssl
import threading
import time
from collections.abc import Callable, Iterable
from contextlib import contextmanager
from dataclasses import asdict
from typing import Any

import httpx
import truststore

from . import __version__
from .common import Problem, clip, fingerprint, load_json, redact, safe_text, write_json
from .models import FLASH, is_astra, model_cache, model_info, normalize, provider_for, validate_effort
from .vercel import Access

API_ROOT = "https://api.openai.com/v1/"
BUSY = {"queued", "in_progress", "cancelling"}


class APIError(Problem):
    def __init__(self, message: str, status: int = 0, code: str = ""):
        self.status = status
        self.code = code
        self.key_rejected = False
        super().__init__(message)


def required_id(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"resp_[\w-]{1,250}", value):
        raise APIError("Identifiant de réponse OpenAI incorrect.")
    return value


def stream_events(lines: Iterable[str]):
    """Les lignes data peuvent être fragmentées par le transport ou répétées par événement."""
    data = []
    for line in lines:
        if line.startswith("data:"):
            data.append(line[5:].lstrip(" "))
        if not line and data:
            value = "\n".join(data)
            data = []
            if value.strip() == "[DONE]":
                return
            yield json.loads(value)
    if data and data != ["[DONE]"]:
        yield json.loads("\n".join(data))


def usage_id(provider: str, key: str) -> str:
    if not key:
        return ""
    digest = fingerprint(("asclii-usage\0" + provider + "\0" + key).encode())
    return provider + "-" + digest[:16]


class ResponsesClient:
    provider = "openai"
    name = "OpenAI"
    root = API_ROOT
    env = "OPENAI_API_KEY"

    def __init__(self, key: str = "", organization: str = "", project: str = "", *, transport=None):
        self.key = key.strip()
        self.organization = organization if self.provider == "openai" else ""
        self.project = project if self.provider == "openai" else ""
        self.transport = transport
        self._lock = threading.Lock()
        self._http = None
        self.rates = {}
        self.backups = []

    def configure_keys(self, keys, cfg):
        for other in self.backups:
            other.close()
        self.backups = []
        self.key = keys[0] if keys else ""
        self.rates.clear()
        for key in keys[1:]:
            other = make_client(self.provider, key, cfg, transport=self.transport)
            if self.provider == "vercel":
                other.home = self.home
            self.backups.append(other)

    @property
    def chain(self):
        for other in self.backups:
            other.organization, other.project = self.organization, self.project
        return (self, *self.backups)

    @property
    def usage_id(self):
        return usage_id(self.provider, self.key)

    @property
    def headers(self) -> dict:
        self.require_key()
        h = {"Authorization": "Bearer " + self.key, "User-Agent": f"asclii/{__version__}"}
        if self.provider != "openai":
            return h
        for field, value in (("OpenAI-Organization", self.organization), ("OpenAI-Project", self.project)):
            if value:
                if not re.fullmatch(r"[\w.-]{1,150}", value, flags=re.ASCII):
                    raise Problem(f"Identifiant invalide pour {field}.")
                h[field] = value
        return h

    def require_key(self):
        if not self.key:
            raise Problem(
                f"Connecte {self.name} avec /connect {self.provider} ou définis {self.env} dans ton terminal."
            )
        if not self.key.isascii() or any(ord(c) < 33 or ord(c) > 126 for c in self.key):
            raise Problem("Clé invalide. Saisis uniquement la clé dans /connect.")

    def close(self):
        for other in self.backups:
            other.close()
        if self._http:
            self._http.close()
            self._http = None

    def _error(self, error: dict | str | None, status: int = 0, ref: str = "") -> APIError:
        if not isinstance(error, dict):
            error = {"message": str(error or "")}
        code = str(error.get("code") or error.get("type") or "")
        msg = clip(safe_text(redact(str(error.get("message", "")), self.key)), 800)
        hint = {
            400: "Vérifie le modèle et les options dans /status.",
            401: f"Clé refusée. Vérifie /connect {self.provider} ou {self.env}.",
            402: "Solde insuffisant. Vérifie les crédits du compte.",
            403: "Accès refusé pour cette clé, ce projet ou ce modèle.",
            404: "Ressource indisponible. /models actualise les modèles accessibles.",
            413: "Contexte trop volumineux. Utilise /compact ou réduis les fichiers joints.",
            429: "Limite atteinte. Vérifie ton quota et la facturation du projet.",
        }.get(status, "")
        if code == "reasoning_deadline_exceeded":
            hint = "Délai Persistent expiré. Lance un nouveau tour pour continuer."
        if code == "max_output_tokens":
            hint = "Plafond de sortie atteint. Augmente /config max_output_tokens ou remets-le à 0."
        if code in ("context_length_exceeded", "max_tokens"):
            hint = "Réduis les pièces jointes et utilise /compact."
        if status == 401:
            msg = ""
        label = self.name + (f" {status}" if status else "") + (f" · {safe_text(code)}" if code else "")
        label, ref = redact(label, self.key), redact(safe_text(ref), self.key)
        return APIError("  ".join(s for s in (label, hint, msg, ref) if s), status, code)

    @contextmanager
    def _connection(self, method: str, path: str, **kwargs):
        if not re.fullmatch(r"[-a-zA-Z0-9_/]+", path) or path.startswith("/"):
            raise Problem("Route API invalide.")
        if self.provider == "deepseek" and (method, path) not in {("GET", "models"), ("POST", "responses")}:
            raise Problem("Cette fonctionnalité nécessite /provider openai.")
        if self.provider == "vercel" and (method, path) not in {
            ("GET", "models"),
            ("GET", "credits"),
            ("POST", "responses"),
        }:
            raise Problem("Cette fonctionnalité nécessite /provider openai.")
        headers = self.headers
        with self._lock:
            if not self._http:
                self._http = httpx.Client(
                    base_url=self.root,
                    verify=truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT),
                    follow_redirects=False,
                    timeout=httpx.Timeout(600, connect=15, write=90, pool=30),
                    transport=self.transport,
                )
        try:
            with self._http.stream(method, path, headers=headers, **kwargs) as resp:
                self.rates = {
                    k.removeprefix("x-ratelimit-"): v
                    for k, v in resp.headers.items()
                    if k.startswith("x-ratelimit-")
                }
                if not resp.is_success:
                    resp.read()
                    try:
                        payload = resp.json()
                        err = payload.get("error", payload)
                    except (ValueError, AttributeError):
                        err = resp.reason_phrase
                    failure = self._error(err, resp.status_code, resp.headers.get("x-request-id", ""))
                    # Une erreur SSE, un délai ou une interruption après acceptation ne passent jamais ici.
                    failure.key_rejected = resp.status_code in (401, 402, 429) or (
                        resp.status_code == 403
                        and (
                            failure.code
                            in (
                                "insufficient_quota",
                                "quota_exceeded",
                                "invalid_api_key",
                                "insufficient_credits",
                                "no_providers_available",
                                "key_budget_exceeded",
                            )
                            or any(
                                word in str(failure).lower()
                                for word in (
                                    "quota exceeded",
                                    "insufficient credits",
                                    "allowance exhausted",
                                    "token pass credit",
                                    "spending limit",
                                )
                            )
                        )
                    )
                    raise failure
                yield resp
        except httpx.TimeoutException as ex:
            raise APIError(
                f"{self.name} ne répond plus. Vérifie ta connexion. Aucun envoi payant relancé automatiquement."
            ) from ex
        except httpx.HTTPError as ex:
            detail = clip(safe_text(redact(str(ex), self.key)), 260)
            raise APIError(f"Connexion {self.name} interrompue ({type(ex).__name__}) · {detail}") from ex
        except (json.JSONDecodeError, UnicodeDecodeError) as ex:
            raise APIError(f"Réponse {self.name} illisible. Le flux a peut-être été interrompu.") from ex

    def _payload(self, result):
        if not isinstance(result, dict):
            raise APIError(f"Réponse {self.name} inattendue.")
        # Un échec de génération confirmé peut contenir des tokens facturés.
        # Laisser le moteur les compter et clôturer le tour comme pour le SSE.
        if result.get("error") and result.get("status") not in ("failed", "incomplete", "cancelled"):
            raise self._error(result["error"])
        return result

    def request(self, method: str, path: str, *, binary=False, **kwargs) -> Any:
        with self._connection(method, path, **kwargs) as resp:
            raw = resp.read()
            if binary:
                return raw
            return self._payload(resp.json())

    def models(self) -> list[str]:
        ids = []
        cursor = None
        seen = set()
        while True:
            result = self.request("GET", "models", params={"after": cursor} if cursor else None, timeout=18)
            if not isinstance(result.get("data"), list):
                raise APIError(f"Catalogue {self.name} illisible.")
            for entry in result["data"]:
                if isinstance(entry, dict) and isinstance(entry.get("id"), str):
                    ids.append(entry["id"])
            if not result.get("has_more"):
                break
            next_id = result.get("last_id") or (ids[-1] if ids else None)
            if not isinstance(next_id, str) or not next_id or next_id in seen:
                raise APIError("Pagination du catalogue impossible.")
            seen.add(next_id)
            cursor = next_id
        if not ids:
            raise APIError("Aucun modèle renvoyé pour ce projet.")
        return sorted(set(ids))

    def response(self, body: dict, delta: Callable[[str], None]) -> dict:
        if provider_for(body.get("model", "")) != self.provider:
            raise Problem("Le modèle ne correspond pas au fournisseur connecté.")
        return self._send(body, delta)

    def _send(self, body: dict, delta: Callable[[str], None]) -> dict:
        if not body.get("stream"):
            return self.request("POST", "responses", json=body)
        with self._connection("POST", "responses", json=body) as resp:
            if "application/json" in resp.headers.get("content-type", "").lower():
                resp.read()
                return self._payload(resp.json())
            for event in stream_events(resp.iter_lines()):
                if not isinstance(event, dict):
                    raise APIError(f"Événement {self.name} illisible.")
                kind = event.get("type")
                if kind in ("response.output_text.delta", "response.refusal.delta"):
                    delta(event.get("delta", ""))
                elif isinstance(kind, str) and kind.endswith(".delta"):
                    # Laisser le moteur traiter une précision pendant une longue préparation
                    # d’outil ou un raisonnement, sans afficher le contenu de ces événements.
                    delta("")
                elif kind == "error":
                    raise self._error(event.get("error", event))
                elif kind in (
                    "response.completed",
                    "response.failed",
                    "response.incomplete",
                    "response.cancelled",
                ):
                    return self._payload(event.get("response"))
        raise APIError("Flux interrompu avant confirmation. Réponse partielle non validée.")


class DeepSeek(ResponsesClient):
    provider = "deepseek"
    name = "DeepSeek"
    root = "https://api.deepseek.com/"
    env = "DEEPSEEK_API_KEY"


class Vercel(ResponsesClient):
    provider = "vercel"
    name = "Vercel AI Gateway"
    root = "https://ai-gateway.vercel.sh/v1/"
    env = "AI_GATEWAY_API_KEY"

    home = None

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._catalog_lock = threading.Lock()
        self._access = None
        self._checked = 0
        self._identity = ""

    def access(self, *, refresh=False, local=False):
        if not self.key and local:
            return None
        self.require_key()
        with self._catalog_lock:
            return self._get_access(refresh, local)

    def _get_access(self, refresh, local):
        identity = fingerprint(self.key.encode())
        path = model_cache(self.home, self.key, "", "", self.provider) if self.home else None
        if self._identity != identity:
            self._identity, self._access, self._checked = identity, None, 0
            if path and not refresh:
                try:
                    cached = load_json(path, {})
                    self._checked = float(cached["checked"])
                    self._access = Access.from_cache(cached)
                except (OSError, ValueError, Problem, KeyError, TypeError, AttributeError):
                    self._access = None
        if not refresh and self._access and 0 <= time.time() - self._checked < 900:
            return self._access
        if local:
            return None
        self._access = None
        if path:
            path.unlink(missing_ok=True)
        credits = self.request("GET", "credits", timeout=18)
        payload = self.request("GET", "models", params={"include_availability": "true"}, timeout=18)
        self._access = Access.parse(payload, credits)
        self._checked = time.time()
        if path:
            write_json(path, {"checked": self._checked, **asdict(self._access)})
        return self._access

    def models(self):
        return list(self.access(refresh=True).ids)

    def use_verified_access(self, trial):
        # Une reconnexion avec la même clé doit aussi actualiser les droits en mémoire.
        with self._catalog_lock:
            self.key = trial.key
            self._identity = trial._identity
            self._checked = trial._checked
            self._access = trial._access

    def check_model(self, model):
        access = self.access()
        if model not in access.ids:
            raise Problem(
                f"{model} indisponible pour cette clé. {access.label}. Choisis un modèle avec /models."
            )

    def response(self, body, delta):
        if provider_for(body.get("model", "")) != "vercel":
            raise Problem("Le modèle ne correspond pas au fournisseur connecté.")
        model = normalize(body["model"])
        self.check_model(model)
        validate_effort(model, body.get("reasoning", {}).get("effort", "auto"), self)
        return self._send({**body, "model": model.replace("vercel/", "deepseek/", 1)}, delta)


class OpenAI(ResponsesClient):
    def retrieve(self, rid: str) -> dict:
        return self.request("GET", "responses/" + required_id(rid), timeout=45)

    def poll(
        self,
        rid: str,
        update: Callable[[str], None],
        *,
        delay: float = 1.5,
        discounted=False,
        redirect: Callable[[], bool] | None = None,
    ) -> dict:
        errors = 0
        while True:
            if redirect and redirect():
                # Seule la génération courante est arrêtée. Attendre la confirmation avant de renvoyer.
                update("Précision reçue · arrêt de la réponse en cours")
                result = self.cancel(rid)
                if result.get("status") not in BUSY:
                    return result
                redirect = None
            try:
                result = self.retrieve(rid)
            except APIError as ex:
                if ex.status not in (0, 408, 429, 500, 502, 503, 504) or errors >= 4:
                    raise
                errors += 1
                update("Reconnexion " + str(errors))
                time.sleep(min(delay * 2**errors, 20))
                continue
            errors = 0
            status = result.get("status")
            if status not in BUSY:
                return result
            update("File d’attente" if status == "queued" else "En cours chez OpenAI")
            # Les GET ne sont pas des inférences. Espacer la surveillance des
            # calculs longs limite le trafic sans retarder les tâches courtes.
            if redirect:
                remaining = delay
                while remaining > 0 and not redirect():
                    step = min(0.5, remaining)
                    time.sleep(step)
                    remaining -= step
            else:
                time.sleep(delay)
            ceiling = 90 if discounted else 25 if status == "queued" else 15
            delay = min(delay * (1.6 if discounted else 1.35), ceiling)

    def cancel(self, rid: str) -> dict:
        return self.request("POST", "responses/" + required_id(rid) + "/cancel", timeout=30)

    def chat(self, model: str, messages: list[dict], tools: list[dict], options: dict) -> dict:
        spec = {"model": model, "messages": messages}
        if tools:
            spec["tools"] = [
                {"type": "function", "function": {k: v for k, v in t.items() if k != "type"}}
                for t in tools
                if t["type"] == "function"
            ]
        if options.get("effort", "auto") != "auto":
            validate_effort(model, options["effort"])
            spec["reasoning_effort"] = options["effort"]
        if options.get("fast"):
            spec["service_tier"] = "fast"
        elif options.get("eco"):
            spec["service_tier"] = "default"
        if options.get("max_output_tokens"):
            spec["max_completion_tokens"] = options["max_output_tokens"]
        if "search-preview" in model:
            spec["web_search_options"] = {}
        result = self.request("POST", "chat/completions", json=spec)
        if not result.get("choices"):
            raise APIError("Chat Completions n’a renvoyé aucun choix.")
        item = result["choices"][0]
        msg = item["message"]
        output = []
        if msg.get("content") or msg.get("refusal"):
            output.append(
                {
                    "type": "message",
                    "content": [{"type": "output_text", "text": msg.get("content") or msg["refusal"]}],
                }
            )
        for tool in msg.get("tool_calls", []):
            output.append({"type": "function_call", "call_id": tool["id"], **tool["function"]})
        return {
            "status": "incomplete"
            if item.get("finish_reason") in ("length", "content_filter")
            else "completed",
            "output": output,
            "usage": result.get("usage"),
            "chat_message": msg,
            "model": result.get("model", model),
            "service_tier": result.get("service_tier"),
            "incomplete_details": {"reason": item.get("finish_reason")},
        }


def make_client(provider, key, cfg, *, transport=None):
    if provider == "vercel":
        return Vercel(key, transport=transport)
    if provider == "deepseek":
        return DeepSeek(key, transport=transport)
    if provider == "openai":
        return OpenAI(key, cfg.organization, cfg.project, transport=transport)
    raise Problem("Fournisseur inconnu.")


def deepseek_body(model, instructions, items, tools, options, client=None):
    """Liste positive des paramètres de /responses. L'historique reste géré localement."""
    if any(options.get(k) for k in ("persistent", "remote", "fast", "daybreak")) or options.get(
        "window"
    ) in ("2h", "8h"):
        raise Problem("Persistent, Fast, Daybreak et l’exécution distante nécessitent OpenAI.")
    body = {"model": model, "input": items, "stream": True}
    if instructions:
        body["instructions"] = instructions
    if options.get("max_output_tokens"):
        body["max_output_tokens"] = options["max_output_tokens"]
    effort = options.get("effort", "auto")
    validate_effort(model, effort, client)
    if effort != "auto":
        body["reasoning"] = {"effort": effort}
    specs = [tool for tool in tools if tool["type"] == "function"]
    if options.get("search"):
        if provider_for(model) == "vercel":
            raise Problem("Recherche web indisponible via Vercel. Utilise /web off.")
        specs.append({"type": "deepseek_web_search" if model == FLASH else "web_search"})
    if specs:
        body["tools"] = specs
    return body


def response_body(
    *,
    model: str,
    instructions: str,
    items: list[dict],
    tools: list[dict],
    options: dict,
    previous: str = "",
    client=None,
) -> dict:
    model = normalize(model)
    if provider_for(model) in ("deepseek", "vercel"):
        if previous:
            raise Problem("DeepSeek attend l’historique local, sans identifiant de reprise distant.")
        return deepseek_body(model, instructions, items, tools, options, client)
    info = model_info(model)
    effort = options.get("effort", "auto")
    persistent = options.get("persistent", False)
    background = persistent or options.get("remote", False)
    specs = list(tools) if info.get("tools") else []
    body = {"model": model, "input": items, "store": bool(background)}
    if instructions:
        body["instructions"] = instructions
    if options.get("cache_key"):
        body["prompt_cache_key"] = options["cache_key"]
    if options.get("one_shot"):
        body["prompt_cache_options"] = {"mode": "explicit"}
    if options.get("eco") and not options.get("fast"):
        body["service_tier"] = "default"
    if options.get("compaction"):
        body["context_management"] = [{"type": "compaction", "compact_threshold": options["compaction"]}]
    if options.get("max_output_tokens"):
        body["max_output_tokens"] = options["max_output_tokens"]
    if options.get("concise"):
        body["text"] = {"verbosity": "low"}
    if background and options.get("window") in ("2h", "8h"):
        body["service_tier"] = "default"
        body["background_options"] = {
            "completion_window": options["window"],
            "continuation_id": options["continuation_id"],
        }
    reasoning = {}
    if persistent:
        if not is_astra(model):
            raise Problem("Le mode Persistent natif nécessite gpt-6.3-astra.")
        reasoning["experimental"] = {"persistent": {"deadline": "24h"}}
        specs.append({"type": "clock"})
    elif effort != "auto":
        validate_effort(model, effort)
        reasoning["effort"] = effort
    if options.get("thinking") and info.get("reasoning"):
        reasoning["summary"] = "auto"
    if reasoning:
        body["reasoning"] = reasoning
    if background:
        body["background"] = True
        if info.get("reasoning"):
            body["include"] = ["reasoning.encrypted_content"]
        if previous:
            body["previous_response_id"] = required_id(previous)
    elif info.get("stream", True) and not model.startswith(
        ("o1-pro", "o3-pro", "o3-deep-research", "o4-mini-deep-research")
    ):
        body["stream"] = True
    if options.get("search") or "deep-research" in model:
        specs.append(
            {"type": "web_search", **({"search_context_size": "low"} if options.get("eco") else {})}
        )
    if options.get("fast"):
        body["service_tier"] = "fast"
    if options.get("daybreak"):
        body["access_programs"] = {"cyber": options["daybreak"]}
    if specs:
        body["tools"] = specs
    return body


def output_text(result: dict) -> str:
    parts = []
    for item in result.get("output", []):
        if item.get("type") == "message":
            for block in item.get("content", []):
                if block.get("type") == "output_text":
                    parts.append(block.get("text", ""))
                elif block.get("type") == "refusal":
                    parts.append(block.get("refusal", ""))
    return "\n".join(parts) or result.get("output_text", "")
