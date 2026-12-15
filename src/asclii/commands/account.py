from __future__ import annotations

import os
import platform
import shutil
import sys
import time
import zipfile

from .. import __version__
from ..common import Problem, identifier, short_path, switch, timestamp
from ..meter import PRICE_DATE, WINDOWS, dollars, limits, merged, model_name
from ..models import (
    CATALOG,
    ENDPOINTS,
    MODELS,
    SNAPSHOTS,
    catalog,
    efforts,
    is_astra,
    model_cache,
    model_info,
    normalize,
    sort_models,
    validate_effort,
)
from ..processes import shell_exe
from ..provider import APIError, OpenAI
from . import command

GROUP = "OpenAI"


@command(
    "connect",
    GROUP,
    "Saisir et vérifier la clé OpenAI en saisie masquée",
    "login auth key",
    "[openai | session | status | --stdin]",
)
def connect(a, arg, key):
    if arg == "status":
        return profile(a, "", "profile")
    if arg not in ("", "openai", "session", "--stdin"):
        raise Problem("Ne colle pas la clé après la commande. Lance /connect puis attends le champ masqué.")
    temporary = arg == "session" or os.name != "nt"
    if arg == "--stdin":
        if sys.stdin.isatty():
            raise Problem("Utilise /connect pour une saisie masquée.")
        token = sys.stdin.readline().strip()
    else:
        detail = (
            "Cette session seulement."
            if temporary
            else "Enregistrement chiffré par Windows. /connect session pour une connexion temporaire."
        )
        address = "https://platform.openai.com/api-keys"
        if a.ui.screen:
            token = a.ui.ask(f"OpenAI  ·  {address}\n{detail}", secret=True)
        else:
            a.ui.heading("OpenAI · connexion")
            a.ui.info("Crée ta clé sur " + address)
            a.ui.info(detail)
            token = a.ui.ask("Clé API", secret=True)
    if not token:
        return
    if len(token) < 12 or any(c.isspace() for c in token):
        raise Problem("Clé trop courte ou contenant des espaces.")
    trial = OpenAI(token, a.cfg.organization, a.cfg.project, transport=a.client.transport)
    a.ui.busy("Validation de la clé auprès d’OpenAI")
    try:
        try:
            models, _ = catalog(trial, a.store.home, verify=True)
        except APIError as ex:
            if ex.status != 403:
                raise
            a.ui.stop_busy()
            if not a.ui.confirm(
                "Lecture du catalogue refusée. Conserver cette clé restreinte sans la valider ?"
            ):
                raise
            models = []
        a.store.vault.save(token, temporary)
        a.client.key = token
        a.models_seen = sort_models(models, a.s.model, a.cfg.recent_models)
        a.ui.secret = token
    finally:
        trial.close()
        a.ui.stop_busy()
    a.ui.ok(
        f"OpenAI connecté · {len(models)} modèles visibles"
        if models
        else "Clé restreinte enregistrée sans vérification."
    )
    if models and a.s.model not in models:
        a.ui.warn(
            f"{a.s.model} ne figure pas dans le catalogue de cette clé. Choisis un modèle avec /models."
        )
    if os.getenv("OPENAI_API_KEY"):
        a.ui.info("Au prochain lancement, OPENAI_API_KEY aura la priorité.")


@command("logout", GROUP, "Oublier la clé du coffre local", "disconnect")
def logout(a, arg, key):
    if arg:
        raise Problem("Utilise /logout sans argument.")
    a.store.vault.forget()
    a.client.key = ""
    a.models_seen = []
    a.ui.secret = ""
    a.disconnect_servers()
    a.ui.ok("Clé locale supprimée. Les sessions restent disponibles.")
    if os.getenv("OPENAI_API_KEY"):
        a.ui.warn("OPENAI_API_KEY reste définie dans le terminal parent.")


@command("provider", GROUP, "Afficher ou sélectionner le fournisseur", "providers", "[openai]")
def provider(a, arg, key):
    if arg.lower() not in ("", "openai"):
        raise Problem("Fournisseur disponible · OpenAI")
    a.ui.ok("OpenAI · api.openai.com/v1 · /connect pour t’identifier")


@command("profile", GROUP, "Voir la connexion, l’organisation et le projet", "me whoami account")
def profile(a, arg, key):
    a.ui.table(
        ("Paramètre", "Valeur"),
        [
            ("Fournisseur", "OpenAI"),
            ("Clé", a.store.vault.source()),
            ("Organisation", a.client.organization or "Celle de la clé"),
            ("Projet", a.client.project or "Celui de la clé"),
            ("Modèle", a.s.model),
        ],
    )
    return None


@command(
    "teams",
    GROUP,
    "Choisir les en-têtes organisation et projet OpenAI",
    "team org orgs project",
    "[org-id [proj_id] | reset]",
)
def teams(a, arg, key):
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
            ENDPOINTS[x["api"]],
            f"{x['window'] // 1000}k" if x.get("window") else "",
            "Persistent" if is_astra(name) else "outils" if x.get("tools") else "",
            "retiré" if x.get("retired") else "déprécié" if x.get("deprecated") else "",
        )
        if y
    )


