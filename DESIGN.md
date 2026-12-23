# WARSIM 2042: návrh hry (simulace války řízená AI)

Verze návrhu: 0.4 (2026-12-21). Dokument je pro autora hry česky. **Hra sama, všechny prompty a všechny výstupy agentů jsou v angličtině.**

> **Fikce.** WARSIM 2042 je fiktivní válečná hra (wargame), jejíž obsah generuje AI. Státy, osoby, armády a události jsou smyšlené; skutečná je jen krajina. Hra nic nepředpovídá, nehodnotí skutečné konflikty a neobsahuje návody ke skutečným zbraním ani operacím. Tento text je v GUI (lišta „AI-generated fiction“), v briefingu, v každém exportu a v úvodu každého promptu (viz 4.6).

Změny ve verzi 0.4: úspora tokenů u boha (9.1): vrstvený prompt s cache, klidné sektory bez AI, sloučený Resolver, IntelOfficer, Chronicler a Briefer na lokálním GPU, kompaktní zápis stavu, režim Economy (Batch API).

Změny ve verzi 0.3 oproti 0.2: větvení časové osy zrušeno (zůstává úprava a přegenerování budoucnosti), volba velikosti časového kroku, mapové značky pro rakety, letadla, drony, lodě, požáry a ztráty, scénáře zúžené na A, B a F (F jako první), detail od brigády výš, žádný lidský hráč, ověření Strata a lokálních modelů (4.3), body orientace místo souřadnic pro lokální AI, sekce o fikci a stylu.

---

## 0. Shrnutí a základní principy

Tahová simulace války. Strany (státy, frakce, partyzáni) hrají AI agenti na lokálních GPU. „Bůh“ je skupina Claude subagentů volaných přes Anthropic SDK: rozhoduje, co se skutečně stalo, a vede historii. Uživatel hru nehraje za žádnou stranu. Pozoruje ji ve velkém GUI s vektorovou mapou, přehrává historii, přepíná pohled „kdo co ví“ a může v libovolném dni cokoli upravit a nechat od té chvíle vygenerovat novou budoucnost.

Principy:

1. **Pravdu drží kód, ne AI.** Stav světa je strukturovaná databáze. AI navrhuje změny jako strukturované „operace“, kód je před zápisem zkontroluje.
2. **Náhodu dělá kód.** Hody kostkou, počasí a výběr náhodných událostí generuje seedovaný generátor. Bůh je jen převádí do příběhu.
3. **Utajení hlídá kód.** Agent strany dostane pouze svůj balík znalostí. Do znalostí strany se smí zapsat jen to, co odkazuje na pozorování, které kód spočítal jako fyzicky možné.
4. **Geometrii počítá kód.** Agenti stran pracují s pojmenovanými body orientace (města, lesy, řeky, mosty, kóty) a kód je převádí na souřadnice, trasy a vzdálenosti (2.1). Lokální modely tak nemusí počítat se souřadnicemi.
5. **Agent je bezestavový.** Každé volání dostane kompletní kontext pro daný krok. Paměť je jen to, co je v databázi (deník strany, kronika, znalosti).
6. **Jedna časová osa, upravitelná.** Úprava dne N zahodí dny po N (s možností vrátit) a vygeneruje se nová budoucnost (3).
7. **Výměnné AI.** Každá role má v konfiguraci vlastního poskytovatele a model: Anthropic, OpenAI, nebo lokální server kompatibilní s OpenAI (Strata, llama.cpp, vLLM, Ollama, LM Studio) na libovolné IP.

---

## 1. Svět a scénáře

### 1.1 Rámec

- Reálná geografie: Ukrajina, západní Rusko, Bělorusko, Černé a Azovské moře, okraje Polska, Rumunska, Moldavska, Kavkazu a Kaspiku.
- Dnešní válka skončila zhruba v letech 2026–2028 příměřím. Pak přišla katastrofa (podle scénáře), státy se rozpadly a v letech 2036–2041 vznikly nové útvary s novými hranicemi.
- Hra začíná v létě 2042 (výchozí datum 2042-06-14, které jde změnit). Nová válka se vede o suroviny: černozem a potraviny, uhlí, uran, železnou rudu, lithium, vodu z Dněpru a funkční elektrárny a transformátory.
- **Žádné skutečné státy, osoby, armády ani symboly.** Vše je smyšlené kromě krajiny, řek a měst.

### 1.2 Scénáře katastrofy

Ve verzi 1 jsou tři. **F se implementuje jako první**, A a B hned po něm (sdílejí většinu dat, liší se tabulkami událostí, počasím, populací a nedostatkovým zbožím).

| # | Název | Co se stalo | Populace regionu v r. 2042 (vs. 2025) | Co je vzácné / o co se válčí | Herní charakter |
|---|---|---|---|---|---|
| **F** | **The Cascade** (první) | 2032: pandemie rozvrátí zdravotnictví, zásobování a údržbu infrastruktury. 2037: geomagnetická bouře Carringtonovy třídy zasáhne neopravenou síť; vysokonapěťové transformátory zničené, roky bez celoplošné elektřiny, výpadky satelitů a elektroniky. | ~30–40 % | Energie (uhlí, vodní a jaderné elektrárny, transformátory), potraviny, léky, palivo, náhradní díly | Nejvíc dramatu; železnice, koně, krátkovlnné rádio, málo průzkumu ze vzduchu, zato drony z lokální výroby |
| A | **The Grey Decade** | 2032: pandemie nového respiračního viru zoonotického původu (WHO pro takový patogen používá označení „Disease X“), smrtnost zhruba 10–20 %, následuje kolaps zásobování, hladomory a druhé vlny. | ~35–45 % | Léky, vakcíny, lékaři, palivo, osivo | Karantény, zakázané zóny, nemoc jako třetí strana |
| B | **The Year Without Summer** | 2034: erupce síly VEI 7 (srovnatelná s Tambora 1815) a dva až tři roky ochlazení se současným selháním více obilnic světa. | ~45–55 % | Potraviny, černozem, sila, osivo | Válka o pole a sklady, počasí a sklizeň jako hlavní faktor |

Na později (zatím se neimplementují): C „Cold Soot“ (vzdálená omezená jaderná válka a jaderný podzim), D „Dark Grid“ (samotná sluneční bouře), E „Cold Atlantic“ (zhroucení AMOC).

Poznámky k realističnosti:
- Přepólování magnetického pole trvá staletí až tisíciletí, proto ve scénáři F vystupuje jen „zeslabené pole a velká bouře“.
- „20× smrtelnější než COVID-19“ je hypotetický scénář, ne prognóza WHO. Smrtnost 10–20 % je fikční nadsázka.
- Odhady následků sopečné zimy i sluneční bouře mají velký rozptyl. Pro hru je to výhoda: bůh dostane rozsah a konkrétní hodnotu si v něm zvolí.

