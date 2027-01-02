from __future__ import annotations

import os
import platform
import shutil
import sys
import time
import zipfile

from .. import __version__
from .. import continuous as cont
from ..common import Problem, identifier, short_path, switch, timestamp
from ..context_display import context_display
from ..key_export import export_keys, list_keys
from ..keyroute import KeyRoute
from ..meter import PRICE_DATE, WINDOWS, dollars, limits, merged, model_name, precise_dollars
from ..models import (
    CATALOG,
    DEEPSEEK,
    EFFORTS,
    ENDPOINTS,
    MODELS,
    PROVIDERS,
    SNAPSHOTS,
    VERCEL,
    catalog,
    efforts,
    is_astra,
    model_cache,
    model_info,
    normalize,
    preferred_model,
    provider_for,
    sort_models,
    validate_effort,
)
from ..processes import shell_exe
from ..provider import APIError, make_client, usage_id
from ..vercel import last_route, pass_balance, route_summary
from . import command
from .verbs import DETAILS

GROUP = "Fournisseurs"


@command(
    "connect",
    GROUP,
    "Connecter OpenAI, DeepSeek ou Vercel AI Gateway en saisie masquée",
    "",
    "[openai | deepseek | vercel] [session | status | --stdin]",
    detail=DETAILS["connect"],
)
def connect(a, arg, key, *, append=False):
    parts = arg.lower().split()
    target = parts.pop(0) if parts and parts[0] in PROVIDERS else a.client.provider
    if parts == ["status"]:
        return profile(a, target, "profile")
    if parts not in ([], ["session"], ["--stdin"]):
        raise Problem("Ne colle pas la clé après la commande. Lance /connect puis attends le champ masqué.")
    if not append:
        a.idle()
    vault = a.store.vaults[target]
    name = PROVIDERS[target]
    temporary = parts == ["session"] or not vault.can_save
    if parts == ["--stdin"]:
        if sys.stdin.isatty():
            raise Problem("Utilise /connect pour une saisie masquée.")
        token = sys.stdin.readline().strip()
    else:
        detail = (
            "Cette session seulement."
            if temporary
            else "Enregistrement dans le trousseau Linux."
            if vault.keyring
            else f"Enregistrement chiffré par Windows. /connect {target} session pour une connexion temporaire."
        )
        address = (
            "https://vercel.com/docs/ai-gateway/authentication-and-byok"
            if target == "vercel"
            else "https://platform.deepseek.com/api_keys"
            if target == "deepseek"
            else "https://platform.openai.com/api-keys"
        )
        if a.ui.screen:
            token = a.ui.ask(f"{name}  ·  {address}\n{detail}", secret=True)
        else:
            a.ui.heading(name + " · connexion")
            a.ui.info("Crée ta clé sur " + address)
            a.ui.info(detail)
            token = a.ui.ask("Clé API", secret=True)
    token = token.strip()
    if not token:
        return
    if len(token) < 12 or any(c.isspace() for c in token):
        raise Problem("Clé trop courte ou contenant des espaces.")
    if token.startswith("vck_") and target != "vercel":
        raise Problem("Utilise /connect vercel pour une clé AI Gateway.")
    before = vault.keys() if append else []
    if append and token in before:
        raise Problem("Cette clé est déjà dans la liste.")
    trial = make_client(target, token, a.cfg, transport=a.client.transport)
    a.ui.busy("Validation de la clé · " + name)
    try:
        try:
            models, _ = catalog(trial, a.store.home, verify=True)
        except APIError as ex:
            if ex.status != 403 or target == "vercel":
                raise
            a.ui.stop_busy()
            if not a.approve(
                "Lecture du catalogue refusée. Conserver cette clé restreinte sans la valider ?"
            ):
                raise
            models = []
        if append:
            vault.edit([*before, token], temporary=temporary)
            a.refresh_keys(target)
            label = "temporaire" if temporary else "enregistrée"
            a.ui.ok(f"{name} · clé {len(before) + 1} {label} · {trial.usage_id}")
            if target == "vercel":
                a.ui.info(trial.access().label)
            return
        vault.save(token, temporary)
        a.refresh_keys(target)
        if target == "vercel":
            a.client_for(target).use_verified_access(trial)
        a.select_provider(target, remember=not temporary)
        a.models_seen = sort_models(models, a.s.model, a.cfg.recent_models)
        a.ui.secret = token
    finally:
        trial.close()
        a.ui.stop_busy()
    a.ui.ok(
        f"{name} connecté · {len(models)} modèles visibles"
        if models
        else "Clé restreinte enregistrée sans vérification."
    )
    if target == "vercel":
        a.ui.info(a.client.access().label)
    if models and a.s.model not in models:
        a.ui.warn(
            f"{a.s.model} ne figure pas dans le catalogue de cette clé. Choisis un modèle avec /models."
        )
    if temporary:
        a.ui.info("Clé temporaire, oubliée en quittant ce processus.")
    if os.getenv(vault.env):
        a.ui.info(f"Au prochain lancement, {vault.env} aura la priorité.")


