"""Assemble le guide autonome pour consultation locale, sans serveur ni CDN."""

from __future__ import annotations

import base64
import html
import re

from guide import load_commands, root  # noqa: E402
from markdown_it import MarkdownIt


def main():
    md = MarkdownIt("commonmark", {"html": False}).enable("table")
    guide = (root / "README.md").read_text("utf-8")
    page = (root / "packaging" / "manual.html").read_text("utf-8")
    reg = load_commands()
    rows = []
    groups = []
    for name, c in sorted(reg.commands.items()):
        if c.group not in groups:
            groups.append(c.group)
        aliases = " ".join("/" + alias for alias in c.aliases)
        usage = (" " + html.escape(c.usage)) if c.usage else ""
        rows.append(
            f'<article data-group="{html.escape(c.group)}"><div><code>/{html.escape(name)}</code><span>{usage}</span></div>'
            f'<p>{html.escape(c.help)}</p><small>{html.escape(aliases)}</small><button aria-label="Copier /{html.escape(name)}" data-copy="/{html.escape(name)}">Copier</button></article>'
        )
    options = "".join("<option>" + html.escape(g) + "</option>" for g in sorted(groups))
    body = md.render(guide[guide.index("## Contrôler ASCLII") :])
    sections = []
    anchors = []
    for i, chunk in enumerate(re.split(r"(?=<h2>)", body)):
        if not chunk.strip():
            continue
        title = re.match(r"<h2>(.+?)</h2>", chunk)[1]
        anchors.append(f'<a href="#guide-{i}">{title}</a>')
        sections.append(f'<section id="guide-{i}">{chunk}</section>')
    for key, name, filename in (
        ("mesures", "Mesures avant / après", "mesures.md"),
        ("addons", "Extensions", "extensions.md"),
        ("dev", "Installation et tests", "developpement.md"),
    ):
        text = (root / "docs" / filename).read_text(encoding="utf-8")
        content = (
            md.render(text)
            .replace("<h2>", "<h3>")
            .replace("</h2>", "</h3>")
            .replace("<h1>", "<h2>")
            .replace("</h1>", "</h2>")
        )
        sections.append(f'<section id="{key}">{content}</section>')
        anchors.append(f'<a href="#{key}">{name}</a>')
    image = base64.b64encode((root / "docs" / "apercu.png").read_bytes()).decode()
    for key, value in {
        "NAV": "".join(anchors),
        "CONTENT": "".join(sections),
        "ROWS": "".join(rows),
        "IMAGE": image,
        "VIDEO": base64.b64encode((root / "docs" / "demo.mp4").read_bytes()).decode(),
        "OPTIONS": options,
        "COUNT": str(len(rows)),
        "ALIASES": str(len(reg.lookup) - len(rows)),
    }.items():
        page = page.replace("{{" + key + "}}", value)
    (root / "docs" / "guide.html").write_text(page, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
