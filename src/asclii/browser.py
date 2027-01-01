"""Contrôle Chromium local. Le pilote reste sur le même thread entre deux tours."""

from __future__ import annotations

import os
import re
import secrets
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from .common import Problem, atomic_write, clip, new_child_env, redact, safe_text, unquote

NAMES = {
    "brave": ("brave", "brave-browser", "brave-browser-stable"),
    "chrome": ("google-chrome", "google-chrome-stable", "chrome"),
    "chromium": ("chromium", "chromium-browser"),
    "edge": ("microsoft-edge", "microsoft-edge-stable", "msedge"),
    "vivaldi": ("vivaldi", "vivaldi-stable"),
    "opera": ("opera",),
}
WINDOWS = {
    "brave": "BraveSoftware/Brave-Browser/Application/brave.exe",
    "chrome": "Google/Chrome/Application/chrome.exe",
    "chromium": "Chromium/Application/chrome.exe",
    "edge": "Microsoft/Edge/Application/msedge.exe",
    "vivaldi": "Vivaldi/Application/vivaldi.exe",
    "opera": "Programs/Opera/launcher.exe",
}
MAC = {
    "brave": "Brave Browser",
    "chrome": "Google Chrome",
    "chromium": "Chromium",
    "edge": "Microsoft Edge",
    "vivaldi": "Vivaldi",
    "opera": "Opera",
}
ACTIONS = (
    "start",
    "tabs",
    "open",
    "window",
    "use",
    "goto",
    "back",
    "forward",
    "reload",
    "snapshot",
    "read",
    "click",
    "fill",
    "press",
    "select",
    "check",
    "uncheck",
    "hover",
    "dblclick",
    "drag",
    "point",
    "scroll",
    "wait",
    "expect",
    "screenshot",
    "upload",
    "download",
    "close",
)
LOCAL = ("list", "attach", "stop")
OBSERVE = {"tabs", "snapshot", "read", "wait", "expect"}


def installed():
    found = {}
    for key, names in NAMES.items():
        paths = [shutil.which(name) for name in names]
        if os.name == "nt":
            paths += [
                str(Path(os.environ[k]) / WINDOWS[key])
                for k in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")
                if k in os.environ
            ]
        if sys.platform == "darwin":
            paths.append(f"/Applications/{MAC[key]}.app/Contents/MacOS/{MAC[key]}")
        for path in paths:
            if path and Path(path).is_file() and os.access(path, os.X_OK):
                found[key] = path
                break
    return found


def url(value):
    try:
        parts = urlsplit(value)
        if (
            parts.scheme in ("https", "http")
            and parts.hostname
            and not parts.username
            and not parts.password
        ):
            return value
    except ValueError:
        pass
    raise Problem("Adresse HTTP ou HTTPS attendue.")


def location(value):
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https"):
        return "about:blank" if value == "about:blank" else parts.scheme + ":…"
    return parts._replace(query="", fragment="", netloc=parts.netloc.split("@")[-1]).geturl()


@dataclass
class Tab:
    page: object
    context: object
    label: str
    window: str
    key: str
    revision: int = 0

    def navigated(self, frame):
        if frame == self.page.main_frame:
            self.revision += 1

    @property
    def prefix(self):
        return f"{self.key}-{self.revision}."

    def title(self):
        return f"{self.key} · {self.label} · fenêtre {self.window} · {location(self.page.url)} · {self.page.title()}"

    def snapshot(self):
        text = self.page.aria_snapshot(mode="ai", timeout=6000)
        # Une valeur saisie peut apparaître même dans un champ mot de passe.
        text = re.sub(
            r"(?m)^(\s*- (?:textbox|searchbox|combobox|spinbutton)\b.*?\[ref=[^\]]+\](?: \[[^\]]+\])*)[:].+$",
            r"\1",
            text,
        )
        text = re.sub(r"(?m)^(\s*- /(?:url|baseURI): .+?)[?#].*$", r"\1", text)
        return re.sub(r"\[ref=((?:f\d+)*e\d+)\]", lambda m: "[ref=" + self.prefix + m[1] + "]", text)

    def locator(self, target):
        if target.startswith("css="):
            return self.page.locator(target)
        if target.startswith("text="):
            return self.page.get_by_text(target[5:], exact=True)
        if not target.startswith(self.prefix):
            raise Problem("Référence périmée ou autre onglet. Relis snapshot.")
        ref = target.removeprefix(self.prefix)
        if not re.fullmatch(r"(?:f\d+)*e\d+", ref):
            raise Problem("Référence absente. Relis snapshot.")
        return self.page.locator("aria-ref=" + ref)


