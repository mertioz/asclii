from __future__ import annotations

import io
import json

import pytest
from rich.console import Console

from asclii import views
from asclii.application import App
from asclii.common import Problem
from asclii.motion import OBJECTS, SEQUENCES, painting, sequence
from asclii.palette import DEFAULT, THEMES, available, contrast, current, parse_choice, store_choice
from asclii.picker import Picker
from asclii.state import Settings
from asclii.ui import UI, Activity


def geometry(rows):
    return tuple("".join(ch for _, ch in line) for line in rows)


def test_defaults_and_palette_contrast():
    cfg = Settings()
    assert cfg.theme == "carmin" and cfg.pet == "off"
    assert current(cfg).primary == "#95152e"
    assert len(THEMES) == 96 and len({(p.primary, p.secondary) for p in THEMES.values()}) == 96
    assert sum(p.group == "Duos" for p in THEMES.values()) == 48
    for p in [*THEMES.values(), parse_choice("#010101 #000000", cfg)]:
        assert int(p.bg[1:3], 16) < 20
        assert contrast(p.accent, p.field) >= 4.5
        assert contrast(p.accent2, p.field) >= 4.5
        assert contrast(p.muted, p.panel) >= 4.5
        assert contrast(p.faint, p.panel) >= 4.5
        assert contrast(p.focus, p.active) >= 4.5
        assert contrast(p.fg, p.active) >= 7
        assert len(p.ramp) == 31


@pytest.mark.parametrize(
    "text,primary,secondary",
    [
        ("rouge foncé", "#95152e", "#e34354"),
        ("mix forêt azur", "#225d45", "#1574d9"),
        ("#811 #FA2", "#881111", "#ffaa22"),
        ("bordeaux+or", "#70152c", "#b78a35"),
        ("#abCCfe, #082117", "#abccfe", "#082117"),
        ("duo velours lagon", "#861430", "#2d98df"),
        ("eclipse", "#99112f", "#8266ff"),
    ],
)
def test_palette_inputs(text, primary, secondary):
    p = parse_choice(text, Settings())
    assert (p.primary, p.secondary) == (primary, secondary)


@pytest.mark.parametrize(
    "value",
    [
        "#12",
        "#aaazzz",
        "file://bad",
        "#aaaaaa #abffff #111111",
        "mix noir inconnu",
        "save carmin #224466 #334455",
        "save ../test",
        "save",
        "primary invisible",
        "xyz;#8800ff",
    ],
)
def test_invalid_colors_leave_configuration_untouched(value):
    cfg = Settings()
    with pytest.raises(Problem):
        parse_choice(value, cfg)
    assert cfg.theme == DEFAULT and not cfg.palettes


def test_save_user_palette_reload_and_reset(env):
    app = App(env.store, UI(env.store.config, interactive=False), env.s, client=env.client)
    try:
        for line in ("/themes #641324 #0099ff", "/themes secondary #ffd88e", "/themes save Cerise-Or"):
            app.execute(line)
        cfg = Settings.load(env.home)
        assert current(cfg).primary == "#641324" and current(cfg).secondary == "#ffd88e"
        assert cfg.theme == "cerise-or"
        app.execute("/themes reset")
        assert app.cfg.theme == "carmin" and "cerise-or" in available(app.cfg)
        app.execute("/themes cerise-or")
        app.execute("/themes delete cerise-or")
        assert app.cfg.theme == "carmin" and "cerise-or" not in app.cfg.palettes
        app.execute("/animations réflexion atome")
        app.execute("/animations réponse hélice")
        app.execute("/animations calme")
        reloaded = Settings.load(env.home)
        assert reloaded.motifs == {"think": "atome", "speak": "helice"} and reloaded.motion == "calme"
        assert not env.requests
    finally:
        app.close()


