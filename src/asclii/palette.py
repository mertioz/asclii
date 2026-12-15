"""Couleurs du terminal. Les tons configurés restent intacts dans chaque dessin."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from functools import cached_property, lru_cache

from .common import Problem

DEFAULT = "carmin"
PERSONAL = "personnel"

# Identifiant, libellé, pigment, reflet. Une ligne représente une palette.
TONES = """
carmin|Carmin|95152e|e34354
bordeaux|Bordeaux|70152c|cc3857
grenat|Grenat|80202a|cf5051
sang-de-boeuf|Sang de bœuf|590e1c|ab202d
rubis|Rubis|bd092f|f9446b
vermillon|Vermillon|b42921|ff6046
coquelicot|Coquelicot|d72c31|ff7561
cerise|Cerise noire|781032|dc1a55
cuivre|Cuivre|9e4929|e79364
terre-cuite|Terre cuite|ad493a|f28768
mandarine|Mandarine|db5022|ff9946
ambre|Ambre|ba630d|ffac34
or|Or ancien|b78a35|ffdf83
miel|Miel|d98f1a|ffd377
sable|Sable|a48162|e7c39b
citron|Citron|aca613|f6f677
olive|Olive|788334|c5d268
mousse|Mousse|497447|92c279
foret|Forêt|225d45|4cab71
emeraude|Émeraude|047453|1dcf87
jade|Jade|168272|56dfaa
sauge|Sauge|74937b|b7d6b3
lime|Citron vert|6db121|c5f362
matcha|Matcha|6c9c4a|b2df83
petrole|Pétrole|125868|269ead
turquoise|Turquoise|058e90|51e5cf
cyan|Cyan|088baa|38daf8
banquise|Banquise|5a9daf|bdeaf4
azur|Azur|1574d9|70c2ff
saphir|Saphir|1942b5|5a8bff
minuit|Minuit|1d2767|4964c6
indigo|Indigo|4135ad|8186ff
iris|Iris|6541bf|aa87ff
amethyste|Améthyste|803bbb|c682fb
lavande|Lavande|8870c2|d2c2ff
prune|Prune|662058|be5ba3
orchidee|Orchidée|983693|fa83df
fuchsia|Fuchsia|bb1874|ff62bf
rose|Rose poudré|be567c|ffb4c8
framboise|Framboise|b01b4b|ff608d
charbon|Charbon|41414b|9296a4
graphite|Graphite|626773|b6bac1
titane|Titane|697784|becfde
argent|Argent|8a8e97|e1e4ec
ivoire|Ivoire|a7a093|f2e7ce
sepia|Sépia|705749|bd9876
brume|Brume|788b9f|c3d3ec
mono|Monochrome|929292|e8e8e8
"""
DUETS = """
velours|Velours · rouge et or|861430|edb15c
eclipse|Éclipse · carmin et indigo|99112f|8266ff
grenadine|Grenadine · rubis et pêche|a21336|ff9a76
obsidienne|Obsidienne · rouge et acier|8d1429|92a2b9
opium|Opium · bordeaux et lilas|821639|d394f3
opera|Opéra · grenat et ivoire|891329|eed7be
dracula|Dracula · prune et écarlate|682383|ff3c54
scarabee|Scarabée · carmin et jade|991733|40d4ac
braise|Braise · mandarine et rose|ff904a|ee486b
volcan|Volcan · lave et cendre|ce341e|ab8f8c
aurore|Aurore · menthe et violet|46cdb5|9981f6
lagon|Lagon · bleu et turquoise|2d98df|2ddeb0
sakura|Sakura · rose et lilas|ee80c6|a389ff
menthe|Menthe · vert et cyan|63e998|2bb6bd
glacier|Glacier · azur et mauve|41ace6|ac8bf7
aube|Aube · or et rose|e99445|fd8cbe
savane|Savane · olive et miel|647436|ebad49
cactus|Cactus · vert et corail|518258|ff725d
toundra|Toundra · mousse et brume|57794a|9bbfda
absinthe|Absinthe · anis et menthe|a7c12f|41dcb5
pacifique|Pacifique · pétrole et or|0c727f|e4b450
mangrove|Mangrove · forêt et cuivre|27674c|db7344
lucioles|Lucioles · pin et citron|145841|edde53
perroquet|Perroquet · vert et violet|23b885|b864f3
neon|Néon · cyan et fuchsia|1cc9e0|fa43ac
abysse|Abysse · cobalt et lagon|263ca6|13cbc3
supernova|Supernova · bleu et orange|3a69ff|ff7a31
comete|Comète · indigo et sable|4b47be|ffc987
polaris|Polaris · bleu et blanc|2973ce|e0f9ff
corail|Corail · turquoise et saumon|06a999|fe8467
nacre|Nacre · brume et rose|86acca|e6a3bd
encre|Encre · marine et cuivre|244278|dc7649
solstice|Solstice · violet et ambre|8c40d6|fab143
nebuleuse|Nébuleuse · améthyste et cyan|903cb5|4ddcfa
cosmos|Cosmos · violet et pêche|6638c7|fc9784
tempete|Tempête · graphite et lavande|48586b|bb9bed
crepuscule|Crépuscule · indigo et framboise|3d3994|eb366c
sorbet|Sorbet · framboise et citron|ce367c|f8dd57
magenta|Magenta · fuchsia et bleu|ca288e|527bff
papillon|Papillon · iris et vert|8952d2|96ea74
vinyle|Vinyle · acier et rouge|667683|e03146
cafe|Café · sépia et crème|835438|e8ca9a
chrome|Chrome · graphite et cyan|697682|47dce5
kintsugi|Kintsugi · ardoise et or|545761|e4b441
pistache|Pistache · vert et vanille|89ad56|f2d594
pivoine|Pivoine · rose et sauge|db7399|9ccb93
flamme|Flamme · orange et bleu|d35816|489ae3
arctique|Arctique · gris et menthe|7b91aa|8ef1d4
"""
ALIASES = {
    "default": DEFAULT,
    "reset": DEFAULT,
    "defaut": DEFAULT,
    "rouge": DEFAULT,
    "rouge-fonce": DEFAULT,
    "dark-red": DEFAULT,
    "red": DEFAULT,
    "crimson": DEFAULT,
    "wine": "bordeaux",
    "burgundy": "bordeaux",
    "oxblood": "sang-de-boeuf",
    "sang": "sang-de-boeuf",
    "ruby": "rubis",
    "or-ancien": "or",
    "gold": "or",
    "yellow": "citron",
    "jaune": "citron",
    "orange": "mandarine",
    "green": "emeraude",
    "vert": "emeraude",
    "bleu": "azur",
    "blue": "azur",
    "navy": "minuit",
    "violet": "iris",
    "purple": "iris",
    "pink": "rose",
    "gris": "graphite",
    "grey": "graphite",
    "gray": "graphite",
    "white": "mono",
    "blanc": "mono",
    "noir": "charbon",
    "black": "charbon",
    "teal": "turquoise",
    "emerald": "emeraude",
    "peche": "#ff9b79",
}


def fold(word: str) -> str:
    return "".join(
        c
        for c in unicodedata.normalize("NFD", word.casefold().replace("œ", "oe"))
        if unicodedata.category(c) != "Mn"
    )


def slug(word: str) -> str:
    return re.sub(r"[\s_]+", "-", fold(word.strip()))


def parse_hex(value: str) -> str:
    code = value.strip().lower().removeprefix("#")
    if len(code) == 3:
        code = "".join(c * 2 for c in code)
    if not re.fullmatch("[0-9a-f]{6}", code):
        raise Problem("Couleur invalide. Utilise un nom ou un code comme #86152b.")
    return "#" + code


@lru_cache(maxsize=2048)
def rgb(value: str):
    return tuple(int(value[k : k + 2], 16) for k in (1, 3, 5))


@lru_cache(maxsize=8192)
def mix(a: str, b: str, t: float):
    t = min(1.0, max(0.0, t))
    return "#" + "".join(f"{round(c + (d - c) * t):02x}" for c, d in zip(rgb(a), rgb(b), strict=True))


def lightness(color: str) -> float:
    def channel(x):
        c = x / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = map(channel, rgb(color))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(ink: str, paper: str):
    x, y = sorted((lightness(ink), lightness(paper)))
    return (y + 0.05) / (x + 0.05)


@lru_cache(maxsize=2048)
def readable(value: str, paper: str, minimum: float = 5.0) -> str:
    if contrast(value, paper) >= minimum:
        return value
    for step in range(1, 33):
        tone = mix(value, "#ffffff", step / 32)
        if contrast(tone, paper) >= minimum:
            return tone
    return "#ffffff"


@dataclass(frozen=True)
class Palette:
    name: str
    title: str
    primary: str
    secondary: str
    group: str = "Nuances"

    @cached_property
    def bg(self):
        return mix("#070709", self.primary, 0.018)

    @cached_property
    def panel(self):
        return mix("#101013", self.primary, 0.039)

    @cached_property
    def field(self):
        return mix("#141316", self.primary, 0.052)

    @cached_property
    def active(self):
        return mix("#19191d", self.primary, 0.17)

    @cached_property
    def border(self):
        return mix("#302e34", self.primary, 0.16)

    @cached_property
    def fg(self):
        return mix("#eeeef1", self.secondary, 0.045)

    @cached_property
    def muted(self):
        return readable(mix("#a3a2aa", self.primary, 0.085), self.panel, 5.1)

    @cached_property
    def faint(self):
        return readable(mix("#88868e", self.primary, 0.085), self.panel, 4.52)

    @cached_property
    def accent(self):
        return readable(self.primary, self.field, 5.7)

    @cached_property
    def accent2(self):
        return readable(self.secondary, self.field, 6.0)

    @cached_property
    def focus(self):
        return readable(self.secondary, self.active, 5.5)

    @cached_property
    def marker(self):
        return readable(self.primary, self.panel, 3.0)

    @cached_property
    def highlight(self):
        return mix(self.accent2, "#ffffff", 0.48)

    @cached_property
    def ramp(self):
        # Réserver les tons pâles aux contours et aux reflets. L'encre
        # choisie reste la tonalité dominante, même pour les couples opposés.
        p = readable(self.primary, self.bg, 1.98)
        s = readable(self.secondary, self.bg, 2.4)
        stops = [
            mix(self.bg, p, 0.22),
            mix(self.bg, p, 0.60),
            mix(self.bg, p, 0.86),
            p,
            mix(p, s, 0.38),
            s,
            self.highlight,
        ]
        return tuple(mix(stops[i // 5], stops[i // 5 + 1], (i % 5) / 5) for i in range(30)) + (
            self.highlight,
        )

    @cached_property
    def swatches(self):
        return tuple(mix(self.primary, self.secondary, i / 5) for i in range(6))

    def __iter__(self):
        # Interface des sorties Rich et des commandes historiques.
        return iter((self.accent, self.accent2, self.fg, self.muted, self.highlight))


def _read(group, table):
    for line in table.strip().splitlines():
        ident, title, first, second = line.split("|")
        yield Palette(ident, title, parse_hex(first), parse_hex(second), group)


THEMES = {p.name: p for p in (*_read("Nuances", TONES), *_read("Duos", DUETS))}


@lru_cache(maxsize=512)
def custom(name: str, first: str, second: str = ""):
    p = parse_hex(first)
    s = parse_hex(second) if second else mix(p, "#ffffff", 0.32)
    return Palette(
        name, "Sur mesure" if name == PERSONAL else name.replace("-", " ").capitalize(), p, s, "Perso"
    )


def available(settings):
    result = THEMES.copy()
    for name, pair in settings.palettes.items():
        if (
            isinstance(pair, list)
            and len(pair) == 2
            and all(isinstance(s, str) for s in pair)
            and name not in THEMES
            and re.fullmatch(r"[a-z0-9][-a-z0-9]{0,31}", name)
        ):
            try:
                result[name] = custom(name, *pair)
            except Problem:
                pass
    return result


def current(settings):
    return available(settings).get(settings.theme, THEMES[DEFAULT])


def resolve(name: str, choices: dict):
    ident = slug(name)
    return choices.get(ALIASES.get(ident, ident))


def pigment(token: str, choices: dict):
    found = resolve(token, choices)
    if found:
        return found.primary
    return parse_hex(ALIASES.get(slug(token), token))


def store_choice(settings, palette: Palette):
    if palette.group == "Perso":
        settings.palettes[palette.name] = [palette.primary, palette.secondary]
    settings.theme = palette.name


def parse_choice(value: str, settings):
    choices = available(settings)
    single = resolve(value, choices)
    if single:
        return single
    args = value.replace("+", " ").replace(",", " ").split()
    if not args:
        raise Problem("Choisis un thème avec /themes.")
    op = fold(args[0])
    name = PERSONAL
    if op in ("save", "sauver", "enregistrer"):
        if len(args) < 2:
            raise Problem("Exemple  /themes save velours-prive #81152d #edb15c")
        name = slug(args[1])
        if (
            name in THEMES
            or name in ALIASES
            or name
            in (
                "save",
                "current",
                "list",
                "duos",
                "duo",
                "mix",
                "primary",
                "secondary",
                "show",
                "delete",
                "custom",
                "perso",
                "nuances",
                "remove",
                "reset",
                "all",
                "sauver",
                "enregistrer",
                "personnel",
                "supprimer",
                "secondaire",
                "principale",
                "primaire",
                "combo",
                "set",
                "edit",
                "creer",
                "monos",
                "ton",
                "status",
            )
            or not re.fullmatch("[a-z][a-z0-9-]{0,31}", name)
        ):
            raise Problem("Donne un nom libre de 1 à 32 lettres, chiffres ou tirets.")
        args = args[2:]
        if not args:
            old = current(settings)
            return custom(name, old.primary, old.secondary)
    elif op in ("custom", "mix", "duo", "combo", "set", "perso"):
        args = args[1:]
    elif op in ("primary", "secondary", "primaire", "principale", "secondaire"):
        if len(args) != 2:
            raise Problem("Exemple  /themes primary #81152d")
        old = current(settings)
        value = pigment(args[1], choices)
        if op in ("primary", "primaire", "principale"):
            return custom(name, value, old.secondary)
        return custom(name, old.primary, value)
    if not 1 <= len(args) <= 2:
        raise Problem("Exemples  /themes carmin   /themes bordeaux or   /themes #851329 #fa8091")
    return custom(name, *(pigment(tok, choices) for tok in args))
