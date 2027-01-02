from __future__ import annotations

from ..common import Problem, split_first, switch
from ..motion import OBJECTS, PHASES, object_id, phase_id
from ..palette import DEFAULT, available, current, fold, parse_choice, slug, store_choice
from ..permissions import MODES
from ..processes import keep_awake
from ..state import Settings
from ..ui import PETS
from . import command
from .verbs import DETAILS

GROUP = "Terminal"


@command(
    "permission",
    "Sécurité",
    "Choisir et enregistrer les autorisations du PC et du mobile",
    "",
    "[ask | auto | full | read | status]",
    detail=DETAILS["permission"],
)
def permission(a, arg, key):
    arg = arg.lower()
    if arg == "status" or (not arg and not a.ui.interactive):
        a.ui.info(f"Mode actuel · {a.permission} · {MODES[a.permission]}")
        a.ui.info(f"Prochains lancements · {a.cfg.permission}")
        if not arg:
            a.ui.table(("Mode", "Autorisations"), list(MODES.items()))
        return
    if not arg:
        arg = a.ui.pick("Autorisations · PC et mobile", list(MODES.items()), selected=a.permission)
        if not arg:
            return
    if arg not in MODES:
        raise Problem("Choisis ask, auto, full ou read.")
    if (
        arg == "full"
        and (a.permission != "full" or a.cfg.permission != "full")
        and not a.ui.confirm(
            "Activer full sur le PC et le téléphone, y compris après redémarrage ? "
            "Commandes shell, suppressions, outils externes et délégations payantes seront autorisés "
            "sans autre confirmation, avec les droits de ton compte, y compris hors projet."
        )
    ):
        a.ui.info("Mode inchangé · " + a.permission)
        return
    a.set_permission(arg)
    a.ui.ok(f"{arg} · {MODES[arg]} · enregistré sur le PC et le mobile")


@command("approve", "Sécurité", "Réessayer une action refusée après réexamen des arguments")
def approve(a, arg, key):
    a.idle()
    if not a.last_denied:
        raise Problem("Aucune action refusée en attente.")
    if a.permission == "read" or not a.toolbox().can_write:
        raise Problem("La lecture seule interdit cette action.")
    box, (name, args) = a.last_denied
    if not a.approve(f"Autoriser une seule fois {name} ?\n{args}"):
        return
    changes = []

    def commit(change):
        batch = change if isinstance(change, list) else [change]
        a.ws.apply(batch)
        changes.extend(batch)

    result = box.invoke(name, args, commit, force=True)
    a.last_denied = None
    a.s.turns.append(
        {
            "user": "/approve " + name,
            "assistant": result,
            "changes": changes,
            "steps": [name],
            "model": a.s.model,
            "agent": a.s.agent,
        }
    )
    a.s.undone.clear()
    a.saved()
    a.ui.tool_result(result)


def gallery(a, kind, *, tab=0, search=""):
    singleton = a.ui.screen is None
    if singleton and a.ui.interactive and not a.ui.plain:
        a.ui.begin_screen(a)
    try:
        if a.ui.screen:
            if kind == "demo":
                return a.ui.screen.prompt("demo")
            return a.ui.screen.gallery(kind, tab, search)
        if kind == "theme":
            palettes = available(a.cfg)
            if a.ui.interactive:
                name = a.ui.pick(
                    "Thèmes",
                    [(p.name, p.title + "  " + p.primary + "  " + p.secondary) for p in palettes.values()],
                    selected=a.cfg.theme,
                )
                return palettes.get(name)
            a.ui.table(
                ("Thème", "Groupe", "Principale", "Secondaire"),
                [(p.name, p.group, p.primary, p.secondary) for p in palettes.values()],
                kind="themes",
            )
            return None
        a.ui.table(("Objet", "Mouvement"), list(OBJECTS.items()), kind="animations")
        a.ui.info("Exemple  /animations réflexion saturne")
        return None
    finally:
        if singleton and a.ui.screen:
            a.ui.close_screen()


