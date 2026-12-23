"""Vágóasztal MI-segéd — mintaválaszok a hálózat nélküli bemutatóhoz.

Előre megírt minták, nem MI-válaszok. Ugyanazon a kérésen és
válaszellenőrzésen mennek át, mint az élő hívás. Három igeszakaszhoz van
kidolgozott minta, máshol az első megfigyelésből készül egy rövid.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from typing import Any

from cutting_table_helper import HelperRequest

# (könyv és fejezet a versfeliratból, szükséges versek) → válasz versszámokkal
_SAMPLES: tuple[tuple[str, tuple[int, ...], Mapping[str, Any]], ...] = (
    (
        "Lk 15,",
        (19, 20, 21),
        {
            "osszefugges": "A fiú úton még egy ajánlattal készül: béresként is megelégedne. Az apja közben elindul "
            "felé. Mire a fiú megszólal, ez az ajánlat már nem hangzik el. A kegyelem itt mozdulatokban látszik, "
            "és ezek megelőzik a fiú szavait.",
            "forrasok": (19, 20, 21),
            "modszer": "elhallgatas",
            "hagyd_igy": False,
            "valtozatok": [
                {
                    "jelleg": "ige_szavaival",
                    "szoveg": "A fiú már tudja, mit fog mondani. Az apja meglátja, és futni kezd. "
                    "A mondat végét, a bérest, már nem halljuk.",
                },
                {
                    "jelleg": "nezopont",
                    "szoveg": "Az apa még nem hallotta, mivel jön haza a fia. Csak azt látta, hogy jön. És elindult.",
                },
            ],
            "kep_hatara": "Azt, hogy miért marad el a félmondat, az ige nem mondja ki. Ezt hagyd meg kérdésnek.",
        },
    ),
    (
        "Mk 4,",
        (38, 39, 40),
        {
            "osszefugges": "A tanítványok kérdeznek, Jézus pedig előbb a viharhoz szól, és csak azután hozzájuk. "
            "A csend tehát előbb lesz meg, mint a válasz. Ez a sorrend maga is hallható.",
            "forrasok": (38, 39, 40),
            "modszer": "hang",
            "hagyd_igy": False,
            "valtozatok": [
                {
                    "jelleg": "ige_szavaival",
                    "szoveg": "Felébresztik, mert attól félnek, hogy elvesznek. Jézus előbb nem hozzájuk szól, "
                    "hanem a szélhez. És csend lesz.",
                }
            ],
            "kep_hatara": "Ne ígérd, hogy minden mai vihar azonnal elül. Itt az a kérdés, ki van a hajóban.",
        },
    ),
    (
        "1Thessz 5,",
        (16, 17, 18),
        {
            "osszefugges": "Ez a három felszólítás rövid, és önmagában is megáll. Mindegyik után jöhet egy lélegzetnyi "
            "csend. Kép nélkül közelebb marad ahhoz, ahogyan az ige is szól.",
            "forrasok": (16, 17, 18),
            "modszer": "kozvetlen",
            "hagyd_igy": True,
            "valtozatok": [],
            "kep_hatara": None,
        },
    ),
)


def _sample(request: HelperRequest) -> dict[str, Any]:
    base = request.base
    has_own_text = len(base.pieces) > len(request.other_ids)
    by_number = {v.number: v for v in base.verses}
    for head, needed, sample in _SAMPLES:
        if all(n in by_number and by_number[n].label.startswith(head) for n in needed):
            if sample["hagyd_igy"] and not has_own_text:
                continue
            return {
                **sample,
                "forrasok": [by_number[n].id for n in sample["forrasok"]],
                "kartya": None,
                "kartya_kapcsolat": None,
            }
    finding = request.findings[0].split(":", 1)[0] if request.findings else "a fő gondolatod"
    return {
        "osszefugges": f"Ez egy mintaválasz. Élőben itt állna, hogyan kapcsolódik a gondolatodhoz ez a megfigyelés: {finding}.",
        "forrasok": [base.verses[0].id] if base.verses else [],
        "modszer": "reszlet",
        "hagyd_igy": False,
        "valtozatok": [
            {"jelleg": "ige_szavaival", "szoveg": "Itt egy-két kimondható mondat állna, a te gondolatodból és az igéből."}
        ],
        "kartya": None,
        "kartya_kapcsolat": None,
        "kep_hatara": None,
    }


def demo_generate_fn(request: HelperRequest) -> Callable[..., str]:
    return lambda _prompt, **_kwargs: json.dumps(_sample(request), ensure_ascii=False)


__all__ = ["demo_generate_fn"]
