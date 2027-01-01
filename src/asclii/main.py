"""Point d'entrée partagé par asclii.exe, python -m asclii et le lanceur local."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import __version__
from .common import ASTRA, Problem, atomic_write, redact, safe_text

HELP = """Démarrage
  asclii                                ouvrir le terminal interactif
  asclii permission status              vérifier les autorisations enregistrées
  asclii mobile status                  vérifier la liaison Android sous Linux
  asclii demo                           voir les animations en boucle, sans appel API
  asclii veille                         voir la floraison en plein écran
  asclii themes                         prévisualiser et composer une palette
  asclii login                          enregistrer la clé en saisie masquée
  asclii keys list                      afficher les priorités de tous les fournisseurs
  asclii keys export                    exporter les clés dans un ZIP chiffré
  asclii keys vercel add                ajouter une clé de secours en saisie masquée
  asclii login vercel                   connecter DeepSeek via Vercel AI Gateway
  asclii -p vercel models               lister les modèles DeepSeek via Vercel
  asclii login deepseek                 connecter DeepSeek et choisir Flash
  asclii -p deepseek models             lister les modèles DeepSeek
  asclii -m deepseek-v4-pro             ouvrir Pro pour cette session
  asclii models                         lister les modèles de ta clé
  asclii usage key                      tokens et coût de la clé active
  asclii usage keys                     voir les identifiants locaux et leurs totaux
  asclii doctor --online                vérifier l’accès au catalogue
  asclii update                         installer la dernière version stable
  asclii update status                  afficher le suivi des mises à jour
  asclii resume --last                  revenir à la dernière discussion du dossier
  asclii exec -a plan "Analyse ce code"
  asclii --eco                          contexte resserré sur le modèle choisi
  asclii quick "Explique une closure"   question isolée sans outils
  asclii exec --budget-usd 0.50 "Corrige et teste"
  asclii --window 8h --background "Analyse le dépôt"
  asclii exec --json "Explique ce projet"
  asclii --continu                     travail et vérification sur ce PC, jusqu’à 24 h
  asclii --continu --background exec "Teste et corrige le projet"
  asclii --persistent                   activer Persistent sur GPT-6.3 Astra
  asclii /plugins add outil.zip --i "Utilise Python"
  asclii terminal review "Relis le code"    ouvrir un agent ASCLII dans un terminal
  asclii --json terminal -              lire les tâches sur stdin et rendre les résultats en JSON Lines
  asclii /help                          lister les commandes disponibles

