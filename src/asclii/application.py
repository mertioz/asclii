"""Coordination entre une conversation active, des agents isolés et le terminal."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed

from . import continuous as cont
from .browser import Browser
from .commands import load_commands
from .common import Problem, redact, timestamp
from .context import expand_mentions
from .engine import Engine
from .extensions import AGENT_ALIASES, DELEGATING, Extensions
from .keyroute import KeyRoute
from .meter import guard, inherit_budget, limits
from .models import (
    VERCEL_FLASH,
    is_astra,
    model_info,
    normalize,
    preferred_model,
    provider_for,
    validate_effort,
)
from .permissions import automatic
from .plugins import draft_path, split_options
from .processes import Jobs, keep_awake
from .provider import make_client
from .state import Session, Settings, Store
from .tools import Toolbox
from .ui import UI
from .updates import Updates
from .workspace import Workspace


class App:
    def __init__(self, store: Store, ui: UI, session: Session, *, permission=None, client=None):
        self.store = store
        self.cfg = store.config
        self.ui = ui
        self.registry = load_commands()
        self.ui.host = self
        self.s = session
        self.clients = {client.provider: client} if client is not None else {}
        self.transport = client.transport if client is not None else None
        self.key_stamps = {}
        if client is not None and client.key:
            # Un client déjà configuré doit figurer dans la même liste que /connect.
            vault = store.vaults[client.provider]
            explicit = [item.key for item in client.chain if item.key]
            existing = vault.keys()
            ordered = list(dict.fromkeys([*explicit, *existing]))
            if ordered != existing:
                vault.register_session(ordered)
            if ordered != explicit:
                client.configure_keys(ordered, self.cfg)
            self.key_stamps[client.provider] = vault.stamp()
        self.permission_override = permission is not None
        self.permission = permission or self.cfg.permission
        self.servers = {}
        self.browser = Browser()
        self.jobs = Jobs()
        self.updates = Updates(store.home, self.cfg)
        self.attachments = []
        self.preset_depth = 0
        self.draft = ""
        self.branch = ""
        self.last_denied = None
        self.running = True
        self.worker_enabled = False
        self.terminal_child = False
        self.in_loop = False
        self.models_seen = []
        self.switch_session(session)

    @property
    def vault(self):
        return self.store.vaults[self.client.provider]

    def client_for(self, provider):
        if provider not in self.clients:
            vault = self.store.vaults[provider]
            try:
                token = vault.get()
            except (OSError, Problem, UnicodeError):
                self.ui.warn(
                    f"Le coffre de clés est illisible. Utilise /connect {provider} ou /logout {provider}."
                )
                vault.override = ""
                token = ""
            client = make_client(provider, token, self.cfg, transport=self.transport)
            self.clients[provider] = client
            if provider == "vercel":
                client.home = self.store.home
            client.configure_keys(vault.keys(), self.cfg)
            self.key_stamps[provider] = vault.stamp()
        return self.clients[provider]

    def refresh_keys(self, provider):
        client = self.client_for(provider)
        vault = self.store.vaults[provider]
        client.configure_keys(vault.keys(), self.cfg)
        self.key_stamps[provider] = vault.stamp()
        if provider == self.client.provider:
            self.ui.secret = client.key
            self.models_seen = []

    def model_client(self, model):
        client = self.client_for(provider_for(model))
        if client.provider == "vercel" and client.key:
            return KeyRoute(client, self.ui).prepare(model, "auto")
        return client

    def select_provider(self, provider, *, remember=True):
        model = self.s.model if provider == self.client.provider else preferred_model(provider, self.cfg)
        if provider == "vercel" and self.client_for(provider).key:
            allowed = KeyRoute(self.clients[provider], self.ui).catalog_client().access().ids
            if model not in allowed:
                model = VERCEL_FLASH if VERCEL_FLASH in allowed else allowed[0]
                self.ui.info(f"Modèle précédent indisponible pour cette clé. Sélection de {model}.")
        if provider != self.client.provider or self.s.model != model:
            self.change_model(model, remember=remember)
        elif remember and self.cfg.model != model:
            self.cfg.model, self.cfg.effort, self.cfg.persistent = model, self.s.effort, self.s.persistent
            self.cfg.continuous = self.s.continuous
            self.configure()

    def openai_only(self):
        if self.client.provider != "openai":
            raise Problem(
                "Cette fonction nécessite OpenAI. Utilise /provider openai pour changer de fournisseur."
            )

    def switch_session(self, session: Session):
        ws = Workspace(session.root, self.store.home)
        ext = Extensions(self.store.home, ws.root, self.cfg)
        if session.agent not in ext.agents:
            session.agent = "code"
        client = self.client_for(provider_for(session.model))
        if getattr(self, "ws", None) and (self.ws.root != ws.root or self.client is not client):
            self.disconnect_servers()
            self.browser.disconnect()
        if getattr(self, "client", None) is not client:
            self.models_seen = []
        self.client = client
        self.ui.secret = client.key
        self.s = session
        self.last_run = None
        self.ws = ws
        self.ext = ext
        self.branch = ws.branch()
        self.last_denied = None
        self.attachments = []
        self.draft = ""
        self.ui.title(session)
        if self.ui.screen:
            self.ui.screen.sync_session()

    def disconnect_servers(self):
        for server in self.servers.values():
            server.close()
        self.servers.clear()

    def close(self):
        self.updates.close()
        self.ui.stop_busy()
        self.ui.close_screen()
        self.ui.restore_title()
        self.jobs.stop()
        self.browser.close()
        self.disconnect_servers()
        for client in self.clients.values():
            client.close()
        if self.cfg.caffeinate:
            keep_awake(False)

    def saved(self):
        self.store.save(self.s)

    def configure(self):
        self.cfg.save(self.store.home)
        self.ui.refresh()
        self.ui.title(self.s)

    def idle(self):
        if self.s.pending:
            raise Problem("Tour en attente. /continue, /cancel ou /new avant cette action.")

    def new(self, root=None, agent=None):
        return Session(
            str(root or self.ws.root),
            self.s.model,
            self.s.effort,
            agent or self.s.agent,
            persistent=self.s.persistent,
            continuous=self.s.continuous,
        )

    def resolve_agent(self, agent):
        agent = AGENT_ALIASES.get(agent.lower(), agent.lower())
        if agent not in self.ext.agents:
            raise Problem("Agent inconnu. Consulte /agent.")
        return agent

    def change_model(self, model, *, remember=True, effort="auto", fixed=False):
        self.idle()
        name = normalize(model)
        validate_effort(name, effort, self.model_client(name))
        if provider_for(name) != self.client.provider:
            # Ne jamais envoyer une conversation, un brouillon ou des pièces jointes
            # au nouveau fournisseur par simple changement de modèle.
            previous = self.s
            fresh = Session(previous.cwd, name, effort, previous.agent)
            for unit, left in limits(previous).items():
                fresh.caps[unit] = left if left > 0 else -1
            self.switch_session(fresh)
            if previous.revision:
                self.ui.info(
                    f"Nouveau fil {self.client.name} · historique précédent conservé dans /resume {previous.short}."
                )
        if self.s.persistent and not is_astra(name):
            self.ui.warn("Persistent désactivé pour ce modèle.")
            self.s.persistent = False
        if (fixed or name != self.s.model) and self.s.continuous:
            self.ui.info("Continu désactivé pour cette sélection.")
            self.s.continuous = False
        self.s.model = name
        self.s.effort = effort
        self.s.fast = False
        self.s.daybreak = ""
        self.s.completion_window = "soonest"
        if model_info(name)["api"] != "responses" or self.client.provider != "openai":
            self.s.remote = False
        if remember:
            prior = self.cfg.model
            self.cfg.model = name
            self.cfg.effort = effort
            self.cfg.persistent = self.s.persistent
            self.cfg.continuous = self.s.continuous
            self.cfg.recent_models = list(dict.fromkeys([name, prior, *self.cfg.recent_models]))[:10]
            self.configure()
        self.saved()
        self.ui.title(self.s)

    def continuous(self, on):
        self.idle()
        if on:
            cont.require(self.s.model)
            if self.s.remote or self.s.completion_window != "soonest":
                raise Problem("Désactive /remote et les fenêtres différées avant /continu.")
        self.s.continuous = on
        if self.s.model == self.cfg.model:
            self.cfg.continuous = on
            self.configure()
        self.saved()
        if on:
            self.ui.warn(
                "Continu actif · jusqu’à 24 h par demande sur ce PC · plusieurs appels facturables. /budget pour régler les seuils."
            )
        else:
            self.ui.ok("Continu désactivé · effort " + self.s.effort)

    def persistent(self, on=True):
        self.idle()
        if on and self.s.continuous:
            raise Problem("Désactive /continu avant /persistent.")
        if on and not is_astra(self.s.model):
            raise Problem("Sélectionne /model gpt-6.3-astra avant d’activer Persistent.")
        self.s.persistent = on
        if self.s.model == self.cfg.model:
            self.cfg.persistent = on
            self.configure()
        self.saved()
        if on:
            self.ui.warn(
                "Persistent natif · jusqu’à 24 h par tour · usage facturé et réponses stockées par OpenAI."
            )
        else:
            self.ui.ok("Persistent désactivé · effort " + self.s.effort)

    def toolbox(self, agent=None, *, session=None, ui=None, read_only=False, delegate=True, plugin=None):
        s = session or self.s
        role = agent or s.agent
        writable = self.ext.agents.get(role, ("", "", False))[2] and not read_only
        callback = (
            self.child
            if delegate and role in DELEGATING and not s.persistent and not s.continuous
            else None
        )
        ws = self.ws
        if plugin and not plugin.get("installed"):
            ws = Workspace(draft_path(self.store.home, plugin))
        return Toolbox(
            ws,
            ui or self.ui,
            self.cfg,
            self.jobs,
            self.servers,
            self.permission,
            writable=writable,
            delegate=callback,
            report=read_only,
            secret=self.client.key,
            extensions=self.ext,
            browser=self.browser,
            terminal_host=self
            if role in ("code", "orchestrator", "debug", "test", "docs")
            and not plugin
            and delegate
            and (not self.terminal_child or role == "orchestrator")
            else None,
            plugin=plugin,
        )

    def approve(self, question, action="command"):
        return automatic(self.permission, action) or self.ui.confirm(question)

    def set_permission(self, mode):
        old = self.cfg.permission
        self.cfg.permission = mode
        try:
            self.cfg.save(self.store.home, force={"permission"})
        except Exception:
            self.cfg.permission = old
            raise
        self.permission_override = False
        self.permission = mode

    def refresh_permission(self):
        if not self.permission_override:
            self.permission = self.cfg.permission

    def run_hook(self, event):
        hook = self.cfg.hooks.get(event)
        if (
            hook
            and hook.get("enabled")
            and self.permission != "read"
            and (self.ui.interactive or self.permission == "full")
        ):
            cmd = hook["command"]
            if self.approve(f"Hook {event} · exécuter dans le shell ?\n{cmd}"):
                self.ui.tool_result(self.jobs.start(cmd, self.ws.root, self.cfg.shell_timeout))

    def ask(
        self,
        text="",
        *,
        role=None,
        extra="",
        resume=False,
        detach=False,
        search=False,
        window=None,
        quick=False,
        continuous=None,
        plugin=None,
    ):
        active = (
            bool(self.s.pending.get("continu"))
            if resume
            else (self.s.continuous if continuous is None else continuous)
        )
        if active:
            cont.require(self.s.model)
        if (
            active
            and not resume
            and (
                quick
                or getattr(self, "quick", False)
                or self.s.remote
                or self.s.completion_window != "soonest"
            )
        ):
            raise Problem("Continu s’utilise sans /quick, /remote ni fenêtre différée.")
        if not resume:
            self.idle()
            guard(self.s, self.s.model, fast=self.s.fast)
        if self.ui.screen and text and not resume:
            self.ui.screen.add("user", self.ui.clean(text))
        self.client.require_key()
        if self.client.provider == "vercel" and not resume and not self.client.backups:
            self.client.check_model(self.s.model)
        if resume and not self.s.pending:
            raise Problem("Aucun tour en attente.")
        agent = self.s.pending["agent"] if resume else role or self.s.agent
        if resume:
            plugin = self.s.pending.get("plugin")
        box = self.toolbox(agent, plugin=plugin)
        engine = Engine(self.store, self.client, self.ui, box, self.ext)
        self.last_run = None
        if not detach:
            engine.screen = self.ui.screen
        quick = quick or bool(getattr(self, "quick", False))
        if active and (detach or self.worker_enabled):
            if self.servers or self.jobs.active() or self.browser.active:
                if detach:
                    raise Problem(
                        "Un navigateur, un serveur MCP ou un processus local est attaché à ce terminal."
                    )
                self.ui.warn("Continu dans cette fenêtre · garde-la ouverte pour les outils connectés.")
            elif self.client.transport is None:
                from .continuous_worker import launch

                engine.runner = lambda session, background: launch(self, session, background)
        if self.cfg.caffeinate:
            keep_awake(True)
        try:
            if quick and model_info(self.s.model)["api"] not in ("responses", "chat_completions"):
                raise Problem("Le mode rapide exige un modèle texte.")
            if not resume and model_info(self.s.model)["api"] not in ("responses", "chat_completions"):
                from .media import dispatch

                return dispatch(self, self.s.model, text)
            if resume:
                result = engine.run(self.s, detach=detach)
            else:
                mentions = text
                if plugin:
                    # La source locale est déjà copiée. Les consignes peuvent citer @scope/outil.
                    mentions = "" if plugin.get("source") else split_options(text)[0]
                items = expand_mentions(self.ws, mentions, self.attachments, self.client.key)
                if items:
                    self.ui.info("Pièces jointes · " + ", ".join(p["name"] for p in items))
                if not quick and self.ext.agents[agent][2]:
                    self.run_hook("before")
                result = engine.start(
                    self.s,
                    text,
                    attachments=items,
                    agent=agent,
                    extra=extra,
                    detach=detach,
                    search=search,
                    window=window,
                    quick=quick,
                    continuous=active,
                )
                self.attachments = []
            if (
                result
                and not engine.runner
                and not quick
                and self.ext.agents.get(agent, ("", "", False))[2]
            ):
                self.run_hook("after")
            if result:
                details = {}
                if self.client.provider == "vercel" and self.s.turns:
                    details["routes"] = self.s.turns[-1].get("routes", [])
                self.ui.emit(
                    "done", session=self.s.id, model=self.s.model, usage=self.s.usage_total(), **details
                )
            return result
        finally:
            if self.s.pending:
                self.attachments = []
            if plugin:
                self.cfg.enabled_plugins = Settings.load(self.store.home).enabled_plugins
                self.ext = Extensions(self.store.home, self.ws.root, self.cfg)
                if self.s.agent not in self.ext.agents:
                    self.s.agent = "code"
            elif box.denied:
                self.last_denied = (box, box.denied)
            if self.cfg.caffeinate:
                keep_awake(False)

    def _child(self, agent, task, *, side=False, split=1, one_shot=False, name=""):
        role = self.resolve_agent(agent)
        if model_info(self.s.model)["api"] not in ("responses", "chat_completions"):
            raise Problem("Les agents nécessitent un modèle textuel.")
        if self.s.persistent or self.s.continuous:
            raise Problem("Désactive /persistent ou /continu avant le multi-agent.")
        session = self.s.fork() if side else self.new(agent=role)
        session.parent = self.s.id
        session.agent = role
        inherit_budget(self.s, session, split)
        session.name = " ".join(name.split())[:55] or role + " · " + " ".join(task.split())[:55]
        ui = UI(self.cfg, quiet=True, interactive=False)
        ui.secret = self.client.key
        ui.answer = lambda text: None
        box = self.toolbox(role, session=session, ui=ui, read_only=True, delegate=False)
        engine = Engine(self.store, self.client, ui, box, self.ext)
        try:
            answer = engine.start(session, task, quick=one_shot)
        except Exception as exc:
            if session.revision:
                if split == 1:
                    self.s.note_child(session)
                    self.saved()
                exc.child_session = session
            raise
        return session, answer

    def child(self, role, task, *, side=False, one_shot=False, name=""):
        if not self.s.revision:
            self.saved()
        s, answer = self._child(role, task, side=side, one_shot=one_shot, name=name)
        self.s.note_child(s)
        self.saved()
        self.ui.info("Agent " + role + " · " + s.short + " · " + str(s.usage["requests"]) + " appels")
        return answer

    def parallel(self, roles, task):
        self.idle()
        self.client.require_key()
        coordinating = self.s.agent == "orchestrator"
        if not task.strip() or not roles or (len(roles) > 5 and not coordinating):
            raise Problem(
                "Indique 1 à 5 agents et une tâche. Exemple  /parallel review,explore Examine les tests"
            )
        resolved = [self.resolve_agent(name) for name in roles]
        roles = resolved if coordinating else list(dict.fromkeys(resolved))
        if len(roles) < len(resolved):
            self.ui.info("Profils identiques regroupés · un lancement par profil.")
        guard(self.s, self.s.model, fast=self.s.fast)
        if not self.s.revision:
            self.saved()
        # Ouvrir les connexions au fournisseur seulement au premier appel.
        self.ui.busy("Agents en lecture · " + ", ".join(roles), phase="think")
        results = []
        try:
            with ThreadPoolExecutor() as pool:
                tasks = {pool.submit(self._child, role, task, split=len(roles)): role for role in roles}
                for future in as_completed(tasks):
                    role = tasks[future]
                    try:
                        s, answer = future.result()
                        results.append((role, s, answer))
                    except Exception as ex:
                        if child := getattr(ex, "child_session", None):
                            self.s.note_child(child)
                        results.append((role, None, self.ui.clean(str(ex))))
                    self.ui.set_busy(f"Analyses terminées · {len(results)}/{len(roles)}")
        finally:
            self.ui.stop_busy()
        for role, s, answer in results:
            if s:
                self.s.note_child(s)
                self.ui.heading(f"{role}  ·  {s.short}  ·  {s.usage['requests']} appels")
                self.ui.responding()
                self.ui.answer(answer)
            else:
                self.ui.error(f"{role} · {answer}")
        if not any(s for _, s, _ in results):
            self.saved()
            raise Problem("Aucun agent n’a terminé.")
        combined = "\n\n".join(f"## {role} · {s.short}\n{ans}" for role, s, ans in results if s)
        self.s.turns.append(
            {
                "user": task,
                "assistant": combined,
                "steps": ["Agents · " + ", ".join(roles)],
                "date": timestamp(),
                "agent": "parallel",
                "model": self.s.model,
                "changes": [],
            }
        )
        self.s.undone.clear()
        if self.s.name == "Nouvelle session":
            self.s.name = "Agents · " + task[:50]
        self.saved()
        self.ui.emit("done", session=self.s.id, model=self.s.model, usage=self.s.usage_total())
        return combined

    def run_preset(self, name, args=""):
        if self.preset_depth >= 3:
            raise Problem("Préréglages imbriqués trop profondément.")
        if name not in self.cfg.presets:
            raise Problem("Préréglage inconnu.")
        value = self.cfg.presets[name]
        text = value.replace("$ARGUMENTS", args) if "$ARGUMENTS" in value else (value + " " + args).strip()
        self.preset_depth += 1
        try:
            return self.execute(text)
        finally:
            self.preset_depth -= 1

    def execute(self, text):
        text = text.strip()
        if not text:
            return None
        if self.s.pending.get("continu") and self.s.revision:
            current = self.store.get(self.s.id)
            if current.revision != self.s.revision:
                self.switch_session(current)
                if not current.pending and current.last:
                    self.ui.answer(current.last)
                    if text.split()[0].lower() in ("/continue", "/cancel"):
                        return current.last
        self.cfg.refresh_shared(self.store.home)
        self.refresh_permission()
        for provider, stamp in list(self.key_stamps.items()):
            if self.store.vaults[provider].stamp() != stamp:
                self.refresh_keys(provider)
        if any(c.key and c.key in text for client in self.clients.values() for c in client.chain) or (
            text.startswith("/") and redact(text, self.client.key) != text
        ):
            raise Problem(
                "Un secret semble présent. Saisis la clé uniquement dans le champ masqué de /connect."
            )
        if text.startswith("//"):
            return self.ask(text[1:])
        if text.startswith("/"):
            return self.registry.execute(self, text)
        if text.startswith("!"):
            return self.registry.execute(self, "/shell " + text[1:])
        return self.ask(text)

    def loop(self):
        self.in_loop = True
        self.ui.begin_screen(self)
        self.ui.banner(self.s, bool(self.client.key), self.branch)
        if self.ui.interactive:
            self.updates.start(self.ui.screen.notice if self.ui.screen else lambda msg: None)
        failures = 0
        input_errors = 0
        while self.running:
            try:
                try:
                    line = self.ui.read(self)
                    input_errors = 0
                except EOFError:
                    break
                except Exception:
                    input_errors += 1
                    if input_errors >= 2:
                        self.ui.error(
                            "Console interactive indisponible. Relance avec asclii exec ou --plain."
                        )
                        return 1
                    raise
                self.execute(line)
            except EOFError:
                break
            except KeyboardInterrupt:
                self.ui.stop_busy()
                self.ui.info("Saisie annulée · /exit pour quitter.")
            except Exception as ex:
                self.ui.error(str(ex) or type(ex).__name__)
                failures += 1
                if self.s.pending:
                    self.ui.info(f"Tour {self.s.short} en attente · /continue ou /cancel")
                if not self.ui.interactive:
                    break
        if self.ui.screen:
            self.ui.close_screen()
            if self.s.revision and not self.s.pending:
                self.ui.info(f"Reprise · asclii resume {self.s.short}")
        if self.s.pending.get("continu"):
            self.ui.info(f"Suivi · asclii --resume {self.s.short} /continu status")
        elif self.s.pending:
            self.ui.warn(f"Tour enregistré. Reprise avec asclii resume {self.s.short} puis /continue.")
        return 1 if failures and not self.ui.interactive else 0
