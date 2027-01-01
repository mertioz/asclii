"""Mise en page en cellules, avec rendu partiel et respect des caractères larges."""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from functools import lru_cache

from prompt_toolkit.utils import get_cwidth
from rich.console import Console
from rich.markdown import Markdown
from rich.syntax import Syntax
from rich.table import Table
from rich.text import Text
from rich.theme import Theme

from .common import safe_text
from .context_display import context_display
from .motion import OBJECTS, painting, sequence

type Line = list[tuple[str, str]]


def cells(line):
    return sum(get_cwidth(text) for _, text in line)


def shorten(s, width):
    if width <= 0:
        return ""
    if get_cwidth(s) <= width:
        return s
    used = 0
    for i, c in enumerate(s):
        used += get_cwidth(c)
        if used >= width:
            return s[:i] + "…"
    return s


def fit(line, width, *, pad=False, style=""):
    result = []
    left = max(0, width)
    for ink, text in line:
        if not left:
            break
        n = get_cwidth(text)
        if n > left:
            text = shorten(text, left)
            n = get_cwidth(text)
        if text:
            result.append((ink, text))
        left -= n
    if pad and left:
        result.append((style, " " * left))
    return result


def pair(left, right, width):
    n = cells(right)
    if n >= width - 8:
        return fit(left, width)
    left = fit(left, width - n - 2)
    return left + [("", " " * (width - n - cells(left)))] + right