Dans le terminal, tape / pour les commandes, @ pour les fichiers et Ctrl+C pour interrompre.
Une tâche distante peut rester active après Ctrl+C. Utilise /continue ou /cancel."""


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Problem("Arguments incorrects. Consulte asclii --help.")


def parser():
    p = Parser(
        prog="asclii",
        usage="asclii [options] [exec | resume | login | models | doctor | /commande] [demande]",
        description="ASCLII  ·  OpenAI et DeepSeek · accès direct ou DeepSeek via Vercel AI Gateway",
        add_help=False,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=HELP,
        allow_abbrev=False,
    )
    p._positionals.title = "Demande ou commande"
    p._optionals.title = "Options"
    p.add_argument("-h", "--help", action="help", help="afficher cette aide")
    p.add_argument(
        "--eco",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="optimiser le contexte et l’effort automatique",
    )
    p.add_argument("--quick", action="store_true", help="question isolée, sans outils ni historique")
    p.add_argument("--window", choices=["soonest", "2h", "8h"], help="fenêtre de traitement différé OpenAI")
    p.add_argument(
        "--budget-usd", metavar="USD", help="pause entre deux appels selon le coût estimé de la session"
    )
    p.add_argument("--budget-tokens", type=int, metavar="N", help="pause selon les tokens déclarés")
    p.add_argument(
        "--max-output-tokens", type=int, metavar="N", help="maximum par réponse texte, raisonnement compris"
    )
    p.add_argument(
        "--max-steps",
        type=int,
        metavar="N",
        help="pause après N appels par exécution (0 par défaut, sans pause)",
    )
    p.add_argument(
        "-V",
        "--version",
        "-v",
        action="version",
        version="asclii " + __version__,
        help="afficher la version",
    )
    p.add_argument("-C", "--cd", "--cwd", metavar="DOSSIER", help="choisir le projet")
    p.add_argument("-m", "--model", help="identifiant API ou alias astra, sol, terra, luna, flash")
    p.add_argument(
        "-p",
        "--provider",
        type=str.lower,
        choices=("openai", "deepseek", "vercel"),
        help="fournisseur pour cette session",
    )
    p.add_argument(
        "-a",
        "--agent",
        "--mode",
        help="code, plan, ask, debug, review, test, docs, explore ou orchestrator",
    )
    p.add_argument("-r", "--resume", nargs="?", const="last", metavar="ID", help="reprendre une session")
    p.add_argument("--last", "--continue", action="store_true", help="dernière session du dossier")
    p.add_argument("--effort", "--variant", help="effort selon le modèle · voir /effort")
    p.add_argument(
        "--persistent",
        "--persist",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="raisonnement natif sur 24 h, avec stockage OpenAI",
    )
    p.add_argument(
        "--continu",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="travail continu local sur 24 h, hors GPT-6.3 Astra",
    )
    p.add_argument("--fast", action="store_true", help="niveau de service Fast payant")
    p.add_argument(
        "--search", "--web", action="store_true", help="autoriser la recherche web pour cette demande"
    )
    p.add_argument(
        "--background", "--detach", action="store_true", help="détacher un tour continu local ou OpenAI"
    )
    p.add_argument(
        "--permission",
        "--permissions",
        "--sandbox",
        dest="permissions",
        choices=["ask", "read", "auto", "read-only", "workspace-write", "full"],
        help="autorisation pour ce lancement, sans modifier la préférence enregistrée",
    )
    p.add_argument(
        "--full-auto",
        "--auto-approve",
        action="store_true",
        help="autoriser les éditions structurées du projet",
    )
    p.add_argument("--read-only", action="store_true", help="lecture seule")
    p.add_argument(
        "-i",
        "--image",
        "--attach",
        dest="attach",
        action="append",
        default=[],
        metavar="FICHIER",
        help="joindre un fichier du projet",
    )
    p.add_argument("--json", action="store_true", help="événements JSON Lines")
    p.add_argument("--plain", "--no-color", action="store_true", help="affichage sans couleur")
    p.add_argument("-q", "--quiet", action="store_true", help="uniquement la réponse finale")
    p.add_argument(
        "-o",
        "--output-last-message",
        "--output",
        dest="output",
        metavar="FICHIER",
        help="enregistrer la réponse dans un nouveau fichier",
    )
    p.add_argument("--online", action="store_true", help="tester le catalogue depuis doctor")
    p.add_argument(
        "--all", action="store_true", help="catalogue de référence ou sessions de tous les dossiers"
    )
    p.add_argument(
        "--with-api-key", "--stdin", action="store_true", help="login uniquement, lire la clé dans un tube"
    )
    p.add_argument("--list-commands", action="store_true", help="inventaire des commandes et alias")
    p.add_argument("--interactive", action="store_true", help="continuer en interactif après l’action")
    p.add_argument(
        "words", nargs="*", metavar="TEXTE", help="demande, commande ou - pour lire l’entrée standard"
    )
    return p


def run(opt):
    from . import continuous as cont
    from .application import App
    from .context import attach
    from .models import is_astra, normalize, preferred_model, provider_for, validate_effort
    from .state import Session, Store, data_home
    from .ui import UI

    cwd = Path(opt.cd or os.getcwd()).expanduser().resolve(strict=True)
    words = list(opt.words)
    op = words[0].lower() if words else ""
    is_exec = op in ("exec", "e", "run")
    if is_exec:
        words.pop(0)
        op = words[0].lower() if words else ""
    if opt.with_api_key and op not in (
        "login",
        "connect",
        "auth",
        "/connect",
    ):
        raise Problem("--with-api-key s’utilise avec asclii login uniquement.")
    if opt.output and opt.background:
        raise Problem("--output exige d’attendre la réponse finale. Retire --background.")
    if opt.quiet and opt.json:
        raise Problem("Choisis --quiet ou --json.")
    store = Store(data_home())
    cfg = store.config
    if opt.eco is not None:
        cfg.temporary("optimization", "eco" if opt.eco else "balanced")
    if opt.max_steps is not None:
        if not 0 <= opt.max_steps <= 1000:
            raise Problem("--max-steps attend un nombre de 0 à 1000.")
        cfg.temporary("max_steps", opt.max_steps)
    if opt.max_output_tokens is not None:
        if not (opt.max_output_tokens == 0 or 256 <= opt.max_output_tokens <= 128000):
            raise Problem("--max-output-tokens attend un nombre de 256 à 128000 ou 0.")
        cfg.temporary("max_output_tokens", opt.max_output_tokens)
    ui = UI(cfg, json_mode=opt.json, plain=opt.plain, quiet=opt.quiet)
    if opt.list_commands:
        from .commands import load_commands

        reg = load_commands()
        ui.table(
            ("Commande", "Alias", "Usage"),
            [
                ("/" + cmd.name, " ".join("/" + k for k in cmd.aliases), cmd.help)
                for cmd in sorted(reg.commands.values(), key=lambda c: c.name)
            ],
            kind="commands",
        )
        return 0
    resume = opt.resume or ("last" if opt.last else "")
    if op in ("resume", "continue"):
        words.pop(0)
        if not resume:
            resume = words.pop(0) if words else "last"
    if resume:
        session = store.get(resume, cwd)
        session.archived = False
    else:
        session = Session(
            str(cwd), cfg.model, cfg.effort, persistent=cfg.persistent, continuous=cfg.continuous
        )
    target_model = (
        normalize(opt.model, opt.provider or provider_for(session.model)) if opt.model else session.model
    )
    if opt.provider and provider_for(target_model) != opt.provider:
        if opt.model:
            raise Problem("Le modèle et --provider ne correspondent pas.")
        target_model = preferred_model(opt.provider, cfg)
    if resume and provider_for(target_model) != provider_for(session.model):
        raise Problem(
            "Cette session appartient à un autre fournisseur. Démarre un nouveau fil sans --resume."
        )
    if opt.model or target_model != session.model:
        session.model = target_model
        session.effort = "auto"
        session.persistent = False
        session.continuous = False
    if opt.agent == "persistent":
        opt.persistent = True
        opt.agent = None
    if opt.effort == "persistent":
        opt.persistent = True
        opt.effort = None
    if opt.continu and is_astra(session.model):
        cont.require(session.model)
    if opt.continu and (opt.effort or opt.persistent):
        raise Problem("--continu ne se combine pas avec --effort ou --persistent.")
    if opt.continu is not None:
        session.continuous = opt.continu
    if opt.effort or opt.persistent:
        session.continuous = False
    if session.continuous:
        cont.require(session.model)
        if opt.quick or opt.window not in (None, "soonest"):
            raise Problem("Continu ne se combine pas avec --quick ou une fenêtre différée.")
    if opt.effort:
        if provider_for(session.model) != "vercel":
            validate_effort(session.model, opt.effort)
        session.effort = opt.effort
        session.persistent = False
    if opt.persistent and opt.effort:
        raise Problem("Persistent ne se combine pas avec --effort. Choisis l’une de ces options.")
    if opt.persistent and not opt.model and not resume and provider_for(session.model) == "openai":
        session.model = ASTRA
        session.effort = "auto"
    if opt.persistent is not None:
        session.persistent = opt.persistent
    if session.persistent and not is_astra(session.model):
        raise Problem("Persistent nécessite gpt-6.3-astra.")
    if opt.fast:
        session.fast = True
    if provider_for(session.model) != "openai" and (
        session.fast or (opt.background and not session.continuous and not session.pending.get("continu"))
    ):
        raise Problem("Fast et l’exécution distante nécessitent OpenAI.")
    if opt.window:
        session.completion_window = opt.window
    if session.completion_window != "soonest":
        from .meter import WINDOWS, model_name

        if session.fast or model_name(session.model) not in WINDOWS:
            raise Problem("La fenêtre différée exige un modèle compatible au tarif Standard.")
    if opt.budget_tokens is not None or opt.budget_usd is not None:
        from .meter import set_budget

        if opt.budget_tokens is not None:
            set_budget(session, "tokens", opt.budget_tokens)
        if opt.budget_usd is not None:
            set_budget(session, "usd", opt.budget_usd)
    adjust_output = (
        session.pending.get("continu", {}).get("truncated")
        and opt.max_output_tokens is not None
        and (words == ["/continue"] or (not words and (is_exec or op == "continue")))
    )
    if session.pending and (
        opt.model
        or opt.agent
        or opt.fast
        or opt.effort
        or opt.window
        or opt.quick
        or opt.eco is not None
        or (opt.max_output_tokens is not None and not adjust_output)
        or opt.persistent is not None
        or opt.continu is not None
    ):
        raise Problem("Termine ou annule le tour en attente avant de changer son modèle ou ses options.")
    if adjust_output:
        session.pending["options"]["max_output_tokens"] = opt.max_output_tokens
    if session.pending.get("continu") and (
        adjust_output or opt.budget_tokens is not None or opt.budget_usd is not None
    ):
        store.save(session)
    permission = opt.permissions
    if opt.full_auto:
        permission = "auto"
    if opt.read_only:
        permission = "read"
    permission = {"read-only": "read", "workspace-write": "auto"}.get(permission, permission)
    app = App(store, ui, session, permission=permission)
    try:
        if (opt.model or opt.effort) and app.client.provider == "vercel":
            validate_effort(
                session.model,
                "auto" if session.continuous else session.effort,
                app.model_client(session.model),
            )
        app.quick = opt.quick
        app.worker_enabled = ui.interactive
        if opt.agent:
            session.agent = app.resolve_agent(opt.agent)
        if opt.attach:
            app.attachments = [attach(app.ws, f, app.client.key) for f in opt.attach]
        if app.permission == "full":
            ui.warn("Accès complet · outils, suppressions et commandes shell sans confirmation.")
        if session.persistent and not session.pending:
            ui.warn("Persistent · jusqu’à 24 h par tour avec stockage OpenAI et consommation variable.")
        if opt.output:
            target = Path(opt.output).expanduser().resolve()
            if target.exists():
                raise Problem("Le fichier de sortie existe déjà.")
        result = None
        command_map = {
            "terminal": "terminal",
            "login": "connect",
            "auth": "connect",
            "connect": "connect",
            "continu": "continu",
            "browser": "browser",
            "harness": "harness",
            "cyber": "cyber",
            "assess": "assess",
            "keys": "keys",
            "logout": "logout",
            "doctor": "doctor",
            "update": "update",
            "upgrade": "update",
            "theme": "theme",
            "themes": "themes",
            "animations": "animations",
            "demo": "demo",
            "veille": "veille",
            "idle": "veille",
            "screensaver": "veille",
            "models": "models",
            "model": "model",
            "agents": "agent",
            "agent": "agent",
            "effort": "effort",
            "variant": "variant",
            "sessions": "sessions",
            "status": "status",
            "init": "init",
            "review": "review",
            "help": "help",
            "mcp": "mcp",
            "usage": "usage",
            "context": "context",
            "cost": "cost",
            "budget": "budget",
            "quick": "quick",
            "eco": "eco",
            "fork": "fork",
            "config": "config",
            "commands": "help",
            "version": "doctor",
            "plan": "plan",
            "profile": "profile",
            "providers": "provider",
            "provider": "provider",
            "permission": "permission",
            "parallel": "parallel",
            "spawn": "spawn",
        }
        if not is_exec and op in command_map:
            words[0] = "/" + command_map[op]
            if op == "models" and len(words) == 1 and not opt.all:
                words.append("list")
            if op in ("cost", "usage") and len(words) == 1 and not resume and not opt.all:
                words.append("project")
        if opt.online and words and words[0] == "/doctor":
            words.append("online")
        if opt.all and words and words[0] in ("/models", "/sessions", "/usage", "/cost"):
            words.append("all")
        if opt.with_api_key:
            words.append("--stdin")
        if is_exec and not words and not session.pending and not sys.stdin.isatty():
            words = ["-"]
        if is_exec and not words and not session.pending:
            raise Problem('Donne une demande. Exemple  asclii exec "Analyse les tests"')
        if words:
            prompt = " ".join(words)
            if prompt == "-":
                if sys.stdin.isatty():
                    raise Problem("Utilise un tube pour passer la demande sur stdin.")
                prompt = sys.stdin.read()
                result = app.ask(prompt, detach=opt.background, search=opt.search)
            elif prompt.startswith("/") or not is_exec and prompt.startswith("!"):
                result = app.execute(prompt)
            else:
                result = app.ask(prompt, detach=opt.background, search=opt.search)
        elif resume and session.pending and (is_exec or op == "continue"):
            result = app.ask(resume=True, detach=opt.background)
        elif resume and not ui.interactive:
            ui.info(f"{session.short} · {session.name}")
            if session.last:
                ui.answer(session.last)
            if session.pending.get("continu"):
                ui.info(f"Suivi · asclii --resume {session.short} /continu status")
            elif session.pending:
                ui.info("Tour en attente. /continue pour le reprendre.")
            return 0
        elif resume and session.last:
            ui.info(f"Reprise · {session.name} · {session.short}")
            ui.answer(session.last[:6000])
        if opt.output:
            if not isinstance(result, str) or not result:
                raise Problem("Aucune réponse finale à écrire.")
            atomic_write(target, result.encode(), exclusive=True)
        if opt.interactive or not (words or is_exec or opt.background or result):
            return app.loop()
        if session.pending and opt.background:
            if not session.pending.get("continu"):
                ui.info(f"Reprise · asclii exec resume {session.short}")
            ui.emit("detached", session=session.id, response=session.pending.get("rid"))
        return 0
    except (KeyboardInterrupt, EOFError):
        ui.error("Interrompu.")
        return 130
    except Exception as err:
        ui.error(str(err) or type(err).__name__)
        if app.s.pending:
            ui.info(f"Tour enregistré · asclii resume {app.s.short}")
        if os.getenv("ASCLII_DEBUG") == "1":
            raise
        return 1
    finally:
        app.close()


def main():
    for stream in (sys.stdout, sys.stderr, sys.stdin):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        if sys.argv[1:] == ["--terminal-worker"]:
            from .terminal_agents import worker

            return worker()
        if sys.argv[1:] == ["--continu-worker"]:
            from .continuous_worker import worker

            return worker()
        if sys.argv[1:] == ["--mobile-link"]:
            from .mobile_link import main as mobile_link

            return mobile_link()
        if sys.argv[1:2] == ["mobile"]:
            import subprocess

            option = " ".join(sys.argv[2:]) or "status"
            action = {
                "on": ["enable", "--now"],
                "off": ["disable", "--now"],
                "status": ["status", "--no-pager"],
            }.get(option)
            if not action or sys.platform != "linux":
                raise Problem("Sous Linux, utilise asclii mobile status, on ou off.")
            return subprocess.run(["systemctl", "--user", *action, "asclii-mobile.service"]).returncode
        if sys.argv[1:] == ["--verify-install"]:
            # Test local de l'installateur, avant le changement de version active.
            from playwright.sync_api import sync_playwright

            from .commands import load_commands
            from .garden import frame
            from .models import MODELS
            from .motion import _cached_flower
            from .palette import THEMES
            from .screen import Screen

            if not (
                Screen
                and ASTRA in MODELS
                and _cached_flower(12)
                and frame(44, 14, 4, THEMES["carmin"])
                and {"update", "browser", "cyber", "harness"} <= load_commands().commands.keys()
            ):
                raise Problem("Installation incomplète.")
            with sync_playwright() as driver:
                if driver.chromium.name != "chromium":
                    raise Problem("Pilote Chromium indisponible.")
            print("asclii " + __version__)
            return 0
        args = sys.argv[1:]
        # Le texte après --i appartient au plugin, même s’il cite des options de la CLI.
        if "/plugins" in args and "--i" in args and args.index("/plugins") < args.index("--i"):
            start = args.index("--i")
            args = [*args[:start], "--", *args[start:]]
        flags = {
            "cyber": ("--option", "--out"),
            "/cyber": ("--option", "--out"),
            "assess": ("--option", "--witness"),
            "/assess": ("--option", "--witness"),
        }
        for i, word in enumerate(args):
            if word in flags and any(k in args[i + 1 :] for k in flags[word]):
                args = [*args[:i], " ".join(args[i:])]
                if not word.startswith("/"):
                    args[-1] = "/" + args[-1]
                break
        return run(parser().parse_intermixed_args(args))
    except KeyboardInterrupt:
        return 130
    except Exception as ex:
        if os.getenv("ASCLII_DEBUG") == "1":
            raise
        message = redact(safe_text(str(ex)), os.getenv("OPENAI_API_KEY", ""))
        message = redact(message, os.getenv("DEEPSEEK_API_KEY", ""))
        print("asclii · " + redact(message, os.getenv("AI_GATEWAY_API_KEY", "")), file=sys.stderr)
        return 1
