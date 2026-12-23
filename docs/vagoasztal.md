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

- **Mellékhatásmentes belépés.** A fül megnyitása nem ír a projektbe, nem fogad el javaslatot és nem hív MI-t. A shell csak a mentor élő módjához kap hívófüggvényt (`mentor_generate_fn`), amelyet kizárólag a „Kérdezem” gomb használ. Írás csak gombnyomásra történik.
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
3. **Elkészült:** védett átadás az Íróasztalra, külön előnézet nélkül (lásd lent).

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

## Átadás az Íróasztalra

Kód: `cutting_table_handoff.py`; a visszaállítás és az editor-szinkron a `writing_desk_ui.py`-ban.

- **Egy gomb, mind a négy nézetben.** Az „Átadás az Íróasztalra” a munkapéldány alján áll. Külön előnézet nincs, mert a Halláspróba a tiszta szöveget mutatja.
- **Csak az elmondandó szöveg.** Kizárólag a szövegrészek `text` mezője kerül át, a beszéd sorrendjében. Minden szövegrész külön bekezdés, a jelenetek között üres sor áll. Cím, jegyzet, jelölés, motívum és mentorválasz nem kerül át. A Halláspróba elrejtései nem számítanak. A munkapéldány nem változik.
- **Üres vázlatpont.** Egy sor jelzi, hány vázlatpont marad ki; az átadást nem akadályozza. Teljesen üres munkapéldánynál a gomb letiltott.
- **Meglévő kézirat.** Üres Íróasztalnál a gomb azonnal átad. Egyébként semmit nem ír, hanem kérdez: Végére fűzöm / Lecserélem / Mégse.
- **Nincs másolat.** Ha az átadandó szöveg egyben, ugyanebben a sorrendben már szerepel a kéziratban, kérdés nélkül megnyílik az Íróasztal, és semmi nem íródik.
- **Visszaállítás.** Csere után az Íróasztalon megjelenik az „Előző kézirat visszaállítása” gomb. A két szöveg helyet cserél, így a közben írt szöveg sem vész el. Egyetlen példány él a munkamenetben (`_wd_replaced_draft`); mentésbe nem kerül, és projektváltáskor, betöltéskor vagy új munkánál törlődik.
- **A közvetlen út változatlan.** Az Igehirdetési műhely átadása (`writing_desk_outline_handoff.py`) nem módosult.

Két régebbi, az Íróasztalt érintő hiba javítása is ide tartozik:

- **Kéziratvesztés fülváltáskor (Streamlit 1.58).** Munka betöltése után az Íróasztalon írt szöveg fülváltáskor elveszett: a mező kulcsa alatt a betöltéskori érték bukkant fel újra, és felülírta a tartós kéziratot. Az `_is_stale_seed` a programból betöltött régi értéket felismeri, és ilyenkor a tartós kézirat az érvényes.
- **Munkamenet-fájl.** A letölthető `.json` nem vitte az Íróasztal adatait, így visszatöltés után a kézirat üres lett. Most viszi (`build_workspace_payload`).

## Homiletikai mentor (bemutató módban kipróbálható, élő mód kikapcsolva)

Külön, opcionális modulként csak olvasva épülhet az aktív munkapéldányra. Javaslatot a felhasználó erősítene meg, a munkapéldányba automatikusan nem írhat, a fül pedig nélküle is teljes értékű marad. A `render_cutting_table_shell` egyetlen, opcionális hívófüggvényt kap (`mentor_generate_fn`, az alkalmazás `generate_text`-je), amelyet csak a mentor élő módja használ, a „Kérdezem” gombra.

**Egyetlen Mentor van.** Mind a négy nézetben ugyanaz a „Mentor” gomb nyitja meg, és azt nézi, ami a lelkész előtt van; saját választója, szakmai kategóriája vagy beállítása nincs. A hat szakmai dokumentum háttértudás: minden kérésben ott van a közös hang és a bibliai hűség (06. modul), és mellé csak az aktuális nézet rövid szempontja kerül.

| Nézet | Amit a Mentor kap | Szempont |
|---|---|---|
| Jelenetek | a kijelölt vázlatpont elmondandó szövege | képalkotás, megszólítás (01, 05) |
| Történetív | a teljes elmondandó szöveg, a jelenetek szerepe és feszültsége, a Fordulat és az Örömhír jelölése | dramaturgia, zárlat (02, 05) |
| Képrács | a kiemelt motívum neve, előfordulásainak helye és jelölése, a hozzájuk tartozó szöveg | motívumok, párhuzam (03, 05) |
| Halláspróba | pontosan az éppen látható szöveg, szerzői adatok nélkül | hallhatóság, megszólítás (04, 05) |

A Halláspróba kivételével átmegy az igehirdetés fő gondolata és az érintett vázlatpontok igehelye is.

