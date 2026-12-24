# Vágóasztal: fejlesztési jegyzet

Opcionális főfül a sorrendben: Textusműhely → Igehirdetési műhely → **Vágóasztal** → Íróasztal. A lelkész a vázlata külön munkapéldányán dolgozik. Az eredeti vázlat és a közvetlen Íróasztal-átadás változatlan marad.

## Modulok

| Fájl | Szerep |
|---|---|
| `cutting_table_data.py` | Tartós adatmodell (Streamlit nélkül): normalizálás, munkapéldány készítése, aktív példány |
| `cutting_table_source.py` | A forrásvázlat csak olvasó pillanatképe, forráslenyomat, változásjelzés |
| `cutting_table_ui.py` | A fül felülete (`render_cutting_table_shell`), projektváltáskori resync, nézetválasztó, korlátfigyelmeztetés |
| `cutting_table_ideas.py` | Ötletmotor: tiszta Python, felület, hálózat és MI nélkül |
| `cutting_table_idea_ui.py` | Az ötletdoboz: a projekt meglévő anyagának összegyűjtése és a megjelenítés |
| `cutting_table_relations.py` | Kapcsolatok a versek között: ismétlés, mozdulatsor, ellentét, kérdéssor (tiszta Python) |
| `cutting_table_helper.py` | Beszélgetés az MI-vel: kérés, prompt, a válasz tagolása, idézetjelölés |
| `cutting_table_helper_ui.py`, `cutting_table_helper_demo.py` | A beszélgetőmező az ötletdobozban; mintaválaszok a helyi bemutatóhoz |
| `idea_library/` | Módszerkártyák (a helyi ötletek és az MI közös alapja), helyi tanácsok, mintapéldák, szólista, az MI utasítása |
| `cutting_table_views.py` | A kártyák sora és a három nézet: Szerkesztés, Áttekintés, Halláspróba |
| `cutting_table_style.py` | Stílus (a `--tx-*` tokenekkel) és a csak olvasó HTML-részek: kártyatartalom, arányos sáv, dramaturgiai görbe, idővonal, rács, motívumút, olvasónézet |

Bekötés: `app.py` (mód, választó, megjelenítési ág, betöltés, „Új munka”), `workspace_data.py` (projektmentés, JSON-export, ujjlenyomat) és `workshop_nav_ui.py`.

## Alapszabályok

- **Mellékhatásmentes belépés.** A fül megnyitása nem ír a projektbe, nem fogad el javaslatot és nem hív MI-t. A shell csak a mentor élő módjához kap hívófüggvényt (`mentor_generate_fn`), amelyet kizárólag a „Kérdezem” gomb használ. A kártyák mentés nélkül készülnek el, és az első módosításkor íródnak a projektbe, ugyanazokkal az azonosítókkal.
- **Forrásrétegek.** Hétpontos modellnél a kitöltött ív-kártyák (`points`) és a kanonikus kidolgozott vázlat (`developed`) a két réteg. Rugalmas modellnél a pontok és az elfogadott kidolgozott vázlat. Függő javaslatból nem készül munkapéldány.
- **Rétegválasztás.** A lap alján, és csak akkor, ha két réteg is van. Az alapértelmezett a friss kidolgozott vázlat, egyébként a vázlatpontok.
- **Egyirányú másolat.** A forrás változása nem írja át a munkapéldányt. A fül jelzi a változást és megmutatja az eltérést. Új példány csak gombnyomásra készül, a régi megmarad. Legfeljebb 10 példány tárolható.
- **Saját azonosítók.** Minden másolt objektum belső azonosítót kap. A forrás kulcsa (`source_key`) csak hivatkozás, ismétlődésnél `#2` utótaggal.
- **Mentési korlátok.** A projektmentés szűrője 200 listaelem / 200 kulcs / 12 szint felett szó nélkül vág, és eldobja a tiltott részletet tartalmazó kulcsokat (pl. `token`). Ezért a modell lapos és listás, a korlátokat (`MAX_*`) pedig maga az adatmodell érvényesíti.
- **Régi projektek.** A `normalize_cutting_table(None)` eredménye determinisztikus, így a mezőt nem ismerő projekt sem jelez hamis módosítást.
- **Visszaállás régebbi telepítésre** elveszítheti a munkapéldányokat. A régi engedélyezőlista eldobja a `cutting_table` kulcsot, és a következő mentés felülírja a projektet.
- **Visszaállás a 2026-12-23-i változatra** nem jár adatvesztéssel, mert nincs új tárolt mező: az „Amit szeretnék elmondani” szövege a forráspillanatkép `thought:<kártya>` kulcsú sorában él. Az a változat a forráslistát 40 bejegyzésnél levágja, ezért a többlet a lista végén, `packed:` kulcsú bejegyzésekbe csomagolva áll (`_pack`, `_unpack`). A régi változat ezt nem mutatja, de mentéskor megőrzi. Teszt: `tests/test_cutting_table_rollback.py`.

