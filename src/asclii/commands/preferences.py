from __future__ import annotations

from ..common import Problem, split_first, switch
from ..motion import OBJECTS, PHASES, object_id, phase_id
from ..palette import DEFAULT, available, current, fold, parse_choice, slug, store_choice
from ..processes import keep_awake
from ..state import Settings
from ..ui import PETS
from . import command

GROUP = "Terminal"
MODES = {
    "ask": "Confirmer chaque édition et chaque commande système",
    "read": "Lecture seule, sans PowerShell ni MCP pour l’agent",
    "auto": "Éditions structurées autorisées, PowerShell sur confirmation",
    "full": "Éditions et PowerShell avec tes droits Windows, sans confirmation",
}


@command(
    "permissions",
    "Sécurité",
    "Régler les autorisations du terminal actuel",
    "approvals permission",
    "[ask | read | auto | full]",
)
def permissions(a, arg, key):
    if not arg:
        arg = a.ui.pick("Autorisations", list(MODES.items()), selected=a.permission)
        if not arg:
            return
    arg = {"read-only": "read", "workspace-write": "auto", "default": "ask", "full-access": "full"}.get(
        arg, arg
    )
    if arg not in MODES:
        raise Problem("Valeurs · ask, read, auto ou full.")
    if (
        arg == "full"
        and a.permission != "full"
        and not a.ui.confirm(
            "Autoriser l’agent à exécuter des commandes sans confirmation, y compris hors projet, avec tes droits Windows pour ce terminal ?"
        )
    ):
        return
    a.permission = arg
    a.ui.ok(f"{arg} · {MODES[arg]}")


@command(
    "auto-approve",
    "Sécurité",
    "Activer ou couper les approbations automatiques du terminal",
    "autoapprove approve-all approveall",
    "[on | off]",
)
def auto_approve(a, arg, key):
    return permissions(a, "full" if switch(arg, a.permission == "full") else "ask", key)


@command(
    "sandbox", "Sécurité", "Restreindre les outils de l’agent à la lecture structurée", "", "[on | off]"
)
def sandbox(a, arg, key):
    on = switch(arg, a.permission == "read")
    permissions(a, "read" if on else "ask", key)
    a.ui.info("Restriction ASCLII au niveau des outils. Le terminal n’est pas une machine virtuelle.")


@command(
    "setup-default-sandbox",
    "Sécurité",
    "Démarrer les prochains terminaux en lecture seule",
    "",
    "[on | off]",
)
def setup(a, arg, key):
    on = switch(arg or "on", a.cfg.read_only)
    a.cfg.read_only = on
    a.configure()
    sandbox(a, "on" if on else "off", key)
    a.ui.info("Préférence enregistrée pour les prochains lancements.")


@command("approve", "Sécurité", "Réessayer une action refusée après réexamen des arguments")
def approve(a, arg, key):
    a.idle()
    if not a.last_denied:
        raise Problem("Aucune action refusée en attente.")
    if a.permission == "read" or not a.toolbox().can_write:
        raise Problem("La lecture seule interdit cette action.")
    box, (name, args) = a.last_denied
    if not a.ui.confirm(f"Autoriser une seule fois {name} ?\n{args}"):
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
    "themes color colors",
    "[nom | #RRGGBB [#RRGGBB] | mix teinte1 teinte2 | save nom | delete nom | list | reset]",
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


@command("veille", GROUP, "Voir le lys en pleine floraison et ses métamorphoses", "idle screensaver")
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
    "animation motion objets demo",
    "[demo | veille | normal | calme | rapide | reset | accueil, réflexion, réponse ou outils puis objet]",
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


@command("pet", GROUP, "Choisir la mascotte ASCII", "pets", "[lynx | owl | bot | fox | off]")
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


@command("tui", GROUP, "Changer l’affichage du terminal", "", "[rich | ascii | plain]")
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