- **Elsőbbség.** Egyértelmű, az átadott versekből igazolható szövegtorzítás megelőzi a nézet szempontját. Vitatható olvasat vagy hiányzó vers nem.
- **Szabálycsomag** (`mentor_rules/`, betöltő: `cutting_table_mentor_rules.py`): a közös utasítás, a válaszséma (változatlan), és a `modules/mentor/` mappában a Mentor utasítása, a bibliai hűség szabályai (`rules.md`), nézetenként egy szempont (`questions/<nézet>.md`), a keretek és az elfogadási próbák. A próbák és a példaválaszok nem mennek a modellnek.
- **Fehérlista** (`FIELD_CATALOG`): a kódban rögzített, küldhető mezők. A csomag nézetenként szűkítheti, bővíteni nem tudja. Soha nem megy ki (`NEVER_SENT_FIELDS`) a privát megjegyzés, a forráshely szövege (csak helyben, hosszú szakasznál a versek kiválasztására), az eredetjelölés, a munkacím, a kulcsmondat, a jelenet címe, jegyzete, nézőpontja és érzékelhető részlete, a motívum megjelenésének és jelentésének leírása, a próbák benyomásai és hallgatói visszajelzései, más munkapéldány és a műhely háttéranyaga.
- **Kontextusépítő** (`cutting_table_mentor_context.py`): nézetenként egy hatókör, rövid, kérésen belüli azonosítók (`r1…`, `v1…`), helyi előellenőrzés (nincs elmondható szöveg, nincs kiemelt motívum, túl nagy anyag), lenyomatok az elavuláshoz. A betöltött szakasz 40 versig egészében átmegy, hosszabbnál csak a megadott igehelyek versei. Ha nincs használható bibliai szöveg, a Mentor kérdezhető marad, a panel jelzi, hogy a szöveghűséget nem tudja megnézni.
- **D7, pontosítva (2026-12-22):** versazonosító akkor kötelező, ha a válasz bibliai állítást tesz, a szöveghűséget minősíti, vagy az állapota „Ellenőrizendő” (`makes_bible_claim`). Nyelvi, dramaturgiai és szerkesztési észrevételhez nem kell. Át nem adott igehelyre a Mentor csak hiányzóként utalhat.
- **Felület** (`cutting_table_mentor_ui.py`, bemutató válaszadó: `cutting_table_mentor_demo.py`):
  - **A panel:** egy sor arról, mit néz és mely versek vannak nála, összecsukott előnézet, „Kérdezem”, majd egyetlen visszajelzés azzal a részlettel, amelyre vonatkozik. A gomb a nézetválasztó sorában jobbra áll, mobilon a 2×2-es rács alatt.
  - **Előnézet:** ugyanazokból a sorokból készül, mint a prompt adatblokkjai; az egyezést teszt őrzi mind a négy nézetben.
  - **Elavulás:** a válasz a saját nézetéhez és tárgyához tartozik. Szerkesztés után korábbi állapotként látszik; a Halláspróbában a látható szöveg változásakor eltűnik.
  - **Központi kapcsoló (D9):** a `TEXTUS_MENTOR_MODE` környezeti változó, ennek hiányában a titkok `[mentor] mode` értéke. Lehetséges értékek: `off` (alapértelmezés, minden ismeretlen érték is ez), `demo` és `live`. Kikapcsolva a Vágóasztal felülete változatlan, és a mentor CSS-e sem töltődik be. A `live` csak ismert modellel és átadott hívófüggvénnyel működik, különben `off` (bemutatóra nem esik vissza).
  - **Bemutató mód:** valódi MI-hívás nincs. Az előre megírt mintaválasz a teljes motoron és válaszellenőrzésen megy át, és a panel „Bemutató” jelzést visel.