@command(
    "theme",
    GROUP,
    "Prévisualiser les couleurs et composer un duo",
    "themes",
    "[nom | #RRGGBB [#RRGGBB] | mix teinte1 teinte2 | save nom | delete nom | list | reset]",
    detail=DETAILS["theme"],
)
def theme(a, arg, key):
    op, tail = split_first(arg)
    if op in ("list", "all"):
        palettes = available(a.cfg)
        a.ui.table(
            ("Thème", "Groupe", "Principale", "Secondaire"),
            [(p.name, p.group, p.primary, p.secondary) for p in palettes.values()],
            kind="themes",
        )
        return
    if op in ("current", "status", "show"):
        p = current(a.cfg)
        a.ui.info(f"{p.name}   ·   principale {p.primary}   ·   secondaire {p.secondary}")
        return
    if op in ("delete", "remove", "supprimer"):
        name = slug(tail)
        if name not in a.cfg.palettes:
            raise Problem("Seules les palettes personnelles peuvent être supprimées.")
        del a.cfg.palettes[name]
        if a.cfg.theme == name:
            a.cfg.theme = DEFAULT
        a.configure()
        a.ui.ok("Palette retirée · " + name)
        return
    if not arg or (
        not tail
        and op
        in (
            "mix",
            "perso",
            "custom",
            "duo",
            "duos",
            "nuances",
            "primary",
            "secondary",
            "principale",
            "secondaire",
            "combo",
            "edit",
        )
    ):
        slot = (
            2
            if op in ("secondary", "secondaire")
            else 1
            if op in ("mix", "custom", "primary", "principale", "edit", "combo")
            else 0
        )
        search = op if op in ("duo", "duos", "nuances", "perso") else ""
        palette = gallery(a, "theme", tab=slot, search=search)
        if not palette:
            return
    else:
        palette = parse_choice(arg, a.cfg)
    store_choice(a.cfg, palette)
    a.configure()
    a.ui.ok(f"Thème · {palette.name}   {palette.primary}  +  {palette.secondary}")


@command("veille", GROUP, "Voir le lys en pleine floraison et ses métamorphoses", "")
def screensaver(a, arg, key):
    if arg:
        raise Problem("Tape /veille sans argument pour lancer l’aperçu.")
    if not a.ui.interactive or a.ui.plain:
        a.ui.info(
            "Veille après 10 minutes sans activité · aperçu dans le terminal interactif avec /veille."
        )
        return
    if a.jobs.active() or a.s.pending.get("stage") == "poll":
        raise Problem("La veille attend la fin du travail en cours.")
    if not a.ui.screen:
        a.ui.begin_screen(a)
    if not a.ui.screen:
        raise Problem("Cette animation nécessite le terminal interactif.")
    a.ui.screen.preview = True
    if not a.in_loop:
        return a.loop()


@command(
    "animations",
    GROUP,
    "Choisir les objets animés et leur vitesse",
    "demo",
    "[demo | veille | normal | calme | rapide | reset | accueil, réflexion, réponse ou outils puis objet]",
    detail=DETAILS["animations"],
)
def animation(a, arg, key):
    op, tail = split_first(arg)
    op = fold(op)
    if op in ("veille", "idle", "screensaver"):
        return screensaver(a, tail, key)
    if op in ("demo", "preview", "apercu") or key == "demo":
        return gallery(a, "demo")
    if op in ("calme", "normal", "rapide", "on", "lent", "slow", "fast", "reset"):
        a.cfg.motion = {
            "on": "normal",
            "slow": "calme",
            "lent": "calme",
            "fast": "rapide",
            "reset": "normal",
        }.get(op, op)
        if op == "reset":
            a.cfg.motifs.clear()
        a.configure()
        a.ui.ok("Animations · " + a.cfg.motion)
        return
    if op in ("list", "status", "current"):
        a.ui.table(("Phase", "Objet"), [(v, a.cfg.motifs.get(k, "auto")) for k, v in PHASES.items()])
        a.ui.info("Vitesse · " + a.cfg.motion)
        a.ui.table(("Objet", "Mouvement"), list(OBJECTS.items()), kind="animations")
        return
    phase = phase_id(op) if op else "home"
    if not tail:
        result = gallery(a, "motion", tab=list(PHASES).index(phase))
        if not result:
            return
        phase, name = result
    else:
        name = object_id(tail)
    if name == "auto":
        a.cfg.motifs.pop(phase, None)
    else:
        a.cfg.motifs[phase] = name
    a.configure()
    a.ui.ok(PHASES[phase] + " · " + name)