@command(
    "keys",
    GROUP,
    "Lister, ordonner et exporter les clés API par fournisseur",
    "",
    "[openai | deepseek | vercel] [list | add [session] | move N M | remove N | test | export [fichier.zip]]",
    detail=DETAILS["keys"],
)
def keys(a, arg, key):
    # Le chemin d’export peut contenir des espaces et des majuscules.
    fields = arg.split(maxsplit=1)
    provider = fields[0].lower() if fields and fields[0].lower() in PROVIDERS else None
    if provider:
        arg = fields[1] if len(fields) > 1 else ""
    target = provider or a.client.provider
    label = PROVIDERS[target]
    if not arg and a.ui.interactive:
        scope = label if provider else "tous les fournisseurs"
        actions = [
            ("list", f"Voir les priorités · {scope}"),
            ("export", f"Exporter en ZIP chiffré · {scope}"),
            ("add", "Ajouter une clé"),
            ("add session", "Ajouter pour cette session"),
        ]
        values = a.store.vaults[target].keys()
        if values:
            actions += [("test", "Vérifier les catalogues sans génération"), ("remove", "Retirer une clé")]
        if len(values) > 1:
            actions.append(("move", "Modifier l’ordre"))
        arg = a.ui.pick(f"Clés · {label}", actions)
        if not arg:
            return
    action = arg.split(maxsplit=1)
    if action and action[0].lower() == "export":
        return export_keys(a, provider, action[1] if len(action) > 1 else "")
    parts = arg.lower().split()
    if not parts or parts == ["list"]:
        return list_keys(a, provider)
    vault = a.store.vaults[target]
    values = vault.keys()
    client = a.client_for(target)
    if parts in (["add"], ["add", "session"]):
        return connect(a, " ".join([target, *parts[1:]]), "connect", append=True)
    if parts == ["test"]:
        if not values:
            a.ui.info(f"Aucune clé {label}. Utilise /keys {target} add.")
            return
        rows = []
        for i, c in enumerate(client.chain, 1):
            try:
                ids, _ = catalog(c, a.store.home, verify=True)
                status = f"{len(ids)} modèles"
                if c.provider == "vercel":
                    status += " · " + c.access().label
            except Problem as ex:
                status = f"Échec {getattr(ex, 'status', 0) or 'réseau ou catalogue'}"
            origin = vault.location(c.key)
            rows.append((i, c.usage_id, origin, status))
        a.ui.table((label + " · priorité", "Identifiant local", "Source", "Test"), rows, kind="keys")
        return
    if parts[0] not in ("move", "remove"):
        raise Problem("Consulte /help keys. Saisis les clés uniquement dans le champ masqué.")
    a.idle()
    if len(parts) == 1 and a.ui.interactive and values:
        menu = [(str(i), c.usage_id) for i, c in enumerate(client.chain, 1)]
        source = a.ui.pick("Clé à déplacer" if parts[0] == "move" else "Clé à retirer", menu)
        if not source:
            return
        parts.append(source)
        if parts[0] == "move":
            destination = a.ui.pick("Nouvelle position", menu)
            if not destination:
                return
            parts.append(destination)
    expected = 3 if parts[0] == "move" else 2
    if len(parts) != expected or not all(
        n.isdecimal() and len(n) < 10 and 1 <= int(n) <= len(values) for n in parts[1:]
    ):
        raise Problem("Utilise les positions de /keys list · /keys move N M ou /keys remove N.")
    source = int(parts[1]) - 1
    token = values.pop(source)
    if parts[0] == "move":
        values.insert(int(parts[2]) - 1, token)
    elif not a.approve(f"Retirer la clé {source + 1} de {label} ?"):
        return
    vault.edit(values)
    a.refresh_keys(target)
    a.ui.ok(f"{label} · {len(values)} clé(s). Modèle et conversation conservés.")
    if vault.has_overrides():
        a.ui.info("Les priorités temporaires et les variables d’environnement valent pour ce processus.")


@command(
    "logout",
    GROUP,
    "Oublier la clé du fournisseur choisi",
    "",
    "[openai | deepseek | vercel]",
    detail=DETAILS["logout"],
)
def logout(a, arg, key):
    target = arg.lower() or a.client.provider
    if target not in PROVIDERS:
        raise Problem("Utilise /logout, /logout openai, /logout deepseek ou /logout vercel.")
    vault = a.store.vaults[target]
    a.idle()
    if len(vault.keys()) > 1 and not a.approve(f"Oublier toutes les clés {PROVIDERS[target]} ?"):
        return
    vault.forget()
    if target in a.clients:
        a.refresh_keys(target)
    if target == a.client.provider:
        a.models_seen = []
        a.ui.secret = ""
        a.disconnect_servers()
    a.ui.ok(f"Clé locale supprimée · {PROVIDERS[target]}. Les sessions restent disponibles.")
    if os.getenv(vault.env):
        a.ui.warn(f"{vault.env} reste définie dans le terminal parent.")


@command(
    "provider",
    GROUP,
    "Choisir OpenAI, DeepSeek ou Vercel AI Gateway",
    "",
    "[openai | deepseek | vercel]",
    detail=DETAILS["provider"],
)
def provider(a, arg, key):
    target = arg.lower()
    if not target:
        target = a.ui.pick(
            "Fournisseurs",
            [
                (k, f"{v} · {a.store.vaults[k].source()} · {preferred_model(k, a.cfg)}")
                for k, v in PROVIDERS.items()
            ],
            selected=a.client.provider,
        )
        if not target:
            return
    a.select_provider(target)
    hint = " · /connect " + target if not a.client.key else " · /models"
    a.ui.ok(f"{a.client.name} · {a.s.model}" + hint)


