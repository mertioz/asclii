"""Compteurs locaux. Le prix indicatif couvre les modèles texte référencés, hors options régionales."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

from .common import Problem
from .models import FLASH, PRO, SNAPSHOTS

# https://developers.openai.com/api/docs/pricing – barème public du 15 décembre 2026.
# Tarifs en millièmes de dollar par million de tokens. Le produit est donc en nanodollars.
# Colonnes : entrée, sortie, lecture du cache. Les écritures ont leur propre taux.
PRICE_DATE = "15/12/2026"
# https://api-docs.deepseek.com/quick_start/pricing/ · tarifs pleins, hors jours fériés chinois.
DEEPSEEK_PEAK = {FLASH: (300, 1200, 6), PRO: (1320, 3960, 44)}
STANDARD = {
    "gpt-6.3-astra": (8000, 40000, 400),
    "gpt-6.2-astra": (8000, 40000, 400),
    "gpt-6.2-sol": (2000, 10000, 100),
    "gpt-6.1-terra": (1000, 5000, 50),
    "gpt-6-luna": (100, 500, 10),
    "gpt-6-astra": (10000, 50000, 1000),
    "gpt-6.1-sol": (2000, 10000, 100),
    "gpt-6-sol": (2000, 10000, 200),
    "gpt-5.6-sol": (5000, 30000, 500),
    "gpt-5.6-terra": (2000, 12000, 200),
    "gpt-5.6-luna": (200, 1200, 20),
    "gpt-5.5": (5000, 30000, 500),
    "gpt-5.4": (2500, 15000, 250),
    "gpt-5.4-mini": (750, 4500, 75),
    "gpt-5.4-nano": (200, 1250, 20),
    "gpt-5.2": (1750, 14000, 175),
    "gpt-5.1": (1250, 10000, 125),
    "gpt-4.1": (2000, 8000, 500),
    "gpt-4.1-mini": (400, 1600, 100),
    "gpt-4.1-nano": (100, 400, 25),
    "gpt-4o": (2500, 10000, 1250),
}
WINDOWS = {"gpt-6.3-astra", "gpt-6.2-astra", "gpt-6.2-sol", "gpt-6.1-terra", "gpt-6-luna"}
LONG_LIMIT = 272000
SCALAR = 1_000_000_000


def precise_dollars(amount):
    value = f"{amount // SCALAR}.{amount % SCALAR:09d}".rstrip("0")
    return (value + "0" * max(0, 2 - len(value.split(".")[1]))).replace(".", ",") + " $"


def dollars(amount):
    if amount and amount < 10000:
        return "< 0,00001 $"
    return f"{amount / SCALAR:.5f} $".replace(".", ",")


def model_name(model):
    return SNAPSHOTS.get(model, re.sub(r"-20\d\d-\d\d-\d\d$", "", model))


def rates(model, inputs, tier="default", *, at=None):
    name = model_name(model)
    if name in DEEPSEEK_PEAK and tier in ("auto", "default", "standard", None):
        now = datetime.fromtimestamp(at, UTC) if at is not None else datetime.now(UTC)
        peak = now.weekday() < 5 and (1 <= now.hour < 4 or 6 <= now.hour < 10)
        return tuple(v if peak else v // 2 for v in DEEPSEEK_PEAK[name])
    if name not in STANDARD or tier not in {"auto", "default", "standard", "fast", "priority", None}:
        return None
    r_in, r_out, r_read = STANDARD[name]
    if inputs > LONG_LIMIT:
        if not name.startswith(("gpt-6", "gpt-5.6")) and name not in ("gpt-5.5", "gpt-5.4"):
            return None
        r_in *= 2
        r_read *= 2
        r_out = r_out * 3 // 2
    if tier in ("fast", "priority"):
        if not name.startswith(("gpt-6", "gpt-5.6")) and name != "gpt-5.4-mini":
            return None
        r_in *= 2
        r_read *= 2
        r_out *= 2
    return r_in, r_out, r_read


def measure(usage, model, *, tier="default", window="soonest", tools=None, at=None):
    raw = usage if isinstance(usage, dict) else {}
    missing = False
    invalid_detail = False

    def total(key, alias):
        nonlocal missing
        value = raw.get(key, raw.get(alias))
        if type(value) is int and value >= 0:
            return value
        missing = True
        return 0

    def detail_count(detail, key):
        nonlocal invalid_detail
        if detail is None:
            return 0
        value = detail.get(key, 0) if isinstance(detail, dict) else None
        if type(value) is int and value >= 0:
            return value
        invalid_detail = True
        return 0

    inputs = total("input_tokens", "prompt_tokens")
    outputs = total("output_tokens", "completion_tokens")
    detail = raw.get("input_tokens_details") or raw.get("prompt_tokens_details")
    cached = detail_count(detail, "cached_tokens")
    writes = detail.get("cache_write_tokens_details") if isinstance(detail, dict) else None
    long_write = detail_count(writes, "ttl_12h_tokens")
    write = detail_count(detail, "cache_write_tokens") or (
        detail_count(writes, "ttl_30m_tokens") + long_write
    )
    short_write = write - long_write
    ordinary = inputs - cached - write
    reasoning = detail_count(
        raw.get("output_tokens_details") or raw.get("completion_tokens_details"), "reasoning_tokens"
    )
    deepseek = model_name(model) in DEEPSEEK_PEAK
    web = (
        detail_count(raw.get("server_tool_use"), "tool_search")
        if deepseek
        else detail_count(tools.get("web_search") if isinstance(tools, dict) else None, "num_requests")
    )
    result = {
        "input": inputs,
        "cached": cached,
        "written_30": max(0, short_write),
        "written_12": max(0, long_write),
        "output": outputs,
        "reasoning": reasoning,
        "requests": 1,
        "web_calls": web,
        "nanousd": 0,
        "unpriced": 0,
        "missing_usage": int(missing),
    }
    rate = rates(model, inputs, tier, at=at)
    if (
        rate is None
        or min(short_write, long_write, cached, ordinary, outputs) < 0
        or invalid_detail
        or result["missing_usage"]
    ):
        result["unpriced"] = 1
        return result
    r_in, r_out, r_read = rate
    # Le raisonnement fait déjà partie des tokens de sortie. Lecture et écriture sont disjointes.
    cost = (
        ordinary * r_in
        + outputs * r_out
        + cached * r_read
        + (5 * short_write + 10 * long_write) * r_in // 4
    )
    if window in ("2h", "8h") and model_name(model) in WINDOWS and tier == "default":
        cost = round(cost * (0.7 if window == "2h" else 0.6))
    # DeepSeek intègre les résultats de recherche à la facturation des tokens.
    result["nanousd"] = cost if deepseek else cost + web * 10_000_000
    return result


def add_usage(usage, delta):
    if "unpriced" not in usage and usage.get("requests"):
        usage["unpriced"] = usage["requests"]
    for k, v in delta.items():
        usage[k] = usage.get(k, 0) + v


def merged(own, children):
    result = {}
    for part in (own, *children.values()):
        data = part if "unpriced" in part else {**part, "unpriced": part.get("requests", 0)}
        add_usage(result, data)
    return result


def limits(session):
    caps = session.caps
    if not caps:
        return {}
    u = session.usage_total()
    left = {}
    if caps.get("tokens"):
        left["tokens"] = caps["tokens"] - u["input"] - u["output"]
    if caps.get("nanousd"):
        left["nanousd"] = caps["nanousd"] - u.get("nanousd", 0)
    return left


def set_budget(session, unit, amount):
    u = session.usage_total()
    if unit == "off":
        session.caps.clear()
        return
    if unit not in ("tokens", "usd"):
        raise Problem("Utilise /budget tokens 50000, /budget usd 1 ou /budget off.")
    if amount == "off":
        session.caps.pop("nanousd" if unit == "usd" else unit, None)
        return
    try:
        value = Decimal(str(amount).replace(",", "."))
    except InvalidOperation as exc:
        raise Problem("Montant invalide.") from exc
    if not value.is_finite() or not 0 < value <= 1_000_000_000:
        raise Problem("Le seuil doit être positif.")
    if unit == "tokens":
        if value != int(value):
            raise Problem("Indique un nombre entier de tokens.")
        session.caps["tokens"] = int(value) + u["input"] + u["output"]
        session.caps["baseline_missing"] = u.get("missing_usage", 0)
    else:
        if value < Decimal("0.00001"):
            raise Problem("Seuil minimal 0,00001 $.")
        session.caps["nanousd"] = int(value * SCALAR) + u.get("nanousd", 0)
        session.caps["baseline_unpriced"] = u.get("unpriced", 0)


def guard(session, model=None, *, fast=False):
    """Seuil de pause entre requêtes, jamais présenté comme une limite bancaire."""
    if not session.caps:
        return
    left = limits(session)
    u = session.usage_total()
    why = ""
    if "tokens" in left and (
        left["tokens"] <= 0 or u.get("missing_usage", 0) > session.caps.get("baseline_missing", 0)
    ):
        why = "Seuil de tokens atteint ou compteur manquant."
    if "nanousd" in left:
        if left["nanousd"] <= 0:
            why = "Seuil de coût estimé atteint."
        elif u.get("unpriced", 0) > session.caps.get("baseline_unpriced", 0):
            why = "Coût de la dernière requête inconnu."
        elif model and not rates(model, 0, "fast" if fast else "default"):
            why = "Ce modèle n’a pas de tarif local pour le seuil en dollars."
    if why:
        raise Problem(why + " Pause avant tout nouvel appel. Consulte /usage puis ajuste /budget.")


def inherit_budget(parent, child, n):
    if not parent.caps:
        return
    guard(parent, child.model, fast=child.fast)
    for k, v in limits(parent).items():
        if v < n:
            raise Problem("Budget insuffisant pour diviser le travail entre ces agents.")
        child.caps[k] = v // n