@command(
    "pet", GROUP, "Choisir la mascotte ASCII", "", "[lynx | owl | bot | fox | off]", detail=DETAILS["pet"]
)
def pet(a, arg, key):
    if not arg:
        arg = a.ui.pick(
            "Mascottes", [(k, v[1] if v else "Masquer") for k, v in PETS.items()], selected=a.cfg.pet
        )
        if not arg:
            return
    if arg not in PETS:
        raise Problem("Mascottes · " + ", ".join(PETS))
    a.cfg.pet = arg
    a.configure()
    if PETS[arg]:
        a.ui.ok("\n  " + "\n  ".join(PETS[arg]))
    else:
        a.ui.ok("Mascotte masquée.")


@command(
    "tui", GROUP, "Changer l’affichage du terminal", "", "[rich | ascii | plain]", detail=DETAILS["tui"]
)
def tui(a, arg, key):
    if not arg:
        arg = a.ui.pick(
            "Affichage",
            [
                ("rich", "Couleurs, Unicode et Markdown"),
                ("ascii", "Animations en caractères ASCII"),
                ("plain", "Affichage simple"),
            ],
            selected=a.cfg.tui,
        )
        if not arg:
            return
    if arg not in ("rich", "plain", "ascii"):
        raise Problem("Choisis rich, ascii ou plain.")
    a.cfg.tui = arg
    if arg == "plain":
        a.ui.close_screen()
    a.configure()
    if a.in_loop:
        a.ui.begin_screen(a)
    a.ui.banner(a.s, bool(a.client.key), a.branch)


@command("vim", GROUP, "Basculer entre l’édition Vim et Emacs", "", "[on | off]", detail=DETAILS["vim"])
@command(
    "timestamps", GROUP, "Afficher l’heure des événements", "", "[on | off]", detail=DETAILS["timestamps"]
)
@command("raw", GROUP, "Afficher la réponse Markdown brute", "", "[on | off]", detail=DETAILS["raw"])
@command(
    "privacy",
    GROUP,
    "Masquer e-mails, IP et profils Windows à l’écran",
    "",
    "[on | off]",
    detail=DETAILS["privacy"],
)
def toggle(a, arg, key):
    name = a.registry.canonical(key)
    enabled = switch(arg, getattr(a.cfg, name))
    setattr(a.cfg, name, enabled)
    a.configure()
    if name == "privacy" and a.ui.screen:
        a.ui.screen.sync_session()
    a.ui.ok(f"{name} · " + ("activé" if enabled else "désactivé"))


@command(
    "statusline",
    GROUP,
    "Configurer les champs de la ligne d’état",
    "",
    "[agent model mode permissions context tokens cwd branch id | off | reset]",
    detail=DETAILS["statusline"],
)
def statusline(a, arg, key):
    fields = "agent model mode permissions context tokens cwd branch id"
    if not arg:
        a.ui.info("Affichés · " + a.cfg.statusline + "\nDisponibles · " + fields)
        if not a.ui.interactive:
            return
        arg = a.ui.ask("Champs", default=a.cfg.statusline)
        if not arg:
            return
    if arg == "reset":
        arg = Settings().statusline
    if arg != "off" and not set(arg.split()) <= set(fields.split()):
        raise Problem("Champs possibles · " + fields)
    a.cfg.statusline = arg
    a.configure()
    a.ui.ok("Ligne d’état · " + arg)


@command(
    "title",
    GROUP,
    "Définir le titre de la fenêtre du terminal",
    "",
    "[texte avec {project} {agent} {model} | off | reset]",
    detail=DETAILS["title"],
)
def title(a, arg, key):
    if not arg:
        a.ui.info(a.cfg.title)
        return
    if arg == "reset":
        arg = Settings().title
    a.cfg.title = a.ui.clean(arg)[:100]
    a.configure()
    a.ui.ok("Titre · " + a.cfg.title)