## Fázisok

1. **Elkészült:** új fül, belépés, menthető munkapéldány, változásjelzés.
2. **Elkészült:** szerkesztőfelület négy nézettel, majd vizuális és homiletikai finomítás; felületét a 4. pont váltotta fel.
3. **Elkészült:** védett átadás az Íróasztalra, külön előnézet nélkül (lásd lent).
4. **Elkészült (egyszerűsítés, 1. szakasz):** ötletdoboz, kétmezős kártya, három nézet.
5. **Elkészült helyben (2. szakasz):** kapcsolatkereső ötletmotor, „Előző” gomb, elhagyható mintapélda, beszélgetés az MI-vel, mintaválaszokkal. A 12 üzenetes élő próba 2026. december 24-én lefutott. Élő módban a mező egyelőre csak a tulajdonos hitelesített fiókjában jelenik meg (`is_owner_account`); `HELPER_LIVE_READY = True` nyitná meg minden bejelentkezett felhasználónak.
6. **Kiadás előtt kötelező:** a beszélgetés bekapcsolásának külön jóváhagyása. A visszaállításkor lehetséges adatvesztés (40-nél több vázlatpont és saját gondolat együtt) megszűnt.

## Ötletdoboz

A fül legtetején áll (a Halláspróbában nem), és kártya vagy vázlat nélkül is azonnal ad ötletet. Nem kér adatot, nem hív MI-t, és semmit nem ír a projektbe; a lapozás állása munkamenet-kulcs (`_ct_ideas`: kártyánként a mutatott ötletek sora, ezen lép az „Előző”).