@command("vim", GROUP, "Basculer entre l’édition Vim et Emacs", "", "[on | off]")
@command("timestamps", GROUP, "Afficher l’heure des événements", "toggle-timestamps", "[on | off]")
@command("raw", GROUP, "Afficher la réponse Markdown brute", "", "[on | off]")
@command("privacy", GROUP, "Masquer e-mails, IP et profils Windows à l’écran", "", "[on | off]")
@command(
    "thinking",
    "Fournisseurs",
    "Régler la réflexion DeepSeek ou les synthèses de raisonnement OpenAI",
    "toggle-thinking",
    "[on | off | effort]",
)
@command("caffeinate", GROUP, "Garder Windows éveillé pendant un tour", "caffenate awake", "[on | off]")
def toggle(a, arg, key):
    name = a.registry.canonical(key)
    if name == "thinking" and arg and arg not in ("on", "off", "toggle"):
        return a.registry.execute(a, "/effort " + arg)
    if name == "thinking" and a.client.provider == "deepseek":
        active = switch(arg, a.s.effort != "none")
        return a.registry.execute(a, "/effort " + ("auto" if active else "none"))
    enabled = switch(arg, getattr(a.cfg, name))
    if name == "caffeinate":
        keep_awake(enabled)
        keep_awake(False)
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
    "[agent model mode permissions tokens cwd branch id | off | reset]",
)
def statusline(a, arg, key):
    fields = "agent model mode permissions tokens cwd branch id"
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
    "Définir le titre de la fenêtre PowerShell",
    "",
    "[texte avec {project} {agent} {model} | off | reset]",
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
    "keys shortcuts",
    "[commande c-touche | reset]",
)
def keymap(a, arg, key):
    if not arg:
        a.ui.table(
            ("Commande", "Raccourci"),
            [("/" + cmd, stroke) for cmd, stroke in a.cfg.keymap.items()]
            + [
                ("Compléter", "Tab"),
                ("Nouvelle ligne", "Alt+Entrée"),
                ("Interrompre", "Ctrl+C"),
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
    "settings prefs",
    "[propriété valeur]",
)
def config(a, arg, key):
    name, value = split_first(arg)
    name = name.replace("-", "_")
    limits = {
        "max_steps": (1, 1000),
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
        "thinking",
        "raw",
        "timestamps",
        "caffeinate",
        "search",
    ]
    if not name:
        a.ui.table(("Réglage", "Valeur"), [(k, str(getattr(a.cfg, k))) for k in [*allowed, *limits]])
        a.ui.info(str(a.store.home / "config.json"))
        return
    if name in allowed:
        if not value:
            return a.ui.info(f"{name} · {getattr(a.cfg, name)}")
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


@command("experimental", GROUP, "Voir les options activables et leurs effets", "features")
def features(a, arg, key):
    if arg:
        cmd, value = split_first(arg)
        if cmd not in ("persistent", "fast", "remote", "thinking", "caffeinate", "web"):
            raise Problem("Fonction expérimentale inconnue.")
        return a.registry.execute(a, "/" + cmd + " " + value)
    a.ui.table(
        ("Option", "État", "Effet"),
        [
            ("/persistent", a.s.persistent, "Délai de 24 h par tour d’Astra"),
            ("/remote", a.s.remote, "Stockage et suivi distant OpenAI"),
            ("/thinking", a.s.effort != "none", "Réflexion DeepSeek")
            if a.client.provider == "deepseek"
            else ("/thinking", a.cfg.thinking, "Synthèses de raisonnement OpenAI"),
            ("/fast", a.s.fast, "Niveau Fast payant"),
            ("/web", a.cfg.search, "Recherche web"),
            ("/caffeinate", a.cfg.caffeinate, "Maintien en éveil pendant le travail"),
        ],
    )


@command("warnings", "Système", "Voir les derniers avertissements de ce terminal", "errors", "[clear]")
def warnings(a, arg, key):
    if arg == "clear":
        a.ui.warning_log.clear()
    a.ui.info("\n".join(a.ui.warning_log) or "Aucun avertissement.")


@command("reload", "Système", "Relire la configuration, les agents, commandes et compétences")
def reload_settings(a, arg, key):
    a.idle()
    a.cfg = Settings.load(a.store.home)
    a.store.config = a.ui.cfg = a.cfg
    a.client.organization = a.cfg.organization
    a.client.project = a.cfg.project
    a.ui.refresh()
    a.switch_session(a.s)
    a.ui.ok("Configuration et extensions rechargées.")
