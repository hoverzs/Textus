"""Vágóasztal MI-segéd — mintaválaszok a hálózat nélküli bemutatóhoz.

Előre megírt minták, nem MI-válaszok. Ugyanazon a kérésen és
válaszellenőrzésen mennek át, mint az élő hívás. Minden minta egy ötlethez
tartozik (igeszakasz, módszer, kapaszkodó); ahol nincs ilyen, egy rövid,
nyíltan megjelölt helykitöltő jön.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from cutting_table_helper import HelperRequest


@dataclass(frozen=True)
class _Sample:
    head: str  # könyv és fejezet a versfeliratból
    method: str
    cue: str  # az ötlet kapaszkodójában vagy tanácsában álló szó
    verses: tuple[int, ...]
    link: str
    variants: tuple[tuple[str, str], ...] = ()
    limit: str | None = None


_SAMPLES = (
    _Sample(
        "Lk 15,",
        "elmarado",
        "béreseid",
        (19, 20, 21),
        "A fiú úton még egy ajánlattal készül: béresként is megelégedne. Az apja közben elindul felé. "
        "Mire a fiú megszólal, ez az ajánlat már nem hangzik el.",
        (
            (
                "ige_szavaival",
                "A fiú már tudja, mit fog mondani. Az apja meglátja, és futni kezd. "
                "A mondat végét, a bérest, már nem halljuk.",
            ),
            ("nezopont", "Az apa még nem hallotta, mivel jön haza a fia. Csak azt látta, hogy jön. És elindult."),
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
            (
                "ige_szavaival",
                "Megszánta, elébe futott, átölelte és megcsókolta. Mikor mondja el a fiú az apjának, hogy vétkezett? Az ölelés után.",
            ),
        ),
    ),
    _Sample(
        "Lk 15,",
        "fogalom",
        "kegyelem",
        (20, 21),
        "A gondolatod a kegyelemről beszél. Az igében ez először nem szó, hanem csók: a fiú még el sem kezdte, "
        "amit mondani akart.",
        (("ige_szavaival", "Az apja megcsókolja. A fiú csak ezután kezd bele abba, amit útközben kigondolt."),),
        "A fiú ekkor már úton volt hazafelé. Ne mondd úgy, mintha el sem indult volna.",
    ),
    _Sample(
        "Lk 15,",
        "parhuzam",
        "kegyelem",
        (20,),
        "A fiú már úton van, de a találkozásban az apa lép először: elébe fut. Mai helyzet akkor illik mellé, "
        "ha abban is az mozdul előbb, akit megbántottak.",
        (
            (
                "elkepzelt",
                "Képzeld el, hogy évek óta nem beszéltek. Te a kapu előtt még a szavakat keresed, ő pedig már nyitja az ajtót.",
            ),
        ),
        "Emberek békülése csak hasonlít erre. A kapunál engedd el a képet, és térj vissza az apához.",
    ),
    _Sample(
        "Lk 15,",
        "nezopont",
        "szolga",
        (22,),
        "A szolgák csak a parancsot hallják, és teszik, amit az apa mond. A fiú fogadtatása így az ő kezükben "
        "is láthatóvá válik.",
        (("nezopont", "A szolga annyit hall: a legszebb ruhát, és hamar. Az ő kezéből kerül a ruha a fiúra."),),
        "A szolga gondolatairól az ige nem beszél. Ezt hagyd nyitva.",
    ),
    _Sample(
        "Lk 15,",
        "hiany",
        "senki",
        (16, 22),
        "A távoli vidéken senki sem ad neki. Otthon az apja adat rá ruhát, gyűrűt és sarut. "
        "Az üres hely előkészíti, amit később kap.",
        (("ige_szavaival", "Éhes volt, és senki sem adott neki. Otthon az apja szól, hogy hozzák a ruhát, és adják rá."),),
    ),
    _Sample(
        "Mk 4,",
        "szo_es_hatas",
        "némulj",
        (38, 39, 40),
        "A tanítványok kérdeznek, Jézus pedig előbb a viharhoz szól, és csak azután hozzájuk. "
        "A csend tehát előbb lesz meg, mint a válasz.",
        (
            (
                "ige_szavaival",
                "Felébresztik, mert attól félnek, hogy elvesznek. Jézus előbb nem hozzájuk szól, hanem a szélhez. És csend lesz.",
            ),
        ),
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


def _sample(request: HelperRequest) -> dict[str, Any]:
    base, idea = request.base, request.chosen
    assert idea is not None  # ötlet nélkül nem indul kérés
    has_own_text = len(base.pieces) > len(request.other_ids)
    by_number = {v.number: v for v in base.verses}
    shown = f"{idea.place} {idea.anchor} {idea.detail} {idea.advice}".casefold()
    rest = {"kartya": None, "kartya_kapcsolat": None}
    for sample in _SAMPLES:
        if sample.method != idea.method or sample.cue.casefold() not in shown or not (sample.variants or has_own_text):
            continue
        if all(n in by_number and by_number[n].label.startswith(sample.head) for n in sample.verses):
            return {
                "osszefugges": sample.link,
                "forrasok": [by_number[n].id for n in sample.verses],
                "hagyd_igy": not sample.variants,
                "valtozatok": [{"jelleg": kind, "szoveg": text} for kind, text in sample.variants],
                "kep_hatara": sample.limit,
                **rest,
            }
    return {
        "osszefugges": f"Ehhez az ötlethez még nincs kidolgozott minta. Élőben itt állna, hogyan kapcsolódik "
        f"a gondolatodhoz ez: {idea.title}.",
        "forrasok": [base.verses[0].id] if base.verses else [],
        "hagyd_igy": False,
        "valtozatok": [
            {"jelleg": request.kinds[0], "szoveg": "Itt egy-két kimondható mondat állna, a te gondolatodból és az igéből."}
        ],
        "kep_hatara": None,
        **rest,
    }


def demo_generate_fn(request: HelperRequest) -> Callable[..., str]:
    return lambda _prompt, **_kwargs: json.dumps(_sample(request), ensure_ascii=False)


__all__ = ["demo_generate_fn"]