- **Miből dolgozik:** betöltött igeszöveg, fő gondolat, jóváhagyott felismerések, elfogadott képek, a vázlat illusztrációs iránya, valamint a kiválasztott kártya gondolata, szövege és igehelye. A saját jegyzetet nem olvassa. Más igehelyhez tartozó szöveget nem használ.
- **Mit ad:** konkrét kapaszkodót (versszám és rövid részlet), rövid, kérdező tanácsot a talált szóra szabva, és csak akkor mintapéldát (összecsukva), ha a témája egyezik a találattal. A tanács önmagában is használható.
- **Több irány egy módszeren belül.** Egy módszernek több tanácsa van (`tanacs = [...]`): nézőpont, történetkezdet, hétköznapi párhuzam, nyitott kérdés. A program az igehely és a találat szerint választ, a lelkész szövegétől függetlenül, ezért a látható tanács írás közben nem cserélődik.
- **Képzelet és ige.** Ha a tanács bibliai jelenetbe képzel bele valamit (`elkepzelt = true`), a doboz kiírja, hogy ez a bibliai szövegben nincs benne.
- **Kevés kép a szakaszban** (`_Reader.few_images`): ha nem jelenet, nincs hasonlata, és versenként 0,2-nél kevesebb a felismert látható dolog, a program ezt megmondja, és a gondolat tétjére, hallgatójára és megmaradó mondatára kérdez. Ilyenkor módszerenként egy ötlet van, és kimarad a „Látható és láthatatlan”, valamint az egyszer említett fogalomhoz keresett párhuzam.
- **Eredet.** Minden módszer egy módszerkártyára hivatkozik (`modszerkartyak.toml`: szabály, határ, forrás). `forras = "konyv"`: Mitchell Képszerű beszéd című könyvének feldolgozott részleteire épülő módszer, oldalszámmal. `forras = "textus"`: önálló módszer. A mintapéldák mind a Textus saját, elképzelt példái. A felület mindkettőt kiírja.
- **Kapcsolatok az első helyen:** elmaradó vagy megváltozó folytatás, visszatérő mondat, mozdulatsor, egy tárgy útja, ellentétpár, kérdéssor, kimondott szó és hatása, hiány, Istenhez fordulás (csak zsoltárban és siralmakban). Ez megfigyelés, nem magyarázat: az okát nem állítja. A lelkész gondolatához is keres láthatót az igében (`[latszik]` a szólistában).
- **A zsoltár felirata nem ötletforrás.** A „karmesternek”, „Dávid zsoltára” típusú mondatokat és a felettük álló szakaszcímet a kereső átugorja; a megjelenített igeszöveg és a versszámozás nem változik. Ha a szakasz ugyanazzal a mondattal nyílik és zárul, azt keretként mutatja; ha a visszatérő mondatot mindkétszer bevezetés előzi meg, azt is idézi.
- **Mi van már a kártyán** (`cutting_table_draft.py`): szó szerint kétszer szereplő rész, már kimondott visszatérő mondat, záró kérdés. Ha a szöveg az ötlet versének mozzanataira utal, a tanács megmutatja, mi következik utána az igében. Csak az ige sorrendjéről állít valamit, a lelkész szövegéről nem, ezért nem kell eldöntenie, ki cselekszik, és milyen sorrendben. Nem minősít, nem töröl, nem ír át. Ezek a tanácsok `[modszer.helyzet.*]` alatt állnak a `modszerek.toml`-ban.
- **Hogyan talál szavakat:** a szólista ragozott alakokat ismer fel (`kenyer*` kezdet, `bor` pontos alak, `-xyz*` kivétel), a többi módszer a mondat szerkezetére épül (kérdés, „De…”, „nem…, hanem…”, „mint a…”, felszólítás). Az igét nem értelmezi.
- **Teológiai korlátok:** Isten és Jézus sosem választható nézőpont; a tiltásból nem lesz felszólítás; elbeszélésben a szereplőnek szóló parancs nem lesz a hallgató feladata; erőszakos mozdulat mellé nem kerül gondoskodó érintés.
- **Sorrend:** előbb a kidolgozott, igehelyhez kötött ötletek (csak ha a jelszavaik a betöltött versekben vannak), aztán módszerenként egy, majd még egy találat. Azonos bemenetre azonos a sor. A kiválasztott kártya szavai és versei előrébb hoznak egy találatot. A kártyára először beírt gondolat vagy szöveg egyszer a leginkább kapcsolódó ötletre váltja a magától adott kezdőötletet (`starter`); ha a lelkész már lapozott vagy üzenetet küldött, nem. Későbbi szerkesztéskor a látható ötlet nem cserélődik ki, akkor sem, ha az a mondat változik, amelyre épül: ezt felirat jelzi.
- **Bővítés:** új példa a `peldak.toml`-ba, új szó a `szolista.toml`-ba kerül; kódot csak új módszerhez kell írni.

## Beszélgetés az MI-vel

Az ötletdoboz alján egyetlen mező áll. Ugyanitt lehet a látható ötletet kidolgozni, szabadon ötletelni, visszakérdezni, egy korábbi irányt továbbvinni vagy egészen mást kérni. Mód- és módszerválasztó nincs. Egy elküldött üzenet legfeljebb egy hívás, ismétlés nincs. Élő módban egyelőre csak a tulajdonos látja.