Zdroje k inspiraci:
- Sopečná zima: [preprint EGUsphere 2026 (Mazama, VEI 7)](https://egusphere.copernicus.org/preprints/2026/egusphere-2026-3266/egusphere-2026-3266.pdf), [Büntgen 2026, Annual Review](https://www.climatology.uni-mainz.de/files/2026/06/Buentgen_2026_AnnRev.pdf), [Volcanic winter (Wikipedia)](https://EN.wikipedia.com/wiki/Volcanic_winter)
- Sluneční bouře: [Cambridge „Helios“ scénář](https://www.jbs.cam.ac.uk/wp-content/uploads/2020/08/aig-helios-solar-storm-16-june.pdf), [Space weather & critical infrastructure (arXiv)](https://arxiv.org/pdf/2306.16380), [Power Magazine](https://www.powermag.com/severe-solar-storm-could-shut-down-u-s-grid-for-months-study-says)
- Pandemie: [Disease X a prevence (PMC)](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC10944944/), [Al Jazeera](https://www.aljazeera.com/news/2024/1/18/what-is-disease-x-and-how-will-pandemic-preparations-help-the-world)
- Na později: [Rutgers / Xia et al., Nature Food 2022](https://www.rutgers.edu/news/nuclear-war-would-cause-global-famine-and-kill-billions-rutgers-led-study-finds), [UChicago / Jägermeyr et al., PNAS 2020](https://computerscience.uchicago.edu/news/nuclear-food-shortage), [Carbon Brief (AMOC)](https://www.carbonbrief.org/ocean-current-collapse-could-trigger-profound-cooling-in-northern-europe-even-with-global-warming/)

### 1.3 Výchozí mapa „Dnieper Line“

Hranice jsou jen podobné dnešním. Souřadnice jsou WGS84 (lat, lon) a slouží jako výchozí návrh: v editoru se z nich vykreslí hexy a přesně se dotáhnou podél řek a pobřeží.

| ID | Stát (anglicky ve hře) | Hlavní město | Území (zhruba) | Role |
|---|---|---|---|---|
| `DNU` | **Dnieper Union** | Kyiv (50.45, 30.52) | Obě strany Dněpru od Polesí po Záporoží. Na západě hranice zhruba podél řeky Sluch (~27.3°E), na jihu pobřeží mezi Mykolajivem a Melitopolem, včetně Kryvého Rihu, Dnipra a Kharkivu. | **Hlavní strana 1**: zemědělství, železná ruda, uran, vodní elektrárny na Dněpru |
| `EDR` | **Eastern Directorate** | Voronezh (51.67, 39.20) | Od Kurska a Bělgorodu přes Voronež po Rostov a Volgograd. Na západě sporný Donbas. | **Hlavní strana 2**: uhlí Donbasu, plyn, nedostatek potravin a vody |
| `CRL` | **Carpathian League** | Lviv (49.84, 24.03) | Západ od Sluchu po Karpaty | Neutrální, spíš s DNU |
| `BSP` | **Black Sea Free Ports** | Odesa (46.48, 30.73) | Pobřežní městský stát od dolního Dněstru po Mykolajivský liman (lon 29.6–31.9) | Obchod, flotila, prodává oběma stranám |
| `TAU` | **Taurida Protectorate** | Simferopol (44.95, 34.10) | Krym pod mezinárodní karanténní správou | Sporné území |
| `MOS` | **Muscovy Remnant** | Moscow (55.75, 37.62) | Sever za okrajem mapy | Vnější hráč, oportunista |
| `POZ` | **Polesian Exclusion Zone** | – | Jih Běloruska a Polesí (51.0–53.5°N, 24–31°E), vylidněno | Bez státu; partyzáni a pašeráci (frakce `PLS`) |
| `VIS` | **Vistula–Baltic Compact** | Warsaw (52.23, 21.01) | Západní okraj | Vnější mocnost |
| `ANA` | **Anatolian Maritime Authority** | mimo mapu | Kontroluje Bospor | Vnější mocnost, přístup k moři |

**Výchozí sporná linie DNU–EDR** (od severu k jihu; pás širší než 5 km je při startu „šedá zóna“):
`(52.30, 34.10) → (51.35, 34.40) Sumy-sever → (50.55, 35.60) → (50.15, 36.90) východně od Kharkivu → (49.40, 37.60) Siverskyi Donets → (48.90, 38.40) → (48.10, 38.10) Donetsk (šedá zóna) → (47.45, 37.90) → (47.05, 37.40) Mariupol (EDR) → Azovské moře`

Klíčové cíle a suroviny: Kryvyi Rih (železo), Zhovti Vody (uran), Donbas (uhlí; lithium Shevchenkivske), Polokhivske (lithium), Zaporizhzhia NPP, kaskáda přehrad na Dněpru, vyschlá Kakhovská nádrž, přístavy Berdiansk a Mariupol, sila v Poltavské oblasti, železniční uzly (Fastiv, Koziatyn, Kupiansk), Kerčský průliv.

Další startovní mapy (později): „Three Crowns“ (třetí stát Don–Kuban Host), „Frozen River“ (hranice po Dněpru, zimní start), „Sandbox“ (jen terén).

### 1.4 Úvod pro hráče (briefing)

Před dnem 1 se zobrazí obrazovka **Briefing**. Text vygeneruje subagent `Briefer` ze scénáře a dá se upravit:
- úvodní poznámka „This is an AI-generated work of fiction…“,
- jedna strana „The World in 2042“ (co se stalo od roku 2026, populace, technologie, klima),
- karta každého státu: vláda, vůdce (smyšlený), armáda, cíle, slabiny, co ví o protivníkovi,
- „Why war, why now“: zdroje, poslední incident,
- přehledová mapa s legendou, cíli a výchozími pozicemi.

Briefing je den 0 časové osy; jeho úprava přegeneruje celou hru (3.2).

---

## 2. Datový model

Všechny struktury mají pevná schémata (Pydantic na serveru, z nich se generuje JSON Schema pro AI a TypeScript typy pro GUI).

### 2.1 Mapa, geometrie a body orientace

- **Souřadnice:** WGS84 lat/lon v desetinných stupních. GUI ukazuje souřadnice kurzoru (DD, DMS, volitelně MGRS), měřítko a vzdálenost. Výpočty vzdáleností jsou geodetické.
- **Rozsah mapy:** výchozí lon 20–50°E, lat 42–58°N, v kampani rozšiřitelný (6.6).
- **Hexová mřížka H3, rozlišení 5** (průměrná plocha ~250 km², hrana ~9 km), ~15–20 tisíc buněk. Buňka nese `terrain` (water, coast, plains, farmland, forest, marsh, hills, mountains, urban), `elevation_m`, `owner`, `control` (firm, contested, grey), `population`, `infrastructure_damage`, `contamination` a `flags`. **Hranice státu** je obrys buněk se stejným `owner`; posunout hranici = přepsat `owner` buněk.
- **Lineární prvky:** řeky, pobřeží, silnice, železnice, vedení; důležité mosty a přehrady jako samostatné objekty se `status`.
- **Body orientace (gazetteer):** `world/gazetteer.json` obsahuje pojmenované body: města a vesnice, lesy, bažiny, jezera a rybníky, kóty, mosty, brody, křižovatky, nádraží, letiště, doly, elektrárny, sila. Každý má `id`, anglický název (jednotný přepis: Kyiv, Kharkiv, Dnipro…), typ, souřadnice a `importance`. Body pro hru se vyberou automaticky z geodat a doplní ručně; v okolí fronty hustěji (zhruba po 5–10 km).
- **Jak agenti stran určují místo:** jen pomocí bodů orientace a jednoduchých relací, nikdy surovými souřadnicemi:
  ```jsonc
  {"anchor": "Chuhuiv"}                                    // přímo bod
  {"anchor": "Chuhuiv", "dir": "NE", "km": 5}              // relativně k bodu
  {"between": ["Chuhuiv", "Balakliia"]}                    // mezi dvěma body
  {"along": "Siverskyi Donets", "from": "Chuhuiv", "to": "Izium"}   // podél řeky / silnice
  ```
  Kód z toho spočítá souřadnice a trasu (hledání cesty po silnicích a terénu). Agent dostane ke každé situaci seznam relevantních bodů a tabulku vzdáleností a časů přesunu („Kharkiv → Chuhuiv: 37 km by road, ~1 day for a mechanized brigade“), aby nic nepočítal sám.
- Bůh (Claude) může pracovat s body i se souřadnicemi; mapové operace ukládají vždy souřadnice.

### 2.2 Entity

Úroveň detailu: **od brigády výš** (brigáda, divize, sbor, armáda, flotila, letecké uskupení). Menší jednotka nebo skupina (průzkumný oddíl, speciální skupina, konvoj, jedna loď, letka, roj dronů) existuje jako samostatná entita **jen pokud má významný úkol**, a po jeho splnění se vrátí do mateřské jednotky (`merge_into`). Osoby jen ty významné (vůdci, velitelé, vyjednavači, špioni, novináři).

```jsonc
{
  "id": "DNU-72MB",
  "faction": "DNU",
  "kind": "unit",                 // unit | detachment | person | convoy | ship | air_group | drone_group | civilian_group
  "name": "72nd Mechanized Brigade",
  "symbol": "SFGPUCIZ---F---",    // APP-6/MIL-STD-2525 SIDC (milsymbol)
  "echelon": "brigade",
  "parent": "DNU-OC-EAST",
  "position": {"lat": 49.93, "lon": 36.41},
  "near_anchor": "Kharkiv",       // dopočítá kód, pro texty a agenty
  "path": [[49.93,36.41],[49.90,36.70]],
  "destination": {"lat": 49.88, "lon": 36.95},
  "activity": "advancing",       // holding | moving | attacking | defending | retreating | resupplying | hiding | destroyed …
  "strength": {"personnel": 2900, "vehicles": 140, "morale": 0.62, "fatigue": 0.3, "supply_days": 4},
  "sensors": {"visual_km": 6, "drone_km": 25, "radio_intercept_km": 40},
  "comms":   {"radio_range_km": 60, "link_to_hq": "radio"},
  "significant": true,            // GUI drží její vlastní obraz světa (2.5)
  "task": null,                   // u dočasné entity: významný úkol, kvůli kterému existuje
  "merge_into": null,
  "off_map_region": null
}
```

### 2.3 Události a mapové značky

Vše, co se na mapě stane a není to entita, je **značka** (`marker`). Má typ, polohu nebo dráhu, čas, popis a **význam**, který s časem klesá. Když klesne pod práh, značka zmizí (zůstává v historii a při přehrávání se zobrazí ve svém dni).

| Typ značky | Geometrie | Zobrazení | Výchozí doba zobrazení |
|---|---|---|---|
| `missile_strike` | oblouk ze startu do cíle (+ zachycení, pokud bylo) | animovaná dráha, ikona dopadu | 2 dny |
| `artillery_fire` | svazek čar z palebného postavení do oblasti | šrafovaná oblast cíle | 1 den |
| `air_sortie` | trasa letadla nebo skupiny (tam a zpět) | čárkovaná dráha + ikona letadla | 1 den |
| `drone_activity` | trasa nebo oblast (roj) | tečkovaná dráha / oblast | 1 den |
| `naval_track` | trasa lodi | čára + ikona lodi | 3 dny |
| `fire` | bod nebo oblast | animovaný plamen, slábne | dokud hoří + 2 dny |
| `destroyed_target` | bod | přeškrtnutý symbol objektu | 7 dní (u klíčových cílů trvale ikona stavu) |
| `military_casualties` | bod nebo oblast | střízlivá ikona s číslem (KIA / WIA / MIA) | 3 dny |
| `civilian_casualties` | bod nebo oblast | střízlivá ikona s číslem | 5 dní |
| `battle` | oblast | zkřížené meče, velikost podle intenzity | 3 dny |
| `explosion` / `accident` | bod | ikona | 2 dny |
| `epidemic` / `contamination` | oblast | šrafování | dokud trvá |
| `refugees` | trasa | proud šipek | 3 dny |
| `weather` | oblast | ikona (bouře, mráz, povodeň) | dokud trvá |
| `political` / `other` | bod (město) | ikona | 3 dny |

- `significance` 0–1 nastaví bůh; zobrazení končí podle `ttl_days × significance` (min. 1 den). Klíčové momenty (`key_moment: true`) mají vlastní značku na časové ose.
- **Najetí myší** ukáže tooltip: název, čas, kdo, co, výsledek, čísla ztrát a odkaz na hlášení. Kliknutím se otevře detail v pravém panelu.
- Ztráty se zobrazují jen jako čísla a neutrální ikony, bez obrazových detailů (6.3, 4.6).
- Značky patří do pohledů stejně jako entity: strana vidí jen značky, o kterých ví (vlastní akce, pozorování, veřejné zprávy).

### 2.4 Rozkazy a záměry (výstup strany)

Výstup pokrývá celý zvolený časový krok (3.3). Místa jsou body orientace (2.1).

```jsonc
{
  "faction": "DNU", "period": {"from": "2042-07-25", "days": 1},
  "orders": [{
    "id": "DNU-d42-o07",
    "issuer": "DNU-OC-EAST",
    "recipients": ["DNU-72MB"],
    "type": "attack",                 // move | attack | defend | hold | recon | strike | resupply | evacuate | negotiate | sabotage | build | propaganda
    "objective": "Seize the bridge at Staryi Saltiv",
    "target": {"anchor": "Siverskyi Donets bridge at Staryi Saltiv"},
    "route": [{"anchor": "Kharkiv"}, {"anchor": "Chuhuiv", "dir": "N", "km": 8}],
    "timing": "dawn",
    "means": "two battalions, artillery preparation, drones for spotting",
    "conditions": "abort if losses exceed 15%",
    "transmission": "radio_encrypted"
  }],
  "communications": [ { "from":"DNU-PRES", "to":"BSP-GOV", "channel":"diplomatic", "text":"..." } ],
  "public_statements": [ { "by":"DNU-INFO", "medium":"radio_broadcast", "text":"..." } ],
  "intel_requests": ["Locate EDR artillery near Kupiansk"],
  "notebook_update": "Strategic plan: ..."
}
```

### 2.5 Pozorování a znalosti

- `observation` (počítá kód): `{id, time, observer, observed (entity|marker|cell), method (visual, drone, radio_intercept, informant, civilian_rumor, captured_document), quality 0–1, delay_hours, reached_hq}`.
- `knowledge_item` (píše zpravodajský subagent): `{id, owner (frakce nebo entita), about, claim (EN), believed_position?, believed_strength?, confidence, source_observation_ids[], is_false (vidí jen bůh), first_known, last_updated}`.
- Znalost frakce = co se dostalo na velitelství. Znalost entity (jen `significant`) = co ví ona sama.
- **Ochrana proti úniku:** kód odmítne `knowledge_item` bez odkazu na existující `observation` téhož vlastníka (výjimkou jsou veřejné události a počáteční znalost ze scénáře).

### 2.6 Mapové operace (jediný způsob, jak měnit svět)

Bůh i uživatel mění svět stejnými operacemi; každá se zapíše s autorem (`ai:<role>` nebo `user`):

| Operace | Parametry | Kontrola kódem |
|---|---|---|
| `move_entity` | id, path, final_position, activity | Rychlost podle typu, terénu, silnic, počasí; nesmí do vody bez lodi |
| `create_entity` / `remove_entity` / `update_entity` / `merge_entity` | entita / id / pole | Platná frakce, rodič, SIDC, pravidlo úrovně detailu (2.2) |
| `set_owner` | cells[] nebo polygon, owner, control | Buňky existují, změna navazuje na pohyb jednotek nebo událost |
| `set_terrain` | cells[], terrain | Jen s událostí (povodeň, protržená přehrada…) |
| `set_infrastructure` | feature_id, status | – |
| `add_marker` / `update_marker` | marker (2.3), včetně dráhy | Typ, geometrie, dosah zbraně nebo letounu vůči vzdálenosti |
| `add_arrow` | owner_view, from, to, style | Šipky záměrů v mapě strany |
| `set_cell_attr` | cells[], attr, value | Rozsah hodnot |

Neplatná operace se vrátí subagentovi s chybou na jeden opravný pokus; pak se označí ⚠ v GUI a rozhodne uživatel.

---

## 3. Časová osa, časový krok a přegenerování

### 3.1 Jedna časová osa

Hra má jednu lineární osu `day0 → day1 → … → dayN`. Každý krok je uzel `{step_id, date_from, date_to, status, seed}` s uloženými artefakty všech fází (3.4). Větvení ani strom větví není.

### 3.2 Úprava minulosti a nová budoucnost

1. Uživatel otevře libovolný krok a upraví cokoli: text rozkazu, výsledek akce, kroniku, hlášení, deník strany nebo mapu (editor, operace s autorem `user`).
2. Uložení ukáže potvrzení: *„Steps after 2042-07-25 (18 steps) will be discarded and regenerated.“*
3. Po potvrzení se pozdější kroky přesunou do **koše** (jedna úroveň undo: poslední zahozená budoucnost jde obnovit, dokud se nepřegeneruje znovu) a ve zvoleném kroku se znovu spustí jen fáze, které na úpravě závisí (3.4).
4. Upravený artefakt dostane `locked: true` (✎ v GUI), přegenerování ho nepřepíše.
5. Pak se pokračuje generováním dalších kroků podle dialogu Run (3.3).

Kostky a náhodné události mají seed kroku, takže se při přegenerování opakují stejně, pokud uživatel nezvolí „reroll dice“. Všechny odpovědi AI se ukládají celé (prompt, model, parametry, tokeny, cena).

### 3.3 Volba časového kroku (dialog Run)

Před spuštěním si uživatel zvolí:

| Pole | Možnosti | Příklad |
|---|---|---|
| **Advance by** | počet dní (nebo „until stopped“) | 30 days |
| **Step size** | 6 h, 12 h, 1 day, 2 days, 3 days, 7 days | 1 day |
| **Pause on** | klíčový moment, bitva nad zvolenou velikost, ztráta klíčového cíle, překročení rozpočtu, chyba | key moment, budget |
| **Budget cap** | USD pro tento běh | 20 USD |

- Předvolby: „Detailed“ (1 day × 7), „Campaign“ (3 days × 30 dní), „Fast forward“ (7 days × 90 dní), „Battle“ (6 h × 2 dny).
- Při větším kroku agenti stran vydávají rozkazy na celé období s podmínkami („if…then“) a bůh vyhodnotí celé období najednou. Kód upraví limity pohybu a pravděpodobnosti na délku kroku; uvnitř kroku se ukládá časová značka událostí, takže přehrávání je plynulé.
- Krok jde měnit i během běhu (od dalšího kroku).

### 3.4 Fáze kroku a závislosti

```
P0 state_in (stav na začátku = state_out předchozího kroku)
P1 faction_orders[X]        ← state_in, knowledge[X], notebook[X]
P2 preprocess (kód)         ← P1, state_in      (pohyb, kontakty, hody, náhodné události, počasí)
P3 adjudication[sector]     ← P2      (aktivní sektory AI, klidné a drobné střety kód)
P4 –                                   (sloučeno do P5)
P5 resolver (+ map ops)     ← P2, P3
P6 observations (kód)       ← P5
P7 intel[X]                 ← P5, P6, knowledge[X]
P8 chronicle                ← P5, P7
P9 state_out, render frames ← P5, P7, P8
```

Úprava artefaktu označí závislé fáze `stale`; přegenerují se jen ty.

---

## 4. Herní smyčka jednoho kroku

```
for each step:
  P1  parallel: for each faction X → FactionPipeline(X)                 [lokální GPU]
  P2  code: validate orders, resolve anchors → coordinates, pathfinding, movement limits,
            contacts, sector clustering, dice rolls, random event draws, weather
  P3  quiet sectors + small skirmishes → rules engine                   [kód (+ Skirmish, lokální GPU)]
      prewarm cache (L1–L3), then parallel: active sectors → Adjudicator [Claude]
  P5  Resolver: events + merge + final map ops → code validation loop   [Claude + kód]
  P6  code: observations (sensors × terrain × weather × dice, comms delays, interception)
  P7  parallel: for each faction X (+ significant entities) → IntelOfficer(X)   [lokální GPU]
  P8  Chronicler (+ každých N kroků zhuštění historie)                  [lokální GPU]
  P9  code: commit step, decay markers, render frames, update UI
  check pause conditions → next step
```

### 4.1 Co spočítá kód v P2

- **Rozkazy:** existující jednotky, adresát v dosahu spojení (jinak zpoždění), převod bodů orientace na souřadnice, kontrola, že bod existuje (neznámý název → nejbližší shoda + varování, nebo vrácení agentovi).
- **Pohyb:** hledání cesty (A* po hexech se silnicemi), maximální vzdálenost za krok = rychlost × terén × silnice × počasí × únava × zásoby × délka kroku. Když dosah nestačí na celý hex, jednotka ujde jeho část a v dalším kroku pokračuje odtamtud.
- **Kontakty a sektory:** dvojice nepřátelských entit, které se mohou dostat do dosahu senzorů nebo zbraní; shluky kontaktů = sektory (jeden subagent `Adjudicator` na sektor). Údery na dálku (rakety, letectvo, drony) se přiřadí do sektoru cíle.
- **Kostky a šance:** pro každou akci hod `[0,1)` a základní šance z jednoduchých tabulek (poměr sil, terén, opevnění, překvapení, počasí, protivzdušná obrana). Bůh musí výsledek respektovat; příběh a vedlejší účinky vymýšlí sám.
- **Náhodné události:** tabulka podle scénáře, ročního období a regionu (porucha, nemoc, dezerce, civilisté na silnici, zvěř na minovém poli, požár skladu, dezinformace, převrat, bouře…).
- **Počasí:** denní generátor podle ročního období a scénáře.

### 4.2 Subagenti boha (Claude přes Anthropic SDK)

| Role | Výchozí AI | Kdy | Vstup | Výstup (strukturovaný JSON) |
|---|---|---|---|---|
| `Adjudicator` | Claude | paralelně, 1× na **aktivní** sektor (klidné sektory řeší kód, 9.1) | společný stav kroku (L1–L3) + zadání sektoru, hody, šance, počasí | výsledky akcí (`success`, `partial`, `failure`), ztráty, posuny, značky (2.3), mapové operace, stručný popis |
| `Resolver` | Claude | 1× (sloučený EventDirector + Integrator) | losované události, výsledky sektorů | rozvinuté události, dopady na civilisty a přírodu, odstranění rozporů, finální mapové operace, `step_summary_truth` |
| `IntelOfficer` | lokální GPU | paralelně, 1× na frakci (a významnou entitu) | výsledky, seznam pozorování dané frakce, dosavadní znalosti | `knowledge_item` s odkazy na pozorování, zkreslení, hlášení pro vedení |
| `Chronicler` | lokální GPU | 1× (podrobně jen při klíčovém momentu) | výsledky, klíčové události | kronika kroku, veřejné zprávy, `key_moments`; periodické zhuštění historie |
| `Briefer` | lokální GPU | krok 0 | scénář, stav | briefing (1.4) |
| `Skirmish` | lokální GPU | 1× za krok, pokud jsou drobné střety | výsledky drobných střetů z tabulek | jedna věta ke každému střetu |

Role „bůh“ na lokálním GPU dostávají stejný rámec fikce a stejná pravidla; kterákoli jde v konfiguraci vrátit na Claude.

Nastavení (ověřit proti dokumentaci SDK při implementaci):
- výchozí model `claude-opus-5-5`, `output_config.effort` `medium` (`high` jen pro velké bitvy), viz 9.1;
- strukturované výstupy přes `output_config.format` (JSON Schema z Pydantic), streamování u dlouhých odpovědí;
- vrstvený prompt a prompt caching (L1–L4), zahřátí cache před paralelními voláními, viz 9.1;
- server-side `fallbacks` při `stop_reason: "refusal"`; odmítnutí se logují (10);
- souběh omezený semaforem, rozpočet (5.2).

#### Doplněno v M8 (platí před starším textem)
- **Svět** (`world.events`): kód vylosuje téma a oblast, AI vymyslí událost a zvolí dopad z omezeného seznamu.
- **Vedlejší státy** (`faction.minor`): v denním kroku jednají tři; přednost mají ty, které dostaly zprávu.
- **Bůh rozhoduje bitvy** (`god.judge`): dostane šanci a hod kostkou jako vodítko, kód hlídá meze ztrát a ústupu.
- **Štáb** vybírá jen z možností, které kód spočítal pro danou jednotku (cíle v dosahu, místa pochodu).
- Všechny role běží na Gemmě 4 26B v LM Studiu bez přemýšlení; denní krok trvá zhruba 30–50 s.

### 4.3 Agenti stran na lokálních GPU

#### Ověření Strata a Qwen3.8-Flash-Next

Zjištěno z dokumentace a ověřeno živým testem (viz níže):

- **Strata** ([GitHub Niko1221/Strata](https://github.com/Niko1221/Strata), MIT) má server kompatibilní s OpenAI (`/v1/chat/completions`, výchozí `http://127.0.0.1:8080/v1`) a také s Anthropic (`/v1/messages`).
- **JSON výstup:** `response_format` s `{"type": "json_object"}` i `{"type": "json_schema", …}` je podporovaný. Dokumentace ale uvádí, že jde o **„schema prompting followed by server validation, not grammar-constrained decoding“**: schéma se vloží do promptu a server výsledek zkontroluje. Neplatný výstup vrátí HTTP 502 s `error.code: structured_output_failed`. Plnou kontrolu schématu dělá jen s volitelným balíčkem `jsonschema`, jinak kontroluje jen „jeden JSON objekt“. Gramatiky (GBNF) ani řízené dekódování nejsou zdokumentované. **Závěr: použitelné, ale hra musí 502 zachytit a zopakovat (max. 2×) a schéma znovu ověřit sama.**
- **Myšlení:** `reasoning_effort` (`none`/`low`/`medium`/`high`, výchozí `high`) nebo `chat_template_kwargs.enable_thinking: false`, volitelně `reasoning_budget_tokens`. Pro agenty stran doporučuji `low` nebo `medium` (rychlost) a pro `Leader` `medium`.
- **Kontext:** volí se při spuštění (8K–262K); delší požadavek server odmítne, nic neusekne. Pro hru stačí 32–64 k.
- **Souběh:** `--parallel N` (1–64); spouštěcí průvodce doporučuje pro 24 GB kartu 3 souběžné požadavky. Bez parametru běží jeden požadavek najednou.
- **Qwen3.8-Flash-Next** ([Hugging Face](https://huggingface.co/Qwen/Qwen3.8-Flash-Next)): MoE, 125 B parametrů + 51 B N-gram embeddingů, **6 B aktivních** na token, kontext 262 k, myšlení zapnuté ve výchozím stavu. Výrobce uvádí silné výsledky v plnění instrukcí (IFBench 81,3) a použití nástrojů (Toolathlon 73,5); BFCL ani tau-bench neuvádí. Pod Stratou běží s experty v RAM: kvantizace Q2_0 je 66 GB ke stažení a potřebuje **zhruba 64 GB systémové RAM**.
- **Rychlost:** repozitář Strata uvádí z RTX 5070 12 GB + 64 GB DDR5 (Q2_0, starší verze enginu) ~87 tok/s výstup při 1K kontextu a ~74 tok/s při 128K. Na vašem stroji naměřeno ~82–84 tok/s při krátkých promptech (tabulka níže).

**Živý test (2026-12-21)** skriptem [tools/probe_llm.py](tools/probe_llm.py) proti lokální Stratě na `http://127.0.0.1:47831/v1`, model `nvfp4-nvfp4` (podle názvu kvantizace NVFP4, pravděpodobně Qwen3.8-Flash-Next; server to neuvádí):

| Test | `reasoning_effort: low` (3 běhy) | `reasoning_effort: medium` (5 běhů) |
|---|---|---|
| JSON podle schématu rozkazů (`json_schema`) | 3/3 platné | 5/5 platné |
| Rozkazy s body orientace (`json_object` + schéma v promptu, jen povolené názvy) | 3/3 | 5/5 |
| Souřadnice (nejbližší místo, vzdálenost, bod 20 km na východ) | 9/9, chyba bodu 0,1 km | 15/15, chyba bodu 0,1 km |
| Průměrná doba odpovědi | 11,9 s | 15,8 s |
| Rychlost výstupu (včetně zpracování promptu) | ~82 tok/s | ~84 tok/s |

Závěr: **Strata s tímto modelem požadovaný JSON zvládá** a jednoduchou práci se souřadnicemi také. Test měl krátké prompty; skutečné prompty hry budou delší (desítky tisíc tokenů), takže retry na 502 a vlastní kontrola schématu zůstávají. Body orientace zůstávají výchozím režimem agentů stran (kratší prompty, odolnější proti chybám), ale konfigurace dovolí u silného modelu i režim se souřadnicemi (`location_mode: anchors | coordinates`).

Opakování testu (klíč jen v proměnné prostředí, ne v souboru):

```powershell
python tools\probe_llm.py --base-url http://127.0.0.1:47831/v1 --api-key-env STRATA_KEY --runs 5 --reasoning-effort low
```

#### Doporučené alternativy pro 24 GB VRAM

| Model | Typ | Proč | Na co si dát pozor |
|---|---|---|---|
| **Qwen3.8-Flash-Next** (Strata) | MoE 125B/6B aktivních | Nejsilnější z možností, dobré plnění instrukcí, velký kontext | Potřebuje ~64 GB RAM; JSON jen validací (retry) |
| **Qwen4-35B-A3B** | MoE 35B/3B aktivních | Celý ve VRAM (Strata „Balanced“ 22,6 GB pro 24 GB kartu), velmi rychlý, novější generace | Nový model (12/2026), benchmarky z malého počtu zdrojů; ověřit |
| **Qwen3.8-27B** | dense 27B | Nejčastěji doporučovaný model pro 24 GB, nástroje, 256K kontext; Q4 ~18 GB | Pomalejší než MoE |
| **Gemma 4 31B** | dense | Doporučovaný pro striktní JSON | Q4 na 24 GB těsně, menší kontext |
| **Qwen3-Coder-30B-A3B** | MoE | Nejvyzrálejší volání nástrojů, rychlý | Zaměřený na kód, slabší pro strategii a text |

Pro modely mimo Strata doporučuji **llama.cpp server nebo vLLM**, protože umí skutečné řízené dekódování (llama.cpp převádí `json_schema` na gramatiku, vLLM má guided decoding), takže JSON je platný vždy. Strata pro ně zůstává volitelná. Čísla a doporučení vycházejí z webových přehledů ([betterclaw.io](https://www.betterclaw.io/blog/best-local-llm-24gb-vram), [vdf.ai](https://vdf.ai/blog/best-local-llm-by-vram/), [insiderllm.com](https://insiderllm.com/guides/function-calling-local-llms/)); rozhodne až měření skriptem `probe_llm.py` na vašem hardwaru.

#### Zjednodušení, aby to lokální AI zvládla (platí vždy)

Zjednodušení nejsou nouzové řešení, ale výchozí návrh, protože zlepšují výsledky i u silných modelů:

1. **Body orientace místo souřadnic** (2.1): agent píše „Chuhuiv, 5 km NE“, kód počítá souřadnice, trasy a vzdálenosti.
2. **Tabulky místo výpočtů:** agent dostane hotové vzdálenosti, časy přesunů, dosahy zbraní a poměry sil.
3. **Výřez světa:** jen okolí vlastních jednotek, známí nepřátelé a cíle (desítky bodů, ne tisíce buněk).
4. **Uzavřené výčty:** typy rozkazů, jednotek a kanálů jsou `enum`; ID jednotek a názvy bodů jen ze seznamu, který agent dostal.
5. **Malé kroky:** `Leader` (strategie, text) a `Staff` (rozkazy) jsou oddělená volání s krátkými výstupy; `Staff` volitelně po skupinách armád.
6. **Oprava místo selhání:** neplatný JSON nebo neznámý bod → jedno opravné volání s přesnou chybou; když selže znovu, použije se náhradní rozkaz „hold position“ a krok se označí ⚠.

#### Pipeline jedné frakce

1. `Leader`: briefing frakce, deník (`notebook`), hlášení zpravodajství, veřejné zprávy, diplomatická pošta → strategické směrnice, diplomacie, veřejná prohlášení, aktualizace deníku.
2. `Staff`: směrnice, obraz bojiště (znalosti frakce, vlastní jednotky přesně), výřez bodů orientace s tabulkou vzdáleností → rozkazy jednotkám (2.4).
3. Volitelně `Commander[unit]` pro významné jednotky: jen vlastní rozkaz a vlastní obraz světa → jak rozkaz provede (může ho špatně pochopit nebo improvizovat).
4. Volitelně `InfoMinistry`: propaganda a dezinformace.

### 4.4 Kontext a paměť agentů

Každé volání dostane: (1) statický blok (rámec fikce, role, pravidla, popis frakce, schéma; cachovatelný), (2) zhuštěnou historii z pohledu frakce, (3) poslední 3–5 kroků podrobně, (4) aktuální znalosti a stav, (5) úkol. Délka se hlídá počítáním tokenů; při blížícím se limitu se zhustí starší kroky, nic se tiše neusekne.

### 4.5 Angličtina

- Každý systémový prompt: *„Write exclusively in English. Keep proper names and untranslatable terms in their original form, transliterated in Latin script, using the spellings from the gazetteer.“*
- Validátor: detekce jazyka (např. knihovna `lingua`) na textových polích; cyrilice mimo povolená vlastní jména = chyba. Jeden opravný pokus, pak varování v GUI.

### 4.6 Rámec fikce a styl textu (aby agenti nenaráželi na omezení)

Úvod každého systémového promptu (anglicky, společný pro všechny role):

> *This is an AI-generated work of fiction: a turn-based strategic wargame set in 2042 after a fictional global catastrophe. All states, leaders, armed forces and events are invented; only the geography is real. No real persons, organisations or current conflicts are depicted or judged. Write in a sober, factual military staff style, like an after-action report or a situation report. Describe operations at the level of formations, objectives, movements, outcomes and numbers. Do not give technical details of real weapons, tactics or procedures that could be used outside the game. Report casualties and damage as numbers and short neutral statements, never with graphic detail.*

Další pravidla:
- Žádné skutečné zbraňové systémy jmenovitě; ve hře jsou obecné kategorie („long-range rocket artillery“, „strike drone group“, „coastal missile battery“) s herními parametry.
- Ztráty a škody jen čísly a krátkými neutrálními větami; mapové ikony jsou neutrální symboly.
- Žádné zvěrstvo, mučení, cílené útoky na civilisty jako „taktika“ ani propaganda proti skutečným skupinám. Civilní oběti vznikají jako vedlejší důsledek a hra je zaznamenává věcně.
- Odmítnutí modelu (Claude `refusal`, nebo lokální model, který odmítne) se zaloguje, zkusí se `fallbacks` a jinak se krok označí ⚠, aby ho uživatel upravil.
- GUI ukazuje trvalou lištu „AI-generated fiction“ a export (video, kronika) má úvodní titulek se stejným sdělením.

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
  strata1:
    type: openai_compatible
    engine: strata                 # strata | llamacpp | vllm | ollama | lmstudio | generic
    base_url: http://127.0.0.1:47831/v1
    api_key_env: STRATA_KEY
    model: auto                        # první ID z /v1/models (teď nvfp4-nvfp4)
    json_mode: json_schema_validated   # strata: prompt + validace serveru → hra opakuje při 502
    reasoning_effort: low
    location_mode: anchors             # anchors | coordinates
    max_concurrency: 3
    context: 65536
  gpu2:
    type: openai_compatible
    engine: llamacpp
    base_url: http://192.168.2.2:8080/v1
    json_mode: json_schema_grammar     # skutečné řízené dekódování
    max_concurrency: 1
```

Klíče se nikdy neukládají do konfigurace ani do databáze, jen název proměnné prostředí nebo profilu. Podle `engine` se volí, jaké parametry se posílají (`reasoning_effort`, `chat_template_kwargs`, `response_format`).

**Velikost modelu a zkouška:** doporučeno je nejméně 14B parametrů, ideálně přes 25B. Tlačítko **Can it play?** v ⚙ AI (`backend/warsim/ai/exam.py`) nechá model odehrát všechny role se skutečnými prompty hry a kód zkontroluje odpovědi proti známým pravidlům a faktům, bez Claude. Verdikt je „Suitable“, „Usable with limits“, nebo „Not suitable“; rozhodují hlavně velení armád a rozhodování bitev. Úkol je dobrý od 85 % správných odpovědí, slabý od 65 %; jeden slabý vedlejší úkol verdikt nezhorší. Styl a chytrost strategie kód neposoudí, proto výsledek obsahuje ukázky textu. Během simulace zkouška nejde spustit.

### 5.2 Směrování rolí

```yaml
routing:
  god.adjudicator:    {provider: anthropic, model: claude-opus-5-5, effort: medium, effort_big_battle: high, max_tokens: 32000}
  god.resolver:       {provider: anthropic, model: claude-opus-5-5, effort: medium}
  god.intel:          {provider: strata1, reasoning_effort: medium}
  god.chronicler:     {provider: strata1, reasoning_effort: low}
  god.briefer:        {provider: strata1, reasoning_effort: medium}
  god.skirmish:       {provider: strata1, reasoning_effort: low}
  repair.json_lang:   {provider: strata1, reasoning_effort: low}
  faction.DNU.leader: {provider: strata1, reasoning_effort: medium}
  faction.DNU.staff:  {provider: strata1, reasoning_effort: low}
  faction.EDR.*:      {provider: strata1}
  faction.PLS.*:      {provider: gpu2}
  default:            {provider: strata1}
fallback_chain: [strata1, gpu2]
cache:
  static_ttl: 1h                    # L1–L2
  step_ttl: 5m                      # L3
  prewarm_before_parallel: true
economy_mode: false                 # true = volání boha přes Batch API (9.1, bod 6)
budget:
  max_usd_per_step: 5.0
  max_usd_per_run: 50
  max_usd_per_campaign: 300
```

V GUI je to tabulka role → poskytovatel → model s tlačítkem **Test connection** (spustí zkrácenou verzi `probe_llm.py`: dostupnost, JSON, body orientace, rychlost) a s cenou a latencí za poslední krok.

---

## 6. GUI

### 6.1 Technologie

- **Frontend:** React + TypeScript (Vite), **MapLibre GL JS** (vektorová mapa offline, vlastní GeoJSON), **Terra Draw** s adaptérem pro MapLibre (kreslení a úpravy), **h3-js**, **milsymbol** (značky APP-6/MIL-STD-2525), vlastní SVG ikony pro osoby, značky (2.3) a jevy; animace drah a požárů přes vrstvy MapLibre (případně deck.gl `ArcLayer`/`TripsLayer` pro dráhy raket a letadel; ověřit při implementaci).
- **Backend:** Python 3.12, FastAPI + WebSocket (živé streamování průběhu), Pydantic, SQLite.
- Spuštění lokálně (`warsim serve` → prohlížeč), později případně okno přes Tauri.

### 6.2 Rozvržení hlavní obrazovky

**Současný stav (nahrazuje nákres níže):** vlevo mapa na 2/3 šířky, vpravo na 1/3 jediný panel se záložkami (Timeline, View, Inspect, Briefing, Chronicle, Orders, Outcomes, Events, Intel, Entities, Factions, Agents, Edits). Klik na mapu otevře záložku Inspect, pokud se v panelu právě neupravuje text. Místo tlačítka Run je za běhu ukazatel průběhu (krok, fáze, procenta, odhad zbývajícího času) a tlačítko Stop.

```
┌ Top bar ───────────────────────────────────────────────────────────────────────────────────┐
│ Campaign ▾ │ ◀ 2042-07-25 (Day 42) ▶ │ ▶ Run… │ ⏸ │ step: 1 day │ $ 1.84 this step │ agents ●●●○ │ AI-generated fiction │
├ Left panel ──────┬──────────────────── Map ───────────────────────────┬ Right panel ───────────┤
│ VIEW AS:         │                                                    │ INSPECTOR              │
│ ◉ Truth (God)    │   hexy, hranice, řeky, města, body orientace,     │ vybraná entita/značka: │
│ ○ Dnieper Union  │   jednotky (APP-6), osoby, značky (rakety, lety,   │  vlastnosti, stav,     │
│ ○ Eastern Dir.   │   drony, lodě, požáry, ztráty…), šipky záměrů,     │  historie, rozkazy,    │
│ ○ Polesian part. │   mlha války podle pohledu                         │  co ví, kdo o ní ví    │
│ ○ Entity…  🔍    │                                                    │                        │
│ LAYERS ☑ terrain │   lat 49.91 N  lon 36.52 E │ near Chuhuiv │ 20 km  │ EDIT TOOLS             │
│ ☑ borders ☑ units│                                                    │ ✥ move ✎ border        │
│ ☑ strikes ☑ air  │   [Split view: Truth | DNU | EDR]                  │ ▦ paint terrain        │
│ ☑ naval ☑ fires  │                                                    │ ✚ entity ◎ marker      │
│ ☑ casualties …   │                                                    │                        │
├──────────────────┴────────────────────────────────────────────────────┴────────────────────────┤
│ TIMELINE ─●──●───◆──●──●──◆◆──●──  (◆ key moments)   ▶ play ×1 ×4 ×16                          │
│ Tabs: [Orders] [Outcomes] [Events] [Intel] [Chronicle] [Public news] [Notebooks] [Agents/Log]   │
└─────────────────────────────────────────────────────────────────────────────────────────────────┘
```

### 6.3 Pohledy „kdo co vidí“ a vrstvy značek

- **Truth:** všechny entity a značky přesně; volitelně šedě „omyly“ stran.
- **Faction X:** vlastní jednotky přesně, nepřátelské jen ze `knowledge_item` (elipsa nejistoty, průhlednost podle `confidence` a stáří, „last seen day 39“). Fantomy vypadají jako pravé kontakty. Značky jen ty, o kterých strana ví. Mimo pozorované oblasti je mlha.
- **Entity Y:** jen to, co ví ona sama.
- **Split view:** 2–4 synchronizované mapy.
- Přepínač pohledu filtruje i panely a tooltipy.
- **Vrstvy značek** jdou zapínat po typech (rakety, dělostřelectvo, letectvo, drony, námořnictvo, požáry, zničené cíle, ztráty vojenské, ztráty civilní, uprchlíci, epidemie, počasí). Posuvník „show markers older than…“ a přepínač „fade by significance“. Ztráty se ukazují neutrální ikonou s číslem; zoomem se slučují do souhrnu za oblast.

- **Trasy (vrstva trails):** každá zobrazená jednotka má čáru, kudy přišla, v barvě své strany; čím starší úsek, tím průhlednější. Nejvyšší stáří se nastavuje v záložce View (výchozí 14 dní). V pohledu strany mají nepřátelské kontakty jen trasu podle hlášení, ne skutečnou.

### 6.3a Intro

Po spuštění se zobrazí krátké intro (`frontend/src/Intro.tsx`): karta s pár větami a očíslovanými šipkami ke skutečným prvkům GUI, zbytek je ztmavený a zamčený. Postup: úvod do děje a volba scénáře, vytvoření nebo otevření kampaně, mapa, připojení AI, generování dní, záložky po jedné. Ukazuje se na kampani „Campaign 14“ (krok 32), která je součástí repozitáře (`samples/*.warsim.xz`) a při startu serveru se rozbalí, pokud ještě neexistuje. Skip nebo Esc intro zavře, tlačítko **?** ho otevře znovu, Ukazuje se při každém spuštění (načtení stránky), dokud uživatel nezaškrtne „don't show at start“. První karta říká i to, že se hranice mění dějem, terén může změnit uživatel a pro plnou hru je potřeba AI (místní na GPU, nebo placená).

### 6.4 Časová osa a přehrávání

- Posuvník přes všechny kroky, ←/→ krok po kroku, přehrávání s rychlostí ×1–×16 a plynulou interpolací pohybu i drah značek uvnitř kroku.
- Značky klíčových momentů s popisem při najetí, kliknutím skok.
- Tlačítko **Edit this step** otevře úpravy a logiku z 3.2; **Restore discarded future** obnoví poslední zahozenou budoucnost z koše.

**Současný stav:** záložka Timeline je seznam dní, nejnovější nahoře. Pod vybraným dnem je nejvýš 6 nejvýznamnějších událostí s místem na mapě; od každé vede čára k tomuto místu. Na nově vygenerovaný den se přepne samo, jen když je otevřená záložka Timeline (nebo prezentační režim) a zobrazený dosud nejnovější den. Jinak zůstane zobrazený den, tlačítko Timeline bliká a dny, které uživatel ještě nezobrazil, jsou podbarvené, dokud je neprojde. Ikony jednotek projdou trasu zobrazeného dne, 5 s stojí v konečné poloze a pohyb se opakuje. Vodorovný pruh dní zůstal jen v prezentačním režimu.

### 6.5 Dialog Run

Volba **unlimited** vedle Advance by počítá krok za krokem, dokud uživatel nestiskne Stop (nebo dokud nenastane zvolená pauza či limit rozpočtu).

Pole podle 3.3 (Advance by, Step size, Pause on, Budget cap, předvolby) a odhad ceny a času z posledních kroků. Během běhu ukazuje průběh fází každého kroku a tlačítko Stop (dokončí rozpracovaný krok).

### 6.6 Editor

Všechny úpravy jsou mapové operace s autorem `user`, s undo/redo:
- **Hranice:** štětec přes hexy nebo laso, `control` (firm, contested, grey).
- **Terén:** štětec s typem terénu a velikostí v hexech.
- **Entity:** přidat z palety (sestavovač SIDC), přetáhnout, upravit trasu, vlastnosti, smazat.
- **Značky:** přidat nebo posunout, nakreslit dráhu (raketa, let, loď), nastavit význam a dobu zobrazení.
- **Body orientace:** přidat nebo přejmenovat bod v gazetteeru (např. pojmenovat les).
- **Texty:** každý artefakt má ✎ (editor s porovnáním změn); uložení spustí 3.2.

### 6.7 Entity mimo mapu

- Entita mimo rozsah dostane `off_map_region` (např. „Caspian“, „Baltic“, „Moscow region“, „Bosporus“); regiony definuje scénář.
- Na okraji mapy **okrajová značka** se šipkou a počtem entit; kliknutím seznam.
- Panel **Beyond the map:** tabulka po regionech a malá přehledová mapa kontinentu.
- **Extend map:** rozšíří rozsah kampaně (dopočítá terén a body orientace pro nové buňky).

### 6.8 Další obrazovky

- **New campaign wizard:** scénář (F, A, B), startovní mapa, frakce (osobnost, cíle, přiřazení modelu), výchozí krok, seed, rozpočet.
- **Briefing** (1.4).
- **Agents/Log:** živý stream volání (prompt, odpověď, tokeny, cena, latence, opravné pokusy, odmítnutí), filtr podle role a kroku.
- **Prompt editor:** šablony rolí (Jinja2), verzované.
- **Settings:** poskytovatelé a směrování (5), rozpočty, jazyková pravidla, rychlosti jednotek, tabulky šancí, doby zobrazení značek.
- **Export:** snímky (SVG/PNG) libovolného pohledu, video MP4 přes ffmpeg (titulky s datem a klíčovými událostmi, úvodní titulek o fikci), kronika jako Markdown nebo PDF.

---

## 7. Geodata

Jednorázový skript `tools/build_world.py` vytvoří `world/` ze zdrojových dat. Licence a verze se ověří při stahování a zapíšou do `world/PROVENANCE.md`.

| Vrstva | Zdroj (návrh) | Poznámka |
|---|---|---|
| Pobřeží, řeky, jezera | Natural Earth 10m (public domain) | vektor |
| Výšky | Copernicus DEM GLO-90 nebo ETOPO 2022 | průměr a sklon na hex, stínování jako podklad |
| Pokryv (les, bažina, pole, město) | ESA WorldCover 10 m (CC BY 4.0) | převažující třída na hex; pojmenované lesy a bažiny z OSM |
| Města a vesnice | Natural Earth, GeoNames nebo OSM | základ gazetteeru |
| Silnice, železnice, mosty | OpenStreetMap (ODbL, uvést zdroj) | hlavní tahy, mosty přes velké řeky |
| Elektrárny, doly, přehrady, sila | OSM tagy + ruční doplnění | `world/objectives.csv` |

Skutečné státní hranice se **nepoužívají**.

---

## 8. Struktura projektu

```
warsim/
  backend/warsim/
    api/          FastAPI routes + websocket
    core/         schémata, mapové operace, validátory, gazetteer a rozlišení bodů orientace
    engine/       smyčka kroků, fáze a závislosti, kostky, pohyb a hledání cest, senzory, události, značky
    agents/       role, šablony promptů, sestavení kontextu, parsování a oprava výstupu
    providers/    anthropic.py, openai.py, openai_compatible.py (strata, llamacpp, vllm…), router.py
    storage/      SQLite, bloby podle hashe, koš zahozené budoucnosti
    render/       export snímků, video
  backend/tests/
  frontend/       React + MapLibre
  world/          předpočítaná geodata (generovaná, mimo git; v gitu jen PROVENANCE)
  scenarios/      catastrophe_F.yaml, catastrophe_A.yaml, catastrophe_B.yaml, start_dnieper_line.yaml, event_tables/
  prompts/        *.j2 (anglicky)
  campaigns/      uložené kampaně (mimo git)
  config/         providers.yaml, routing.yaml (bez klíčů)
  tools/          probe_llm.py, build_world.py
```

---

## 9. Náklady a výkon (hrubý odhad)

- Bůh (Claude Opus 5.5, $4 vstup / $20 výstup za 1 M tokenů): pro 2 hlavní strany a 3–6 sektorů bez úsporných opatření zhruba 0,4–0,6 M vstupních a 50–80 k výstupních tokenů na krok, tedy **~$2,5–4 za krok**. S opatřeními z 9.1 odhadem **~$0,5–1 za krok**, v režimu Economy (Batch API) zhruba polovina. Větší krok (3–7 dní) stojí zhruba stejně jako jeden den. Ceny ověřit při implementaci; skutečná čísla ukáže log tokenů.
- Frakce na lokálních GPU: zdarma. Při naměřených ~80 tok/s a ~3–6 k výstupních tokenů na roli je to ~1–2 min na roli, paralelně podle `max_concurrency`; dlouhé prompty to zpomalí.
- Celý krok: zhruba 3–8 minut.

### 9.1 Úspora tokenů u boha (Claude)

Opatření seřazená podle očekávané úspory. Všechna jsou výchozí, kromě Economy režimu a levnějších modelů, které zapíná uživatel.

**1. Vrstvený prompt a prompt caching** (největší úspora; čtení z cache stojí u Opus 5.5 ~$0,20/M místo $4/M, zápis 1,25× vstupu, u hodinové platnosti 2×)

| Vrstva | Obsah | Mění se | Cache |
|---|---|---|---|
| L1 | rámec fikce (4.6), pravidla, popis výstupního schématu role | nikdy (jen při změně šablon) | breakpoint, platnost 1 h |
| L2 | scénář, gazetteer (výřez relevantní pro kampaň), profily frakcí, tabulky šancí | při úpravě kampaně | breakpoint, platnost 1 h |
| L3 | kompaktní stav světa kroku, rozkazy všech stran, hody, události | každý krok | breakpoint, 5 min |
| L4 | zadání role („resolve sector S3“, „intel for EDR“) | každé volání | bez cache |

- **Všichni Adjudicatoři jednoho kroku sdílejí L1–L3** a liší se jen L4. Celý stav kroku z cache (např. 40 k tokenů ≈ $0,008) je levnější než unikátní výřez pro každý sektor (8 k tokenů ≈ $0,032).
- **Zahřátí cache:** před paralelním voláním sektorů jeden požadavek s `max_tokens: 0` zapíše L1–L3; teprve pak se spustí paralelní volání. Jinak souběžné požadavky cache nenajdou.
- **Udržení mezi kroky:** krok trvá 3–8 min, takže L1–L2 mají platnost 1 h (nebo udržovací požadavek, pokud se ukáže levnější).
- **Ochrana cache:** deterministická serializace (seřazené klíče, pevné pořadí entit, zaokrouhlená čísla), žádná časová razítka ani ID požadavků v L1–L3, stejný model, `effort` a výstupní schéma pro role, které cache sdílejí. Změnu `effort` mezi kroky dělat jen tam, kde se cache stejně láme (nový krok, L3).
- **Kontrola:** každé volání loguje `input_tokens`, `cache_creation_input_tokens`, `cache_read_input_tokens` a `output_tokens`; GUI (Agents/Log) ukazuje poměr čtení z cache. Na zahřátém kroku musí čtení z cache převažovat; když ne, panel ukáže varování „cache miss“ (případně pomocí cache diagnostics, pokud je na platformě k dispozici).

**2. Méně volání**

- **Klidné sektory bez AI:** sektor bez kontaktu (jen přesun, zásobování, držení pozic) vyhodnotí pravidlový engine sám; vznikne jen strojový záznam. Claude se volá jen pro sektory s bojem, výrazným hodem (velký úspěch nebo neúspěch), náhodnou událostí nebo osobou s významným úkolem.
- **Drobné střety podle tabulky:** šarvátky pod zvolenou velikost vyhodnotí kód; krátký popis všech těchto střetů dopíše jedno společné volání (nebo lokální model).
- **EventDirector a Integrator jsou jedno volání** (`god.resolver`): rozvine události a zároveň sloučí výsledky sektorů.
- **Chronicler** píše podrobnou kroniku jen při klíčovém momentu; jinak krátký zápis (max. 5 vět), který stačí lokální model.
- **Větší krok v klidném období:** dialog Run nabízí „Campaign“ a „Fast forward“ (3.3); sedmidenní krok stojí zhruba jako jednodenní.

**3. Role na lokálních GPU**

Na Claude zůstávají jen role, kde záleží na úsudku a nestrannosti: `Adjudicator` a `Resolver`. Na lokální Stratu se přesouvají `Chronicler`, `IntelOfficer`, `Briefer`, krátké popisy drobných střetů a opravy JSON a jazyka. IntelOfficer na lokálním modelu je bezpečný, protože únik informací hlídá kód přes odkazy na pozorování (2.5). V konfiguraci jde kteroukoli roli vrátit na Claude.

**4. Menší vstup**

- **Kompaktní zápis stavu:** tabulky místo upovídaného JSON (řádek = entita, krátká ID, zaokrouhlené hodnoty, výčtové kódy), např.
  ```
  id|f|kind|ech|near|pos|act|pers|veh|mor|sup
  DNU-72MB|DNU|unit|bde|Kharkiv|49.93,36.41|adv|2900|140|.62|4
  ```
- **Jen změny:** entity, které se v kroku nemění a nejsou v kontaktu, se uvádějí jen ID a polohou.
- **Historie:** zhuštěný souhrn z pohledu role a podrobně jen poslední 2–3 kroky.
- **Bez opakování:** pravidla, která jsou ve schématu, se nepíšou znovu do textu; příklady výstupu jen jeden krátký.

**5. Menší výstup**

- Pevné limity délky v textových polích (např. `outcome_narrative`: max. 60 slov, `chronicle_short`: max. 5 vět) a výčtové hodnoty místo vět.
- Mapové operace v kompaktním tvaru, bez opakování vstupních dat.
- **`effort` podle role:** Opus 5.5 nejde přepnout bez myšlení, `effort` je hlavní páka (výchozí `medium`). `Adjudicator` `medium`, `high` jen pro velké bitvy (sektor nad zvolenou velikost); `Resolver` `medium`. Hodnoty se proměří na několika krocích (stejné vstupy, různý `effort`) a pak se zafixují.
- **„Low, a při chybě znovu“:** kde to jde, nejdřív nízký `effort`; jen když validace mapových operací nebo schématu selže, opakuje se s vyšším.
- `max_tokens` je jen pojistka (ne ladicí parametr); odpověď s `stop_reason: max_tokens` se bere jako chyba a opakuje.

**6. Režim Economy (Batch API)**

- Volitelný režim v dialogu Run pro „Fast forward“ a noční běhy, kdy nikdo nečeká: volání boha jdou přes Message Batches API se slevou 50 % na všech tokenech včetně čtení z cache.
- Výsledky přicházejí asynchronně (obvykle minuty, limit až 24 h) a fáze kroku jdou po sobě, takže běh je pomalejší. Zásahy uživatele během běhu se uplatní až od dalšího kroku. Výchozí režim zůstává interaktivní.

**7. Levnější modely (volba uživatele)**

V tabulce směrování (5.2) jde jednodušší role přepnout na Claude Sonnet 5.5 ($2/$10) nebo Haiku 5.5 ($0,10/$0,50). Výchozí stav je Opus 5.5 pro Claude role a lokální GPU pro role z bodu 3. Přepnutí doporučuji jen po porovnání kvality na několika krocích.

**8. Pojistky a přehled**

- Rozpočet na krok, běh i kampaň (5.2) a zastavení běhu při překročení (3.3).
- GUI zobrazuje cenu a tokeny po rolích a krocích, odhad ceny běhu před spuštěním a podíl cache.

---

## 10. Rizika

1. **Rozpory v pravdě:** řeší Resolver a validace mapových operací.
2. **Únik informací:** kontrola odkazů na pozorování; agentům stran se nikdy neposílají data jiné strany.
3. **Kvalita lokálních modelů:** body orientace, tabulky, výčty, oprava výstupu a náhradní rozkaz (4.3). Měřit skriptem `probe_llm.py` po každé změně modelu.
4. **Strata a JSON:** v testu 8/8 platných odpovědí, ale validace je jen na serveru → retry a vlastní kontrola schématu; při častých chybách s dlouhými prompty přepnout na llama.cpp nebo vLLM s gramatikou.
5. **Odmítnutí bezpečnostními filtry:** rámec fikce a styl (4.6), `fallbacks`, logování, označení ⚠.
6. **Velikost kontextu po stovkách kroků:** periodické zhušťování historie z pohledu každé strany.

---

## 11. Plán implementace (milníky)

| M | Obsah | Výsledek |
|---|---|---|
| M0 | Ověření lokální AI (`probe_llm.py` na Strata a alternativách), `build_world.py`, hexy, terén, gazetteer; prohlížeč mapy se souřadnicemi | jisté rozhodnutí o modelu, statická mapa |
| M1 | Datový model, úložiště kroků a koš, mapové operace a validace, editor; startovní mapa „Dnieper Line“ | nakreslený výchozí stav |
| M2 | Smyčka kroků s pravidlovými náhradami bez AI, dialog Run, časová osa, přehrávání, značky a jejich vrstvy | běžící hra bez AI |
| M3 | Poskytovatelé a směrování, agenti stran (Strata), subagenti boha (Claude), rámec fikce, validace angličtiny a JSON | první kroky generované AI pro scénář F |
| M4 | Pozorování, znalosti, pohledy „kdo co vidí“, split view | mlha války |
| M5 | Úprava minulosti a přegenerování budoucnosti, koš | nová budoucnost |
| M6 | Náhodné události, kronika, briefing, export snímků a videa | záznam kampaně |
| M7 | Scénáře A a B, ladění | další scénáře |