def list_models(a, *, show=False, all_models=False, cache=False, query="", force=False):
    a.ui.busy("Catalogue OpenAI")
    try:
        cached = model_cache(a.store.home, a.client.key, a.client.organization, a.client.project)
        recent = cached.is_file() and 0 <= time.time() - cached.stat().st_mtime < 900
        ids, source = catalog(
            a.client, a.store.home, refresh=force or not (cache or recent), all_models=all_models
        )
    finally:
        a.ui.stop_busy()
    ids = sort_models(ids, a.s.model, a.cfg.recent_models)
    if a.client.key and not all_models:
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
        title = "Modèles OpenAI" + ("  ·  " + source if a.ui.screen else "")
        chosen = a.ui.pick(title, rows, selected=a.s.model)
        if chosen:
            return model(a, chosen, "model")


@command(
    "model",
    GROUP,
    "Choisir un modèle ou parcourir le catalogue de la clé",
    "models",
    "[identifiant [effort] | list | all | info | refresh | search texte]",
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
        target = normalize(arg[5:]) if len(arg) > 5 else a.s.model
        a.ui.heading(target)
        a.ui.info(model_line(target))
        a.ui.info("Efforts · " + "  ".join(efforts(target)))
        if target in MODELS or target in SNAPSHOTS:
            a.ui.info("https://developers.openai.com/api/docs/models/" + SNAPSHOTS.get(target, target))
        return
    a.idle()
    parts = arg.rsplit(maxsplit=1)
    variant = "auto"
    if len(parts) == 2 and parts[-1] in (
        "none",
        "minimal",
        "low",
        "medium",
        "high",
        "xhigh",
        "max",
        "auto",
        "persistent",
    ):
        arg, variant = parts
    name = normalize(arg)
    if model_info(name).get("retired"):
        a.ui.warn("Modèle retiré du catalogue actif. La clé risque de refuser cet identifiant.")
    if variant == "persistent" and not is_astra(name):
        raise Problem("Persistent nécessite gpt-6.3-astra.")
    if a.models_seen and name not in a.models_seen:
        a.ui.warn("Identifiant absent du dernier catalogue de ta clé. Tu peux tout de même l’essayer.")
    if is_astra(name) and variant != "persistent" and len(parts) == 2 and parts[-1] in efforts(name):
        a.s.persistent = False
    a.change_model(name, effort="auto" if variant == "persistent" else variant)
    suffix = "Persistent actif" if a.s.persistent or variant == "persistent" else f"effort {a.s.effort}"
    a.ui.ok(f"{a.s.model} · {model_line(a.s.model)} · {suffix}")
    if variant == "persistent":
        a.persistent()


@command(
    "effort",
    GROUP,
    "Régler l’effort du modèle",
    "reasoning variant variants think",
    "[auto | none | minimal | low | medium | high | xhigh | max | persistent]",
)
def effort(a, arg, key):
    a.idle()
    options = list(efforts(a.s.model))
    if is_astra(a.s.model):
        options.append("persistent")
    if not arg:
        arg = a.ui.pick(
            "Effort de raisonnement",
            [
                (
                    v,
                    {"auto": "Réglage du modèle", "persistent": "24 h · facturation variable"}.get(
                        v, "Effort fixe"
                    ),
                )
                for v in options
            ],
            selected="persistent" if a.s.persistent else a.s.effort,
        )
        if not arg:
            return
    if arg == "persistent":
        return a.persistent()
    validate_effort(a.s.model, arg)
    a.s.persistent = False
    a.s.effort = arg
    if a.s.model == a.cfg.model:
        a.cfg.effort = arg
        a.configure()
    a.saved()
    a.ui.ok("Effort · " + arg)


@command(
    "persistent",
    GROUP,
    "Activer le raisonnement Persistent natif d’Astra",
    "persist",
    "[on | off | status]",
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


@command("fast", GROUP, "Activer le niveau de service Fast facturé par OpenAI", "", "[on | off]")
def fast(a, arg, key):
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
    "daybreak", GROUP, "Choisir le programme OpenAI autorisé pour le projet", "", "[blue | off | status]"
)
def daybreak(a, arg, key):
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


@command("remote", GROUP, "Exécuter les tours Responses en arrière-plan chez OpenAI", "", "[on | off]")
def remote(a, arg, key):
    a.idle()
    if model_info(a.s.model)["api"] != "responses":
        raise Problem("Cette option nécessite un modèle Responses.")
    a.s.remote = switch(arg, a.s.remote)
    a.saved()
    a.ui.info(
        "Exécution distante avec stockage OpenAI. Ctrl+C détache le suivi."
        if a.s.remote
        else "Arrière-plan désactivé, sauf Persistent."
    )


@command("status", GROUP, "Afficher le contexte et les réglages de la session", "info")
def status(a, arg, key):
    s = a.s
    a.ui.heading(s.name)
    a.ui.table(
        ("Session", "Valeur"),
        [
            ("ID", s.short),
            ("Projet", short_path(s.cwd)),
            ("Git", a.branch or "hors dépôt"),
            ("Clé", a.store.vault.source()),
            ("Modèle", s.model + " · " + model_line(s.model)),
            ("Agent", s.agent),
            ("Autorisations", a.permission if a.toolbox().can_write else "lecture seule"),
            ("Raisonnement", "Persistent · 24 h" if s.persistent else s.effort),
            (
                "Service",
                "Fast"
                if s.fast
                else "Standard"
                if s.completion_window != "soonest" or a.cfg.optimization == "eco"
                else "défaut du projet",
            ),
            ("Contexte", "Éco" if a.cfg.optimization == "eco" else "Équilibré"),
            ("Fenêtre", s.completion_window),
            ("Recherche web", "oui" if a.cfg.search else "non"),
            ("Tours", len(s.turns)),
            ("Tokens", s.usage_total()["input"] + s.usage_total()["output"]),
            ("Objectif", s.goal_status + " " + s.goal if s.goal else "aucun"),
            ("En attente", s.pending.get("rid") or s.pending.get("stage", "non")),
            ("Échéance", s.pending.get("deadline") or "—"),
            ("MCP", ", ".join(a.servers) or "aucun"),
        ],
        kind="status",
    )


@command(
    "eco",
    GROUP,
    "Réduire le contexte et l’effort automatique sans changer de modèle",
    "economy",
    "[on | off | status]",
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
    "delai",
    "[soonest | 2h | 8h]",
)
def window(a, arg, key):
    if arg:
        a.idle()
        if arg not in ("soonest", "2h", "8h"):
            raise Problem("Choisis soonest, 2h ou 8h.")
        if arg != "soonest" and (model_name(a.s.model) not in WINDOWS or a.s.fast):
            raise Problem("Mode différé indisponible sur ce modèle ou en Fast.")
        a.s.completion_window = arg
        a.saved()
    if a.s.completion_window != "soonest":
        a.ui.warn(
            f"Fenêtre {a.s.completion_window} · Standard en arrière-plan avec stockage OpenAI, délai indicatif. /window soonest pour annuler ce réglage."
        )
    else:
        a.ui.info("Exécution dès que possible.")


@command(
    "usage",
    GROUP,
    "Voir le coût indicatif, les tokens et les lectures et écritures du cache",
    "cost stats tokens limits",
    "[last | all | project]",
)
def usage(a, arg, key):
    if arg not in ("", "last", "all", "project"):
        raise Problem("Choisis /usage, /usage last, /usage project ou /usage all.")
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
            "Coût estimé" + (" partiel" if missing else ""),
            dollars(cost) if u["requests"] > missing else "non disponible",
        ),
    ]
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
                    ("Compactions OpenAI · tour", stats.get("compactions", 0)),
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
    a.ui.info(
        f"Estimation locale au {PRICE_DATE} · barème texte, hors médias, options et taxes. Facturation · https://platform.openai.com/usage"
    )