- **Emlékezet.** A beszélgetés a kártyához és a betöltött igeszakaszhoz tartozik, lapozáskor megmarad. Az utolsó hat kérdés-válasz megy át (legfeljebb 12 000 karakter, egész üzenetek). Csak a munkamenetben él, a projektbe nem kerül, projektváltáskor törlődik. A sikertelen üzenet a következőig olvasható, de nem megy át.
- **Mit kap:** a látható ötletet, tanácsát és módszerkártyáját (a vázlat illusztrációs irányának szövegét nem), a kártya két mezőjét, a fő gondolatot, a verseket, a program megfigyeléseit, a többi kártya gondolatát, a jóváhagyott felismeréseket, az elfogadott képeket, az exegézis kapcsolódó bekezdéseit (legfeljebb 2500 karakter), a beszélgetés eddigi részét és az új üzenetet. A „Mit kap meg az MI?” ugyanabból a listából rajzol, mint a prompt (`sections`). Saját jegyzet, megjegyzés és próbajegyzet soha nem kerül bele.
- **Szerkesztés után** a kérés a kártya mostani szövegéből épül (`current_version`). Ha a látható ötlet mondata eltűnt, az ötlet nem megy át, a beszélgetés folytatható.
- **Mit ellenőriz a program:** csak a bibliai idézeteket és az igehelyeket (`doubtful_parts`), a teljes betöltött szakaszhoz mérve. A pontatlan részt aláhúzza, alá írja az okot, és ahhoz a bekezdéshez nincs beillesztő gomb. A válasz többi része változatlanul használható. A lelkész által szóba hozott igehelyet nem jelöli. A jelölésről a modell is értesül, így kérésre javíthatja. Igehely nélkül, emlékezetből idézett más bibliai mondatot a program nem ismer fel.
- **Beillesztés.** Az elmondható részek (`>` sorok) alatt külön-külön „Beteszem a szövegem végére” gomb áll. A tárolt szöveg végére kerül, visszavonható, felülírni nem tud. Ha a rész olyasmihez tér vissza, ami már a kártyán áll, a program ezt kiírja.
- **Utasítás:** `idea_library/segito.md`. A könyv szövege nem megy ki.
- **Kapcsoló, hozzáférés, keret:** a Mentoré, a napi keret közös (`mentor_usage`).

## Szerkesztőfelület

- **Szerkesztés.** Kártyánként két mező: „Amit szeretnék elmondani” és „Ahogyan elmondanám”. Minden más (cím, igehely, jegyzet, Fordulat, Örömhír, képi rész, sorrend, eredeti vázlatszöveg, törlés) a „További beállítások” alatt van. Oldalt az ige és a háttéranyag olvasható.
- **Korábbi, összetett kártyák.** A több jelenetből és részletből álló kártyák szövegei egymás alatt jelennek meg, összevonás nélkül. A régi mezők (nézőpont, forráshely, kulcsmondat stb.) csak ott látszanak, ahol van bennük adat.
- **Áttekintés.** Szószám-arányos sáv a Fordulat és az Örömhír helyével, alatta a motívumok. A „Dramaturgia” összecsukott és elhagyható: a görbe két megadott feszültségértéktől jelenik meg, a megadatlan rész soha nem nulla.
- **Motívumok.** A kiemelt motívumnál megjelölhető, mely kártyákon tér vissza. Automatikus jelzés csak a Megjelenik és a Visszatér; az Elmélyül, Átértelmeződik és Beteljesedik minősítést a felhasználó adja.
- **Halláspróba.** Tiszta olvasónézet címek és jegyzetek nélkül. A „Próba kép nélkül” összecsukva érhető el; az elrejtés a nézet elhagyásakor megszűnik, tartós adatot nem ír.
- **Mentés és visszavonás.** Minden mező `on_change`-re a tartós adatba ír, és onnan töltődik. Törlés előtti pillanatkép (`_ct_undo`) a következő módosításig visszahozható.
- **Korlátok, csendes vágás nélkül.** A hosszabb bemenetet a műveletek elutasítják (`CuttingTableLimitError`), betelt darabszámnál a „hozzáadás” gomb letiltva, magyarázattal jelenik meg, 80% fölött figyelmeztetés látszik.
- **Mobil.** A kártyák vízszintesen görgethető sort alkotnak, a nézetválasztó három egyenlő oszlop. A CSS a Streamlit kulcsos konténereire (`.st-key-…`) épül; Streamlit-frissítéskor böngészős ellenőrzés kell.

