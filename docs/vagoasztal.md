# Vágóasztal: fejlesztési jegyzet

Opcionális főfül a sorrendben: Textusműhely → Igehirdetési műhely → **Vágóasztal** → Íróasztal. A lelkész a vázlata külön munkapéldányán dolgozik. Az eredeti vázlat és a közvetlen Íróasztal-átadás változatlan marad.

## Modulok

| Fájl | Szerep |
|---|---|
| `cutting_table_data.py` | Tartós adatmodell (Streamlit nélkül): normalizálás, munkapéldány készítése, aktív példány |
| `cutting_table_source.py` | A forrásvázlat csak olvasó pillanatképe, forráslenyomat, változásjelzés |
| `cutting_table_ui.py` | A fül felülete (`render_cutting_table_shell`), projektváltáskori resync, nézetválasztó, korlátfigyelmeztetés |
| `cutting_table_views.py` | A négy nézet: Jelenetek, Történetív, Képrács, Halláspróba |
| `cutting_table_style.py` | Stílus (a `--tx-*` tokenekkel) és a csak olvasó HTML-részek: áttekintő sáv, ív, idővonal, rács, olvasónézet |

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
2. **Elkészült:** szerkesztőfelület négy nézettel (lásd lent).
3. Tiszta előnézet és védett átadás az Íróasztalra (`apply_developed_outline_handoff` nélkül).

## A 2. fázis szerkesztőfelülete

- **Egy adat, három nézet.** A Jelenetek, a Történetív és a Képrács ugyanazokat a rekordokat olvassa és írja (`scenes`, `segments`, `motifs`, `occurrences`). Egy motívum-előfordulás például a jelenetkártyán és a rácsban is szerkeszthető, és mindkét helyen ugyanazt a rekordot módosítja.
- **Áttekintő sáv.** Mind a négy nézet fölött a teljes beszéd látszik: vázlatpontok, jelenetpöttyök (kép, kitöltött, üres) és a Fordulat/Örömhír jelzés.
- **Jelenetkártya.** Az alapnézet egyszerű: munkacím, „Így mondanám el” mezők, új részlet, Fel/Le. Minden más a „Kérdések, jelölések és jegyzetek” lenyílóban van: egyszerre egy segítő kérdés („Másik kérdés”), nézőpont, érzékelhető részlet, jegyzet, részletenként képi mondat, Fordulat, Örömhír, eredet, forráshely, saját megjegyzés, valamint a jelenet motívumai és a törlés.
- **Háttéranyag.** Helyben, csak olvashatóan jelenik meg a vázlatpont kidolgozott támaszaiból (`source_key` alapján), a textus fő gondolatából, a jóváhagyott felismerésekből, az Íróasztal-kivonatokból és a vázlatkosárból. A munkapéldányba semmi nem másolódik át.
- **Történetív.** A szószám szerint arányos sáv mutatja a Fordulat és az Örömhír helyét. Alatta függőleges idővonal fut a jelenetekkel és a megjelölt mondatokkal. A jelölések a lenyílóban állíthatók; ugyanaz a részlet lehet mindkettő.
- **Képrács.** A sorok a motívumok, az oszlopok a vázlatpontok. A jelzések: első, visszatér (kihagyás után), új jelentés (eltér az előzőtől). Mobilon a táblázat helyett motívumonként függőleges út jelenik meg. Alatta a kiválasztott motívum útja pontonként szerkeszthető.
- **Halláspróba.** Tiszta, serif olvasónézet munkacímek és belső jegyzetek nélkül, az egész beszédre vagy egy jelenetre. A „Próba kép nélkül” kapcsoló átmenetileg elrejti a képi mondatokat, az adatot nem módosítja; a nézet elhagyásakor alaphelyzetbe áll. A még el nem mentett próbajegyzet piszkozata nézetváltáskor is megmarad (csak a munkamenetben). A saját benyomás és a hallgatói visszajelzés külön mezőben menthető.
- **Nincs kényszer.** Minden mező és jelölés elhagyható. A kép nélküli, érvelő beszéd is teljes, és nincs kötelező kitöltési sorrend.
- **Mentési mód.** Minden mező `on_change`-re azonnal a tartós adatba ír, és minden kirajzoláskor onnan töltődik, így nézet- vagy fülváltáskor sem vész el szöveg. A tartalommal bíró elem törlése kétlépcsős megerősítést kér.
- **Korlátok, csendes vágás nélkül.** A szöveghossz legfeljebb 200 karakter (cím), 4000 karakter (részlet) vagy 2000 karakter (jegyzet) lehet: a mezők `max_chars`-szal jelzik, a műveletek pedig a hosszabb bemenetet elutasítják (`CuttingTableLimitError`). A darabszám-korlátoknál a „hozzáadás” gomb letiltva, magyarázattal jelenik meg. 80% fölött figyelmeztetés jelenik meg; a munkapéldány tárhelyének ajánlott felső határa 600 kB. A korlátig töltött munkapéldány a projektmentés szűrőjén változatlanul megy át, ezt teszt ellenőrzi.

## Későbbi MI-mentorálás (most nincs beépítve)

Külön, opcionális modulként csak olvasva épülhet az aktív munkapéldányra. Javaslatot a felhasználó erősítene meg, a munkapéldányba automatikusan nem írhat, a fül pedig nélküle is teljes értékű marad. A `render_cutting_table_shell` ezért ma szándékosan nem kap `generate_fn`-t.
