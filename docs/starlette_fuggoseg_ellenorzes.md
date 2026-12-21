# Ellenőrizendő: Starlette-verzió a Streamlit 1.58 mellett

**Állapot:** nyitott, külön ellenőrizendő feladat. A Vágóasztal 1.58-as kompatibilitási ellenőrzésekor derült ki (2026-12-21). Nem része a Vágóasztalnak, és egyelőre a függőségek sem változtak.

## Megfigyelés

A Vágóasztalt külön virtuális környezetben próbáltam ki, amely tisztán a `requirements.txt` alapján települt (`streamlit==1.58.0`). A helyi szerver naplójában ilyenkor ASGI-hibák jelentek meg:

```
RuntimeError: Expected ASGI message 'http.response.start', but got 'http.response.body'.
```

- A hibák a Streamlit beépített Starlette-szerverének válaszútvonalain keletkeztek: statikus fájl kiszolgálásakor (`starlette_static_routes` → `staticfiles`) és egy egyszerű HTTP-válasznál (`routing` → `responses`). Mindkét esetben átmentek a gzip-köztes rétegen (`starlette_gzip_middleware`).
- Az alkalmazás szkriptjéből (`app.py`, Vágóasztal-modulok) egyik hívási lánc sem indul.
- A felületen nem jelent meg hiba, a böngészőkonzol üres volt, és az ellenőrzött folyamatok mind működtek.

## Valószínű ok

A Streamlit 1.58 csak alsó korlátot ad a szerverfüggőségeire: `starlette>=0.40.0` és `uvicorn>=0.30.0`. Felső korlát nincs, és a `requirements.txt` sem rögzíti őket, ezért a pip a legfrissebb kiadásokat telepíti.

| Környezet | streamlit | starlette | uvicorn | Hiba a naplóban |
|---|---|---|---|---|
| Friss venv a `requirements.txt` alapján | 1.58.0 | 1.11.2 | 0.58.0 | igen |
| Helyi fejlesztői környezet | 1.64.0 | 1.2.1 | 0.48.0 | nem |

A két környezet több ponton is eltér, ezért az okot még nem bizonyítottam, csak ez a legvalószínűbb.

## Miért fontos

Ha az éles környezet (Streamlit Community Cloud) telepítéskor szintén a legújabb Starlette-et húzza be, ugyanez a hiba élesben is előfordulhat. Ott a látható hatás is más lehet, például egy-egy statikus erőforrás hiányos betöltése.

## Javasolt ellenőrzés (még nincs elvégezve)

1. Az éles telepítési naplóból kiolvasni, ténylegesen melyik `starlette` és `uvicorn` verzió települ.
2. Ugyanabban a 1.58-as környezetben, csak a `starlette` verziót cserélve (például 1.2.1-re), megnézni, eltűnik-e a hiba. Így eldől, hogy a Starlette okozza-e.
3. Megnézni, hogy a hiba csak megszakított kapcsolatnál jön-e elő (például amikor a böngésző betöltés közben bezárja a fület), vagy normál használatkor is.
4. Ha az ok igazolódik, dönteni a javításról: vagy felső korlát a `requirements.txt`-ben (`starlette<…`), vagy Streamlit-frissítés. A `requirements.txt` megjegyzése szerint 1.59-től változik a `st.tabs` DOM-ja, ezért a frissítés külön felületi ellenőrzést igényel.

## Visszaállítás

Mivel most semmi nem változott, nincs mit visszaállítani. Az ellenőrzéshez használt elkülönített venv a munkamenet ideiglenes mappájában van, a projektet nem érinti.