@command(
    "keymap",
    GROUP,
    "Afficher ou modifier les raccourcis clavier",
    "",
    "[commande c-touche | reset]",
    detail=DETAILS["keymap"],
)
def keymap(a, arg, key):
    if not arg:
        a.ui.table(
            ("Commande", "Raccourci"),
            [("/" + cmd, stroke) for cmd, stroke in a.cfg.keymap.items()]
            + [
                ("Changer de mode", "↑ / ↓"),
                ("Historique de saisie", "Ctrl+↑ / Ctrl+↓"),
                ("Compléter", "Tab"),
                ("Nouvelle ligne", "Alt+Entrée"),
                ("Copier la sélection", "Ctrl+Shift+C"),
                ("Interrompre", "Ctrl+C sans sélection"),
                ("Quitter", "Ctrl+D sur ligne vide"),
            ],
        )
        return
    if arg == "reset":
        a.cfg.keymap = Settings().keymap
    else:
        cmd, stroke = split_first(arg)
        cmd = cmd.lstrip("/")
        if cmd not in a.cfg.keymap or stroke not in (
            "c-b",
            "c-e",
            "c-f",
            "c-g",
            "c-h",
            "c-j",
            "c-k",
            "c-n",
            "c-o",
            "c-p",
            "c-r",
            "c-t",
            "c-u",
            "c-y",
            "f2",
            "f3",
            "f4",
            "f5",
            "f6",
            "f7",
            "f8",
            "f9",
            "f10",
            "f11",
            "f12",
        ):
            raise Problem(
                "Choisis une commande de /keymap et une touche libre, par exemple /keymap model f2."
            )
        if stroke in a.cfg.keymap.values() and a.cfg.keymap[cmd] != stroke:
            raise Problem("Raccourci déjà attribué.")
        a.cfg.keymap[cmd] = stroke
    a.configure()
    a.ui.ok("Raccourcis enregistrés.")


@command(
    "config",
    GROUP,
    "Consulter ou modifier la configuration utilisateur",
    "",
    "[propriété valeur]",
    detail=DETAILS["config"],
)
def config(a, arg, key):
    name, value = split_first(arg)
    name = name.replace("-", "_")
    limits = {
        "max_steps": (0, 1000),
        "shell_timeout": (5, 3600),
        "context_chars": (4000, 2000000),
        "max_output_tokens": (0, 128000),
    }
    allowed = [
        "model",
        "effort",
        "theme",
        "pet",
        "tui",
        "title",
        "statusline",
        "vim",
        "privacy",
        "reasoning_summary",
        "raw",
        "timestamps",
        "caffeinate",
        "search",
    ]

    def read(field):
        if field == "reasoning_summary":
            return a.cfg.thinking
        if field in ("model", "effort"):
            return getattr(a.s, field)
        return getattr(a.cfg, field)

    if not name:
        a.ui.table(("Réglage", "Valeur"), [(k, str(read(k))) for k in [*allowed, *limits]])
        a.ui.info(str(a.store.home / "config.json"))
        return
    if name in allowed:
        if not value:
            return a.ui.info(f"{name} · {read(name)}")
        if name in ("reasoning_summary", "caffeinate"):
            enabled = switch(value, read(name))
            if name == "reasoning_summary":
                a.openai_only()
                a.cfg.thinking = enabled
            else:
                keep_awake(enabled)
                keep_awake(False)
                a.cfg.caffeinate = enabled
            a.configure()
            a.ui.ok(f"{name} · " + ("activé" if enabled else "désactivé"))
            return
        return a.registry.execute(a, "/" + ("web" if name == "search" else name) + " " + value)
    if name not in limits:
        raise Problem("Réglage inconnu. Consulte /config.")
    low, high = limits[name]
    if not value:
        return a.ui.info(str(getattr(a.cfg, name)))
    if not value.isdigit() or not low <= int(value) <= high:
        raise Problem(f"Choisis un entier entre {low} et {high}.")
    if name == "max_output_tokens" and 0 < int(value) < 256:
        raise Problem("Choisis un plafond de 256 à 128000 tokens, ou 0 pour le désactiver.")
    a.cfg.pin(name)
    setattr(a.cfg, name, int(value))
    a.configure()
    a.ui.ok(f"{name} · {value}")


@command(
    "warnings",
    "Système",
    "Voir les derniers avertissements de ce terminal",
    "",
    "[clear]",
    detail=DETAILS["warnings"],
)
def warnings(a, arg, key):
    if arg == "clear":
        a.ui.warning_log.clear()
    a.ui.info("\n".join(a.ui.warning_log) or "Aucun avertissement.")


@command("reload", "Système", "Relire la configuration, les agents, commandes et compétences")
def reload_settings(a, arg, key):
    a.idle()
    a.cfg = Settings.load(a.store.home)
    a.store.config = a.ui.cfg = a.cfg
    a.refresh_permission()
    a.client.organization = a.cfg.organization
    a.client.project = a.cfg.project
    a.ui.refresh()
    a.switch_session(a.s)
    a.ui.ok("Configuration et extensions rechargées.")