@command(
    "profile",
    GROUP,
    "Voir le fournisseur et la connexion",
    "",
    "[openai | deepseek | vercel]",
    detail=DETAILS["profile"],
)
def profile(a, arg, key):
    target = arg.lower() or a.client.provider
    if target not in PROVIDERS:
        raise Problem("Fournisseur inconnu. Choisis openai, deepseek ou vercel.")
    rows = [("Fournisseur", PROVIDERS[target]), ("Clé", a.store.vaults[target].source())]
    client = a.client_for(target)
    rows.append(("Priorité 1", client.usage_id or "—"))
    rows.append(("Clés configurées", len(client.chain) if client.key else 0))
    if target == "openai":
        rows += [
            ("Organisation", a.cfg.organization or "Celle de la clé"),
            ("Projet", a.cfg.project or "Celui de la clé"),
        ]
    if target == "vercel" and client.key:
        rows.append(("Portée", client.access().label))
    rows.append(("Modèle", a.s.model if target == a.client.provider else preferred_model(target, a.cfg)))
    a.ui.table(("Paramètre", "Valeur"), rows)


@command(
    "teams",
    GROUP,
    "Choisir les en-têtes organisation et projet OpenAI",
    "project",
    "[org-id [proj_id] | reset]",
    detail=DETAILS["teams"],
)
def teams(a, arg, key):
    a.openai_only()
    if not arg:
        return profile(a, "", key)
    a.idle()
    if arg == "reset":
        org, project = "", ""
    elif key == "project":
        org, project = a.cfg.organization, identifier(arg)
    else:
        parts = arg.split()
        if len(parts) > 2:
            raise Problem("Exemple  /teams org-XXX proj_YYY")
        org, project = identifier(parts[0]), identifier(parts[1]) if len(parts) > 1 else ""
    a.client.organization = a.cfg.organization = org
    a.client.project = a.cfg.project = project
    a.models_seen = []
    a.configure()
    return profile(a, "", key)


def model_line(name):
    x = model_info(name)
    return " · ".join(
        y
        for y in (
            x.get("name") or ENDPOINTS[x["api"]],
            "vision" if x.get("vision") else "",
            "1M"
            if name in DEEPSEEK or name in VERCEL
            else f"{x['window'] // 1000}k"
            if x.get("window")
            else "",
            "Persistent" if is_astra(name) else "outils" if x.get("tools") else "",
            "retiré" if x.get("retired") else "déprécié" if x.get("deprecated") else "",
        )
        if y
    )


def list_models(a, *, show=False, all_models=False, cache=False, query="", force=False):
    a.ui.busy("Catalogue " + a.client.name)
    try:
        cached = model_cache(
            a.store.home, a.client.key, a.client.organization, a.client.project, a.client.provider
        )
        recent = cached.is_file() and 0 <= time.time() - cached.stat().st_mtime < 900
        route = KeyRoute(a.client, a.ui)
        while True:
            try:
                ids, source = catalog(
                    route.current,
                    a.store.home,
                    refresh=(force or not (cache or recent))
                    if not route.index
                    else route.current.provider != "vercel",
                    all_models=all_models,
                    verify=bool(route.index and route.current.provider != "vercel"),
                )
                break
            except APIError as exc:
                if not route.advance(exc):
                    raise
    finally:
        a.ui.stop_busy()
    ids = sort_models(ids, a.s.model, a.cfg.recent_models)
    if a.client.key and (not all_models or a.client.provider == "vercel"):
        a.models_seen = ids
    if query:
        ids = [i for i in ids if query.casefold() in i.casefold() + " " + model_line(i).casefold()]
    if not ids:
        raise Problem("Aucun modèle correspondant.")
    rows = [(name, model_line(name)) for name in ids]
    if not a.ui.screen or show:
        a.ui.info(f"{len(ids)} modèles · {source}")
    if show or not a.ui.interactive:
        a.ui.table(("Modèle", "Usage"), rows, kind="models")
    else:
        title = "Modèles " + a.client.name + ("  ·  " + source if a.ui.screen else "")
        chosen = a.ui.pick(title, rows, selected=a.s.model)
        if chosen:
            return model(a, chosen, "model")


