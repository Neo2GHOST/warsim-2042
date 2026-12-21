# WARSIM 2042: návrh hry (simulace války řízená AI)

Verze návrhu: 0.2 (2026-12-21). Dokument je pro autora hry česky. **Hra sama, všechny prompty a všechny výstupy agentů jsou v angličtině.**

---

## 0. Shrnutí a základní principy

Tahová simulace války. Strany (státy, frakce, partyzáni) hrají AI agenti na lokálních GPU. „Bůh“ je skupina Claude subagentů volaných přes Anthropic SDK: rozhoduje, co se skutečně stalo, a vede historii. Uživatel všechno sleduje ve velkém GUI s vektorovou mapou. Může přehrávat historii, přepínat pohled „kdo co ví“, ručně upravit cokoli v libovolném dni a od té chvíle nechat vygenerovat novou větev časové osy.

Principy, na kterých návrh stojí:

1. **Pravdu drží kód, ne AI.** Stav světa je strukturovaná databáze. AI navrhuje změny jako strukturované „operace“ a kód je před zápisem zkontroluje.
2. **Náhodu dělá kód.** Hody kostkou, počasí a výběr náhodných událostí generuje seedovaný generátor. Bůh výsledky hodů jen převádí do příběhu.
3. **Utajení hlídá kód.** Agent strany dostane pouze svůj balík znalostí. Zpravodajský subagent boha smí do znalostí strany zapsat jen to, co odkazuje na pozorování, která kód spočítal jako fyzicky možná.
4. **Agent je bezestavový.** Každé volání dostane kompletní kontext pro daný krok. Jeho paměť je jen to, co je uložené v databázi: deník strany, kronika a znalosti.
5. **Všechno je verzované.** Každý herní den je uzel ve stromu časové osy. Úprava starého dne nic nepřepisuje, jen založí novou větev.
6. **Výměnné AI.** Každá role (agent i subagent) má v konfiguraci vlastní poskytovatele a model: Anthropic, OpenAI, lokální server kompatibilní s OpenAI na libovolné IP, nebo člověk.

---

## 1. Svět a scénáře

### 1.1 Rámec

- Reálná geografie: Ukrajina, západní Rusko, Bělorusko, Černé a Azovské moře, okraje Polska, Rumunska, Moldavska, Kavkazu a Kaspiku.
- Dnešní válka skončila zhruba v letech 2026–2028 příměřím. Pak přišla katastrofa (podle scénáře, ~2032–2037), státy se rozpadly a v letech 2036–2041 vznikly nové útvary s novými hranicemi.
- Hra začíná v létě 2042 (výchozí datum 2042-06-14, které jde změnit). Nová válka se vede o suroviny: černozem a potraviny, uhlí, uran, železnou rudu, lithium, vodu z Dněpru a funkční elektrárny a transformátory.
- **Žádné skutečné státy, osoby, armády ani symboly.** Všechny státy a postavy jsou smyšlené. Skutečná zůstává jen krajina, řeky a města.

### 1.2 Varianty katastrofy

Při zakládání kampaně si hráč jednu vybere. Všechny vycházejí ze skutečných studií nebo historických událostí, jen jsou dotažené dál, než studie předpovídají (fikce, nikoli předpověď).

| # | Název | Co se stalo | Populace regionu v r. 2042 (vs. 2025) | Co je vzácné / o co se válčí | Herní charakter |
|---|---|---|---|---|---|
| A | **The Grey Decade** | 2032: pandemie nového respiračního viru zoonotického původu (WHO pro takový patogen používá označení „Disease X“), smrtnost zhruba 10–20 %. Následuje kolaps zásobování, hladomory a druhé vlny. | ~35–45 % | Léky, vakcíny, lékaři, palivo, osivo | Karantény, zakázané zóny, nemoc jako nepřítel obou stran |
| B | **The Year Without Summer** | 2034: erupce o síle VEI 7 (srovnatelná s Tambora 1815) a dva až tři roky ochlazení se současným selháním více obilnic světa. | ~45–55 % | Potraviny, černozem, sklady obilí, osivo | Válka o pole a sila, počasí a sklizeň jako hlavní faktor |
| C | **Cold Soot** | 2033: omezená jaderná válka daleko od regionu (jiný kontinent). Saze ve stratosféře, „jaderný podzim“, hladomor ve 4. roce. Region nebyl zasažen přímo. | ~40–50 % | Potraviny, palivo, obchodní cesty | Uprchlíci z celé Evropy, přeplněná pole, obchod přes Černé moře |
| D | **Dark Grid** | 2036: geomagnetická bouře Carringtonovy třídy v době zeslabeného magnetického pole. Zničené vysokonapěťové transformátory, roky bez sítě, výpadek elektroniky a satelitů. | ~50–60 % | Elektřina, transformátory, vodní a jaderné elektrárny, uhlí, náhradní díly | Návrat ke koním, železnici a krátkovlnnému rádiu, téměř žádný průzkum ze vzduchu |
| E | **Cold Atlantic** | 2030s: zhroucení proudění AMOC, tuhé zimy v severozápadní Evropě a masová migrace na jihovýchod. Pomalejší katastrofa s menšími ztrátami na životech. | ~70–80 % (migrace) | Černozem jako evropská obilnice, voda, pracovní síla | Válka o půdu a uprchlíky, silné vnější mocnosti |
| F | **The Cascade** (doporučená výchozí) | Kombinace: pandemie 2032 rozvrátí údržbu infrastruktury a sluneční bouře 2037 dorazí na neopravenou síť. | ~30–40 % | Všechno výše, hlavně energie a potraviny | Nejvíc dramatu, a přesto každý krok reálně podložený |

