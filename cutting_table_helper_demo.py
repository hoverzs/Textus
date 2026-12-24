"""Vágóasztal ötletelő — mintaválaszok a hálózat nélküli bemutatóhoz.

Előre megírt minták, nem MI-válaszok. Ugyanazon a kérésen és idézetvizsgálaton
mennek át, mint az élő hívás. Ha az üzenethez nincs minta, egy rövid, nyíltan
megjelölt helykitöltő jön. A „pontatlan” szóra a bemutató egy szándékosan
elrontott idézetet ad, hogy a jelölés is kipróbálható legyen.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from cutting_table_helper import HelperRequest

_ELABORATE = ("dolgoz", "folytas", "írd meg", "fejtsd ki")


@dataclass(frozen=True)
class _Sample:
    head: str  # könyv és fejezet a versfeliratból
    method: str
    cue: str  # az ötlet kapaszkodójában vagy tanácsában álló szó
    verses: tuple[int, ...]
    link: str
    says: tuple[str, ...] = ()
    limit: str = ""


_SAMPLES = (
    _Sample(
        "Lk 15,",
        "elmarado",
        "béreseid",
        (19, 20, 21),
        "A fiú úton még egy ajánlattal készül: béresként is megelégedne. Az apja közben elindul felé. "
        "Mire a fiú megszólal, ez az ajánlat már nem hangzik el.",
        (
            "A fiú már tudja, mit fog mondani. Az apja meglátja, és futni kezd. A mondat végét, a bérest, már nem halljuk.",
            "Az apa még nem hallotta, mivel jön haza a fia. Csak azt látta, hogy jön. És elindult.",
        ),
        "Azt, hogy miért marad el a félmondat, az ige nem mondja ki. Ezt hagyd meg kérdésnek.",
    ),
    _Sample(
        "Lk 15,",
        "lanc",
        "futott",
        (17, 18, 19, 20, 21),
        "A fiú a 17–20. versben magába száll és elindul hazafelé. Az apja a 20. versben átöleli, a fiú pedig "
        "a 21. versben mondja el neki, hogy vétkezett. Itt azt tudod megmutatni, hogy az ölelés megelőzi a kimondott vallomást.",
        (
            "Megszánta, elébe futott, átölelte és megcsókolta. Mikor mondja el a fiú az apjának, hogy vétkezett? Az ölelés után.",
        ),
    ),
    _Sample(
        "Lk 15,",
        "fogalom",
        "kegyelem",
        (20, 21),
        "A gondolatod a kegyelemről beszél. Az igében ez először nem szó, hanem csók: a fiú még el sem kezdte, "
        "amit mondani akart.",
        ("Az apja megcsókolja. A fiú csak ezután kezd bele abba, amit útközben kigondolt.",),
        "A fiú ekkor már úton volt hazafelé. Ne mondd úgy, mintha el sem indult volna.",
    ),
    _Sample(
        "Lk 15,",
        "parhuzam",
        "kegyelem",
        (20,),
        "A fiú már úton van, de a találkozásban az apa lép először: elébe fut. Mai helyzet akkor illik mellé, "
        "ha abban is az mozdul előbb, akit megbántottak.",
        ("Képzeld el, hogy évek óta nem beszéltek. Te a kapu előtt még a szavakat keresed, ő pedig már nyitja az ajtót.",),
        "Emberek békülése csak hasonlít erre. A kapunál engedd el a képet, és térj vissza az apához.",
    ),
    _Sample(
        "Lk 15,",
        "nezopont",
        "szolga",
        (22,),
        "A szolgák csak a parancsot hallják, és teszik, amit az apa mond. A fiú fogadtatása így az ő kezükben "
        "is láthatóvá válik.",
        ("A szolga annyit hall: a legszebb ruhát, és hamar. Az ő kezéből kerül a ruha a fiúra.",),
        "A szolga gondolatairól az ige nem beszél. Ezt hagyd nyitva.",
    ),
    _Sample(
        "Lk 15,",
        "hiany",
        "senki",
        (16, 22),
        "A távoli vidéken senki sem ad neki. Otthon az apja adat rá ruhát, gyűrűt és sarut. "
        "Az üres hely előkészíti, amit később kap.",
        ("Éhes volt, és senki sem adott neki. Otthon az apja szól, hogy hozzák a ruhát, és adják rá.",),
    ),
    _Sample(
        "Mk 4,",
        "szo_es_hatas",
        "némulj",
        (38, 39, 40),
        "A tanítványok kérdeznek, Jézus pedig előbb a viharhoz szól, és csak azután hozzájuk. "
        "A csend tehát előbb lesz meg, mint a válasz.",
        ("Felébresztik, mert attól félnek, hogy elvesznek. Jézus előbb nem hozzájuk szól, hanem a szélhez. És csend lesz.",),
        "Ne ígérd, hogy minden mai vihar azonnal elül. Itt az a kérdés, ki van a hajóban.",
    ),
    _Sample(
        "1Thessz 5,",
        "felszolitas",
        "",
        (16, 17, 18),
        "Ez a három felszólítás rövid, és önmagában is megáll. Mindegyik után jöhet egy lélegzetnyi csend. "
        "Kép nélkül közelebb marad ahhoz, ahogyan az ige is szól.",
    ),
)


# Szabad ötletelés egyetlen szakaszhoz: (a válaszhoz illő szavak, válasz).
_TALK = (
    (
        ("kezdés", "ötlet", "irány"),
        """**1. Az útról.** Kezdd a fiúval, aki menet közben a mondókáját gyakorolja. Mindenki tudja, milyen fejben próbálni egy nehéz mondatot.

