# Architektura

**Stav:** návrh k realizaci, 20. 12. 2026. Nejde o popis existujícího nasazení. Požadavky jsou v [requirements.md](requirements.md), pořadí realizace v [roadmap.md](roadmap.md).

## 1. Shrnutí rozhodnutí

| Oblast | Rozhodnutí | Zdůvodnění |
|---|---|---|
| Klient | Jedna PWA v Reactu a TypeScriptu pro web i Android | Jeden kód a instalace na plochu. Hra s enginem stejně potřebuje připojení, nativní aplikace by teď nic podstatného nepřinesla. |
| Web | Azure Static Web Apps, plán Free, na `sachy.tomasonline.net` | Statické soubory a bezplatný certifikát. Plán Free podporuje [dvě vlastní domény](https://learn.microsoft.com/azure/static-web-apps/plans). |
| Přístup k API | Přímo na vstup Azure Container Apps (ACA) na `api.sachy.tomasonline.net` se spravovaným certifikátem | [Propojení ACA se SWA](https://learn.microsoft.com/azure/static-web-apps/apis-container-apps) vyžaduje plán Standard a směruje jen cestu `/api`. Pro API ve SWA [platí](https://learn.microsoft.com/azure/static-web-apps/apis-overview): jen HTTP, bez WebSocketu a nejvýše 45 s na požadavek. To by blokovalo hru s přáteli. [Vstup ACA](https://learn.microsoft.com/azure/container-apps/ingress-overview) WebSocket podporuje a má limit požadavku 240 s. ACA Express zatím nepodporuje vlastní doménu. |
| Backend | Jedna aplikace v Pythonu (FastAPI) s enginy ve vlastních procesech UCI v témže kontejneru | Jeden obraz a jeden studený start. Pravidla zajistí python-chess, Maia-3 je napsaná v Pythonu. |
| Škálování | `minReplicas: 0`, `maxReplicas: 1`, `cooldownPeriod: 1200` | Platí se jen za skutečné používání. Jedna replika stačí malému okruhu a zjednoduší správu enginů i rozboru. |
| Data | Azure Cosmos DB for NoSQL v režimu serverless | Platba za požadavky bez minimální kapacity a podmíněné zápisy přes ETag. |
| Jazykový model | GPT-6.2 Sol v Azure AI Foundry, volání přes spravovanou identitu | Požadavek vlastníka. Bez klíčů v konfiguraci. |
| Komunikace hry | V MVP HTTPS příkazy a stav s revizí. WebSocket až pro hru s přáteli. | Hra proti počítači nepotřebuje okamžité doručení změn od serveru. Obnova po uspání telefonu je jednodušší. WebSocket přidáme, až změříme jeho vliv na škálování. |
| Monitoring | Application Insights přes OpenTelemetry | Odezva, studené starty a cena modelu na jednom místě. |

## 2. Přehled

```mermaid
flowchart LR
    U["Prohlížeč / Android PWA"]
    G["Google Identity"]
    SWA["Static Web Apps<br/>sachy.tomasonline.net"]
    subgraph ACA["Container Apps: api.sachy.tomasonline.net"]
        API["FastAPI<br/>pravidla, hodiny, relace"]
        MAIA["Maia-3 (UCI)"]
        SF["Stockfish (UCI)"]
        AN["Rozbor partií"]
        CON["Úlohy, zahájení,<br/>koncovky"]
    end
    DB[("Cosmos DB<br/>serverless")]
    LLM["Foundry<br/>GPT-6.2 Sol"]
    AI["Application Insights"]
    EXT["chess.com / Lichess"]
    U -->|"stažení aplikace"| SWA
    U -->|"přihlášení"| G
    U -->|"HTTPS: tahy, heartbeat"| API
    API --> MAIA
    API --> SF
    API --> AN
    AN --> SF
    AN --> MAIA
    AN -->|"ověřená fakta"| LLM
    API --> DB
    AN --> DB
    API --> CON
    API -->|"import partií"| EXT
    API -.->|"telemetrie"| AI
```

Kontejnerová aplikace přistupuje k Foundry i Cosmos DB přes spravovanou identitu. Telemetrie neobsahuje osobní údaje.

## 3. Komponenty

### 3.1 Klient

- **Technologie:** React, TypeScript a Vite. Šachovnice [chessground](https://github.com/lichess-org/chessground) podporuje tažení i dvě klepnutí, šipky, animace a tah předem. Legální cíle v rozhraní spočítá [chessops](https://github.com/niklasf/chessops) nebo [chess.js](https://github.com/jhlywa/chess.js); rozhoduje ale vždy server.
- **PWA:** manifest s `display: standalone` a ikonami. Service worker ukládá jen statické soubory aplikace, nikdy odpovědi API s osobními daty.
- **Stav:** klient zobrazuje poslední potvrzený stav ze serveru. Nepotvrzený tah po obnovení spojení odešle znovu se stejným identifikátorem požadavku a očekávanou revizí; server duplicitu pozná.
- **Hodiny:** odpočet v klientovi je jen zobrazení. Vychází ze serverového stavu a lokálních monotónních hodin a každá odpověď ho opraví.
- **Další:** katalog překladů (čeština), zvuky přes Web Audio, haptika přes Vibration API tam, kde je k dispozici.

### 3.2 API

Jedna aplikace FastAPI rozdělená do modulů:

| Modul | Odpovědnost |
|---|---|
| `auth` | Ověření tokenu Google, seznam povolených adres, relace a CSRF |
| `games` | Pravidla (python-chess), hodiny, revize, idempotence a výsledek |
| `bots` | Procesy enginů, nastavení obtížnosti a časové limity |
| `analysis` | Fronta úloh rozboru, výpočty enginů a detekce motivů |
| `coach` | Volání jazykového modelu a validace výkladu |
| `profile` | Rating Glicko-2 a slabá místa |
| `learning` | Úlohy, opakování v intervalech, lekce a gamifikace |
| `imports` | Stahování partií z chess.com a Lichess |
| `activity` | Heartbeat a rozhodnutí, zda je aktivita stále skutečná |

### 3.3 Enginy

**Proč Maia.** Rodina Maia z University of Toronto se netrénuje na nejsilnější tah, ale na předpověď tahu, který by zahrál člověk určité úrovně. Maia-1 tvoří sítě Lc0 pro rating 1100–1900 na Lichess, Maia-2 je jednotný model pro všechny úrovně (MIT). Volíme [Maia-3](https://github.com/CSSLab/maia3) (AGPL-3.0): podle [karty modelu](https://huggingface.co/UofTCSSLab/Maia3-5M) dosahuje 57,1% shody s lidskými tahy a nabízí modely 5M, 23M a 79M s rozhraním UCI. Její hlava WDL předpovídá výsledek lidské partie, ne objektivní hodnocení, proto je podkladem pro praktickou šanci (ROZ-7). Modely obvykle hrají o něco silněji než rating, na kterém byly trénovány. Proto se síla stupňů musí změřit, ne odvodit z nastavení.

- **Maia-3** poběží jako proces UCI. Začneme modelem 5M určeným pro CPU, model 23M nasadíme jen tehdy, pokud to dovolí naměřená odezva. Engine má volby `Elo`, `SelfElo`, `OppoElo`, `Temperature`, `TopP` a `MultiPV` a používá historii pozic, proto mu server předává celou posloupnost tahů. Váhy budou součástí obrazu, aby se při studeném startu nestahovaly.
- **Stockfish:** oficiální binární soubor se zapnutým `UCI_ShowWDL` a `MultiPV` pro rozbor. Případné oslabení pro roli soupeře určí kalibrace.
- **Dvě skupiny procesů:** *hra* (Maia a Stockfish pro tahy soupeře, přednost) a *rozbor* (Stockfish s jedním vláknem a nižší prioritou, nejvýše jeden rozbor najednou). Každý výpočet má časový limit. Spadlý proces se automaticky restartuje.
- **Zdroje:** výchozí velikost repliky 2 vCPU a 4 GiB, upraví se podle měření.

### 3.4 Úložiště

| Kontejner | Klíč oddílu | Obsah |
|---|---|---|
| `users` | `/userId` | Vazba na Google `sub`, nastavení, rating, uživatelská jména pro import |
| `games` | `/gameId` | Účastníci, tempo, tahy s časy, revize, hodiny, výsledek, zpracované požadavky |
| `analyses` | `/gameId` | Výsledky enginů po pozicích, varianty, klíčové momenty, výklad a verze |
| `training` | `/userId` | Položky k opakování, výsledky úloh, XP a odznaky |
| `jobs` | `/userId` | Úlohy rozboru a importu se stavem a průběhem |

Zápisy partie používají optimistickou souběžnost přes ETag (`If-Match`). Přístup k datům je přes Entra ID a roli datové roviny, místní klíče jsou vypnuté.

### 3.5 Výukový obsah

- **Úlohy:** předzpracovaná podmnožina [databáze úloh Lichess](https://database.lichess.org/) (CC0) podle ratingu a témat. Názvy témat z této databáze slouží i jako jednotné označení motivů v profilu hráče.
- **Zahájení:** [lichess-org/chess-openings](https://github.com/lichess-org/chess-openings) (CC0) jako součást obrazu.
- **Koncovky:** tabulky Syzygy pro 3–5 kamenů (zhruba 1 GB) na připojeném úložišti, nebo veřejná služba. Rozhodne se ve fázi F3.

### 3.6 Jazykový model

- Cílové nasazení v Azure AI Foundry je `gpt-6.2-sol` (model GPT-6.2 Sol, verze `2026-11-17`, typ nasazení `GlobalStandard`). Backend načte adresu a název nasazení z `FOUNDRY_ENDPOINT` a `FOUNDRY_DEPLOYMENT`. Konkrétní hodnoty prostředí, včetně regionu a identifikátorů prostředků, zůstanou mimo Git. Kvůli odezvě poběží ACA ve stejném regionu jako prostředek Foundry.
- Spravovaná identita kontejnerové aplikace dostane na prostředku Foundry roli **Cognitive Services OpenAI User** pro [volání modelu bez klíčů](https://learn.microsoft.com/azure/foundry/foundry-models/how-to/configure-entra-id).
- Vstupem je JSON s ověřenými fakty, výstupem JSON podle schématu: odstavce s odkazy na `positionId` a `variantId` a typovaná tvrzení (šach, mat, materiál, hrozba) pro validaci.

## 4. Toky dat

### 4.1 Přihlášení

```mermaid
sequenceDiagram
    participant K as Klient
    participant G as Google
    participant A as API
    participant D as Cosmos DB
    K->>G: přihlášení (Google Identity Services)
    G-->>K: ID token
    K->>A: POST /auth/google s tokenem
    A->>A: ověří podpis, iss, aud, exp a email_verified
    A->>A: je e-mail v seznamu povolených?
    A->>D: najde nebo vytvoří hráče podle sub
    A-->>K: relační cookie
```

1. Server [ověří ID token](https://developers.google.com/identity/gsi/web/guides/verify-google-id-token) veřejnými klíči Google, které se ukládají do mezipaměti podle hlavičky `Cache-Control`. Kontroluje `aud` (identifikátor klienta OAuth aplikace), `iss` (`accounts.google.com` nebo `https://accounts.google.com`) a `exp`.
2. E-mail musí být ověřený a v seznamu povolených. Při prvním přihlášení se hráč spáruje se svým `sub`. U adres, za které Google neručí (nejsou z Gmailu ani Google Workspace), potvrdí první spárování vlastník aplikace.
3. Relační cookie má příznaky `HttpOnly`, `Secure` a `SameSite=Lax`. Web i API leží pod stejnou registrovanou doménou, cookie se tedy posílá i při volání `fetch` s `credentials: "include"`. CORS povolí jen původ `https://sachy.tomasonline.net` s pověřeními.
4. Ochrana proti CSRF: `SameSite`, kontrola hlavičky `Origin` u každého měnícího požadavku a příjem jen typu `application/json`.

### 4.2 Tah a hodiny

```mermaid
sequenceDiagram
    participant K as Klient
    participant A as API
    participant D as Cosmos DB
    participant B as Soupeř (UCI)
    K->>A: POST /games/{id}/moves (tah, revize, requestId)
    A->>D: načte partii
    A->>A: ověří hráče, revizi, čas a legalitu
    A->>D: uloží tah, hodiny a revizi (If-Match)
    A->>B: pozice a časový limit
    B-->>A: bestmove
    A->>A: ověří legalitu a odečte čas soupeře
    A->>D: uloží tah soupeře (If-Match)
    A-->>K: nový stav s oběma tahy a časy
```

**Hodiny.** U hry bez času se neodečítá čas, nepřičítá přírůstek a nevyhodnocuje prohra na čas. Limit na výpočet tahu enginu platí i v tomto režimu. U časované partie server ukládá zbývající čas obou stran, stranu na tahu a okamžik `turnStartedAt`, kdy jí začaly běžet hodiny.

- Aktuální zůstatek strany na tahu: `zbývá − (teď − turnStartedAt)`.
- Při přijetí tahu: `spotřeba = teď − turnStartedAt`. Je-li spotřeba větší nebo rovna zbývajícímu času, partie skončila na čas. Jinak `zbývá = zbývá − spotřeba + přírůstek`, nastaví se nové `turnStartedAt` a hodiny se předají soupeři. Stejné pravidlo platí pro počítačového soupeře, jeho limit na výpočet se odvozuje od jeho zbývajícího času.
- Vypršení času se vyhodnotí při každém čtení i zápisu a v běžící replice také časovačem. K vyhodnocení tedy není potřeba ani telefon, ani nepřetržitě běžící server. Remízu při nedostatku matovacího materiálu posoudí python-chess.

**Revize a idempotence.** Klient posílá očekávanou revizi a jedinečné `requestId`. Opakovaný požadavek dostane uložený výsledek, i když je už na tahu soupeř. Zastaralá revize vrátí aktuální stav. Dva souběžné tahy ke stejné revizi nemohou oba uspět.

**Obnova.** Pokud replika spadne po uložení tahu hráče, ale před tahem soupeře, další požadavek na partii zjistí chybějící tah a dopočítá ho. Opožděná odpověď enginu nesmí přepsat novější revizi ani ukončenou partii. Když engine selže, služba ohlásí chybu a hráči nepřipíše prohru.

### 4.3 Rozbor partie

```mermaid
flowchart TD
    E["Konec partie"] --> J["Úloha rozboru<br/>v Cosmos DB"]
    J --> S1["Stockfish: rychlý průchod"]
    S1 --> S2["Hlubší výpočet<br/>u zlomů"]
    S2 --> M["Maia-3: tah člověka<br/>dané úrovně"]
    M --> F["Fakta: hodnocení, WDL,<br/>klasifikace, motivy, varianty"]
    F --> L["GPT-6.2 Sol:<br/>český výklad v JSON"]
    L --> V{"Validace kódem"}
    V -->|"ověřeno"| S["Uložit a zobrazit"]
    V -->|"neověřeno"| X["Vypustit větu"]
    S --> P["Aktualizace profilu"]
```

1. Po skončení partie se uloží úloha s klíčem `gameId`, konečná revize a verze enginů, modelu a zadání. Opakované doručení stejné úlohy nepřidá do profilu druhou chybu ani body.
2. Stockfish projde všechny pozice. Graf a klasifikace se zobrazí ihned, výklad doplní později. U velkých změn hodnocení a nejasných pozic se výpočet prohloubí. Pokud zahraný tah chybí mezi hlavními variantami, propočítá se samostatně.
3. Maia-3 doplní pravděpodobný tah člověka úrovně hráče. Jeho důsledky vyhodnotí Stockfish stejně jako ostatní tahy.
4. Taktické motivy (nekrytá figura, vidlička, vazba, mat na poslední řadě a další) rozpoznají deterministické detektory nad pozicemi a variantami. Model je jen popisuje.
5. Model dostane fakta s identifikátory a nezbytný anonymní souhrn dovedností. Validátor přehraje každou variantu z příslušné pozice a ověří každé typované tvrzení. Co nelze doložit, vypustí.
6. Každý dokončený krok se ukládá. Po restartu repliky worker pokračuje nedokončenými úlohami. Tahy soupeře mají vždy přednost před rozborem.

**Kdy rozbor oddělit:** pokud měření ukáže, že rozbor zpomaluje tahy soupeře, nebo pokud hromadné importy potřebují doběhnout bez otevřené aplikace, přesune se rozbor do [ACA Job spouštěného zprávou ve frontě](https://learn.microsoft.com/azure/container-apps/jobs).

### 4.4 Import partií

1. Hráč v aplikaci zadá své uživatelské jméno. Uloží se jen k jeho profilu.
2. API stáhne veřejné partie. Chess.com [Published-Data API](https://www.chess.com/news/view/published-data-api) je jen pro čtení a člení partie po měsících. Pro Lichess se použije [export partií uživatele](https://lichess.org/api).
3. Partie se deduplikují podle identifikátoru ve zdroji, zkontroluje se varianta, barva, tempo a dostupnost času. Rozbory se zařadí do fronty s nižší prioritou.
4. Činnost uvnitř kontejneru repliku vzhůru neudrží. Když se API uspí, import i rozbor se při příštím spuštění obnoví z uloženého průběhu.

## 5. Nasazení

| Prostředek | Poznámka |
|---|---|
| Static Web App, plán Free | Web a PWA, doména `sachy.tomasonline.net` |
| Prostředí Container Apps (Consumption) a kontejnerová aplikace | API a enginy, doména `api.sachy.tomasonline.net`, spravovaná identita |
| Cosmos DB for NoSQL, serverless | Přístup přes Entra ID, místní klíče vypnuté |
| Application Insights a pracovní prostor Log Analytics | Telemetrie se vzorkováním |
| Existující prostředek Foundry s nasazením GPT-6.2 Sol | Sdílený, tento projekt ho nevytváří, jen dostane roli pro volání |

- **Infrastruktura jako kód:** Bicep v repozitáři. Skutečné hodnoty parametrů jsou v souboru mimo Git, v repozitáři je jen vzor bez konkrétních hodnot.
- **CI/CD:** GitHub Actions s federovaným přihlášením OIDC do Azure, bez hesel. Obraz se publikuje jako veřejný balíček v GitHub Container Registry, což usnadňuje i zpřístupnění zdroje podle AGPL. SWA se nasadí tokenem uloženým v GitHub Secrets.
- **Obraz:** Python slim, binární Stockfish a váhy Maia-3 přímo v obrazu. Studený start ověří [průzkum](roadmap.md#otevřené-otázky-a-průzkumy); alternativou k PyTorch je ONNX Runtime.

### DNS a certifikáty

| Záznam | Typ | Cíl |
|---|---|---|
| `sachy` | CNAME | Výchozí název Static Web App |
| `api.sachy` | CNAME | Vygenerovaná doména kontejnerové aplikace |
| `asuid.api.sachy` | TXT | Ověřovací kód domény z ACA |

Pro [spravovaný certifikát ACA](https://learn.microsoft.com/azure/container-apps/custom-domains-managed-certificates) musí CNAME ukazovat přímo na doménu aplikace, ne přes prostředníka, například proxy. Pokud má kořenová doména záznam CAA, musí povolit `digicert.com`. Aplikace nesmí být při vydání a obnově certifikátu zastavená. Že obnovu nepřeruší škálování na nulu, ověříme při první obnově.

### Konfigurace

Repozitář obsahuje jen názvy proměnných, nikdy hodnoty:

| Proměnná | Typ | Význam |
|---|---|---|
| `GOOGLE_CLIENT_ID` | Konfigurace | Identifikátor klienta OAuth |
| `ALLOWED_EMAILS` | Tajemství | Seznam povolených adres |
| `SESSION_SECRET` | Tajemství | Klíč pro podpis relací |
| `FOUNDRY_ENDPOINT`, `FOUNDRY_DEPLOYMENT` | Konfigurace | Endpoint a název nasazení modelu |
| `COSMOS_ENDPOINT` | Konfigurace | Endpoint databáze |
| `PUBLIC_SOURCE_URL` | Konfigurace | Odkaz na zdrojový kód nasazené verze (AGPL čl. 13) |

## 6. Škálování a nečinnost

Vlastník požaduje škálování na nulu, ale až po zhruba 20 minutách skutečné nečinnosti, ne během hry.

- Pravidlo škálování HTTP s `minReplicas: 0` a `maxReplicas: 1`. Prodleva `cooldownPeriod: 1200` (výchozí hodnota je 300 s) je v [schématu ACA](https://learn.microsoft.com/azure/templates/microsoft.app/2025-07-01/containerapps#scale) k dispozici. Podle [dokumentace škálování](https://learn.microsoft.com/azure/container-apps/scale-app) se týká jen přechodu z poslední repliky na nulu.
- Za aktivitu se počítají jen požadavky přes vstup ACA. Výpočet soupeře, rozbor, časovače ani volání `localhost` uvnitř kontejneru repliku vzhůru neudrží.

```mermaid
stateDiagram-v2
    state "Nula replik" as Nula
    state "Start a načtení enginů" as Start
    state "Aktivní" as Aktivni
    state "Dobíhání (cooldown)" as Dobihani
    [*] --> Nula
    Nula --> Start: požadavek na vstup
    Start --> Aktivni: připraveno
    Aktivni --> Aktivni: tah, heartbeat, dotaz
    Aktivni --> Dobihani: žádné požadavky
    Dobihani --> Aktivni: nový požadavek
    Dobihani --> Nula: cíl 1200 s bez požadavku
```

### Heartbeat a vnitřní kontrola

Při aktivní hře, rozboru nebo lekci posílá klient přibližně každých 60 s přes vstup ACA autentizovaný `POST /activity` (heartbeat). Server ověří oprávnění hráče a stav příslušné partie, rozboru nebo lekce. Po odpovědi `continue: false` klient přestane požadavky posílat. Heartbeat sám není interakcí hráče a nemění pozici, revizi ani hodiny.

| Situace | Klient | Server |
|---|---|---|
| Otevření aplikace | Ihned zavolá `/ready`, čímž probudí API, a ukáže „Připravuji soupeře“. | Odpoví až po načtení enginů. Hodiny partie do té doby nestartují. |
| Časovaná partie, stránka viditelná | Heartbeat po celou dobu hry, i při delším přemýšlení. | Ověří, že partie trvá a hodiny nevypršely. |
| Partie bez času, stránka viditelná | Heartbeat po zahájení či obnovení hry a dokud hráč v posledních 5 minutách pracoval s deskou (např. vybral figuru nebo zahrál tah). Při odložení ihned skončí. | Ověří, že partie je rozehraná a není odložená. Nečinnost není důvodem k ukončení partie. |
| Rozbor nebo lekce | Heartbeat i dotazy na průběh jen při viditelné stránce a interakci v posledních 5 minutách. | Ověří, že rozbor nebo lekce patří hráči a je otevřená. |
| Domovská stránka, skrytá karta, uspaný telefon nebo konec hry | Žádný heartbeat. | Stav zůstává v databázi. Při odložení nebo konci hry vrátí na opožděný heartbeat `continue: false`. |

**Uspání Androidu nerozhoduje o partii.** Po návratu klient načte potvrzený stav ze serveru a obnoví heartbeat jen pro aktivní hru. V časované partii server dopočítá zbývající čas a případný výsledek z uložených časových razítek. Ve hře bez času lze i po uspání API pokračovat ze stejné uložené pozice. Pětiminutové okno interakce řídí jen odesílání požadavků; prodlevu ACA měříme od posledního požadavku na vstupu.

**Proč server nepinguje sám sebe.** Kdyby server posílal požadavky na vlastní veřejnou adresu, nahradil by skutečný signál od hráče vlastním. Chyba v podmínce by pak službu udržovala vzhůru neomezeně. Server proto jen rozhoduje, zda heartbeat od klienta ještě platí.

**Měření, ne záruka.** Jestli platforma uspí repliku přibližně po 1 200 s, ověříme podle metrik počtu replik, ne dotazováním API, které by ho probudilo. Scénáře měření jsou v [roadmapě](roadmap.md#f0-průzkumy-a-příprava). Otevřenou otázkou zůstává, zda se jako aktivita počítá otevřený WebSocket. Je to důležité pro hru s přáteli.

## 7. Bezpečnost a soukromí

- **Oprávnění:** každý dotaz na partii, rozbor, profil nebo lekci ověří, že patří přihlášenému hráči (u hry s přáteli účastníkovi).
- **Vstupy:** tahy ve formátu UCI ověřuje python-chess. Klient nemůže zadat libovolný výpočet ani přímo ovládat enginy. Rozhraní pro jazykový model mají limity podle LLM-7.
- **Hlavičky webu:** Content Security Policy v `staticwebapp.config.json` povolí `connect-src` jen pro API a služby Google pro přihlášení.
- **Veřejný repozitář:** zapnutý secret scanning s ochranou při pushi a Dependabot. Seznam povolených adres, jména, uživatelská jména a identifikátory prostředků Azure jsou jen v konfiguraci.
- **Telemetrie a zadání pro model:** jen interní identifikátory, žádné e-maily ani jména.
- **Data hráče:** export a smazání včetně odvozeného profilu (AUTH-5).

## 8. Licence

Projekt je pod [AGPL-3.0](../LICENSE). Licence ověřené 20. 12. 2026:

| Součást | Licence | Poznámka |
|---|---|---|
| [Maia-3](https://github.com/CSSLab/maia3), kód | AGPL-3.0 | Hlavní důvod volby AGPL pro celý projekt |
| [Maia-3](https://huggingface.co/UofTCSSLab/Maia3-5M), váhy | Karta modelu odkazuje na licenci repozitáře | Před distribucí obrazu ověřit |
| [Stockfish](https://github.com/official-stockfish/Stockfish) | GPL-3.0 | Engine pro soupeře a rozbor |
| [chessground](https://github.com/lichess-org/chessground), [chessops](https://github.com/niklasf/chessops) | GPL-3.0 | Šachovnice a pravidla v klientovi |
| [chess.js](https://github.com/jhlywa/chess.js) | BSD-2-Clause | Alternativa k chessops |
| [python-chess](https://github.com/niklasf/python-chess) | GPL-3.0 | Pravidla na serveru |
| [FastAPI](https://github.com/fastapi/fastapi) | MIT | Webový framework |
| Databáze Lichess a chess-openings | CC0 | Úlohy a zahájení |
| Tabulky Syzygy, sady figur, zvuky | Ověřit | Každou sadu evidovat zvlášť |

Kód pod GPL-3.0 lze s AGPL-3.0 kombinovat. Podle čl. 13 AGPL musí provozovatel upravené verze nabídnout jejím uživatelům přes síť odpovídající zdrojový kód. Proto aplikace odkazuje na přesnou nasazenou verzi (`PUBLIC_SOURCE_URL`) a obraz je veřejný.

## 9. Odhad nákladů

Orientační ceny z veřejného ceníku Azure (Azure Retail Prices API, USD bez daně, region v EU, 20. 12. 2026). Ceny se mohou změnit, před nasazením je ověřte v cenové kalkulačce.

| Položka | Cena |
|---|---|
| ACA, aktivní vCPU | 0,000024 USD za vCPU-s |
| ACA, aktivní paměť | 0,000003 USD za GiB-s |
| ACA, požadavky | 0,40 USD za milion |
| ACA, [bezplatný grant](https://learn.microsoft.com/azure/container-apps/billing) | 180 000 vCPU-s a 360 000 GiB-s měsíčně na předplatné, sdílené s ostatními aplikacemi v něm |
| Cosmos DB serverless | 0,305 USD za milion RU, úložiště 0,25 USD za GB měsíčně |
| Log Analytics | Prvních 5 GB měsíčně bez poplatku, potom 2,99 USD za GB |
| Static Web Apps Free | 0 USD |

**Modelový měsíc:** 60 sezení po 45 minutách používání a 20 minutách dobíhání, tedy 65 minut a celkem 234 000 s běhu repliky 2 vCPU / 4 GiB.

| Položka | S grantem | Bez grantu |
|---|---:|---:|
| vCPU: 468 000 vCPU-s | 6,91 USD | 11,23 USD |
| Paměť: 936 000 GiB-s | 1,73 USD | 2,81 USD |
| Požadavky, Cosmos DB (pod 1 milion RU a pod 1 GB), logy | méně než 1 USD | méně než 1 USD |
| **Celkem bez jazykového modelu** | **přibližně 9–10 USD** | **přibližně 15 USD** |

Dobíhání po každém sezení tvoří zhruba 30 % doby běhu. Je to cena za to, že se hráč při krátké pauze nedočká studeného startu. Cenu jazykového modelu tento odhad nezahrnuje: spotřebu tokenů na jeden rozbor změříme ve fázi F0 a omezíme limity podle LLM-7.

## 10. Pozorovatelnost

OpenTelemetry posílá data do Application Insights se vzorkováním. Sledujeme:

- délku studeného startu a dobu do připravenosti enginů,
- odezvu potvrzení tahu a tahu soupeře (p50 a p95),
- délku rozboru a jeho fronty,
- tokeny a odhad ceny jazykového modelu,
- počet tvrzení odmítnutých validací,
- počet replik v čase (metrika platformy) pro ověření škálování na nulu.

## 11. Budoucí rozšíření

- **Hra s přáteli:** WebSocket přes vstup ACA. S jednou replikou není potřeba sdílená zpráva mezi replikami. Při více replikách by bylo nutné doplnit službu pro publikování zpráv. Server bude zavírat nečinná spojení, aby otevřená karta nebránila uspání.
- **Hra bez připojení:** [frontend maiachess.com](https://github.com/CSSLab/maia-platform-frontend) (GPL-3.0) ukazuje, že Maia (přes onnxruntime-web) i Stockfish (WebAssembly) mohou běžet přímo v prohlížeči. Je to možnost pro tréninkový režim bez připojení. Hodnocené partie a rating zůstanou na serveru.
- **Rozbor jako ACA Job**, viz [kapitola 4.3](#43-rozbor-partie).
- **Další jazyky** rozhraní a výkladu.
