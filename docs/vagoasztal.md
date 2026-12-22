# Vágóasztal: fejlesztési jegyzet

Opcionális főfül a sorrendben: Textusműhely → Igehirdetési műhely → **Vágóasztal** → Íróasztal. A lelkész a vázlata külön munkapéldányán dolgozik. Az eredeti vázlat és a közvetlen Íróasztal-átadás változatlan marad.

## Modulok

| Fájl | Szerep |
|---|---|
| `cutting_table_data.py` | Tartós adatmodell (Streamlit nélkül): normalizálás, munkapéldány készítése, aktív példány |
| `cutting_table_source.py` | A forrásvázlat csak olvasó pillanatképe, forráslenyomat, változásjelzés |
| `cutting_table_ui.py` | A fül felülete (`render_cutting_table_shell`), projektváltáskori resync, nézetválasztó, korlátfigyelmeztetés |
| `cutting_table_views.py` | Vázlatpont-kártyák (navigáció) és a négy nézet: Jelenetek, Történetív, Képrács, Halláspróba |
| `cutting_table_style.py` | Stílus (a `--tx-*` tokenekkel) és a csak olvasó HTML-részek: kártyatartalom, arányos sáv, dramaturgiai görbe, idővonal, rács, motívumút, olvasónézet |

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
2. **Elkészült:** szerkesztőfelület négy nézettel, majd a 2.5-ös vizuális és homiletikai finomítás (lásd lent).
3. Tiszta előnézet és védett átadás az Íróasztalra (`apply_developed_outline_handoff` nélkül).

## A 2. fázis szerkesztőfelülete

- **Egy adat, három nézet.** A Jelenetek, a Történetív és a Képrács ugyanazokat a rekordokat olvassa és írja (`scenes`, `segments`, `motifs`, `occurrences`). Egy motívum-előfordulás például a jelenetkártyán és a rácsban is szerkeszthető, és mindkét helyen ugyanazt a rekordot módosítja.
- **Áttekintés.** Mind a négy nézet fölött a teljes beszéd látszik (a 2.5. fázistól kártyasorként, lásd lent).
- **Jelenetkártya.** Az alapnézet egyszerű: munkacím és „Így mondanám el” mezők. A többi rész külön, egymástól függetlenül nyitható (lásd a 2.5. fázist).
- **Háttéranyag.** Helyben, csak olvashatóan jelenik meg a vázlatpont kidolgozott támaszaiból (`source_key` alapján), a textus fő gondolatából, a jóváhagyott felismerésekből, az Íróasztal-kivonatokból és a vázlatkosárból. A munkapéldányba semmi nem másolódik át.
- **Történetív.** A szószám szerint arányos sáv mutatja a Fordulat és az Örömhír helyét. Alatta függőleges idővonal fut a jelenetekkel és a megjelölt mondatokkal. A jelölések a lenyílóban állíthatók; ugyanaz a részlet lehet mindkettő.
- **Képrács.** A sorok a motívumok, az oszlopok a vázlatpontok. Mobilon a táblázat helyett motívumonként függőleges út jelenik meg. (A jelzéseket a 2.5. fázis pontosította.)
- **Halláspróba.** Tiszta, serif olvasónézet munkacímek és belső jegyzetek nélkül, az egész beszédre vagy egy jelenetre. A képi mondatok átmenetileg elrejthetők (lásd a 2.5. fázist); az adat nem változik, és a nézet elhagyásakor minden alaphelyzetbe áll. A még el nem mentett próbajegyzet piszkozata nézetváltáskor is megmarad (csak a munkamenetben). A saját benyomás és a hallgatói visszajelzés külön mezőben menthető.
- **Nincs kényszer.** Minden mező és jelölés elhagyható. A kép nélküli, érvelő beszéd is teljes, és nincs kötelező kitöltési sorrend.
- **Mentési mód.** Minden mező `on_change`-re azonnal a tartós adatba ír, és minden kirajzoláskor onnan töltődik, így nézet- vagy fülváltáskor sem vész el szöveg. A tartalommal bíró elem törlése kétlépcsős megerősítést kér.
- **Korlátok, csendes vágás nélkül.** A szöveghossz legfeljebb 200 karakter (cím), 4000 karakter (részlet) vagy 2000 karakter (jegyzet) lehet: a mezők `max_chars`-szal jelzik, a műveletek pedig a hosszabb bemenetet elutasítják (`CuttingTableLimitError`). A darabszám-korlátoknál a „hozzáadás” gomb letiltva, magyarázattal jelenik meg. 80% fölött figyelmeztetés jelenik meg; a munkapéldány tárhelyének ajánlott felső határa 600 kB. A korlátig töltött munkapéldány a projektmentés szűrőjén változatlanul megy át, ezt teszt ellenőrzi.