> Fölkel, elindul, és minden lépésnél igazít egy kicsit azon, amit az apjának mondani fog.

**2. A házból.** Elképzelt jelenet: valaki az udvaron abbahagyja a munkát, mert ilyet még nem látott. A ház ura fut.

> Elképzelem, hogy az egyik szolga kezében megáll a munka. A gazda fut. Miért fut?

**3. A legvégéről.** Kezdd a lakoma zajával, és csak azután kérdezd meg, ki az, akinek mindez szól.

Melyikben hallod meg inkább azt, amit vasárnap mondani szeretnél?""",
    ),
    (
        ("nézőpont", "szolga", "helyéről"),
        """Elképzelt jelenet: a szolga, akinek hoznia kell a ruhát. Semmit nem magyaráznak meg neki, csak annyit hall, hogy hamar.

> Elképzelem a szolgát, ahogy a legszebb ruhával a karján visszafelé siet. Nem tudja, mi történt. Csak azt látja, kire adják rá.

Mit kérdezne ez a szolga este a többiektől?""",
    ),
)


def _misquote(request: HelperRequest) -> str:
    """Egy pontos és egy szándékosan felcserélt szórendű idézet a betöltött versekből."""
    verse = next((v for v in request.base.verses if len(v.text.split()) >= 4), None)
    if verse is None:
        return "Ehhez előbb tölts be egy igeszakaszt."
    first = verse.text.split()[:5]
    wrong = [first[1], first[0], *first[2:]]
    return (
        f"Ez az idézet pontos: „{' '.join(first).rstrip(',.;:')}” ({verse.label}).\n\n"
        f"> Így hangzik el: „{' '.join(wrong).rstrip(',.;:')}” ({verse.label}).\n\n"
        "> Ez a mondat bibliai idézet nélkül is elmondható, ezért használható marad."
    )


def _answer(request: HelperRequest, message: str) -> str:
    asked, idea = message.casefold(), request.chosen
    if "pontatlan" in asked:
        return _misquote(request)
    by_number = {v.number: v for v in request.base.verses}

    def loaded(head: str, numbers: tuple[int, ...]) -> bool:
        return all(n in by_number and by_number[n].label.startswith(head) for n in numbers)

    if idea is not None and any(word in asked for word in _ELABORATE):
        shown = f"{idea.place} {idea.anchor} {idea.detail} {idea.advice}".casefold()
        for sample in _SAMPLES:
            if sample.method == idea.method and sample.cue.casefold() in shown and loaded(sample.head, sample.verses):
                return "\n\n".join(p for p in (sample.link, *(f"> {s}" for s in sample.says), sample.limit) if p)
    if loaded("Lk 15,", (17, 18, 19, 20, 21, 22)):
        for words, text in _TALK:
            if any(word in asked for word in words):
                return text
    before = f" Az eddigi {len(request.history)} üzenetváltást is figyelembe venné." if request.history else ""
    about = f" A látható ötlet: {idea.title}." if idea else ""
    return (
        f"Ehhez az üzenethez nincs előre megírt minta. Élőben itt jönne a felelet arra, amit kértél.{before}{about}\n\n"
        "> Itt egy-két kimondható mondat állna, a te gondolatodból és az igéből."
    )


def demo_generate_fn(request: HelperRequest, message: str) -> Callable[..., str]:
    return lambda _prompt, **_kwargs: _answer(request, message)


__all__ = ["demo_generate_fn"]
