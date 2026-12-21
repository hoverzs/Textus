# Vágóasztal: fejlesztési jegyzet

Opcionális főfül a sorrendben: Textusműhely → Igehirdetési műhely → **Vágóasztal** → Íróasztal. A lelkész a vázlata külön munkapéldányán dolgozik. Az eredeti vázlat és a közvetlen Íróasztal-átadás változatlan marad.

## Modulok

| Fájl | Szerep |
|---|---|
| `cutting_table_data.py` | Tartós adatmodell (Streamlit nélkül): normalizálás, munkapéldány készítése, aktív példány |
| `cutting_table_source.py` | A forrásvázlat csak olvasó pillanatképe, forráslenyomat, változásjelzés |
| `cutting_table_ui.py` | A fül felülete (`render_cutting_table_shell`), projektváltáskori resync |

Bekötés: `app.py` (mód, választó, megjelenítési ág, betöltés, „Új munka”), `workspace_data.py` (projektmentés, JSON-export, ujjlenyomat) és `workshop_nav_ui.py` (2 × 2 mobilrács négy nézetnél).

## Alapszabályok

- **Mellékhatásmentes belépés.** A fül megnyitása nem ír a projektbe, nem fogad el javaslatot és nem hív MI-t. A shell nem kap `generate_fn`-t. Írás csak gombnyomásra történik.
- **Forrásrétegek.** Hétpontos modellnél a kitöltött ív-kártyák (`points`) és a kanonikus kidolgozott vázlat (`developed`) a két réteg. Rugalmas modellnél a pontok és az elfogadott kidolgozott vázlat. Függő javaslatból nem készül munkapéldány.
- **Rétegválasztás.** Választani csak akkor kell, ha két réteg is van. Az alapértelmezett a friss kidolgozott vázlat, egyébként a vázlatpontok.
- **Egyirányú másolat.** A forrás változása nem írja át a munkapéldányt. A fül jelzi a változást és megmutatja az eltérést. Új példány csak gombnyomásra készül, a régi megmarad. Legfeljebb 10 példány tárolható.
- **Saját azonosítók.** Minden másolt objektum belső azonosítót kap. A forrás kulcsa (`source_key`) csak hivatkozás, ismétlődésnél `#2` utótaggal.
- **Mentési korlátok.** A projektmentés szűrője 200 listaelem / 200 kulcs / 12 szint felett szó nélkül vág, és eldobja a tiltott részletet tartalmazó kulcsokat (pl. `token`). Ezért a modell lapos és listás, a korlátokat (`MAX_*`) pedig maga az adatmodell érvényesíti.
- **Régi projektek.** A `normalize_cutting_table(None)` eredménye determinisztikus, így a mezőt nem ismerő projekt sem jelez hamis módosítást.
- **Visszaállás régebbi telepítésre** elveszítheti a munkapéldányokat. A régi engedélyezőlista eldobja a `cutting_table` kulcsot, és a következő mentés felülírja a projektet.

## Fázisok

1. **Elkészült:** új fül, belépés, menthető munkapéldány, változásjelzés.
2. Jelenetek, szövegrészek, jelölések (Fordulat/Örömhír), eredetjelölések, Segítő kérdések, Történetív, Képrács és Halláspróba. A Halláspróba egyelőre tiszta olvasónézet. A sémában már szerepelnek: `scenes`, `segments`, `motifs`, `occurrences`, `rehearsals`.
3. Tiszta előnézet és védett átadás az Íróasztalra (`apply_developed_outline_handoff` nélkül).

## Későbbi MI-mentorálás (most nincs beépítve)

Külön, opcionális modulként csak olvasva épülhet az aktív munkapéldányra. Javaslatot a felhasználó erősítene meg, a munkapéldányba automatikusan nem írhat, a fül pedig nélküle is teljes értékű marad. A `render_cutting_table_shell` ezért ma szándékosan nem kap `generate_fn`-t.