## A 2.5. fázis finomításai

- **Kártyanavigáció.** A vázlatpontok kártyái egyben a navigáció: kattintásra (vagy Tab + Enter) a vázlatpont jelenetei nyílnak meg; a korábbi, ismétlődő csempesoros választó megszűnt. A kártya opcionálisan mutatja az igehelyet, a kulcsmondatot és a fő motívumot (a „Kártyarészletek” kapcsolóval elrejthető), mindig mutatja a jelenetek és képek számát, a becsült időt és a Fordulat/Örömhír jelet. A kiválasztott kártya kiemelt kerettel és „Kiválasztva” jelzéssel jelenik meg. Ez a jelzés a gomb feliratának része, így képernyőolvasó is felolvassa. A fókuszált kártyának arany körvonala van. Mobilon a sor vízszintesen görgethető filmszalag: a következő kártya kilóg a képből, látható görgetősáv és „görgess oldalra” felirat jelzi a többit.
- **Új, elhagyható mezők** (a `schema_version` marad 1; a régi adat alapértékkel töltődik):
  - vázlatpont: `passage`, `key_sentence`, `main_motif_id`. A fő motívum azonosítóval hivatkozik, így az átnevezés mindenhol érvényesül. A motívum törlésekor, illetve betöltéskor az árva hivatkozás kiürül.
  - jelenet: `tension` (0 = nincs megadva, egyébként 1–5), `role` és `role_custom`. A szerepek: Ráhangolás, Kérdésfelvetés, Feszültségteremtés, Kibontás, Elmélyülés, Szembesítés, Felismerés, Csúcspont, Feloldás, Alkalmazás, Kitekintés, Lezárás, Egyéni (saját megnevezéssel). Egyik sem kötelező, és mindkettő független a Fordulat/Örömhír jelöléstől.
  - motívum-előfordulás: `development` (Elmélyül, Átértelmeződik, Beteljesedik — csak kézzel).
- **Szétbontott jelenetszerkesztő.** A vázlatpont szintjén teljes szélességben az eredeti vázlat áll, mellette a „Vázlatpont adatai” (munkacím, igehely, kulcsmondat, fő motívum, sorrend) és a „Háttéranyag” lenyíló. A jelenetkártyán részletenként egy kis „Jelölések” panel nyílik: képi mondat, Fordulat, Örömhír, eredet, forráshely, jegyzet, mozgatás, törlés. A segítő kérdés, a „Nézőpont és érzékelés”, a „Dramaturgia” és a „Motívumok” külön nyílik, a feliratukon összefoglalóval. Ezek a lenyílók kulcsot kapnak, mert különben a felirat változásakor bezáródnának.
- **Dramaturgiai görbe** (Történetív, alapból kikapcsolva). A sávval közös, szószám-arányos tengelyen csak a megadott feszültségértékek kapnak pontot. Két egymást követő megadott jelenet között folytonos vonal fut. Ha közöttük megadatlan jelenet van, csak halvány pontozott összekötés látszik. A megadatlan jelenet a görbe alatt szaggatott karikaként jelenik meg, nullaként soha nem. A szerep a pont fölött és az idővonalon látszik. Feszültség és szerep a nézetben jelenetenként is szerkeszthető.
- **Képrács jelzései.** A szövegösszevetésen alapuló „új jelentés” megszűnt. Automatikus jelzés csak a Megjelenik (első előfordulás) és a Visszatér (kihagyás után). Az Elmélyül, Átértelmeződik és Beteljesedik minősítést csak a felhasználó adhatja, előfordulásonként. A „Motívum kiemelése” csempe (újbóli érintéssel kikapcsolható) kiemeli a motívum sorát és fölötte az útját, a többi sort halványítja, és megnyitja alatta a szerkesztőt.
- **Halláspróba-elrejtés.** Egyetlen igazságforrás van: a munkamenetben tárolt, elrejtett képi részletek halmaza. Az egyedi jelölőnégyzetek ezt módosítják. Az összesített kapcsoló akkor áll bekapcsolva, ha a próbált rész minden képi mondata el van rejtve. Bekapcsolva mindet elrejti, kikapcsolva mindet visszahozza. Az olvasónézet (nagy párbeszédablak, csak betűméret-választóval) ugyanezt a halmazt használja. A nézet elhagyásakor minden elrejtés megszűnik, a tartós adat és az átadási beállítás nem változik (ezt teszt ellenőrzi).
- **Mobil.** A nézetválasztó 640 px alatt egyenletes 2 × 2-es rács, visszafogott ikonokkal (`:material/…:`; az értékek változatlanok). A kártyák és a nézetválasztó CSS-e a Streamlit kulcsos konténereinek (`.st-key-…`) szerkezetére épül, és a Textus általános gombstílusát nagyobb specifitással írja felül. Streamlit-frissítéskor böngészős ellenőrzés kell.