class Browser:
    """Un pilote par terminal. Les pages externes restent ouvertes à la déconnexion."""

    def __init__(self):
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="asclii-browser")
        self.driver = None
        self.connections = []
        self.tabs = {}
        self.current = ""

    @property
    def active(self):
        return bool(self.connections)

    def run(self, ws, action, tab="", target="", value="", *, manual=False, headless=False):
        if action not in ACTIONS and not (manual and action in LOCAL):
            raise Problem("Action navigateur inconnue. Consulte /browser.")
        if action == "list":
            return (
                "\n".join(f"{key} · {path}" for key, path in installed().items())
                or "Aucun navigateur détecté. Utilise /browser start suivi du chemin de l’exécutable."
            )
        if action == "stop":
            self.disconnect()
            return "Navigation terminée. Les navigateurs externes restent ouverts."
        headless = headless or os.getenv("ASCLII_BROWSER_HEADLESS") == "1"
        result = self.executor.submit(self._run, ws, action, tab, target, value, manual, headless).result()
        return redact(safe_text(result))

    def disconnect(self):
        if self.driver:
            self.executor.submit(self._stop).result()

    def close(self):
        try:
            self.disconnect()
        finally:
            self.executor.shutdown(wait=True)

    def _stop(self):
        for _, _, owned in self.connections:
            if owned:
                with suppress(Exception):
                    owned.close()
        self.connections.clear()
        self.tabs.clear()
        self.current = ""
        if self.driver:
            with suppress(Exception):
                self.driver.stop()
            self.driver = None

    def _start(self, target, manual, headless, attach):
        from playwright.sync_api import sync_playwright

        if attach:
            if not target.isdigit() or not 1 <= int(target) <= 65535:
                raise Problem("Utilise /browser attach PORT avec le port local du navigateur.")
            label = "CDP " + target
        else:
            choices = installed()
            label = target.lower() if target and target != "auto" else next(iter(choices), "")
            path = choices.get(label)
            if not path and manual and target:
                candidate = Path(unquote(target)).expanduser()
                if candidate.is_file():
                    label, path = candidate.stem, str(candidate.resolve())
            if not path:
                raise Problem(
                    "Navigateur introuvable. Consulte /browser list ou indique son chemin avec /browser start."
                )
        if not self.driver:
            self.driver = sync_playwright().start()
        chromium = self.driver.chromium
        if attach:
            browser = chromium.connect_over_cdp(
                f"http://127.0.0.1:{int(target)}", timeout=7000, no_defaults=True
            )
            owned = None
        else:
            owned = chromium.launch_persistent_context(
                "",
                executable_path=path,
                headless=headless,
                no_viewport=True,
                chromium_sandbox=True,
                handle_sigint=False,
                env=new_child_env(),
                timeout=20000,
                accept_downloads=True,
            )
            browser = owned.browser
        self.connections.append((label, browser, owned))
        self._refresh()
        self.current = next((t.key for t in self.tabs.values() if t.context.browser == browser), "")
        return self._list()

    def _refresh(self):
        self.connections[:] = [c for c in self.connections if c[1].is_connected()]
        pages = {}
        for label, browser, _ in self.connections:
            for ctx in browser.contexts:
                for page in ctx.pages:
                    if not page.is_closed():
                        pages[page] = (ctx, label)
        self.tabs = {k: t for k, t in self.tabs.items() if t.page in pages}
        known = {t.page for t in self.tabs.values()}
        for page, (ctx, label) in pages.items():
            if page in known:
                continue
            window = "?"
            from playwright.sync_api import Error

            try:
                cdp = ctx.new_cdp_session(page)
                try:
                    window = str(cdp.send("Browser.getWindowForTarget")["windowId"])
                finally:
                    cdp.detach()
            except Error:
                if page.is_closed():
                    continue
            item = Tab(page, ctx, label, window, "t" + secrets.token_hex(3))
            page.on("framenavigated", item.navigated)
            self.tabs[item.key] = item
        if self.current not in self.tabs:
            self.current = next(iter(self.tabs), "")

    def _list(self):
        return (
            "\n".join(
                ("* " if key == self.current else "  ") + tab.title() for key, tab in self.tabs.items()
            )
            or "Aucun onglet. Utilise open ou start."
        )

    def _new(self, base, window):
        base.page.bring_to_front()
        if window:
            cdp = base.context.new_cdp_session(base.page)
            try:
                with base.context.expect_page(timeout=8000) as opened:
                    cdp.send("Target.createTarget", {"newWindow": True, "url": "about:blank"})
                page = opened.value
            finally:
                cdp.detach()
        else:
            page = base.context.new_page()
        self._refresh()
        return next(t for t in self.tabs.values() if t.page == page)

    def _run(self, ws, action, tab, target, value, manual, headless):
        from playwright.sync_api import Error, expect

        item = None
        try:
            self._refresh()
            if action in ("start", "attach"):
                return self._start(target, manual, headless, action == "attach")
            if action == "tabs":
                return self._list()
            if action in ("open", "window", "goto") and (target or action == "goto"):
                url(target)
            first = not self.tabs and not tab and action in ("open", "window", "goto")
            if first:
                self._start("", False, headless, False)
            item = self.tabs.get(tab or self.current)
            if not item:
                raise Problem("Onglet indisponible. Relis tabs avant toute autre action.")
            if action in ("open", "window") and not first:
                item = self._new(item, action == "window")
            self.current = item.key
            page = item.page
            note = ""
            if action in ("open", "window", "goto"):
                if target:
                    response = page.goto(target, wait_until="domcontentloaded", timeout=20000)
                    if response:
                        note = f"HTTP {response.status}"
            elif action == "close":
                page.close()
                self._refresh()
                return self._list()
            elif action == "use":
                page.bring_to_front()
            elif action in ("back", "forward", "reload"):
                fn = {"back": page.go_back, "forward": page.go_forward, "reload": page.reload}[action]
                fn(wait_until="domcontentloaded", timeout=15000)
            elif action == "read":
                loc = item.locator(target) if target else page.locator("body")
                return item.title() + "\n" + clip(loc.inner_text(timeout=6000), 150000)
            elif action == "scroll":
                page.mouse.wheel(0, int(value))
            elif action == "point":
                page.mouse.click(int(target), int(value))
            elif action == "drag":
                item.locator(target).drag_to(item.locator(value), timeout=8000)
            elif action == "press" and not target:
                page.keyboard.press(value)
            elif action == "screenshot":
                path = ws.path(value or f"capture-{item.key}-{secrets.token_hex(3)}.png")
                if path.suffix.lower() != ".png" or path.exists():
                    raise Problem("Choisis un nouveau fichier .png dans le projet.")
                data = page.screenshot(timeout=12000, mask=[page.locator('input[type="password"]')])
                atomic_write(path, data, exclusive=True)
                return "Capture · " + ws.rel(path) + "\n" + item.title()
            elif action == "expect":
                if not target and not value:
                    raise Problem("Indique un texte ou un élément à vérifier.")
                loc = item.locator(target) if target else page.locator("body")
                loc.wait_for(state="visible", timeout=6000)
                if value:
                    expect(loc).to_contain_text(value, timeout=6000, use_inner_text=True)
                return "Vérifié · " + item.title()
            elif action != "snapshot":
                loc = item.locator(target)
                if action == "fill":
                    loc.fill(value, timeout=6000)
                elif action == "press":
                    loc.press(value, timeout=6000)
                elif action == "select":
                    loc.select_option(value, timeout=6000)
                elif action == "wait":
                    loc.wait_for(state="visible", timeout=10000)
                elif action == "upload":
                    path = ws.path(value)
                    if not path.is_file():
                        raise Problem("Fichier du projet introuvable.")
                    loc.set_input_files(str(path), timeout=8000)
                elif action == "download":
                    path = ws.path(value)
                    if path.exists():
                        raise Problem("Le fichier de destination existe déjà.")
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with page.expect_download(timeout=15000) as opened:
                        loc.click(timeout=6000)
                    download = opened.value
                    with download.path().open("rb") as src, path.open("xb") as out:
                        try:
                            shutil.copyfileobj(src, out)
                        except BaseException:
                            out.close()
                            path.unlink(missing_ok=True)
                            raise
                    note = "Téléchargé · " + ws.rel(path)
                else:
                    getattr(loc, action)(timeout=6000)
            previous = set(self.tabs)
            if action != "snapshot":
                page.wait_for_timeout(120)
            self._refresh()
            new_tabs = [t.title() for k, t in self.tabs.items() if k not in previous]
            if new_tabs:
                note += "\nOnglets ouverts · " + "\n".join(new_tabs)
            if page.is_closed():
                return "Page fermée.\n" + self._list()
            try:
                tree = item.snapshot()
            except Error:
                tree = "Page en transition · relis snapshot."
            return "\n".join(filter(None, [note, item.title(), clip(tree, 120000)]))
        except (Error, AssertionError, StopIteration, ValueError, OSError, OverflowError) as exc:
            detail = clip(str(exc).split("Call log:")[0].split("Browser logs:")[0], 300)
            if value and action in ("fill", "press"):
                detail = detail.replace(value, "…")
            raise Problem(
                f"Navigateur · {action} · {detail or type(exc).__name__}. Consulte tabs ou snapshot avant de réessayer."
            ) from exc