class Sheet:
    def __init__(self, width, height):
        self.w = width
        self.h = height
        self.lines = [[] for _ in range(height)]

    def at(self, x, y, line):
        if not 0 <= y < self.h or x >= self.w:
            return
        x = max(0, x)
        row = self.lines[y]
        start = cells(row)
        if start > x:
            row[:] = fit(row, x)
        margin = x - cells(row)
        if margin > 0:
            row.append(("", " " * margin))
        row.extend(fit(line, self.w - x))

    def mid(self, y, line):
        self.at((self.w - cells(line)) // 2, y, line)

    def draw(self, x, y, art):
        for j, r in enumerate(art):
            self.at(x, y + j, r)


def swatch(p, n=2):
    return [(tone, "█" * n) for tone in p.swatches]


def stripe(p, selected):
    return "bg:" + p.active + " " if selected else ""


def artwork(p, name, w, h, t, *, ascii_only=False, energy=0.55, fade=1.0):
    return painting(name, max(1, w), max(1, h), t, p, ascii_only=ascii_only, energy=energy, fade=fade)


def start_page(page, p, art_t, settings, connected, *, message="", short=False, provider="OpenAI"):
    """Le dessin laisse place à la saisie et se réduit sur les consoles basses."""
    if page.h <= 1:
        return
    free = page.h - (3 if not connected or message else 1)
    if short:
        free = min(free, 11)
    height = min(25, free, max(2, (page.w - 2) // 2))
    if height >= 5:
        w = min(page.w, int(height * 2.48) + 2)
        name, t, fade = sequence("home", art_t, settings.motifs.get("home"), settings.motion)
        y = max(0, (free - height) // 2)
        page.draw(
            (page.w - w) // 2,
            y,
            artwork(p, name, w, height, t, ascii_only=settings.tui == "ascii", fade=fade),
        )
    if message:
        page.mid(page.h - 2, [(p.accent2, shorten(message, page.w - 1))])
    elif not connected:
        line = [(p.accent2 + " bold", "/connect"), (p.muted, "  pour ajouter ta clé " + provider)]
        if page.w >= 72:
            alternate = "DeepSeek · Vercel" if provider == "OpenAI" else "OpenAI"
            line += [(p.faint, "    ·    "), (p.accent2, "/provider"), (p.muted, "  " + alternate)]
        if cells(line) > page.w - 1:
            line = [(p.accent2, "/connect"), (p.muted, "  ·  " + provider)]
        page.mid(page.h - 2, line)


def identity(a, w, p):
    s = a.s
    name = a.ui.clean(s.root.name or str(s.root))
    left = [(p.marker, "◆  "), (p.fg + " bold", shorten(name, max(8, w // 3)))]
    if a.branch and w > 54:
        left.extend([(p.faint, "   /   "), (p.muted, shorten(a.ui.clean(a.branch), max(8, w // 5)))])
    if w >= 86 and s.name != "Nouvelle session":
        left.extend([(p.faint, "   /   "), (p.muted, shorten(a.ui.clean(s.name), 28))])
    right = [
        (p.accent2 if a.client.key else p.faint, "● " if a.client.key else "○ "),
        (p.muted, a.client.name),
    ]
    if a.cfg.pet != "off" and w > 50:
        from .ui import PETS

        pet = PETS.get(a.cfg.pet)
        if pet:
            right = [(p.accent2, pet[1].strip() + "    ")] + right
    return pair(left, right, w)


def with_context(a, p, w, left, right=()):
    if not {"context", "tokens"}.intersection(a.cfg.statusline.split()):
        return pair(left, list(right), w) if right else fit(left, w)
    width = min(w, max(6, min(24, w // 4)))
    display = context_display(a.s)
    filled, empty = display.bar(width, a.cfg.tui == "ascii")
    color = p.highlight if display.maximum and (display.used or 0) >= 0.9 * display.maximum else p.accent2
    gauge = [(color, filled), (p.faint, empty)]
    # Réserver la jauge avant de tronquer les libellés, même sur une fenêtre étroite.
    room = w - width - 2
    if room < 6 or not (left or right):
        return gauge
    content = pair(left, list(right), room) if right else fit(left, room)
    return content + [("", " " * (w - width - cells(content)))] + gauge


def footer(a, p, w, scroll=0):
    s = a.s
    perm = {"ask": "confirmer", "read": "lecture", "auto": "édition auto", "full": "accès complet"}[
        a.permission
    ]
    if not a.ext.agents[s.agent][2]:
        perm = "lecture"
    bits = {
        "agent": s.agent,
        "model": s.model,
        "mode": "Continu 24 h"
        if s.continuous or s.pending.get("continu")
        else "Persistent 24 h"
        if s.persistent
        else s.effort,
        "permissions": perm,
        "cwd": s.root.name,
        "id": s.short,
        "branch": a.branch,
    }
    result = []
    for name in a.cfg.statusline.split():
        if not bits.get(name):
            continue
        if name == "mode" and bits[name] == "auto":
            continue
        if name == "permissions" and perm == "confirmer":
            continue
        if result:
            result.append((p.faint, "  ·  "))
        result.append(
            (
                p.accent2 if name == "agent" or (name == "mode" and s.persistent) else p.muted,
                a.ui.clean(bits[name]),
            )
        )
    if a.cfg.optimization == "eco":
        result.append((p.accent, "   éco"))
    if s.completion_window != "soonest":
        result.append((p.accent, "   " + s.completion_window))
    if s.caps.get("nanousd") or s.caps.get("tokens"):
        result.append((p.muted, "   seuil actif"))
    if s.goal_status == "active":
        result.append((p.accent, "   objectif"))
    if a.attachments:
        result.append((p.accent2, f"   +{len(a.attachments)} fichier(s)"))
    if scroll:
        right = [(p.accent2, f"↑ {scroll}   Fin pour revenir")]
    elif s.pending:
        right = [(p.accent2, "/continue"), (p.muted, "    /cancel")]
    else:
        right = [(p.accent2, "/"), (p.muted, " commandes")] + (
            [(p.faint, "    "), (p.accent2, "@"), (p.muted, " fichier")] if w > 62 else []
        )
    return with_context(a, p, w, result, right if result or s.pending or scroll else ())


def menu(page, p, title, items, active, *, footer_hint="", compact=False):
    h, w = page.h, page.w
    if h < 1:
        return
    size = min(max(1, h - (3 if h >= 6 else 1)), 10 if compact else 16, len(items))
    start = max(0, min(max(0, len(items) - size), active - size // 2))
    top = h - size - 2 if compact else (h - size - 2) // 2
    top = max(0, top)
    count = (f"{active + 1} / {len(items)}" if active >= 0 else f"{len(items)}") if items else "0"
    page.at(0, top, pair([(p.fg + " bold", title)], [(p.faint, count)], w))
    if not items:
        page.at(0, top + 2, [(p.muted, "Aucun résultat")])
        return
    field_w = min(max(get_cwidth(r[0]) for r in items) + 3, max(12, w // 3)) if w >= 40 else w - 4
    for n, (name, desc) in enumerate(items[start : start + size], start):
        sel = n == active
        prefix = stripe(p, sel)
        short = shorten(name, field_w - 2)
        line = [
            (prefix + (p.focus if sel else p.faint), " › " if sel else "   "),
            (
                prefix + (p.focus + " bold" if sel else p.accent2),
                short + " " * (field_w - get_cwidth(short)),
            ),
            (prefix + (p.fg if sel else p.muted), shorten(desc, max(1, w - field_w - 4))),
        ]
        page.at(0, top + 1 + n - start, fit(line, w, pad=True, style=prefix.strip()))
    if footer_hint:
        page.at(0, h - 1, [(p.faint, footer_hint)])


def selector(
    page,
    p,
    title,
    rows,
    active,
    tabs,
    tab,
    t,
    *,
    themes,
    ascii_only=False,
    speed="normal",
    selected="",
    demo_phase="home",
):
    """Tableau des encres ou des objets. La recherche et les raccourcis restent accessibles en bas."""
    w, h = page.w, page.h
    wide = w >= 57 and h >= 12
    list_w = min(w // 2, 49) if wide else w
    tiny = not wide and h >= 13 and w >= 23
    small_art_height = min(9, max(5, (h - 5) // 2)) if tiny else 0
    page.at(
        0,
        0,
        pair(
            [(p.fg + " bold", title)],
            [(p.faint, (f"{active + 1} / {len(rows)}" if rows else "0 résultat"))],
            w,
        ),
    )
    heading = []
    for i, label in enumerate(tabs):
        if i:
            heading.append((p.faint, "   " if w > 61 else "  "))
        heading.append((p.accent2 + " bold" if tab == i else p.faint, label))
    page.at(0, 2, heading)
    count = min(18, max(1, h - 5 - (0 if wide else 2) - small_art_height))
    start = max(0, min(len(rows) - count, active - count // 2))
    if not rows:
        page.at(0, 4, [(p.muted, "Aucun résultat")])
    for n, item in enumerate(rows[start : start + count], start):
        name, label, paint = item
        sel = n == active
        pre = stripe(p, sel)
        prefix = [(pre + (p.focus if sel else p.faint), " › " if sel else "   ")]
        if paint:
            prefix += [(pre + paint.primary, "██"), (pre + paint.secondary, "██"), (pre, "  ")]
        end = "  ✓ " if name == selected else "    "
        text = shorten(label, list_w - cells(prefix) - len(end))
        row = prefix + [(pre + (p.fg + " bold" if sel else p.muted), text)]
        row = fit(row, max(1, list_w - len(end)), pad=True, style=pre.strip())
        page.at(0, 4 + n - start, row + [(pre + p.accent2, end)])
    if not wide:
        if tiny:
            obj = "fleur" if themes else (rows[active][0] if rows else "auto")
            name, dt, factor = sequence("home" if themes else demo_phase, t, obj, speed)
            artwidth = min(w, small_art_height * 3)
            page.draw(
                (w - artwidth) // 2,
                h - 2 - small_art_height,
                artwork(p, name, artwidth, small_art_height, dt, ascii_only=ascii_only, fade=factor),
            )
        if themes:
            page.at(0, h - 2, swatch(p, 1) + [(p.muted, "   " + p.primary + "   " + p.secondary)])
        elif rows:
            page.at(0, h - 2, [(p.accent2, OBJECTS.get(rows[active][0], "Cycle automatique"))])
        return
    preview_w = page.w - list_w - 4
    center = list_w + 4 + preview_w // 2
    if themes:
        name, dt, fade = sequence("home", t, "fleur", speed)
    else:
        selection = rows[active][0] if rows else "auto"
        name, dt, fade = sequence(demo_phase, t, selection, speed)
    height = max(4, min(18, h - 8, preview_w // 2))
    artwidth = min(preview_w, height * 3)
    y = 2 + max(0, (h - 7 - height) // 2)
    page.draw(
        center - artwidth // 2, y, artwork(p, name, artwidth, height, dt, ascii_only=ascii_only, fade=fade)
    )
    if themes:
        if h >= 13:
            page.at(center - 9, h - 4, swatch(p, 3))
        first = [(p.primary, "██"), (p.muted, " " + p.primary.upper())]
        second = [(p.secondary, "██"), (p.muted, " " + p.secondary.upper())]
        page.at(center - 12, h - 2, first + [("", "    ")] + second)
    else:
        text = OBJECTS.get(name, "")
        page.at(center - min(preview_w, len(text)) // 2, h - 2, [(p.muted, text)])


def activity(page, p, phase, elapsed, settings, *, label="", energy=0.5, short=False, index=0):
    name, t, fade = sequence(phase, elapsed, settings.motifs.get(phase), settings.motion, index)
    labels = {"think": "Réflexion", "speak": "Réponse", "tool": "Exécution", "home": "Accueil"}
    title = labels[phase]
    h, w = page.h, page.w
    if not h:
        return
    if phase == "speak":
        title = "Réponse"
    if phase == "tool" and label:
        title = label
    suffix = f"{int(elapsed) // 60:02d}:{int(elapsed) % 60:02d}"
    if phase == "think" and label and "étape" in label:
        suffix = label.split("·")[-1].strip() + "   " + suffix
    status = [(p.accent2 + " bold", title), (p.faint, "   " + suffix)]
    if h < 5:
        spin = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"[int(elapsed * 10) % 10]
        page.at(1, h // 2, [(p.accent2, spin + " ")] + status)
        return
    height = min(h - 2, 18 if not short else 10)
    width = min(w, 64 if name in ("onde", "infini", "helice") else height * 3)
    y = max(0, (h - height - 2) // 2)
    page.draw(
        (w - width) // 2,
        y,
        artwork(p, name, width, height, t, ascii_only=settings.tui == "ascii", energy=energy, fade=fade),
    )
    page.mid(y + height + 1, status)


@lru_cache(maxsize=12)
def rich_console(p, w):
    theme = Theme(
        {
            "markdown.h1": "bold " + p.accent2,
            "markdown.h2": "bold " + p.accent2,
            "markdown.h3": "bold " + p.fg,
            "markdown.h4": "bold " + p.fg,
            "markdown.hr": p.border,
            "markdown.item.bullet": p.accent2,
            "markdown.code": p.accent2 + " on " + p.field,
            "markdown.block_quote": p.muted,
            "markdown.link": "underline " + p.accent2,
        }
    )
    return Console(
        width=w,
        file=io.StringIO(),
        force_terminal=True,
        color_system="truecolor",
        theme=theme,
        no_color=False,
        markup=False,
        emoji=False,
        highlight=False,
        legacy_windows=False,
    )


def _render_rich(renderable, width, p):
    console = rich_console(p, width)
    segments = console.render_lines(renderable, console.options.update(width=width), pad=False)
    lines = []
    for row in segments:
        parts = []
        for seg in row:
            if seg.control or not seg.text:
                continue
            style = seg.style
            fg = p.fg
            add = ""
            if style:
                if style.color and not style.color.is_default:
                    fg = style.color.get_truecolor().hex
                if style.bold:
                    add += " bold"
                if style.italic:
                    add += " italic"
                if style.underline:
                    add += " underline"
                if style.dim:
                    fg = p.muted
                if style.bgcolor and not style.bgcolor.is_default:
                    add += " bg:" + p.panel
            # Le préfixe, l’heure et le dessin dans la marge restent hors de la sélection.
            parts.append((fg + add + " class:message", safe_text(seg.text)))
        lines.append(parts)
    return lines


@dataclass
class Entry:
    kind: str
    value: object
    timestamp: str = ""
    _cache: tuple = field(default=(), repr=False)

    def lines(self, p, width, raw=False):
        key = (p, width, raw)
        if self._cache and self._cache[0] == key:
            return self._cache[1]
        marks = {
            "user": ("❯", p.fg),
            "answer": ("✦", p.fg),
            "error": ("×", p.accent2),
            "warning": ("!", p.highlight),
            "ok": ("✓", p.accent2),
            "progress": ("·", p.fg),
            "info": (" ", p.muted),
            "tool": ("↳", p.accent),
            "tool_result": ("│", p.muted),
            "heading": ("◆", p.fg),
        }
        mark, color = marks.get(self.kind, (" ", p.muted))
        content = self.value
        if self.kind == "answer" and not raw:
            content = Markdown(
                self.value, code_theme="monokai", hyperlinks=False, inline_code_theme="ansi_dark"
            )
        elif self.kind == "table":
            headers, rows = self.value
            content = Table(
                box=None,
                padding=(0, 1),
                collapse_padding=True,
                pad_edge=False,
                header_style=p.muted + " bold",
            )
            for i, h in enumerate(headers):
                content.add_column(h, style=p.accent2 if i == 0 else p.fg, overflow="fold")
            for row in rows:
                content.add_row(*(Text(c) for c in row))
        elif self.kind == "diff":
            content = Syntax(
                self.value, "diff", theme="ansi_dark", word_wrap=True, background_color="default"
            )
        else:
            content = Text(
                str(self.value), style=color + (" bold" if self.kind == "heading" else ""), overflow="fold"
            )
        prefix_width = 3 + len(self.timestamp)
        content_width = max(4, width - prefix_width - 1)
        lines = _render_rich(content, content_width, p)
        if self.kind == "user":
            ink = p.muted
        else:
            ink = p.accent2
        for i, row in enumerate(lines):
            prefix = (
                [(p.faint, self.timestamp), (ink + " bold", f" {mark} ")]
                if i == 0
                else [("", " " * prefix_width)]
            )
            lines[i] = prefix + row
        if self.kind in ("user", "answer", "heading", "table", "diff"):
            lines.insert(0, [])
        self._cache = (key, lines)
        return lines