def diagnostics(a):
    return [
        ("ASCLII", __version__),
        ("Python", platform.python_version()),
        ("Système", platform.system() + " " + platform.release()),
        ("PowerShell", shell_exe()),
        ("Git", shutil.which("git") or "absent"),
        (
            "Commande",
            sys.executable
            if getattr(sys, "frozen", False)
            else shutil.which("asclii.exe") or shutil.which("asclii") or "non installée dans le PATH",
        ),
        ("Données", str(a.store.home)),
        ("Clé", a.store.vault.source()),
        (
            "Catalogue",
            str(len(MODELS)) + " modèles + " + str(len(SNAPSHOTS)) + " versions · " + CATALOG["date"],
        ),
        ("Fournisseur", "OpenAI Responses"),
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
    "about version debug-config",
    "[online]",
)
def doctor(a, arg, key):
    rows = diagnostics(a)
    if key == "debug-config":
        rows += [
            ("Fichier", str(a.store.home / "config.json")),
            ("Variable de clé", "présente" if os.getenv("OPENAI_API_KEY") else "absente"),
            ("Modèle enregistré", a.cfg.model),
            ("Modèle du tour", a.s.model),
        ]
    if arg == "online":
        models = a.client.models()
        rows.append(
            (
                "API en ligne",
                f"{len(models)} modèles · {a.s.model} " + ("visible" if a.s.model in models else "absent"),
            )
        )
    a.ui.table(("Diagnostic", "Résultat"), rows, kind="doctor")


@command(
    "feedback", "Système", "Créer un ZIP de diagnostic local, sans conversation ni clé", "", "[commentaire]"
)
def feedback(a, arg, key):
    path = a.ws.root / ("asclii-diagnostic-" + timestamp()[:19].replace(":", "-") + ".zip")
    with zipfile.ZipFile(path, "x", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr(
            "diagnostic.txt",
            "\n".join(
                f"{k}  {v}"
                for k, v in diagnostics(a)
                if k not in ("PowerShell", "Git", "Commande", "Données", "Clé")
            ),
        )
        if arg:
            z.writestr("commentaire.txt", a.ui.clean(arg))
    a.ui.ok(f"Archive locale · {path} · aucun envoi")