@command(
    "model",
    GROUP,
    "Choisir un modèle ou parcourir le catalogue de la clé",
    "models",
    "[identifiant [effort] | list | all | info | refresh | search texte]",
    detail=DETAILS["model"],
)
def model(a, arg, key):
    if arg in ("", "list", "all", "refresh", "cache") or arg.startswith("search "):
        return list_models(
            a,
            show=arg == "list",
            all_models=arg == "all",
            cache=arg == "cache",
            force=arg == "refresh",
            query=arg[7:].strip() if arg.startswith("search ") else "",
        )
    if arg == "info" or arg.startswith("info "):
        target = normalize(arg[5:], a.client.provider) if len(arg) > 5 else a.s.model
        a.ui.heading(target)
        a.ui.info(model_line(target))
        a.ui.info("Efforts · " + "  ".join(efforts(target, a.client)))
        if provider_for(target) == "vercel":
            a.ui.info("https://vercel.com/ai-gateway/models/" + target.replace("vercel/", "deepseek/"))
        if target in DEEPSEEK:
            a.ui.info("https://api-docs.deepseek.com/quick_start/pricing/")
        if target in MODELS or target in SNAPSHOTS:
            a.ui.info("https://developers.openai.com/api/docs/models/" + SNAPSHOTS.get(target, target))
        return
    a.idle()
    parts = arg.rsplit(maxsplit=1)
    variant = "auto"
    explicit = len(parts) == 2 and parts[-1] in (*EFFORTS, "persistent")
    if explicit:
        arg, variant = parts
    name = normalize(arg, a.client.provider)
    if model_info(name).get("retired"):
        a.ui.warn("Modèle retiré du catalogue actif. La clé risque de refuser cet identifiant.")
    if variant == "persistent" and not is_astra(name):
        raise Problem("Persistent nécessite gpt-6.3-astra.")
    if (
        a.client.provider != "vercel"
        and provider_for(name) == a.client.provider
        and a.models_seen
        and name not in a.models_seen
    ):
        a.ui.warn("Identifiant absent du dernier catalogue de ta clé. Tu peux tout de même l’essayer.")
    if is_astra(name) and variant != "persistent" and len(parts) == 2 and parts[-1] in efforts(name):
        a.s.persistent = False
    a.change_model(name, effort="auto" if variant == "persistent" else variant, fixed=explicit)
    suffix = "Persistent actif" if a.s.persistent or variant == "persistent" else f"effort {a.s.effort}"
    if a.s.continuous:
        suffix = "Continu actif"
    a.ui.ok(f"{a.s.model} · {model_line(a.s.model)} · {suffix}")
    if variant == "persistent":
        a.persistent()


@command(
    "effort",
    GROUP,
    "Régler l’effort du modèle",
    "variant",
    "[niveau]",
    detail=DETAILS["effort"],
)
def effort(a, arg, key):
    a.idle()
    client = a.model_client(a.s.model)
    options = efforts(a.s.model, client)
    if not arg:
        active = "continu" if a.s.continuous else "persistent" if a.s.persistent else a.s.effort
        if not a.ui.interactive or len(options) == 1:
            a.ui.info(f"{a.s.model} · effort {active} · niveaux disponibles · {'  '.join(options)}")
            return
        descriptions = {
            "auto": "Choix automatique",
            "none": "Sans raisonnement",
            "minimal": "Minimal",
            "low": "Faible",
            "medium": "Moyen",
            "high": "Élevé",
            "xhigh": "Très élevé",
            "max": "Maximum",
        }
        arg = a.ui.pick(f"Effort · {a.s.model}", [(v, descriptions[v]) for v in options], selected=active)
        if not arg:
            return
    arg = arg.lower()
    validate_effort(a.s.model, arg, client)
    a.s.persistent = False
    a.s.continuous = False
    a.s.effort = arg
    if a.s.model == a.cfg.model:
        a.cfg.effort = arg
        a.cfg.persistent = False
        a.cfg.continuous = False
        a.configure()
    a.saved()
    a.ui.ok("Effort · " + arg)


@command(
    "persistent",
    GROUP,
    "Activer le raisonnement Persistent natif d’Astra",
    "",
    "[on | off | status]",
    detail=DETAILS["persistent"],
)
def persistent(a, arg, key):
    if arg == "status":
        a.ui.info(
            ("Actif" if a.s.persistent else "Inactif")
            + " · "
            + (a.s.pending.get("deadline") or "aucune échéance en cours")
        )
    else:
        a.persistent(switch(arg, a.s.persistent))


@command(
    "fast",
    GROUP,
    "Activer le niveau de service Fast facturé par OpenAI",
    "",
    "[on | off]",
    detail=DETAILS["fast"],
)
def fast(a, arg, key):
    a.openai_only()
    a.idle()
    active = switch(arg, a.s.fast)
    if active and a.s.completion_window != "soonest":
        raise Problem(
            "Une fenêtre différée exige le tarif standard. /window soonest pour revenir au mode immédiat."
        )
    a.s.fast = active
    a.saved()
    a.ui.info(
        "Fast · supplément possible suivant le modèle et la clé."
        if a.s.fast
        else "Niveau du projet restauré."
    )


@command(
    "daybreak",
    GROUP,
    "Choisir le programme OpenAI autorisé pour le projet",
    "",
    "[blue | off | status]",
    detail=DETAILS["daybreak"],
)
def daybreak(a, arg, key):
    a.openai_only()
    a.idle()
    if arg in ("", "status"):
        a.ui.info(
            "Programme · "
            + (a.s.daybreak or "réglage du projet")
            + " · réservé aux projets approuvés par OpenAI."
        )
        return
    if arg not in ("on", "blue", "off", "standard"):
        raise Problem("Utilise /daybreak blue, standard ou off.")
    a.s.daybreak = {"off": "", "standard": "standard"}.get(arg, "daybreak_blue")
    a.saved()
    a.ui.ok("Programme · " + (a.s.daybreak or "réglage du projet"))