- **Motor** (`cutting_table_mentor_engine.py`): egy kérés legfeljebb egy `generate_fn`-hívás, javítóhívás nélkül. Szigorú válaszellenőrzés (hét mező, állapot, `cel`, `forrasok`, 100 szó, kéretlen változat). Elutasítja a pontatlan bibliai idézetet, az igazolatlan szó szerinti egyezést és az ismeretlen belső azonosítót (`cutting_table_mentor_quotes.py`). A kéziratból vett idézetre és a kiemelt kifejezésre nincs általános bibliai egyezésvizsgálat. A látható szövegben maradt `v1` jelölést a kérés saját megfeleltetése szerint versszámra cseréli, idézőjelen belül semmit sem módosít. A technikai hiba nem szakmai állapot. A válasz a munkamenetben, `ct_mentor_results` kulcson él, így projektváltáskor a meglévő törlés viszi.
- **Élő kapcsolat, M4** (beállítások: `cutting_table_mentor_config.py`, illesztő: `cutting_table_mentor_live.py`):
  - **Beállítások** a titkok `[mentor]` szakaszában (sablon: `.streamlit/secrets.toml.example`): `mode`, `model`, `timeout_s` (alap 45), `daily_limit_shared_key` (alap 15), `show_usage`. Helyben a `TEXTUS_MENTOR_MODE` és a `TEXTUS_MENTOR_MODEL` környezeti változó felülírja őket.
  - **Modell (D8):** az M5 vakpróba alapján `gemini-3.6-flash`, konfigurálható; a mentor a beállított modellt használja (`model_override`), nem a fül szerinti vagy a saját kulcsos választást, így az M5 összehasonlítás két modellen azonos feltételekkel futhat. Ismeretlen modellnél nincs élő mód.
  - **Gondolkodási keret:** a modul `thinking_budget` értékét (1024) a modellcsalád szerint fordítjuk. A 2.5-ös modellek `thinkingBudget` értéket kapnak a saját tartományukba szorítva (Flash Lite legalább 512, a Pro nem kapcsolható ki). A 3-as család `thinkingLevel` szintet kap (≤ 2048 → `low`, 0 → `minimal`, ha a modell ismeri). A kettő sosem megy együtt. A 2.5-ös családnál a gondolkodás a `maxOutputTokens` (2048) keretből fogy.
  - **Újrapróbálás tiltva:** egy „Kérdezem” egyetlen HTTP-kísérlet (`allow_retries=False`), gyorsítótár nélkül (`use_cache=False`), így egy elutasított válasz újrakérdezéskor nem jön vissza. Időtúllépés, 429 és 5xx után sincs várakozás és ismétlés.
  - **Tokenmérés:** a `generate_text` a hívó által adott `usage_sink` szótárba írja a kimenetel gépi kódját és a `usageMetadata` számait (bemenet, kimenet, gondolkodás, összes, gyorsítótárazott). Az illesztő ebből hívásonként `MentorUsage` rekordot készít (`ct_mentor_usage`, legfeljebb 50), és egy szöveg nélküli `[MENTOR USAGE]` naplósort ír. `show_usage = true` mellett a válasz alatt egy mérési sor is megjelenik (csak üzemeltetői próbához).
  - **Technikai kimenetel** a gépi kódból, nem a hibaszövegből: időtúllépés, várakozás, túlterhelés (429/5xx), hiányzó kulcs, félbeszakadt válasz, egyéb szolgáltatói hiba. A felület mindig rögzített, rövid üzenetet mutat.
  - **Napi keret (D10):** közös kulccsal 15 hívás a konfigurálható induló érték, saját kulccsal nincs keret (`daily_limit_for`). A kikényszerítés: lásd a következő pontot.
  - **Hozzáférés és költségvédelem, M6** (`cutting_table_mentor_access.py`):
    - **Ki látja:** élő módban minden bejelentkezett felhasználó, külön beállítás nélkül, a közös kulccsal. Vendégnek a gomb sem jelenik meg. A bemutató csak a fejlesztő saját gépén látszik.
    - **Hová megy a szöveg:** a „Kérdezem” gomb fölött mindig olvasható, hogy az előnézetben látható rész a Google Gemini szolgáltatáshoz kerül.
    - **Kikapcsolás:** `[mentor] mode = "off"` a titkokban, új telepítés nélkül. A Vágóasztal ilyenkor teljes értékű marad.
    - **Napi keret:** a hívás előtt foglal helyet a meglévő `user_preferences` tárolóban (`mentor_usage`: nap UTC szerint és darabszám). Új munkamenet vagy újraindítás nem nullázza. A sikertelen és a várakozás miatt elmaradt hívás is számít. Ha a tároló nem érhető el, nem indul kérés.
    - **Egy hívás felső határa:** legfeljebb 30 000 karakter anyag, 2048 kimeneti token, egyetlen kísérlet.
  - **A 24 élő próba célzott javításai (0.3.1, 2026-12-23):**
    - Több részlet összevetésekor a szövegben maradt `r1` jelölés a részlet beszédbeli helyére cserélődik. A tartományt és az ismeretlen jelölést továbbra is elutasítjuk.
    - A lelkész két saját helyének „szó szerinti” összevetése nem számít bibliai egyezésnek, ha a válasz nem hivatkozik az igére.
    - A felcserélt szórendű bibliai idézet már két szónál is megváltoztatott idézet.
    - Az utasítás pontosabban írja le, mi előzi meg a nézet szempontját, és átolvasást kér az elírások ellen. Ennek a hatását csak élő próba mutatja meg; az még nem történt meg.
  - **A meglévő MI-funkciók változatlanok:** a `generate_text` új paraméterei (`model_override`, `thinking_config`, `allow_retries`, `usage_sink`) alapértelmezésben hatástalanok. A gyorsítótár kulcsa csak megadott `thinking_config` esetén bővül.