## Homiletikai mentor (bemutató módban kipróbálható, élő hívás nélkül)

Külön, opcionális modulként csak olvasva épülhet az aktív munkapéldányra. Javaslatot a felhasználó erősítene meg, a munkapéldányba automatikusan nem írhat, a fül pedig nélküle is teljes értékű marad. A `render_cutting_table_shell` ezért ma szándékosan nem kap `generate_fn`-t.

Az M0–M3 lépés kész, valódi MI-hívás nélkül. Az első művelet: „Hű maradtam az igéhez?” a Jelenetekben (szakmai alap: a homiletikai mentor 06. modulja).

- **Szabálycsomag** (`mentor_rules/`, betöltő: `cutting_table_mentor_rules.py`): a közös utasítás, a válaszséma (a szakmai csomag `mentor_valasz.schema.json` fájlja, változatlanul) és modulonként a kérdések, a mentorutasítás, a döntési szabályok, a keretek és az elfogadási próbák. Új szakmai modul új mappát és egy manifestsort igényel, kódot nem. Új adatmező vagy hatókör kódmódosítással jár.
- **Fehérlista** (`FIELD_CATALOG`): a kódban rögzített, küldhető mezők. A modul kérdésenként szűkítheti, bővíteni nem tudja. Soha nem megy ki a privát megjegyzés, a forráshely szövege (csak helyben, a versek előválasztására), a jelenet címe, jegyzete, nézőpontja és érzékelhető részlete, a próbák benyomásai és hallgatói visszajelzései, más munkapéldány és a műhely háttéranyaga.
- **Kontextusépítő** (`cutting_table_mentor_context.py`): rövid, kérésen belüli azonosítók (`r1…`, `v1…`), helyi előellenőrzés (üres részlet, hiányzó vagy eltérő igehelyű bibliai szöveg, többfejezetes szakasz, nincs kiválasztott vers, túl nagy anyag), lenyomatok az elavuláshoz. Döntések: D1 részlet és mondatválasztó, D3 rövid szomszédok alapból, D4 fő gondolat kikapcsolhatóan, D6 többfejezetes szakasz helyi üzenettel, D7 legalább egy versazonosító.
- **Felület, M3** (`cutting_table_mentor_ui.py`, bemutató válaszadó: `cutting_table_mentor_demo.py`):
  - **Elhelyezés (D2):** a „Mentor” gomb a nézetválasztó sorában jobbra áll, mobilon a 2×2-es rács alatt. Csak a Jelenetekben jelenik meg. Helyben lenyíló „Igehirdetési mentor” panelt nyit, a kártyasoron kiválasztott vázlatponthoz.
  - **A panel lépései:** részletválasztó, mondatválasztó (ha a részlet több mondat), versválasztó előválasztással, és egy összecsukott előnézet („Ezt kapja meg a mentor · …”) kapcsolókkal. Az előnézet pontosan azt a szöveget mutatja, ami átmegy, és felsorolja, mi nem kerül át.
  - **D5:** az „Eredet kategóriája” részletenként külön kapcsolható, és mindig kikapcsolva indul. A forráshely szövege és a megjegyzések sosem mennek át. A szerkesztő címkéje ezért „Eredet” lett, magyarázó súgóval.
  - **Központi kapcsoló (D9):** a `TEXTUS_MENTOR_MODE` környezeti változó, ennek hiányában a titkok `[mentor] mode` értéke. Lehetséges értékek: `off` (alapértelmezés, minden ismeretlen érték is ez) és `demo`. Kikapcsolva a Vágóasztal felülete változatlan, és a mentor CSS-e sem töltődik be. Élő mód (`live`) az M4-ben jön; addig az is `off`-ként viselkedik.
  - **Bemutató mód:** valódi MI-hívás nincs. Az előre megírt mintaválaszok a teljes motoron és válaszellenőrzésen mennek át, és a panel „Bemutató” jelzést visel.
- **Motor** (`cutting_table_mentor_engine.py`): egy kérés legfeljebb egy `generate_fn`-hívás, javítóhívás nélkül. Szigorú válaszellenőrzés (hét mező, állapot, `cel`, `forrasok`, 100 szó, kéretlen változat). A technikai hiba nem szakmai állapot. A válasz a munkamenetben, `ct_mentor_results` kulcson él, így projektváltáskor a meglévő törlés viszi.