@command(
    "remote",
    GROUP,
    "Exécuter les tours Responses en arrière-plan chez OpenAI",
    "",
    "[on | off]",
    detail=DETAILS["remote"],
)
def remote(a, arg, key):
    a.openai_only()
    a.idle()
    if model_info(a.s.model)["api"] != "responses":
        raise Problem("Cette option nécessite un modèle Responses.")
    if a.s.continuous and switch(arg, a.s.remote):
        raise Problem("Désactive /continu avant /remote.")
    a.s.remote = switch(arg, a.s.remote)
    a.saved()
    a.ui.info(
        "Exécution distante avec stockage OpenAI. Ctrl+C détache le suivi."
        if a.s.remote
        else "Arrière-plan désactivé, sauf Persistent."
    )


def vercel_rows(a, *, last=False):
    if a.client.provider != "vercel":
        return []
    rows = []
    if not last and a.client.key:
        access = a.client.access(local=True)
        rows.append(("Portée", access.label if access else "À vérifier avec /doctor online"))
        if access and a.s.model not in access.ids:
            rows.append(("Sélection", "Modèle indisponible pour cette clé · utilise /models"))
    route = last_route(a.s)
    if route:
        rows.append(("Dernière réponse", route_summary(route)))
        if route["generation_id"]:
            rows.append(("Génération Vercel", route["generation_id"]))
    return rows


@command("status", GROUP, "Afficher le contexte et les réglages de la session", "")
def status(a, arg, key):
    s = a.s
    a.ui.heading(s.name)
    a.ui.table(
        ("Session", "Valeur"),
        [
            ("ID", s.short),
            ("Projet", short_path(s.cwd)),
            ("Git", a.branch or "hors dépôt"),
            ("Fournisseur", a.client.name),
            ("Clé", a.vault.source()),
            ("Clés configurées", len(a.client.chain) if a.client.key else 0),
            ("Dernière clé utilisée", s.last_key_id or "—"),
            ("Modèle sélectionné", s.model + " · " + model_line(s.model)),
            *vercel_rows(a),
            ("Agent", s.agent),
            ("Exécution distante", "oui" if s.remote else "non"),
            ("Synthèses OpenAI", "oui" if a.cfg.thinking else "non")
            if a.client.provider == "openai"
            else ("Efforts disponibles", " · ".join(efforts(s.model, a.client, local=True))),
            ("Autorisations", a.permission),
            ("Droits de l’agent", "écriture" if a.toolbox().can_write else "lecture seule"),
            (
                "Raisonnement",
                "Continu local · 24 h"
                if s.continuous or s.pending.get("continu")
                else "Persistent · 24 h"
                if s.persistent
                else s.effort,
            ),
            (
                "Service",
                "Vercel AI Gateway"
                if a.client.provider == "vercel"
                else "DeepSeek · tarif horaire"
                if a.client.provider == "deepseek"
                else "Fast"
                if s.fast
                else "Standard"
                if s.completion_window != "soonest" or a.cfg.optimization == "eco"
                else "défaut du projet",
            ),
            ("Profil de contexte", "Éco" if a.cfg.optimization == "eco" else "Équilibré"),
            ("Délai de réponse", "immédiat" if a.client.provider != "openai" else s.completion_window),
            ("Recherche web", "oui" if a.cfg.search else "non"),
            ("Tours", len(s.turns)),
            ("Tokens cumulés", s.usage_total()["input"] + s.usage_total()["output"]),
            ("Objectif", s.goal_status + " " + s.goal if s.goal else "aucun"),
            ("En attente", s.pending.get("rid") or s.pending.get("stage", "non")),
            ("Échéance", s.pending.get("deadline") or "—"),
            ("MCP", ", ".join(a.servers) or "aucun"),
            ("Contexte · dernière entrée", context_display(s).details()),
        ],
        kind="status",
    )


@command(
    "eco",
    GROUP,
    "Réduire le contexte et l’effort automatique sans changer de modèle",
    "",
    "[on | off | status]",
    detail=DETAILS["eco"],
)
def eco(a, arg, key):
    if arg not in ("status", "show"):
        a.idle()
        target = "eco" if switch(arg, a.cfg.optimization == "eco") else "balanced"
        a.cfg.pin("optimization")
        a.cfg.optimization = target
        a.configure()
    if a.cfg.optimization == "eco":
        a.ui.ok(
            "Éco activé · historique resserré, réponses courtes, effort automatique réduit si possible."
        )
        if a.s.fast:
            a.ui.warn("Fast est toujours actif. /fast off pour supprimer ce supplément.")
        if a.s.persistent:
            a.ui.info("Persistent conserve son délai natif. Aucun effort fixe imposé.")
    else:
        a.ui.ok("Profil équilibré · contexte optimisé et effort du modèle conservé.")


@command(
    "window",
    GROUP,
    "Choisir une fenêtre différée OpenAI pour les tâches compatibles",
    "",
    "[soonest | 2h | 8h]",
    detail=DETAILS["window"],
)
def window(a, arg, key):
    if arg:
        a.idle()
        if arg not in ("soonest", "2h", "8h"):
            raise Problem("Choisis soonest, 2h ou 8h.")
        if arg != "soonest" and (model_name(a.s.model) not in WINDOWS or a.s.fast or a.s.continuous):
            raise Problem("Mode différé indisponible sur ce modèle ou en Fast.")
        a.s.completion_window = arg
        a.saved()
    if a.s.completion_window != "soonest":
        a.ui.warn(
            f"Fenêtre {a.s.completion_window} · Standard en arrière-plan avec stockage OpenAI, délai indicatif. /window soonest pour annuler ce réglage."
        )
    else:
        a.ui.info("Exécution dès que possible.")