## Átadás az Íróasztalra

Kód: `cutting_table_handoff.py`; a visszaállítás és az editor-szinkron a `writing_desk_ui.py`-ban.

- **Egy gomb, minden nézetben.** Az „Átadás az Íróasztalra” a munkapéldány alján áll. Külön előnézet nincs, mert a Halláspróba a tiszta szöveget mutatja.
- **Csak az elmondandó szöveg.** Kizárólag a szövegrészek `text` mezője kerül át, a beszéd sorrendjében. Minden szövegrész külön bekezdés, a jelenetek között üres sor áll. Cím, jegyzet, jelölés, motívum és mentorválasz nem kerül át. A Halláspróba elrejtései nem számítanak. A munkapéldány nem változik.
- **Üres kártya.** Egy sor jelzi, hány kártya marad ki; az átadást nem akadályozza. Teljesen üres munkapéldánynál a gomb letiltott.
- **Meglévő kézirat.** Üres Íróasztalnál a gomb azonnal átad. Egyébként semmit nem ír, hanem kérdez: Végére fűzöm / Lecserélem / Mégse.
- **Nincs másolat.** Ha az átadandó szöveg egyben, ugyanebben a sorrendben már szerepel a kéziratban, kérdés nélkül megnyílik az Íróasztal, és semmi nem íródik.
- **Visszaállítás.** Csere után az Íróasztalon megjelenik az „Előző kézirat visszaállítása” gomb. A két szöveg helyet cserél, így a közben írt szöveg sem vész el. Egyetlen példány él a munkamenetben (`_wd_replaced_draft`); mentésbe nem kerül, és projektváltáskor, betöltéskor vagy új munkánál törlődik.
- **A közvetlen út változatlan.** Az Igehirdetési műhely átadása (`writing_desk_outline_handoff.py`) nem módosult.

Két régebbi, az Íróasztalt érintő hiba javítása is ide tartozik:

- **Kéziratvesztés fülváltáskor (Streamlit 1.58).** Munka betöltése után az Íróasztalon írt szöveg fülváltáskor elveszett: a mező kulcsa alatt a betöltéskori érték bukkant fel újra, és felülírta a tartós kéziratot. Az `_is_stale_seed` a programból betöltött régi értéket felismeri, és ilyenkor a tartós kézirat az érvényes.
- **Munkamenet-fájl.** A letölthető `.json` nem vitte az Íróasztal adatait, így visszatöltés után a kézirat üres lett. Most viszi (`build_workspace_payload`).

## Homiletikai mentor (bemutató módban kipróbálható, élő mód kikapcsolva)

Külön, opcionális modulként csak olvasva épülhet az aktív munkapéldányra. Javaslatot a felhasználó erősítene meg, a munkapéldányba automatikusan nem írhat, a fül pedig nélküle is teljes értékű marad. A `render_cutting_table_shell` egyetlen, opcionális hívófüggvényt kap (`mentor_generate_fn`, az alkalmazás `generate_text`-je), amelyet csak a mentor élő módja használ, a „Kérdezem” gombra.