Poznámky k realističnosti:
- *Přepólování magnetického pole* trvá podle současných poznatků staletí až tisíciletí. Proto je ve scénáři D jen „zeslabené pole a velká bouře“, ne náhlé přepólování.
- U pandemie se jako „20× smrtelnější než COVID-19“ citují hypotetické scénáře, nejde o prognózu WHO. Smrtnost 10–20 % je fikční nadsázka.
- Odhady následků jaderné zimy, sopečné zimy i zhroucení AMOC mají velký rozptyl a závisí na předpokladech. Pro hru je to výhoda: bůh dostane rozsah a konkrétní hodnotu si v něm zvolí.

Zdroje k inspiraci:
- Jaderná válka a hladomor: [Rutgers / Xia et al., Nature Food 2022](https://www.rutgers.edu/news/nuclear-war-would-cause-global-famine-and-kill-billions-rutgers-led-study-finds), [UChicago / Jägermeyr et al., PNAS 2020](https://computerscience.uchicago.edu/news/nuclear-food-shortage), [Eos](https://eos.org/research-spotlights/regional-nuclear-war-could-cause-a-global-famine)
- Sopečná zima: [preprint EGUsphere 2026 (Mazama, VEI 7)](https://egusphere.copernicus.org/preprints/2026/egusphere-2026-3266/egusphere-2026-3266.pdf), [Büntgen 2026, Annual Review](https://www.climatology.uni-mainz.de/files/2026/06/Buentgen_2026_AnnRev.pdf), [Volcanic winter (Wikipedia)](https://EN.wikipedia.com/wiki/Volcanic_winter)
- Sluneční bouře: [Cambridge „Helios“ scénář](https://www.jbs.cam.ac.uk/wp-content/uploads/2020/08/aig-helios-solar-storm-16-june.pdf), [Space weather & critical infrastructure (arXiv)](https://arxiv.org/pdf/2306.16380), [Power Magazine](https://www.powermag.com/severe-solar-storm-could-shut-down-u-s-grid-for-months-study-says)
- AMOC: [Carbon Brief](https://www.carbonbrief.org/ocean-current-collapse-could-trigger-profound-cooling-in-northern-europe-even-with-global-warming/), [Universiteit Utrecht](https://www.uu.nl/en/publication/what-will-happen-to-europe-if-the-gulf-stream-weakens-significantly), [Live Science (potraviny)](https://www.livescience.com/planet-earth/climate-change/there-are-no-easy-answers-here-new-study-forecasts-a-dire-dip-in-food-production-if-key-atlantic-currents-collapse)
- Pandemie: [Disease X a prevence (PMC)](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC10944944/), [Al Jazeera](https://www.aljazeera.com/news/2024/1/18/what-is-disease-x-and-how-will-pandemic-preparations-help-the-world)

### 1.3 Výchozí mapa „Dnieper Line“ (varianta 1)

Hranice jsou jen podobné dnešním, nejsou s nimi totožné. Souřadnice jsou WGS84 (lat, lon) a slouží jako výchozí návrh: v editoru se z nich vykreslí polygony a přesně se dotáhnou podél řek a pobřeží.

| ID | Stát (anglicky ve hře) | Hlavní město | Území (zhruba) | Role |
|---|---|---|---|---|
| `DNU` | **Dnieper Union** | Kyiv (50.45, 30.52) | Obě strany Dněpru od Polesí po Záporoží. Na západě hranice zhruba podél řeky Sluch (~27.3°E), na jihu po pobřeží mezi Mykolajivem a Melitopolem, včetně Kryvého Rihu, Dnipra a Kharkivu. | **Hlavní strana 1**: zemědělství, železná ruda, uran (Zhovti Vody), kapacita vodních elektráren na Dněpru |
| `EDR` | **Eastern Directorate** (Don–Volga Directorate) | Voronezh (51.67, 39.20) | Od Kurska a Bělgorodu přes Voronež po Rostov a Volgograd. Na západě sporný Donbas. | **Hlavní strana 2**: uhlí Donbasu, plyn, nedostatek potravin a vody |
| `CRL` | **Carpathian League** | Lviv (49.84, 24.03) | Západ od Sluchu po Karpaty. Volyň, Halič, Zakarpatí. | Neutrální, spíš s Dnieper Union |
| `BSP` | **Black Sea Free Ports** | Odesa (46.48, 30.73) | Pobřežní městský stát od dolního Dněstru po Mykolajivský liman (lon 29.6–31.9) | Obchod, flotila, prodává oběma stranám |
| `TAU` | **Taurida Protectorate** | Simferopol (44.95, 34.10) | Krym pod mezinárodní karanténní správou | Sporné území, vnější mocnosti |
| `MOS` | **Muscovy Remnant** | Moscow (55.75, 37.62) | Sever mimo hlavní mapu (Tula–Moskva) | Vnější hráč, oslabený, oportunista |
| `POZ` | **Polesian Exclusion Zone** | – | Jih Běloruska a Polesí (51.0–53.5°N, 24–31°E), vylidněno | Bez státu: mrchožrouti, pašeráci, partyzáni (frakce `PLS`) |
| `VIS` | **Vistula–Baltic Compact** | Warsaw (52.23, 21.01) | Západní okraj mapy | Vnější mocnost, sankce a dobrovolníci |
| `ANA` | **Anatolian Maritime Authority** | Ankara, mimo mapu | Kontroluje Bospor | Vnější mocnost, ovládá přístup k moři |

**Výchozí sporná linie DNU–EDR** (body od severu k jihu; pás širší než 5 km je při startu „šedá zóna“):
`(52.30, 34.10) → (51.35, 34.40) Sumy-sever → (50.55, 35.60) → (50.15, 36.90) východně od Kharkivu → (49.40, 37.60) Siverskyi Donets → (48.90, 38.40) → (48.10, 38.10) Donetsk (šedá zóna) → (47.45, 37.90) → (47.05, 37.40) Mariupol (EDR) → Azovské moře`

Klíčové sporné body a suroviny (body na mapě, ve hře jako `resource` a `objective`):
Kryvyi Rih (železo), Zhovti Vody (uran), Donbas (uhlí; Shevchenkivske lithium u Pokrovska), Polokhivske (lithium, Kirovohradská oblast), Zaporizhzhia NPP, kaskáda přehrad na Dněpru, Kakhovská nádrž (vyschlá), přístavy Berdiansk a Mariupol, sila v Poltavské oblasti, železniční uzly (Fastiv, Koziatyn, Kupiansk), Kerčský průliv.

**Další varianty startu** (každá je samostatný soubor ve `scenarios/`):
- Varianta 2 „Three Crowns“: DNU, EDR a třetí silný stát `DKH` (Don–Kuban Host) mezi Rostovem a Krasnodarem, válka tří stran.
- Varianta 3 „Frozen River“: hranice DNU/EDR přímo po Dněpru (východní břeh EDR), zimní start (2042-12-01), zamrzlá řeka jako cesta.
- Varianta 4 „Sandbox“: jen terén bez hranic. Hranice si nakreslí uživatel nebo je vygeneruje bůh podle zvoleného scénáře.

### 1.4 Úvod pro hráče (briefing)

Před dnem 1 se zobrazí obrazovka **Briefing**. Text vygeneruje subagent `Chronicler` ze scénáře a dá se upravit:
- jedna strana „The World in 2042“ (co se stalo od roku 2026, populace, technologie, klima),
- karta každého státu: vláda, vůdce (smyšlený), armáda, cíle, slabiny, co ví o protivníkovi,
- „Why war, why now“: zdroje, poslední incident,
- přehledová mapa s legendou, sporné body a výchozí pozice.

Briefing je zároveň uzel `day 0` v časové ose, takže jeho úprava může založit novou větev.

---

## 2. Datový model

Všechny struktury mají pevná schémata (Pydantic na serveru, z nich se generuje JSON Schema pro AI a TypeScript typy pro GUI).

### 2.1 Mapa a geometrie

- **Souřadnice:** WGS84 lat/lon, uložené v desetinných stupních. GUI ukazuje souřadnice kurzoru (DD, DMS, volitelně MGRS), měřítko a vzdálenost.
- **Projekce zobrazení:** Web Mercator přímo v MapLibre. Pro výpočty vzdáleností se používá geodetická vzdálenost (haversine nebo geographiclib).
- **Rozsah mapy:** výchozí lon 20–50°E, lat 42–58°N. Rozsah jde v kampani rozšířit (viz 7.6).
- **Mřížka terénu a vlastnictví:** hexagonální mřížka H3, rozlišení 5 (průměrná plocha ~250 km², hrana ~9 km), v daném rozsahu ~15–20 tisíc buněk. Pro detail (města, fronta) volitelně rozlišení 6 lokálně.
  - Každá buňka nese `terrain` (water, coast, plains, farmland, forest, marsh, hills, mountains, urban), `elevation_m`, `owner` (ID státu nebo `null`), `control` (`firm`, `contested`, `grey`), `population`, `infrastructure_damage`, `contamination` (radiace/epidemie) a `flags` (zaminováno, zatopeno…).
  - **Hranice státu není samostatný polygon.** Vzniká jako obrys buněk se stejným `owner`. Posunout hranici znamená změnit `owner` sady buněk. Kód tak pozná, kdo co vlastní, a hranice jsou vždy uzavřené a bez překryvů.
- **Lineární prvky (vektor):** řeky, pobřeží, silnice, železnice, plynovody, elektrické vedení. Každý má `status` (intact, damaged, destroyed), důležité mosty a přehrady jsou samostatné objekty.
- **Body:** města, sila, doly, elektrárny, letiště, přístavy, sklady.

### 2.2 Entity (cokoli, co se pohybuje nebo jedná)

```jsonc
{
  "id": "DNU-72MB",               // stabilní ID
  "faction": "DNU",
  "kind": "unit",                 // unit | person | convoy | ship | aircraft | group | civilian_group | animal_herd | phenomenon
  "name": "72nd Mechanized Brigade",
  "symbol": "SFGPUCIZ---E---",    // APP-6/MIL-STD-2525 SIDC pro ikonu (milsymbol)
  "echelon": "brigade",
  "parent": "DNU-OC-EAST",        // hierarchie velení
  "position": {"lat": 49.93, "lon": 36.41},
  "heading": 95,
  "path": [[49.93,36.41],[49.90,36.70]],  // plánovaná / aktuální trasa
  "destination": {"lat": 49.88, "lon": 36.95},
  "activity": "advancing",       // holding | moving | attacking | defending | retreating | resupplying | hiding | destroyed …
  "strength": {"personnel": 2900, "vehicles": 140, "morale": 0.62, "fatigue": 0.3, "supply_days": 4},
  "sensors": {"visual_km": 6, "drone_km": 25, "radio_intercept_km": 40},
  "comms":   {"radio_range_km": 60, "link_to_hq": "radio"},   // radio | courier | wire | none
  "significant": true,            // GUI drží jeho vlastní obraz světa (viz 2.5)
  "off_map_region": null          // vyplní se, když je mimo rozsah mapy (viz 7.6)
}
```

Osoby (`person`) mají navíc `role` (president, general, spy, journalist, smuggler…), `loyalty`, `health` a `location_entity` (třeba štáb, ve kterém se nachází).

### 2.3 Události a značky

`event`: `{id, day, time_of_day, type (battle, strike, accident, weather, epidemic, defection, disaster, political, civilian, animal…), position | area, participants[], summary, severity, visible_to_public, ttl_days}`. Na mapě se zobrazí jako ikona. Klíčové události (`key_moment: true`) se ukážou i na časové ose.

### 2.4 Rozkazy a záměry (výstup strany)

```jsonc
{
  "faction": "DNU", "day": 42,
  "orders": [{
    "id": "DNU-d42-o07",
    "issuer": "DNU-OC-EAST",          // kdo rozkaz vydal
    "recipients": ["DNU-72MB"],
    "type": "attack",                 // move | attack | defend | recon | strike | resupply | evacuate | negotiate | sabotage | build | propaganda …
    "objective": "Seize the bridge at Chuhuiv",
    "target": {"lat": 49.84, "lon": 36.69},
    "route": [[49.93,36.41],[49.86,36.60]],
    "timing": "dawn",
    "means": "two battalions, artillery prep 30 min, drones for spotting",
    "conditions": "abort if losses exceed 15%",
    "transmission": "radio_encrypted"  // ovlivňuje šanci na odposlech
  }],
  "communications": [ { "from":"DNU-PRES", "to":"BSP-GOV", "channel":"diplomatic", "text":"..." } ],
  "public_statements": [ { "by":"DNU-INFO", "medium":"radio_broadcast", "text":"..." } ],
  "intel_requests": ["Locate EDR artillery near Kupiansk"],
  "notebook_update": "Strategic plan: ..."    // soukromá dlouhodobá paměť strany
}
```

### 2.5 Pozorování a znalosti

- `observation` (počítá kód): `{id, day, observer (entity), observed (entity|event|cell), method (visual, drone, radio_intercept, informant, civilian_rumor, captured_document), quality 0–1, delay_hours, reached_hq: bool}`.
- `knowledge_item` (píše zpravodajský subagent boha): `{id, owner (frakce nebo entita), about, claim (anglický text), believed_position?, believed_strength?, confidence, source_observation_ids[], is_false: bool (vidí jen bůh), first_known_day, last_updated_day}`.
- **Znalosti se ukládají na dvou úrovních.** Znalost frakce obsahuje to, co se dostalo na velitelství. Znalost entity (jen u `significant`) obsahuje to, co ví ona sama, třeba odříznutá jednotka nebo špion.
- **Ochrana proti úniku informací:** kód odmítne `knowledge_item`, který neodkazuje na existující `observation` téhož vlastníka. Jediné výjimky jsou veřejné události (`visible_to_public`) a scénářová počáteční znalost.

### 2.6 Mapové operace (jediný způsob, jak měnit svět)

Bůh i uživatel mění svět stejnými operacemi a každá se zapíše s autorem (`ai:<role>` nebo `user`):

| Operace | Parametry | Kontrola kódem |
|---|---|---|
| `move_entity` | id, path, final_position, activity | Rychlost podle typu, terénu, silnic a počasí; nesmí do vody bez lodi |
| `create_entity` / `remove_entity` / `update_entity` | entita / id / pole | Platná frakce, rodič, SIDC |
| `set_owner` | cells[] nebo polygon, owner, control | Buňky existují, změna je lokální (mimo jednotky jen se zdůvodněním) |
| `set_terrain` | cells[], terrain | Bůh smí jen s událostí (povodeň, protržená přehrada, sopka) |
| `set_infrastructure` | feature_id, status | – |
| `add_event` / `update_event` | event | – |
| `add_arrow` | owner_view, from, to, style | Šipky záměrů pro mapu dané strany |
| `set_cell_attr` | cells[], attr, value | Rozsah hodnot |

Když operace kontrolou neprojde, kód vrátí chybu subagentovi a ten dostane jeden pokus o opravu. Pokud ani pak neprojde, operace se označí ⚠ v GUI a uživatel rozhodne.

---

## 3. Časová osa, větve a přegenerování

### 3.1 Strom

```
day0 ─ day1 ─ day2 ─ day3 ─ day4 ─ day5        branch "main"
                       └─ day3' ─ day4' ─ day5'  branch "bridge-holds" (uživatel změnil výsledek dne 3)
```

- **Uzel** = jeden herní den v jedné větvi: `{node_id, parent_node_id, branch, date, turn_length, status, seed}`.
- **Větev** = pojmenovaný ukazatel na poslední uzel. Uzly se sdílejí, nic se nekopíruje: obsah se ukládá podle hashe (content-addressed), takže nezměněná data jsou jen odkazy.
- Délka tahu je výchozí 1 den. Dá se nastavit (6 h pro intenzivní boje, 3–7 dní pro klidná období) a ukládá se v uzlu.

### 3.2 Fáze dne a závislosti

Každý den se skládá z fází. Každá fáze má uložený výstup (artefakt):

```
P0 state_in (stav na začátku dne = state_out předchozího uzlu)
P1 faction_orders[X]        ← state_in, knowledge[X], notebook[X]
P2 preprocess (kód)         ← P1, state_in      (pohyb, kontakty, hody, náhodné události)
P3 adjudication[sector]     ← P2
P4 event_director           ← P3, P2
P5 integration (+ map ops)  ← P3, P4
P6 observations (kód)       ← P5
P7 intel[X]                 ← P5, P6, knowledge[X]
P8 chronicle                ← P5, P7
P9 state_out, render frames ← P5, P7, P8
```

### 3.3 Úpravy uživatelem

- Uživatel může v kterémkoli uzlu upravit **libovolný artefakt**: text rozkazu, výsledek bitvy, kroniku, zpravodajské hlášení, deník strany, ale i mapu v editoru (operace s autorem `user`).
- Při první úpravě v uzlu, který má potomky, se nabídne:
  - **Fork** (výchozí): nová větev od tohoto uzlu. Původní větev zůstane beze změny.
  - **Edit in place**: jen u posledního uzlu větve, nebo když uživatel vědomě přepisuje (s varováním).
- Po úpravě kód podle grafu závislostí označí navazující fáze jako `stale`. Tlačítko **Regenerate from here** znovu spustí jen zastaralé fáze tohoto dne a pak pokračuje dalšími dny (počet dní volí uživatel nebo „až do zastavení“).
- Upravený artefakt dostane `locked: true`, takže ho přegenerování nepřepíše, a v GUI je označený ✎.
- **Porovnání větví:** dvě mapy vedle sebe se synchronizovaným posunem a zoomem, rozdíl entit a vlastnictví buněk, rozdíl kroniky.

### 3.4 Opakovatelnost

Každý uzel má `seed`, takže kostky a náhodné události jsou při přegenerování stejné. Volitelně jde zvolit „reroll dice“. Odpovědi AI deterministické nejsou, proto se ukládají celé, včetně promptu, modelu, parametrů, počtu tokenů a ceny.

---

## 4. Herní smyčka jednoho dne

```
for each day:
  P1  parallel: for each faction X → FactionPipeline(X)                 [lokální GPU]
  P2  code: validate orders, compute movement feasibility, contacts,
            sector clustering, dice rolls, random event draws, weather
  P3  parallel: for each sector → Adjudicator(sector)                   [Claude]
  P4  EventDirector                                                     [Claude]
  P5  Integrator → final outcomes + map ops → code validation loop      [Claude + kód]
  P6  code: observations (sensor ranges × terrain × weather × dice, comms delays, interception)
  P7  parallel: for each faction X (+ significant entities) → IntelOfficer(X)   [Claude]
  P8  Chronicler (+ každých N dní kompaktace historie)                  [Claude]
  P9  code: commit node, render frames, update UI
  if auto-run and no stop condition: next day
```

### 4.1 Co spočítá kód v P2

- **Kontrola rozkazů:** existující jednotky, adresát v dosahu spojení (jinak rozkaz dorazí opožděně nebo vůbec), zda je trasa fyzicky možná.
- **Pohyb:** maximální vzdálenost za den = základní rychlost × terén × silnice × počasí × únava × zásoby. Výsledkem je „nejdál možný bod“, bůh ho může jen zkrátit.
- **Kontakty:** dvojice entit nepřátelských stran, které se během dne mohou dostat do dosahu senzorů nebo zbraní. Z kontaktů se shlukují **sektory**, jeden sektor = jeden subagent `Adjudicator`.
- **Kostky:** pro každý rozkaz nebo akci `roll ∈ [0,1)` a pro každý kontakt sada hodů. Kód spočítá i **základní šanci** podle jednoduchých tabulek (poměr sil, terén, opevnění, překvapení). Bůh dostane obojí a výsledek musí respektovat: když hod < šance, akce převážně uspěje. Příběh, rozsah a vedlejší účinky vymyslí bůh.
- **Náhodné události:** tabulka událostí podle scénáře, ročního období a regionu (počasí, porucha, nemoc, dezerce, civilisté zablokují silnici, stádo na minovém poli, požár skladu, dezinformace, politický převrat…). Kód losuje 0–N událostí a místo; bůh je zapracuje do děje.
- **Počasí:** denní generátor podle ročního období a scénáře (sopečná zima = studená léta) pro celou mapu, s regionálními rozdíly.

### 4.2 Subagenti boha (Claude přes Anthropic SDK)

| Role | Kdy | Vstup | Výstup (strukturovaný JSON) |
|---|---|---|---|
| `Adjudicator` | paralelně, 1× na sektor | stav sektoru, rozkazy všech stran v sektoru, hody, šance, počasí | výsledky akcí (`success`, `partial`, `failure`), ztráty, posuny, nové události, návrh mapových operací, krátký popis (EN) |
| `EventDirector` | 1× | losované události, celkový přehled, výsledky sektorů | rozvinuté události (kdo, kde, dopad), dopady na civilisty a přírodu, mapové operace |
| `Integrator` | 1× | všechny výsledky | sloučení a odstranění rozporů (dvě jednotky na stejném místě, dvojí započtení), finální seznam mapových operací, `day_summary_truth` |
| `IntelOfficer` | paralelně, 1× na frakci (a významnou entitu) | výsledky dne, seznam pozorování dané frakce (z P6), dosavadní znalosti | nové a aktualizované `knowledge_item` s odkazy na pozorování, chyby a zkreslení (`is_false`), denní hlášení pro vedení frakce |
| `Chronicler` | 1× | výsledky dne, klíčové události | kronika dne (pravdivá), veřejné zprávy (co ví svět), `key_moments`; každých 10 dní souhrn starší historie |
| `Briefer` | den 0 a na vyžádání | scénář, stav | briefing pro hráče (1.4) |

Nastavení podle Anthropic SDK (ověřit při implementaci):
- výchozí model `claude-opus-5-5` s adaptivním myšlením a `output_config.effort` podle role (`high` pro Adjudicator a Integrator, `medium` pro Chronicler);
- strukturované výstupy přes `output_config.format` (JSON Schema z Pydantic) a streamování u dlouhých odpovědí;
- **prompt caching**: neměnný blok (pravidla, popis světa, statická mapa, schémata) na začátku a pak breakpoint, aby se opakované části platily levně;
- **server-side fallbacks** při `stop_reason: "refusal"` (válečné téma může občas narazit na bezpečnostní filtr); popisy držet na úrovni štábní hry;
- souběh omezený semaforem (počet souběžných volání nastavitelný).

### 4.3 Agenti stran (lokální GPU)

Pipeline jedné frakce (každá role může běžet na jiném modelu nebo serveru):

1. `Leader` (prezident a vláda): dostane briefing frakce, deník (`notebook`), denní zpravodajské hlášení, veřejné zprávy a diplomatickou poštu. Vydá strategické směrnice, diplomacii, veřejná prohlášení a aktualizuje deník.
2. `Staff` (generální štáb): dostane směrnice, svůj obraz bojiště (znalosti frakce, vlastní jednotky s přesnými údaji) a mapu ve formě seznamu buněk a objektů v okolí. Vydá konkrétní rozkazy jednotkám.
3. Volitelně `Commander[unit]` pro významné jednotky nebo osoby: dostane jen svůj rozkaz a svůj vlastní obraz světa. Vrátí, jak rozkaz provede. Může ho pochopit špatně, odmítnout nebo improvizovat.
4. Volitelně `InfoMinistry`: propaganda, dezinformace a cenzura.

Výstupy se sloučí do jednoho JSON dokumentu (2.4). Pro lokální modely:
- vynucený JSON (guided decoding nebo gramatika, podle serveru: vLLM, llama.cpp server, Ollama nebo LM Studio; ověřit podporu na konkrétním serveru) a jako záloha oprava nevalidního JSON druhým voláním;
- kontext 32–128 k tokenů, takže jde poslat jen relevantní výřez mapy (okolí vlastních jednotek a známých nepřátel), ne celý svět;
- přísná anglická politika (4.5).

Kteroukoli frakci může místo AI hrát **člověk**: GUI pak ukáže formulář rozkazů s mapou té frakce a hra čeká na odeslání.

### 4.4 Kontext a paměť agentů

Každé volání dostane:
1. statický blok: role, pravidla, popis frakce, schéma výstupu (cachovatelný),
2. souhrn historie (zhuštěná kronika z pohledu frakce),
3. posledních 3–5 dní podrobně,
4. aktuální znalosti a stav,
5. úkol pro tento den.

Délka se hlídá počítáním tokenů. Když se blíží limit modelu dané role, zhustí se starší dny, nikdy se nic tiše neusekne.

### 4.5 Angličtina

- Každý systémový prompt obsahuje pravidlo: *„Write exclusively in English. Keep proper names and untranslatable terms in their original form (e.g. place names, ranks such as 'otaman'), transliterated in Latin script where possible.“*
- Validátor výstupu: detekce jazyka (např. knihovna `lingua`) na všech textových polích. Pokud text není anglický, nebo je v něm cyrilice mimo seznam povolených vlastních jmen, následuje jeden opravný pokus se zpětnou vazbou a pak varování v GUI.
- Názvy míst používají jeden anglický přepis (Kyiv, Kharkiv, Dnipro, Zaporizhzhia…) podle slovníku ve `world/gazetteer.json`, který dostávají všichni agenti.

---

## 5. Konfigurace AI

### 5.1 Poskytovatelé

```yaml
providers:
  anthropic:
    type: anthropic                # oficiální anthropic SDK
    auth: profile                  # ant auth login, nebo env ANTHROPIC_API_KEY
  openai:
    type: openai
    api_key_env: OPENAI_API_KEY
  gpu1:
    type: openai_compatible        # vLLM / llama.cpp / Ollama / LM Studio
    base_url: http://192.168.3.50:8000/v1
    api_key_env: GPU1_KEY          # volitelné
    json_mode: guided_json         # guided_json | grammar | json_object | none
    max_concurrency: 1
  gpu2:
    type: openai_compatible
    base_url: http://192.168.3.51:11434/v1
    max_concurrency: 2
  human:
    type: human
```

Klíče se nikdy neukládají do konfigurace ani do databáze, jen název proměnné prostředí nebo profilu.

### 5.2 Směrování rolí

```yaml
routing:
  god.adjudicator:   {provider: anthropic, model: claude-opus-5-5, effort: high, max_tokens: 32000}
  god.integrator:    {provider: anthropic, model: claude-opus-5-5, effort: high}
  god.event_director:{provider: anthropic, model: claude-opus-5-5, effort: medium}
  god.intel:         {provider: anthropic, model: claude-opus-5-5, effort: medium}
  god.chronicler:    {provider: anthropic, model: claude-opus-5-5, effort: medium}
  faction.DNU.leader:{provider: gpu1, model: <lokální model>, temperature: 0.8}
  faction.DNU.staff: {provider: gpu1, model: <lokální model>}
  faction.EDR.*:     {provider: gpu2, model: <lokální model>}
  faction.PLS.*:     {provider: gpu2, model: <menší lokální model>}
  default:           {provider: gpu1}
fallback_chain: [gpu1, gpu2]          # když server neodpovídá
budget:
  max_usd_per_day: 5.0
  max_usd_per_campaign: 200
  stop_on_budget: true
```

V GUI je to tabulka role → poskytovatel → model s tlačítkem **Test connection** (pošle krátký dotaz a ověří JSON), ukazatelem latence a cenou za poslední den.

---

## 6. GUI

### 6.1 Technologie

- **Frontend:** React + TypeScript (Vite), **MapLibre GL JS** pro vektorovou mapu (bez externích dlaždic, vše z vlastních GeoJSON nebo vektorových dat offline), **Terra Draw** s adaptérem pro MapLibre pro kreslení a úpravy, **h3-js** pro hexy, **milsymbol** pro vojenské značky APP-6/MIL-STD-2525, vlastní SVG ikony pro osoby, události, zvířata a jevy.
- **Backend:** Python 3.12, FastAPI + WebSocket (živé streamování průběhu agentů), Pydantic, SQLite.
- Spuštění lokálně (`warsim serve` → prohlížeč). Později jde zabalit do okna (Tauri nebo Electron).
- Alternativa: Godot. Pro geodata, souřadnice a vektorové vrstvy je ale web výrazně jednodušší.

### 6.2 Rozvržení hlavní obrazovky

```
┌ Top bar ─────────────────────────────────────────────────────────────────────────┐
│ Campaign ▾ │ Branch: main ▾ │ ◀ 2042-07-25 (Day 42) ▶ │ ▶ Run day │ ▶▶ Run N │ ⏸ │ $ 1.84 today │ agents ●●●○ │
├ Left panel ──────┬──────────────────── Map ───────────────────────────┬ Right panel ───────┤
│ VIEW AS:         │                                                    │ INSPECTOR          │
│ ◉ Truth (God)    │   vektorová mapa, hexy, hranice, řeky, města,      │ vybraná entita:    │
│ ○ Dnieper Union  │   jednotky (APP-6), osoby, události, šipky,        │  vlastnosti, stav, │
│ ○ Eastern Dir.   │   mlha války podle pohledu                         │  historie pozic,   │
│ ○ Polesian part. │                                                    │  rozkazy, co ví,   │
│ ○ Entity…  🔍    │   lat 49.91 N  lon 36.52 E  │  scale 20 km         │  kdo o ní ví (a jak│
│ LAYERS ☑ terrain │                                                    │  přesně)           │
│ ☑ borders ☑ units│   [Split view: Truth | DNU]   [Compare branches]   │                    │
│ ☑ events ☑ arrows│                                                    │ EDIT TOOLS (God)   │
│ ☑ supply ☐ pop.  │                                                    │ ✥ move ✎ border    │
│ FILTERS …        │                                                    │ ▦ paint terrain …  │
├──────────────────┴────────────────────────────────────────────────────┴────────────────────┤
│ TIMELINE ─●──●───◆──●──●──◆◆──●── (◆ key moments) ▶ play ×1 ×4 ×16 │ branch graph ⎇        │
│ Tabs: [Orders] [Outcomes] [Events] [Intel] [Chronicle] [Public news] [Notebooks] [Agents/Log]│
└──────────────────────────────────────────────────────────────────────────────────────────────┘
```

### 6.3 Pohledy „kdo co vidí“

- **Truth:** všechny entity přesně. Volitelně šedě překryté „omyly“ stran (kde si strany myslí, že něco je).
- **Faction X:** vlastní jednotky přesně, nepřátelské jen ze `knowledge_item` frakce. Pozice je zobrazená s elipsou nejistoty, průhlednost odpovídá `confidence` a stáří informace („last seen day 39“). Falešné kontakty (fantomy) se zobrazí stejně jako pravé, protože strana je od pravých nerozezná. Mimo pozorované oblasti je mlha.
- **Entity Y** (významná jednotka nebo osoba): jen to, co ví ona sama.
- **Split view:** 2–4 synchronizované mapy (např. Truth | DNU | EDR).
- Každý pohled jde přehrávat v čase. Přepínač pohledu platí pro mapu i pro všechny panely: rozkazy a hlášení se filtrují podle toho, co daný pozorovatel smí vidět.

### 6.4 Časová osa a přehrávání

- Posuvník přes všechny dny větve, klávesy ←/→ krok po dni, přehrávání s volitelnou rychlostí a plynulou interpolací pohybu mezi dny.
- Značky klíčových momentů s popisem při najetí myší, kliknutím skok na den.
- **Graf větví** (podobný gitu): kliknutím na uzel se načte, pravým tlačítkem Fork / Rename / Compare / Delete branch (mazání s potvrzením).

### 6.5 Editor (role „God“ pro uživatele)

Všechny úpravy se zapisují jako mapové operace s autorem `user` a jdou vrátit (undo/redo):
- **Hranice:** štětec přes hexy (přiřadit vlastníka) nebo polygonová „laso“ výběrem; nastavení `control` (firm, contested, grey).
- **Terén:** štětec s typem terénu (voda, pevnina, hory, bažina…), velikost štětce v hexech.
- **Entity:** přidat z palety (APP-6 sestavovač SIDC), přetáhnout, upravit trasu a cíl (body trasy), editovat vlastnosti v inspektoru, smazat.
- **Události a značky:** přidat nebo posunout, nastavit dobu trvání.
- **Infrastruktura:** stav mostů, přehrad a tratí kliknutím.
- **Texty:** každý artefakt v záložkách má tlačítko ✎ (editor s porovnáním změn). Uložení spustí logiku forku a označení `stale` (3.3).

### 6.6 Entity mimo mapu

- Entita s pozicí mimo rozsah mapy dostane `off_map_region` (např. „Caspian“, „Baltic“, „Moscow region“, „Bosporus“). Regiony jsou pojmenované oblasti definované ve scénáři.
- Na okraji mapy se zobrazí **okrajová značka** se šipkou směrem k regionu a počtem entit, kliknutím se otevře seznam.
- Panel **Beyond the map:** tabulka entit mimo mapu po regionech a malá vložená přehledová mapa (inset) celého kontinentu.
- Tlačítko **Extend map**: rozšíří rozsah kampaně (předpočítá terén pro nové buňky z geodat) a od toho dne pracuje s větší mapou.

### 6.7 Další obrazovky

- **New campaign wizard:** scénář katastrofy (1.2), startovní mapa (1.3), frakce (AI nebo člověk, osobnost, cíle), délka tahu, seed, rozpočet.
- **Briefing** (1.4).
- **Agents/Log:** živý stream každého volání (prompt, odpověď, tokeny, cena, latence, opravné pokusy), filtr podle role a dne, tlačítko „replay this call“.
- **Prompt editor:** šablony promptů rolí (Jinja2), verzované; úprava šablony se projeví od dalšího generování.
- **Settings:** poskytovatelé, směrování, rozpočty, pravidla jazyka, rychlosti jednotek a tabulky šancí.
- **Export:** snímky (SVG/PNG) libovolného pohledu za zvolený rozsah dní, video MP4 přes ffmpeg (titulky s datem a klíčovými událostmi) a kronika jako Markdown nebo PDF.

---

## 7. Geodata (příprava mapy)

Jednorázový skript `tools/build_world.py` vytvoří `world/` ze zdrojových dat. Licence a přesné verze se ověří při stahování a zapíšou do `world/PROVENANCE.md`.

| Vrstva | Zdroj (návrh) | Poznámka |
|---|---|---|
| Pobřeží, řeky, jezera | Natural Earth 10m (public domain) | vektor, zjednodušené |
| Výšky (hory a kopce) | Copernicus DEM GLO-90 nebo ETOPO 2022 | výškový průměr na hex, sklon; stínování jako rastrový podklad |
| Pokryv (les, bažina, pole, město) | ESA WorldCover 10 m (CC BY 4.0) | převažující třída na hex |
| Města | Natural Earth populated places nebo GeoNames | populace 2025 jako základ pro přepočet podle scénáře |
| Silnice a železnice | OpenStreetMap (ODbL, nutné uvést zdroj) | jen hlavní tahy, zjednodušené |
| Elektrárny, doly, přehrady | OSM tagy, ručně doplněné | kontrolní seznam ve `world/objectives.csv` |

Skutečné státní hranice se **nepoužívají**. Hranice vznikají ze scénáře (1.3) přiřazením hexů.

---

## 8. Struktura projektu

```
warsim/
  backend/
    warsim/
      api/            FastAPI routes + websocket
      core/           schémata (Pydantic), mapové operace, validátory
      engine/         denní smyčka, fáze, graf závislostí, kostky, pohyb, senzory, události
      agents/         role, šablony promptů, sestavení kontextu, parsování výstupu
      providers/      anthropic.py, openai.py, openai_compatible.py, human.py, router.py
      storage/        SQLite, content-addressed blobs, větve
      render/         export snímků, video
    tests/
  frontend/           React + MapLibre app
  world/              předpočítaná geodata (generovaná, mimo git; v gitu jen skript a PROVENANCE)
  scenarios/          catastrophe_*.yaml, start_map_*.yaml, factions_*.yaml, event_tables/*.yaml
  prompts/            *.j2 (anglicky)
  campaigns/          uložené kampaně (mimo git)
  config/             providers.yaml, routing.yaml (bez klíčů)
  tools/              build_world.py, …
```

Úložiště kampaně: `campaigns/<name>/campaign.db` (SQLite: branches, nodes, artifacts, ops, observations, knowledge, llm_calls) + `blobs/` (komprimovaný JSON podle hashe) + `frames/`.

---

## 9. Náklady a výkon (hrubý odhad)

- Bůh (Claude Opus 5.5, $4 vstup / $20 výstup za 1 M tokenů): pro 2 hlavní strany a 3–6 sektorů zhruba 0,4–0,6 M vstupních a 50–80 k výstupních tokenů na den, tedy **~$2,5–4 za den bez cache a ~$1,5–2,5 s cache**. 100 dní tedy vyjde zhruba na $150–400. Ceny ověřit při implementaci. Rozpočtové limity jsou v konfiguraci (5.2).
- Frakce na lokálních GPU: zdarma, rychlost závisí na modelu. Paralelismus = počet GPU serverů.
- Délka jednoho dne: zhruba 2–6 minut (paralelní frakce, paralelní sektory). Režim **Auto-run** pak běží sám, dokud ho uživatel nezastaví, nedojde rozpočet nebo nenastane podmínka konce (kapitulace, mír, zvolené datum).

---

## 10. Rizika a otevřené otázky

1. **Rozpory v pravdě:** paralelní adjudikátoři si mohou odporovat. Řeší to Integrator a validace mapových operací.
2. **Únik informací:** zpravodajské subagenty kontroluje kód přes odkazy na pozorování; agentům stran se nikdy neposílají data jiné strany.
3. **Kvalita lokálních modelů:** malé modely mohou vydávat nesmyslné rozkazy. Pomůže validace, opravné pokusy, výřez mapy a jednoduchý seznam možných akcí.
4. **Odmítnutí bezpečnostními filtry:** abstraktní štábní styl, fallbacks, logování odmítnutí. Pokud je odmítnutí opakované, úlohu převezme jiný model nebo ji rozhodne uživatel.
5. **Velikost kontextu po stovkách dní:** periodické zhušťování historie z pohledu každé strany.
6. **Otevřené otázky pro autora:**
   - Má být uživatel jen pozorovatel a „bůh nad bohem“, nebo má hrát i za jednu stranu? (Návrh obojí umožňuje.)
   - Úroveň detailu: od brigád výš, nebo i jednotlivé čety a osoby? (Doporučení: brigády a prapory plus vybrané osoby.)
   - Jak brutální popisy? (Doporučení: střízlivý štábní styl.)
   - Kterou katastrofu a startovní mapu udělat jako první? (Doporučení: F „The Cascade“ + „Dnieper Line“.)

---

## 11. Plán implementace (milníky)

| M | Obsah | Výsledek |
|---|---|---|
| M0 | `build_world.py`, hexy, terén, gazetteer; prohlížeč mapy (MapLibre) se souřadnicemi | statická mapa regionu |
| M1 | Datový model, úložiště uzlů a větví, mapové operace a validace; startovní mapa „Dnieper Line“ v editoru (hranice, terén, entity) | kreslení a ukládání výchozího stavu |
| M2 | Denní smyčka s „hloupými“ agenty (pravidlové náhrady bez AI); časová osa, přehrávání | běžící hra bez AI, testovatelná |
| M3 | Poskytovatelé a směrování, agenti stran (lokální GPU), subagenti boha (Claude), validace angličtiny a JSON | první skutečné dny generované AI |
| M4 | Pozorování, znalosti, pohledy „kdo co vidí“, split view | mlha války |
| M5 | Úpravy textů, forky, `stale` a přegenerování, porovnání větví | alternativní historie |
| M6 | Náhodné události, kronika, briefing, export snímků a videa | záznam kampaně |
| M7 | Další scénáře a startovní mapy, člověk jako hráč, ladění | obsahové rozšíření |