def price_summary(counters):
    count = counters.get("requests", 0)
    missing = counters.get("unpriced", 0)
    if not count or missing == count:
        return "indisponible"
    value = precise_dollars(counters["nanousd"])
    if missing:
        value += " (partiel)"
    return value


def key_usage(a, arg):
    active = a.client.usage_id
    totals, legacy = a.store.key_usage_index()
    selected = arg.removeprefix("key").strip() or active
    if active:
        totals.setdefault(active, {})
    # Une clé de secours jamais débitée existe déjà dans /keys list.
    # Ne pas contacter le fournisseur pour afficher son compteur à zéro.
    if arg == "keys" or (selected and selected not in totals):
        for name, vault in a.store.vaults.items():
            if arg != "keys" and not selected.startswith(name + "-"):
                continue
            try:
                configured = vault.keys()
                for token in configured:
                    totals.setdefault(usage_id(name, token), {})
            except (OSError, Problem, UnicodeError):
                a.ui.warn(f"Coffre {PROVIDERS[name]} inaccessible. Seul l’historique local est disponible.")
    if arg == "keys":
        rows = []
        for name, usage in sorted(totals.items()):
            rows.append(
                (
                    name + (" · active" if name == active else ""),
                    usage.get("requests", 0),
                    usage.get("input", 0) + usage.get("output", 0),
                    price_summary(usage),
                )
            )
        for provider, old in sorted(legacy.items()):
            rows.append(
                (provider + " · sans attribution", old["requests"], old["input"] + old["output"], "—")
            )
        if rows:
            a.ui.table(("Identifiant local", "Appels", "Tokens", "Coût USD"), rows, kind="usage_keys")
        else:
            a.ui.info("Aucune clé active ou utilisation enregistrée.")
        a.ui.info("Utilise /usage key suivi de l’identifiant local. Ne colle jamais de clé API.")
        return

    if not selected:
        raise Problem("Connecte un fournisseur ou sélectionne un identifiant dans /usage keys.")
    if selected not in totals:
        raise Problem("Identifiant local inconnu. Consulte /usage keys, sans saisir de clé API.")
    provider = selected.split("-", 1)[0]
    old = legacy.get(provider)
    u = totals.get(selected, {})
    rows = [
        ("Identifiant local", selected),
        ("Appels attribués", u.get("requests", 0)),
        ("Entrée", u.get("input", 0)),
        ("  dont cache lu", u.get("cached", 0)),
        ("Sortie", u.get("output", 0)),
        ("  dont raisonnement", u.get("reasoning", 0)),
        ("Total des tokens", u.get("input", 0) + u.get("output", 0)),
        ("Coût déclaré par Vercel" if provider == "vercel" else "Coût estimé", price_summary(u)),
    ]
    if not u.get("requests"):
        rows = [rows[0], ("Suivi local", "Aucun appel attribué à cette clé pour le moment")]
    if u.get("unpriced"):
        rows.append(("Appels sans coût connu", u["unpriced"]))
    if u.get("missing_usage"):
        rows.append(("Appels sans relevé de tokens", u["missing_usage"]))
    a.ui.table(("Clé · sessions locales conservées", "Mesure"), rows, kind="usage")
    if old:
        a.ui.info(
            f"Historique {PROVIDERS[provider]} non attribué · {old['requests']} appel(s), "
            f"{old['input']} en entrée et {old['output']} en sortie, soit {old['input'] + old['output']} tokens exclus du total par clé."
        )
    balance = None
    if provider == "vercel" and selected == active:
        try:
            credits = a.client.request("GET", "credits", timeout=12)
            balance = pass_balance(credits)
            if balance:
                a.ui.table(
                    ("Token Pass · équipe, cycle en cours", "USD"),
                    [
                        (label, precise_dollars(balance[k]))
                        for label, k in [
                            ("Consommé", "used"),
                            ("Restant", "remaining"),
                            ("Crédit initial", "granted"),
                        ]
                    ],
                    kind="token_pass",
                )
            elif credits.get("token_pass") is not None:
                a.ui.info("Solde Token Pass momentanément indisponible.")
        except Problem:
            a.ui.warn("Solde Vercel inaccessible. Seules les mesures locales sont affichées.")
    a.ui.emit("key_meter", key_id=selected, usage=u, unattributed=old, team_pass_nanousd=balance)


