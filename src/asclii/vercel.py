"""Droits du catalogue et métadonnées de routage de Vercel AI Gateway."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from .common import Problem, redact
from .models import EFFORTS, VERCEL_FLASH

# En cas de portée incertaine, limiter le choix aux variantes documentées du pass.
# https://vercel.com/docs/ai-gateway/token-pass/models-and-routing
PASS_MODELS = {VERCEL_FLASH, VERCEL_FLASH + "-1017", VERCEL_FLASH + "-1214"}
SCOPE_LABELS = {
    "token-pass": "Clé limitée au Token Pass",
    "standard": "Accès hors Token Pass autorisé · crédits AI Gateway possibles",
    "unknown": "Portée non confirmée · choix limité aux modèles du Token Pass",
}


def mapping(value):
    return value if isinstance(value, dict) else {}


@dataclass(frozen=True)
class Access:
    scope: str
    ids: tuple[str, ...]
    subscription: bool
    levels: dict[str, tuple[str, ...]]

    @property
    def label(self):
        label = SCOPE_LABELS[self.scope]
        if self.scope != "token-pass" and self.subscription:
            label += " · abonnement Token Pass actif"
        return label

    @classmethod
    def from_cache(cls, cached):
        scope = cached["scope"]
        ids = cached["ids"]
        if (
            scope not in SCOPE_LABELS
            or not isinstance(ids, list)
            or not ids
            or not all(
                isinstance(m, str) and re.fullmatch(r"vercel/deepseek-[a-z0-9][a-z0-9.-]{0,150}", m)
                for m in ids
            )
            or scope != "standard"
            and not set(ids) <= PASS_MODELS
            or not isinstance(cached["subscription"], bool)
        ):
            raise ValueError("Cache Vercel invalide")
        levels = cached["levels"]
        if (
            not isinstance(levels, dict)
            or set(levels) != set(ids)
            or any(
                not isinstance(values, list) or any(v not in EFFORTS[1:] for v in values)
                for values in levels.values()
            )
        ):
            raise ValueError("Efforts Vercel invalides")
        return cls(scope, tuple(ids), cached["subscription"], {k: tuple(v) for k, v in levels.items()})

    @classmethod
    def parse(cls, payload, credits):
        # /credits décrit l'équipe. Seules les décisions du catalogue concernent la clé.
        runtime = mapping(payload.get("request_context_availability")).get("http")
        if mapping(runtime).get("status") != "available" or not isinstance(payload.get("data"), list):
            raise Problem("Vercel ne confirme pas la disponibilité HTTP. Réessaie /models refresh.")
        scoped = False
        ids = set()
        levels = {}
        for row in payload["data"]:
            eligibility = mapping(mapping(row).get("model_eligibility"))
            if eligibility.get("reason") == "token_pass_key_scope":
                scoped = True
            if eligibility.get("status") != "eligible" or eligibility.get("evaluated_runtime") != "http":
                continue
            name = row.get("id")
            if isinstance(name, str) and re.fullmatch(r"deepseek/deepseek-[a-z0-9][a-z0-9.-]{0,150}", name):
                model = name.replace("deepseek/", "vercel/", 1)
                ids.add(model)
                # supported_parameters décrit la fonction, reasoning_options les valeurs.
                controls = row.get("reasoning_options")
                values = set()
                for control in controls if isinstance(controls, list) else []:
                    if mapping(control).get("type") == "effort" and isinstance(control.get("values"), list):
                        values.update(v for v in control["values"] if isinstance(v, str))
                levels[model] = tuple(v for v in EFFORTS[1:] if v in values)
        scope = "token-pass" if scoped else "standard" if ids - PASS_MODELS else "unknown"
        if scope != "standard":
            ids &= PASS_MODELS
        if not ids:
            raise Problem(f"{SCOPE_LABELS[scope]} · aucun modèle DeepSeek autorisé par Vercel.")
        return cls(
            scope,
            tuple(sorted(ids)),
            isinstance(credits.get("token_pass"), dict),
            {k: levels[k] for k in sorted(ids)},
        )


def nanodollars(value):
    """Les tarifs Vercel sont des chaînes en dollars. Distinguer une valeur nulle d’un prix absent."""
    try:
        amount = Decimal(str(value))
        if amount.is_finite() and 0 <= amount <= 1_000_000_000:
            return round(amount * 1_000_000_000)
    except InvalidOperation:
        pass
    return None


def gateway_cost(result):
    gateway = mapping(mapping(result.get("provider_metadata")).get("gateway"))
    if gateway.get("gatewayCost") is not None:
        return nanodollars(gateway["gatewayCost"])
    cost = nanodollars(gateway.get("cost"))
    surcharge = nanodollars(gateway.get("surchargeCost", 0))
    if cost is not None and surcharge is not None:
        return cost + surcharge
    return None


def pass_balance(credits):
    account = mapping(credits.get("token_pass"))
    granted = nanodollars(account.get("granted"))
    remaining = nanodollars(account.get("remaining"))
    if granted is None or remaining is None or remaining > granted:
        return None
    return {"granted": granted, "remaining": remaining, "used": granted - remaining}


def routing(result, requested, secret):
    """Ne conserver que les identifiants utiles, jamais les erreurs ni les en-têtes des tentatives."""

    def clean(value):
        if (
            isinstance(value, str)
            and re.fullmatch(r"[a-zA-Z0-9_.:/@-]{1,256}", value)
            and redact(value, secret) == value
        ):
            return value
        return ""

    gateway = mapping(mapping(result.get("provider_metadata")).get("gateway"))
    route = mapping(gateway.get("routing"))
    attempts = route.get("modelAttempts")
    success = (
        next((a for a in reversed(attempts) if isinstance(a, dict) and a.get("success") is True), {})
        if isinstance(attempts, list)
        else {}
    )
    canonical = clean(success.get("canonicalSlug")) or clean(route.get("canonicalSlug"))
    return {
        "requested": requested.replace("vercel/", "deepseek/", 1),
        "routed": canonical,
        "reported": clean(result.get("model")),
        "provider": clean(route.get("finalProvider")),
        "generation_id": clean(gateway.get("generationId")),
    }


def model_id(name):
    """Comparer les identifiants sans perdre le fournisseur tiers ni le suffixe de version."""
    return name.casefold().removeprefix("deepseek/")


def route_key(route):
    # L'identifiant de génération varie à chaque appel, même à routage constant.
    return (
        model_id(route["requested"]),
        model_id(route["routed"]),
        model_id(route["reported"]),
        route["provider"],
    )


def route_summary(route):
    text = "Demandé · " + route["requested"]
    if route["routed"]:
        text += "   Routé · " + route["routed"]
    elif route["reported"]:
        text += "   Déclaré · " + route["reported"] + " (routage non confirmé)"
    else:
        text += "   Modèle servi non confirmé"
    if route["routed"] and route["reported"] and model_id(route["reported"]) != model_id(route["routed"]):
        text += "   Déclaré · " + route["reported"]
    return text + "   Fournisseur final · " + (route["provider"] or "non confirmé")


def last_route(session):
    for turn in [session.pending, *reversed(session.turns)]:
        if turn.get("routes"):
            return turn["routes"][-1]
        if turn.get("model", "").startswith("vercel/") and turn is not session.pending:
            return routing({}, turn["model"], "")
    return None