**Egyetlen Mentor van.** Minden nézetben ugyanaz a „Mentor” gomb nyitja meg, és azt nézi, ami a lelkész előtt van; saját választója, szakmai kategóriája vagy beállítása nincs. A hat szakmai dokumentum háttértudás: minden kérésben ott van a közös hang és a bibliai hűség (06. modul), és mellé csak az aktuális nézet rövid szempontja kerül.

| Nézet | Amit a Mentor kap | Szempont |
|---|---|---|
| Szerkesztés (`scenes`) | a kijelölt kártya elmondandó szövege | képalkotás, megszólítás (01, 05) |
| Áttekintés (`arc`) | a teljes elmondandó szöveg, a jelenetek szerepe és feszültsége, a Fordulat és az Örömhír jelölése | dramaturgia, zárlat (02, 05) |
| Áttekintés kiemelt motívummal (`grid`) | a kiemelt motívum neve, előfordulásainak helye és jelölése, a hozzájuk tartozó szöveg | motívumok, párhuzam (03, 05) |
| Halláspróba | pontosan az éppen látható szöveg, szerzői adatok nélkül | hallhatóság, megszólítás (04, 05) |

A Halláspróba kivételével átmegy az igehirdetés fő gondolata és az érintett vázlatpontok igehelye is.

- **Elsőbbség.** Egyértelmű, az átadott versekből igazolható szövegtorzítás megelőzi a nézet szempontját. Vitatható olvasat vagy hiányzó vers nem.
- **Szabálycsomag** (`mentor_rules/`, betöltő: `cutting_table_mentor_rules.py`): a közös utasítás, a válaszséma (változatlan), és a `modules/mentor/` mappában a Mentor utasítása, a bibliai hűség szabályai (`rules.md`), nézetenként egy szempont (`questions/<nézet>.md`), a keretek és az elfogadási próbák. A próbák és a példaválaszok nem mennek a modellnek.
- **Fehérlista** (`FIELD_CATALOG`): a kódban rögzített, küldhető mezők. A csomag nézetenként szűkítheti, bővíteni nem tudja. Soha nem megy ki (`NEVER_SENT_FIELDS`) a privát megjegyzés, a forráshely szövege (csak helyben, hosszú szakasznál a versek kiválasztására), az eredetjelölés, a munkacím, a kulcsmondat, a jelenet címe, jegyzete, nézőpontja és érzékelhető részlete, a motívum megjelenésének és jelentésének leírása, a próbák benyomásai és hallgatói visszajelzései, más munkapéldány és a műhely háttéranyaga.
- **Kontextusépítő** (`cutting_table_mentor_context.py`): nézetenként egy hatókör, rövid, kérésen belüli azonosítók (`r1…`, `v1…`), helyi előellenőrzés (nincs elmondható szöveg, nincs kiemelt motívum, túl nagy anyag), lenyomatok az elavuláshoz. A betöltött szakasz 40 versig egészében átmegy, hosszabbnál csak a megadott igehelyek versei. Ha nincs használható bibliai szöveg, a Mentor kérdezhető marad, a panel jelzi, hogy a szöveghűséget nem tudja megnézni.
- **D7, pontosítva (2026-12-22):** versazonosító akkor kötelező, ha a válasz bibliai állítást tesz, a szöveghűséget minősíti, vagy az állapota „Ellenőrizendő” (`makes_bible_claim`). Nyelvi, dramaturgiai és szerkesztési észrevételhez nem kell. Át nem adott igehelyre a Mentor csak hiányzóként utalhat.
- **Felület** (`cutting_table_mentor_ui.py`, bemutató válaszadó: `cutting_table_mentor_demo.py`):
  - **A panel:** egy sor arról, mit néz és mely versek vannak nála, összecsukott előnézet, „Kérdezem”, majd egyetlen visszajelzés azzal a részlettel, amelyre vonatkozik. A gomb a nézetválasztó sorában jobbra áll, mobilon a választó alatt.
  - **Előnézet:** ugyanazokból a sorokból készül, mint a prompt adatblokkjai; az egyezést teszt őrzi minden nézőpontban.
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