def test_picker_is_sandboxed_until_accept():
    cfg = Settings()
    picker = Picker("theme", cfg, current(cfg))
    picker.refresh("duo")
    assert len(picker.rows) == 48
    picker.move(1)
    assert current(cfg).name == "carmin"
    picker.change_tab(1)
    picker.refresh("#a86224")
    picker.change_tab(1)
    picker.refresh("#657aea")
    preview = picker.result()
    assert preview.primary == "#a86224" and preview.secondary == "#657aea"
    assert cfg.theme == "carmin" and cfg.palettes == {}
    store_choice(cfg, preview)
    assert current(cfg) == preview


@pytest.mark.parametrize("name", OBJECTS)
@pytest.mark.parametrize("as_ascii", [False, True])
def test_each_scene_moves_including_when_fixed(name, as_ascii):
    p = THEMES["carmin"]
    frames = []
    for t in (0.0, 0.31, 0.84, 3.8, 11.0, 127.8, 86402.6):
        scene, dt, fade = sequence("think", t, name)
        assert scene == name
        frame = geometry(painting(name, 36, 13, dt, p, ascii_only=as_ascii, fade=fade))
        assert len(frame) == 13 and all(len(line) == 36 for line in frame)
        assert all(line.isascii() for line in frame) if as_ascii else any(not s.isascii() for s in frame)
        assert len("".join(frame).strip()) > 12
        frames.append(frame)
    assert len(set(frames)) >= 6


def test_cyclic_lys_and_sequences_never_go_blank():
    p = THEMES["carmin"]
    assert painting("fleur", 49, 19, 1.5, p) == painting("fleur", 49, 19, 11.5, p)
    assert painting("fleur", 49, 19, 10.0, p) == painting("fleur", 49, 19, 0.0, p)
    assert painting("fleur", 49, 19, 9.92, p) != painting("fleur", 49, 19, 0.0, p)
    for phase in ("think", "speak"):
        names = set()
        for i in range(100):
            name, dt, factor = sequence(phase, i / 2)
            names.add(name)
            assert factor >= 0.5
        assert names == set(SEQUENCES[phase])


@pytest.mark.parametrize("width,height", [(23, 7), (38, 9), (56, 21), (66, 12), (90, 24), (150, 40)])
def test_responsive_views_do_not_wrap(width, height):
    cfg = Settings()
    p = current(cfg)
    picker = Picker("theme", cfg, p)
    for view in ("menu", "landing", "choice", "working"):
        paper = views.Sheet(width, height)
        if view == "menu":
            views.menu(paper, p, "Choix", [("/éléphant", "Très longue description de test. " * 3)] * 40, 32)
        elif view == "landing":
            views.start_page(paper, p, 0.85, cfg, False)
        elif view == "choice":
            views.selector(
                paper,
                p,
                "Thèmes",
                [(r.value, r.label, r.paint) for r in picker.rows],
                10,
                picker.tabs(),
                0,
                1.6,
                themes=True,
            )
        else:
            views.activity(paper, p, "think", 223.0, cfg)
        assert len(paper.lines) == height
        assert all(views.cells(row) <= width for row in paper.lines)
        assert "ASCLII" not in str(paper.lines)


def test_speaking_uses_live_input_without_resetting_clock():
    active = Activity("agent", "think", 0.0)
    active.push("Bonjour")
    assert active.phase == "speak"
    first = active.since
    active.push(" à toi")
    assert first == active.since
    assert active.power(first) > active.power(first + 5.0)
    active.prepare_audio(b"\x00\x00" * 1200 + b"\xff\x5f" * 1200)
    assert active.power(active.since) < active.power(active.since + 0.06)


def test_json_and_plain_do_not_emit_animation(env, capsys):
    ui = UI(env.store.config, json_mode=True)
    ui.busy("question", phase="think")
    ui.delta("ok")
    ui.stop_busy()
    assert ui.screen is None and ui.live is None
    data = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [r["type"] for r in data] == ["working", "delta"]
    buf = io.StringIO()
    ui = UI(env.store.config, plain=True, interactive=False, console=Console(file=buf))
    ui.busy("test")
    ui.answer("abc")
    assert buf.getvalue().strip() == "abc"