@command(
    "usage",
    GROUP,
    "Voir le coût indicatif, les tokens et les lectures et écritures du cache",
    "cost",
    "[last | all | project | key [identifiant] | keys]",
    detail=DETAILS["usage"],
)
def usage(a, arg, key):
    if arg in ("key", "keys") or arg.startswith("key "):
        return key_usage(a, arg)
    if arg not in ("", "last", "all", "project"):
        raise Problem("Choisis /usage, /usage last, /usage project, /usage all, /usage key ou /usage keys.")
    pending = 0
    if arg in ("all", "project"):
        records, pending = a.store.usage_index(a.s.root if arg == "project" else None)
        # Chaque sous-agent est un fil à part. Ne pas additionner aussi sa copie dans le parent.
        u = merged(
            {"input": 0, "output": 0, "requests": 0, "reasoning": 0, "cached": 0},
            records,
        )
        scope = "Projet" if arg == "project" else "Sessions locales"
    elif arg == "last":
        if not a.s.last_usage:
            a.ui.info("Aucune mesure détaillée pour le dernier appel.")
            return
        u = a.s.last_usage
        scope = "Dernier appel"
    else:
        u = a.s.usage_total()
        scope = "Session"
        pending = int(bool(a.s.pending))
    cost = u.get("nanousd", 0)
    missing = u.get("unpriced", 0)
    ordinary = max(0, u["input"] - u["cached"] - u.get("written_30", 0) - u.get("written_12", 0))
    rows = [
        ("Appels avec réponse", u["requests"]),
        ("Entrée totale", u["input"]),
        ("  ordinaire", ordinary),
        ("  cache lu", u["cached"]),
        ("  écritures 30 min", u.get("written_30", 0)),
        ("  écritures 12 h", u.get("written_12", 0)),
        ("Sortie totale", u["output"]),
        ("  dont raisonnement", u["reasoning"]),
        ("Total des tokens", u["input"] + u["output"]),
        ("Recherches web déclarées", u.get("web_calls", 0)),
        (
            (
                "Coût déclaré"
                if u.get("reported_prices") and u["reported_prices"] == u["requests"] - missing
                else "Coût estimé"
            )
            + (" partiel" if missing else ""),
            (precise_dollars(cost) if u.get("reported_prices") else dollars(cost))
            if u["requests"] > missing
            else "non disponible",
        ),
    ]
    if arg == "last":
        rows.extend(vercel_rows(a, last=True))
    if missing:
        rows.append(("Appels sans estimation", missing))
    if pending:
        rows.append(("Tours en attente, coût final inconnu", pending))
        if not arg and a.s.pending.get("stage") == "submitting":
            rows.append(("Dernier envoi", "réception non confirmée · aucun renvoi automatique"))
    if not arg:
        if a.s.child_usage:
            rows.append(
                (
                    "Tokens agents annexes",
                    u["input"] + u["output"] - a.s.usage["input"] - a.s.usage["output"],
                )
            )
        for unit, left in limits(a.s).items():
            rows.append(
                ("Avant pause", dollars(max(0, left)) if unit == "nanousd" else f"{max(0, left)} tokens")
            )
        stats = a.s.pending or a.s.savings
        if stats:
            rows.extend(
                [
                    ("Extraits réduits · tour", stats.get("reduced_results", 0)),
                    ("Doublons évités · tour", stats.get("duplicate_results", 0)),
                    ("Caractères retirés · tour", stats.get("chars_saved", 0)),
                    ("Compactions distantes · tour", stats.get("compactions", 0)),
                    ("Réductions locales · tour", stats.get("local_folds", 0)),
                ]
            )
        rows.extend(sorted(a.client.rates.items()))
    a.ui.table((scope, "Mesure"), rows, kind="usage")
    if a.ui.json:
        a.ui.emit(
            "meter",
            scope=scope,
            usage=u,
            pending=pending,
            estimate_usd=cost / 1_000_000_000 if u["requests"] > missing else None,
        )
    a.ui.info(f"Estimation locale au {PRICE_DATE} · barème texte, hors médias, options et taxes.")
    if a.client.provider == "vercel" or arg in ("project", "all"):
        a.ui.info("Vercel · tarifs variables, consulte le tableau de bord AI Gateway pour les coûts.")
    if a.client.provider == "deepseek" or arg in ("project", "all"):
        a.ui.info(
            "DeepSeek · heures UTC, hors exceptions des jours fériés chinois · https://platform.deepseek.com/usage"
        )
    if a.client.provider == "openai" or arg in ("project", "all"):
        a.ui.info("OpenAI · https://platform.openai.com/usage")


@command(
    "update",
    "Système",
    "Vérifier ou installer la dernière version depuis GitHub",
    "",
    "[status | check | now | on | off | main | stable]",
    detail=DETAILS["update"],
)
def update(a, arg, key):
    if arg in ("main", "stable"):
        a.updates.set_channel(arg)
        a.ui.ok(f"Source Linux · {arg} · /update check pour vérifier.")
        return
    if arg in ("on", "off"):
        a.cfg.auto_update = arg == "on"
        a.configure()
        a.updates.wake.set()
        if arg == "on" and not a.updates.root:
            a.ui.info(
                "La version installée active les mises à jour automatiques. La copie de développement reste indépendante."
            )
        if arg == "on" and os.getenv("ASCLII_NO_UPDATE") == "1":
            a.ui.warn("ASCLII_NO_UPDATE=1 désactive la vérification pour ce lancement.")
        arg = "status"
    if arg == "status":
        a.ui.table(("Mises à jour", "État"), a.updates.status(), kind="updates")
        return
    if arg not in ("", "check", "now"):
        raise Problem("Consulte /help update pour les options.")
    a.ui.busy(
        "GitHub · vérification de main"
        if a.updates.channel == "main"
        else "GitHub · vérification des versions stables"
    )
    try:
        message = a.updates.check(install=arg != "check")
    finally:
        a.ui.stop_busy()
    a.ui.ok(message)


