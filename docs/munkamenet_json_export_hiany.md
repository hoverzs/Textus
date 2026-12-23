# Javítandó: a „Munkamenet mentése (.json)” nem viszi a teljes munkát

**Állapot:** részben javítva. Az Íróasztal kézirata és kivonatai (`writing_desk`) 2026-12-23 óta benne vannak a fájlban. A többi hiány nyitott, külön javítandó feladat. A Vágóasztal fejlesztése során derült ki, és nem része annak (2026-12-21, b56a2bc).

## A hiba

A Beállítások „Munkamenet mentése és betöltése” része azt írja, hogy „a teljes műhely-állapot” egy fájlba menthető. A letöltött JSON viszont a `workspace_data.build_workspace_payload()` szűkebb kulcskészletéből készül:

- `WORKSPACE_STR_KEYS` és `WORKSPACE_LIST_KEYS`,
- `sermon_workshop`,
- 2026-12 óta a `cutting_table` (Vágóasztal).

**Kimarad** a teljes projektmentés (`build_project_data`) több tartós része:

| Kulcs | Mi vész el |
|---|---|
| `writing_desk_chat` | Az Íróasztal Segítő chatje |
| `text_workshop` | A Textusműhely (textus fő gondolata, felismerések, összegzés) |
| `occasion_context` | Az alkalmi háttér |
| `series_cadence`, `series_weeks` | A sorozattervező beállításai |

A javítás előtt mentett fájlokban a kézirat nincs benne, ezért azok visszatöltése továbbra is **üres Íróasztalt** ad (`app.py`, `deserialize_workspace`). A `text_workshop` és az `occasion_context` csak akkor íródik felül, ha a fájlban szerepel, ezért ezeknél az előző munka értéke bent maradhat. Ez másik irányú hiba: idegen tartalom szivároghat át.

## Kit érint

Leginkább a bejelentkezés nélküli felhasználót, akinek a fájl az egyetlen mentési módja. A bejelentkezett felhasználó felhőmentése (`build_project_data`) teljes.

## Javasolt javítás

1. A `build_workspace_payload` vigye a `build_project_data` összes beágyazott kulcsát (`PROJECT_NESTED_KEYS`) és a sorozatmezőket is. Egyszerűbb, ha a JSON-export maga is a `build_project_data`-ra épül, és csak az `_app`/`_version`/`_saved_at` metaadattal egészül ki.
2. A `deserialize_workspace` minden beágyazott kulcsot a projektbetöltés (`_apply_project_data_to_session`) mintájára állítson be. Hiányzó kulcsnál üres alapérték kerüljön be, és minden érintett felületnél fusson le a resync.
3. A régi, szűkebb fájlok betöltése továbbra is működjön. A hiányzó kulcs üres alapértéket jelent, de erről adjunk rövid figyelmeztetést, ha a felhasználónak volt Íróasztal-kézirata.
4. Tesztek: teljes oda-vissza út a JSON-fájlon át mindegyik kulccsal, régi (szűkebb) fájl betöltése és projektváltás utáni szivárgásmentesség.

## Mit nem érint

A felhőbe mentett projektek (`project_data`) teljesek, ott nincs adatvesztés.