def diagnostics(a):
    vercel_catalog = " · ".join(VERCEL)
    if a.client.provider == "vercel" and a.client.key:
        access = a.client.access(local=True)
        vercel_catalog = " · ".join(access.ids) if access else "À vérifier avec /doctor online"
    return [
        ("ASCLII", __version__),
        ("Python", platform.python_version()),
        ("Système", platform.system() + " " + platform.release()),
        ("Shell", shell_exe()),
        ("Git", shutil.which("git") or "absent"),
        (
            "Commande",
            sys.executable
            if getattr(sys, "frozen", False)
            else shutil.which("asclii.exe") or shutil.which("asclii") or "non installée dans le PATH",
        ),
        ("Données", str(a.store.home)),
        ("Fournisseur", a.client.name),
        ("Clé", a.vault.source()),
        (
            "Catalogue",
            vercel_catalog
            if a.client.provider == "vercel"
            else " · ".join(DEEPSEEK)
            if a.client.provider == "deepseek"
            else str(len(MODELS)) + " modèles + " + str(len(SNAPSHOTS)) + " versions · " + CATALOG["date"],
        ),
        ("API", a.client.root + "responses"),
        ("Sortie", sys.stdout.encoding or "inconnue"),
        (
            "Commandes",
            str(len(a.registry.commands))
            + " + "
            + str(len(a.registry.lookup) - len(a.registry.commands))
            + " alias",
        ),
    ]


@command(
    "doctor",
    "Système",
    "Vérifier l’installation ou tester l’accès au catalogue",
    "debug-config",
    "[online]",
    detail=DETAILS["doctor"],
)
def doctor(a, arg, key):
    if arg == "online":
        models = a.client.models()
    rows = diagnostics(a)
    if a.client.provider == "vercel" and a.client.key:
        access = a.client.access(local=True)
        rows.append(("Portée", access.label if access else "À vérifier avec /doctor online"))
    if key == "debug-config":
        rows += [
            ("Fichier", str(a.store.home / "config.json")),
            ("Variable de clé", "présente" if os.getenv(a.vault.env) else "absente"),
            ("Modèle enregistré", a.cfg.model),
            ("Modèle du tour", a.s.model),
        ]
    if arg == "online":
        rows.append(
            (
                "API en ligne",
                f"{len(models)} modèles · {a.s.model} " + ("visible" if a.s.model in models else "absent"),
            )
        )
    a.ui.table(("Diagnostic", "Résultat"), rows, kind="doctor")


@command(
    "feedback",
    "Système",
    "Créer un ZIP de diagnostic local, sans conversation ni clé",
    "",
    "[commentaire]",
    detail=DETAILS["feedback"],
)
def feedback(a, arg, key):
    path = a.ws.root / ("asclii-diagnostic-" + timestamp()[:19].replace(":", "-") + ".zip")
    with zipfile.ZipFile(path, "x", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr(
            "diagnostic.txt",
            "\n".join(
                f"{k}  {v}"
                for k, v in diagnostics(a)
                if k not in ("Shell", "Git", "Commande", "Données", "Clé")
            ),
        )
        if arg:
            z.writestr("commentaire.txt", a.ui.clean(arg))
    a.ui.ok(f"Archive locale · {path} · aucun envoi")


@command(
    "continu",
    GROUP,
    "Poursuivre et vérifier une tâche sur ce PC pendant 24 h au maximum",
    "",
    "[on | off | status | pause | renew | demande]",
    detail=DETAILS["continu"],
)
def continuous(a, arg, key):
    s = a.s
    cont.require(s.model)
    op = arg.lower()
    p = s.pending
    job = p.get("continu")
    if op == "status":
        a.ui.info(
            f"{s.model} · continu " + ("actif" if s.continuous else "désactivé pour les prochains tours")
        )
        if job:
            active = cont.running(a.store.home, job)
            a.ui.info(("En cours · " if active else "En pause · ") + cont.describe(p))
            if job.get("notice"):
                a.ui.warn(job["notice"])
            if not active and job.get("draft"):
                a.ui.info("Proposition non validée · " + job["draft"][:1400])
        elif s.turns and s.turns[-1].get("continu"):
            last = s.turns[-1]["continu"]
            a.ui.info(f"Dernier tour · {cont.phase_name(last)} · {last['reviews']} vérification(s)")
        return
    if op in ("pause", "renew"):
        if not job:
            raise Problem("Aucun tour continu en attente.")
        if op == "pause":
            if cont.running(a.store.home, job):
                cont.signal(a.store.home, job, "pause")
                a.ui.info("Pause demandée après l’étape en cours.")
            else:
                a.ui.info("Déjà en pause. /continue pour reprendre.")
            return
        with cont.lease(a.store.home, job):
            cont.renew(p)
            a.saved()
        a.ui.ok(f"Nouvelle échéance · {p['deadline']} · /continue pour reprendre.")
        return
    if op in ("", "on", "off", "toggle"):
        return a.continuous(switch(op, s.continuous))
    return a.ask(arg, continuous=True)
