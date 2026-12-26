# Architektura

**Stav k 20. 12. 2026:** dohodnutý kontrakt nasazení a návrh chování aplikace. Názvy rozhraní, proměnných a prostředků níže určují, jak do sebe mají části zapadat. Nejsou potvrzením provozu v Azure. Způsob ověření popisuje [roadmapa](roadmap.md), chování pro hráče [požadavky](requirements.md).

## 1. Shrnutí rozhodnutí

| Oblast | Rozhodnutí | Zdůvodnění |
|---|---|---|
| Klient | Jedna PWA v Reactu a TypeScriptu pro web i Android | Jeden kód a instalace na plochu. Hra s enginem stejně potřebuje připojení, nativní aplikace by teď nic podstatného nepřinesla. |
| Web | Azure Static Web Apps, plán Free, na `sachy.tomasonline.net` | Statické soubory a bezplatný certifikát. Plán Free podporuje [dvě vlastní domény](https://learn.microsoft.com/azure/static-web-apps/plans). |
| Přístup k API | Přímo na vstup Azure Container Apps (ACA) na `api.sachy.tomasonline.net` se spravovaným certifikátem | [Propojení ACA se SWA](https://learn.microsoft.com/azure/static-web-apps/apis-container-apps) vyžaduje plán Standard a směruje jen cestu `/api`. Pro API ve SWA [platí](https://learn.microsoft.com/azure/static-web-apps/apis-overview): jen HTTP, bez WebSocketu a nejvýše 45 s na požadavek. To by blokovalo hru s přáteli. [Vstup ACA](https://learn.microsoft.com/azure/container-apps/ingress-overview) WebSocket podporuje a má limit požadavku 240 s. ACA Express zatím nepodporuje vlastní doménu. |
| Backend | Jeden obraz pro dvě úlohy: herní API ve FastAPI a samostatný proces pro rozbor v Azure Container Apps Job | API obsluhuje interaktivní požadavky. Rozbor celé partie běží nezávisle na klientovi a replikách API. Oba procesy používají python-chess, Stockfish přes UCI a Maia-3 přímo jako model PyTorch. |
| Škálování | API: `minReplicas: 0`, `maxReplicas: 1`, `cooldownPeriod: 1200`. Rozbory: spuštění podle zpráv v Azure Storage Queue `analysis`. | Cílem je nízká odezva při hře a škálování API na nulu při nečinnosti. Souběh úloh rozboru se řídí samostatně. |
| Data | Azure Cosmos DB for NoSQL v režimu serverless | Platba za požadavky bez minimální kapacity a podmíněné zápisy přes ETag. |
| Síť | Vyhrazené prostředí ACA Consumption ve vlastní virtuální síti, z internetu je dostupné jen API. Cosmos DB a fronta jsou dostupné jen přes privátní endpointy, veřejný přístup a klíče mají vypnuté. | Data nejsou dosažitelná z internetu ani s uniklým klíčem. Cenou je pevný měsíční poplatek za load balancer a veřejné IP adresy prostředí, privátní endpointy a DNS zóny ([kapitola 9](#9-odhad-nákladů)). |
| Jazykový model | GPT-6.2 Sol v Azure AI Foundry, volání přes spravovanou identitu | Požadavek vlastníka. Bez klíčů v konfiguraci. |
| Komunikace hry | V MVP HTTPS příkazy a stav s revizí. WebSocket až pro hru s přáteli. | Hra proti počítači nepotřebuje okamžité doručení změn od serveru. Obnova po uspání telefonu je jednodušší. WebSocket přidáme, až změříme jeho vliv na škálování. |
| Monitoring | Plán: Application Insights přes OpenTelemetry | Odezva, studené starty a cena modelu na jednom místě. Zatím není zavedeno: šablony ho nezakládají a aplikace telemetrii neodesílá ([kapitola 10](#10-pozorovatelnost)). |

## 2. Přehled

```mermaid
flowchart LR
    U["Prohlížeč / Android PWA"]
    G["Google Identity"]
    SWA["Static Web Apps<br/>sachy.tomasonline.net"]
    subgraph NET["Virtuální síť, Germany West Central"]
        subgraph ACA["Container Apps: api.sachy.tomasonline.net"]
            API["FastAPI<br/>pravidla, hodiny, relace"]
            MAIA["Maia-3<br/>PyTorch v procesu"]
            SF["Stockfish (UCI)"]
            CON["Úlohy, zahájení,<br/>koncovky"]
        end
        JOB["ACA Job<br/>worker s enginy"]
        PE["Privátní endpointy<br/>a DNS zóny"]
    end
    DB[("Cosmos DB<br/>items")]
    Q["Storage Queue<br/>analysis"]
    LLM["Hlavní Foundry<br/>GPT-6.2 Sol"]
    AI["Application Insights<br/>(plán)"]
    EXT["chess.com / Lichess"]
    U -->|"stažení aplikace"| SWA
    U -->|"přihlášení"| G
    G -->|"GIS přes prohlížeč"| API
    U -->|"Tahy a POST /api/heartbeat"| API
    API --> MAIA
    API --> SF
    API -->|"hra, rozbor, fronta"| PE
    JOB -->|"partie a výsledky"| PE
    PE <--> DB
    PE <--> Q
    Q -.->|"spuštění podle fronty"| JOB
    JOB -->|"výklad partie"| LLM
    API -->|"dotaz nebo trénink"| LLM
    API --> CON
    API -->|"import partií, tablebase koncovek"| EXT
    API -.->|"plánovaná telemetrie"| AI
    JOB -.-> AI
```

API i úloha rozboru přistupují k prostředkům Azure přes spravovanou identitu. Klient nečte databázi ani frontu a nevolá Foundry přímo. Diagram ukazuje produkční prostředí podle šablon v `infra/` ([kapitola 5](#5-nasazení)): Cosmos DB a frontu obě úlohy dosáhnou jen přes privátní endpointy uvnitř virtuální sítě, z internetu je dostupné jen API na vstupu ACA (podrobnosti v [kapitole 5](#síť-a-přístup-k-datům)). Čárkovaně vedené Application Insights šablony nezakládají a aplikace do nich zatím nic neposílá.

## 3. Komponenty

### 3.1 Klient

- **Technologie:** React, TypeScript a Vite. Šachovnice [chessground](https://github.com/lichess-org/chessground) podporuje tažení i dvě klepnutí, šipky, animace a tah předem. Legální cíle v rozhraní spočítá [chessops](https://github.com/niklasf/chessops) nebo [chess.js](https://github.com/jhlywa/chess.js); rozhoduje ale vždy server.
- **PWA:** manifest s `display: standalone` a ikonami. Service worker ukládá jen statické soubory aplikace, nikdy odpovědi API s osobními daty.
- **Stav:** klient zobrazuje poslední potvrzený stav ze serveru. Nepotvrzený tah po obnovení spojení odešle znovu se stejným identifikátorem požadavku a očekávanou revizí; server duplicitu pozná.
- **Hodiny:** odpočet v klientovi je jen zobrazení. Vychází ze serverového stavu a lokálních monotónních hodin a každá odpověď ho opraví.
- **Další:** katalog překladů (výchozí čeština a angličtina podle UI-10; chybějící anglický klíč je chyba kompilace), zvuky přes Web Audio, haptika přes Vibration API tam, kde je k dispozici.

### 3.2 API

Navržené rozdělení odpovědností ve společném kódu API a úlohy rozboru:

| Modul | Odpovědnost |
|---|---|
| `auth` | Ověření tokenu Google, seznam povolených adres, relace a CSRF |
| `games` | Pravidla (python-chess), hodiny, revize, idempotence a výsledek |
| `bots` | Procesy enginů, nastavení obtížnosti a časové limity |
| `analysis` | Zadání automatického rozboru do fronty, výpočty enginů a detekce motivů |
| `tomchess.worker` | Samostatný vstupní bod úlohy ACA: čtení zpráv, provedení rozboru, uložení výsledku |
| `coach` | Volání jazykového modelu a validace výkladu |
| `profile` | Rating Glicko-2 a slabá místa |
| `learning` | Úlohy, opakování v intervalech, lekce a gamifikace |
| `imports` | Stahování partií z chess.com a Lichess |
| `activity` | Heartbeat a rozhodnutí, zda je aktivita stále skutečná |

### 3.3 Enginy

**Proč Maia.** Rodina Maia z University of Toronto se netrénuje na nejsilnější tah, ale na předpověď tahu, který by zahrál člověk určité úrovně. Maia-1 tvoří sítě Lc0 pro rating 1100–1900 na Lichess, Maia-2 je jednotný model pro všechny úrovně (MIT). Volíme [Maia-3](https://github.com/CSSLab/maia3) (AGPL-3.0): podle [karty modelu](https://huggingface.co/UofTCSSLab/Maia3-5M) dosahuje 57,1% shody s lidskými tahy a nabízí modely 5M, 23M a 79M s vlastním rozhraním UCI (TomChess ho nepoužívá a volá model přímo, viz níže). Předpověď tahu používáme pro soupeře a lidské varianty. Hodnotová hlava WDL není pro začátečníky spolehlivě kalibrovaná, proto do Vyhlídek nevstupuje. Modely obvykle hrají o něco silněji než rating, na kterém byly trénovány. Proto se síla stupňů musí změřit, ne odvodit z nastavení.

- **Maia-3** běží v procesu API jako model PyTorch (port architektury z [CSSLab/maia3](https://github.com/CSSLab/maia3); váhy 5M z Hugging Face v pevné revizi se načítají striktně a jsou součástí obrazu, aby se při studeném startu nestahovaly). Soupeř používá `SelfElo`, `OppoElo`, `Temperature` a `TopP` a dostává historii pozic. Model 23M nasadíme jen tehdy, pokud to dovolí naměřená odezva.
- **Stupně obtížnosti** (`backend/tomchess/engines/opponents.json`, jediné místo pro předvolby) podle kalibrace, žebříček v2: Maia-3 5M se skutečnou historií partie a `OppoElo` 800. Stupně 1–3 hrají s `Temperature` 1 a `TopP` 1 (`SelfElo` 400, 800, 1500). Stupně 4–7 mají nižší teplotu a `TopP` 0,9 (`SelfElo` 1300 s T 0,7, 1500 s T 0,5, 2000 s T 0,5, 2500 s T 0,3), aby nevybíraly náhodné hrubé chyby. Prvních `openingPlies` (4) půltahů hrají s `Temperature` 1 a `TopP` 1, aby se zahájení neopakovala. Stupeň 8 je Stockfish (`Skill Level` 6, 20 000 uzlů). Výchozí je stupeň 2 (`maia-800`). Mezi stupni 2–8 je 90–170 bodů škály TomChess. Vyřazená ID starších verzí (`maia-0` až `maia-1800`) se při nové partii, pokračování i z uloženého nastavení převedou na stupeň nejbližší síly (`replacedBy`, klient je dostane v `/api/config` jako `replacedLevels`). Rozehrané partie hrají dál s nastavením uloženým v partii.
- **Stockfish 19:** oficiální binární soubor (Linux x86-64 universal, ověřený kontrolním součtem) se zapnutým `UCI_ShowWDL` a `MultiPV` pro rozbor. Kalibrace ukázala, že ani nejslabší nastavení (`Skill Level` 0, tedy `UCI_Elo` 1320) nejde na úroveň začátečníků a je silnější než Maia 1500. Stockfish proto slouží hlavně k rozboru a jako nejvyšší stupeň žebříčku (`Skill Level` 6, 20 000 uzlů, kolem 0,1 s na tah). „Nelidský sparing“ (`Skill Level` 0, 2 000 uzlů) zůstává vypnutý (BOT-2).
- **Oddělené výpočty:** API obsluhuje tahy soupeře, živé hodnocení odboček a dotazy k pozici. Automatický rozbor celé partie má v ACA Job vlastní instance enginů. Nesdílí jejich stav ani časové limity s rozehranou partií. Každý výpočet má časový limit; po selhání lze proces obnovit.
- **Zdroje:** návrh pro repliku API je 2 vCPU a 4 GiB. Velikost a souběh úloh rozboru se posuzují zvlášť podle měření.

### 3.4 Úložiště

Kontrakt pro Cosmos DB for NoSQL: databáze určená `COSMOS_DATABASE`, jediný kontejner `items`, klíč oddílu `/userId` (ověřené Google `sub`) a `defaultTtl: -1`. Položky standardně nevyprší; jen u dočasné položky lze zadat vlastní `ttl` v sekundách. Databázi a kontejner zakládá Bicep, nikoli aplikace za běhu. API a worker používají datová oprávnění přes Entra ID, bez klíčů.

Typy položek rozliší prefix `id`. Jde o **logické záznamy v jednom kontejneru**, ne o další kontejnery:

| Záznam | Ukládaný obsah |
|---|---|
| Profil | Nastavení, rating, údaje pro import |
| Partie | Počáteční pozice a historie, účastníci, tempo, tahy, případné hodiny, revize, výsledek a zpracované požadavky |
| Rozbor | Stav úlohy a průběh, výsledky po pozicích, varianty, klíčové momenty, výklad a verze |
| Trénink | Položky k opakování, výsledky úloh, XP a odznaky |
| Import | Zdroj, průběh a údaje pro deduplikaci |

API odvodí `userId` z relace, nikoli z těla požadavku. Zápisy partie používají optimistickou souběžnost přes ETag (`If-Match`). Pro hru s přáteli bude třeba určit jeden autoritativní záznam a přístup obou účastníků; dvě nezávislé kopie hodin nejsou přípustné.

### 3.5 Výukový obsah

- **Úlohy:** předzpracovaná podmnožina [databáze úloh Lichess](https://database.lichess.org/) (CC0) jako součást obrazu (`backend/tomchess/data/puzzles.tsv.gz`, asi 7 900 úloh s ratingem 400–1999, zdroj a datum v hlavičce). Výběr vytváří `backend/scripts/build_puzzles.py`: jen oblíbené a často hrané úlohy s nízkou nejistotou ratingu, vyvážené podle hlavního tématu a stobodových pásem ratingu, aby začátečník měl dost matů, vidliček a visících figur.
- **Zahájení:** [lichess-org/chess-openings](https://github.com/lichess-org/chess-openings) (CC0) jako součást obrazu (`backend/tomchess/data/openings.tsv`, zdroj a commit v hlavičce souboru). Slouží k označení tahů „teorie“ a názvu zahájení v rozboru.
- **Koncovky:** veřejná [tablebase Lichess](https://tablebase.lichess.ovh/) (tabulky Syzygy do 7 kamenů a Op1 pro 8 kamenů s blokovanými pěšci), adresa v `TABLEBASE_URL`. Odchází jen FEN učebnicové pozice, nikdy údaje hráče. Odpovědi drží API v paměti (LRU 4 096 pozic). Když služba neodpoví, vede obránce Stockfish a pokus se označí `verifiedBy: "engine"`. Štítek „Ověřeno tabulkami koncovek“ (`verifiedBy: "tablebase"`) se ukáže, až když každý dosavadní verdikt pokusu včetně nápovědy byl přesnou odpovědí tablebase. Před prvním tahem a při pouhé hranici z osmikamenových tabulek se neukazuje nic. Nápověda uvádí, kdo radí. Vlastní tabulky by i jen pro věžovky s pěšcem znamenaly desítky MB až jednotky GB v obraze nebo na připojeném úložišti, a lekce potřebují jen pár pozic.
- **Lekce:** autorský český obsah v `backend/tomchess/data/lessons.json` (repertoár, maty, koncovky). Katalog se při startu validuje (legální tahy, účel každého tahu repertoáru, jednoznačná odpověď hráče, platné pozice) a `backend/scripts/verify_lessons.py` ověří obsah proti Stockfishi a tablebase: každý tah repertoáru ztrácí méně než 0,05 očekávaného výsledku (hranice nepřesnosti), kroky „najdi tah“ mají správná řešení a cíle koncovek jsou v tablebase vyhrané, resp. remízové. Limit matu potvrdí jen vzdálenost do matu (DTM), samotný výsledek výhry nestačí. Krok „najdi mat“ přijme jen matující tahy, stejně jako aplikace. Start, který osmikamenové tabulky jen ohraničí (`maybe-win`), skript vypíše jako „bound“, ne jako ověřený.

### 3.6 Jazykový model

- Cílové nasazení v Azure AI Foundry je `gpt-6.2-sol` (model GPT-6.2 Sol, verze `2026-11-17`, typ nasazení `GlobalStandard`). API i worker načtou adresu a název nasazení z `AZURE_OPENAI_ENDPOINT` a `AZURE_OPENAI_DEPLOYMENT`. Adresa a identifikátory prostředku Foundry zůstanou mimo Git.
- Výklad rozboru může běžet na samostatném nasazení `AZURE_OPENAI_REVIEW_DEPLOYMENT` (např. `gpt-6.3-astra`), jinak se použije hlavní. Živé komentáře v tréninku model nevolají. `AZURE_OPENAI_FAST_DEPLOYMENT` a `AZURE_OPENAI_DEEP_DEPLOYMENT` zůstávají jen pro kompatibilitu. Při aktivní ostré partii API nevydá ani hotový rozbor s radami.
- Volání jde přes rozhraní Responses (`/openai/v1`) s tokenem Entra ID ze spravované identity.
- Spravovaná identita pro API a worker potřebuje na prostředku Foundry oprávnění pro [volání modelu bez klíčů](https://learn.microsoft.com/azure/foundry/foundry-models/how-to/configure-entra-id), například roli **Cognitive Services OpenAI User**.
- **Rozbor:** pravdu určuje kód, model jen formuluje. `tomchess.coach.teaching` z desky, průběhu hry a legálních variant sestaví ověřený výklad každého půltahu. Důsledky skutečné odpovědi odliší od možnosti ve variantě. U teorie používá jen zahájení známé v daném tahu. Výsledek bere ze záznamu partie, ne z hodnocení.
- **Poziční fakta:** `tomchess.analysis.insight` porovná ustálené pozice obou větví (po dokončení výměny) a najde zdvojené a izolované pěšce, ztrátu dvojice střelců, oslabený kryt krále, ztrátu rošády, věž na uvolněném sloupci, převahu pěšců ve středu, změnu ve vývinu a tempo. `tomchess.coach.positional` je popíše. Verdikt „výměna prospěla“ zazní jen tehdy, když všechny důsledky svědčí jedné straně, aspoň jeden je strukturální a Stockfish té straně přičte aspoň 5 procentních bodů očekávaného skóre (`positional.VERDICT_GAIN`). Verdikt mlčí i tehdy, když byl některý tah uvnitř výměny chyba, hrubá chyba nebo promarněná šance a hodnocení se během výměny otočilo: rozhodla chyba, ne výměna. Jinak výklad popíše důsledky bez verdiktu. Verdikt (`teaching.trade_verdict`) zazní jednou, u tahu, kterým výměna začala, a s ověřitelným důvodem (dvojice střelců, struktura, vytažený král, vývin).
- **Techniky:** `insight.move_facts` pojmenuje vidličku (i pěšcovou), vazbu, napíchnutí, odtažný útok a šach, dvojitý šach, odstranění obránce, zabránění rošádě a chycenou figuru. Chycená figura, odtažný útok, vazba, napíchnutí i odstranění obránce se hlásí jen se ziskem potvrzeným variantou enginu. Odtažný útok navíc jen tehdy, když odkrytá figura zůstane v bezpečí; pouhý únik krále ze šachu se nepočítá. Vazba ani napíchnutí se nehlásí, když napadená figura může útočníka výhodně vzít. Vazba znamená „nesmí opustit linii“, ne „nesmí uhnout“. Úplnou nehybnost výklad tvrdí, jen když ji potvrdí legální tahy. „Tempo“ se odvozuje jen ze šachu, ne z pouhého napadení. Napíchnutí se slibuje, jen když král skutečně musí uhnout a cíl pak padne. `tomchess.coach.techniques` je uvede u zahraného tahu, u odpovědi soupeře i u lepší možnosti. Hypotetické větve jsou v podmiňovacím způsobu, „teď“ platí jen pro skutečnou pozici. Výklad se zastaví po matu, i uvnitř varianty. „Dvě výhody najednou“ vyžaduje dva různé ověřené přínosy, z nichž aspoň jeden je silný: šach, taktika, zabránění rošádě nebo útok na dámu či věž. Vidlička nebo odtažný šach přes krále se k šachu nepočítá podruhé. „Nemá jinou možnost“ platí jen pro jediný legální tah a věta vždy jmenuje tah, ke kterému patří. Rošáda se posuzuje z historie partie: proběhlá rošáda, ztracené právo a dočasně blokovaný průchod jsou tři různé věci a dočasná blokace se nepočítá jako výhoda. Polootevřený sloupec se nikdy nepopisuje jako otevřený.
- **Maty:** `tomchess.analysis.mates` dokáže krátký mat úplným prohledáním všech obran, nezávisle na hloubce enginu. Přehlédnutý mat (nejvýš do tří) je jen ověřený mat, který zahraný tah skutečně vzdal nebo prodloužil. Když pozdější propočet mat znovu nenajde, nic to nedokazuje. Vyhrávající tah s přehlédnutým matem dostane známku `more` („Šlo víc“), nikdy „nejlepší“. Rada k přehlédnutému matu rozlišuje mat jedním tahem (podle `is_checkmate()` na následující desce, ne podle samotného šachu) od delší matové sítě. Delší síť popíše celou, např. „šach Dae4+ zažene krále a po Kg5 dá druhá dáma mat tahem D8g6#“.
- **Poučení „Pro příště“:** `teaching._plan` standardně vybere za partii jedno poučení svázané s konkrétním motivem partie. Druhé přidá jen pro nezávislý mechanismus s váhou aspoň 0,15. Partie může být i bez poučení. Berou se jen z vlastních chyb, promarněných šancí nebo dobře nalezených technik s konkrétním přenositelným mechanismem. Přehlédnutý mat do dvou tahů má pevnou minimální váhu 0,3. Stejný mechanismus v sousedních tazích (do 6 půltahů) je jedna epizoda. Ostatní tahy mají výklad bez rady a fráze typu „důvod tu nevidím“ se nepoužívají. Lehká paměť: worker uloží témata ukázaných poučení do `gamestat` a do rozboru dá `recentTips` z posledních 3 dříve rozebraných partií. Příbuzná témata (např. počítání výměny a výměnná varianta, odlákání a nekrytá figura) se počítají jako jedno. Téma z nich se znovu neukáže, pokud není hlavní příčinou nevyhrané partie. Pak výklad dodá „Podobnou otázku jsme řešili minule/nedávno.“ Paměť zná jen téma rady, ne důkaz, že šlo o stejnou chybu. Rada se drží svého tahu: „Před braním na X“ jen u braní, jinak obecný vzorec (např. „Než pohneš pěšcem, zkontroluj, co přestane krýt a jakou linii otevře“).
- **Příběh partie:** `tomchess.coach.story` převede hodnocení na stavy (vyhraná, lepší, vyrovnaná, horší, prohraná) a najde všechny změny stavu včetně návratů. Úvodní věta se počítá přes všechny stavy („Vedení se několikrát změnilo“). Vedle strukturálních stavů používá pro věty jemnější pásma očekávaného skóre hráče: vyhráno ≥ 0,85, velká výhoda 0,75–0,85, lepší 0,65–0,75, o něco lepší 0,57–0,65, vyrovnaná 0,43–0,57, o něco horší 0,35–0,43, horší 0,15–0,35, prohra ≤ 0,15. Vybere nejvýš 3 momenty: rozhodující, největší promarněnou šanci a nejpoučnější. Za promarněnou šanci se počítá jen přehlédnutý zisk nebo mat, vlastní chyba zní „Tady ses o výhodu připravil“. „Největší šanci jsi měl…“ zazní jen u skutečně největšího promarněného zisku v partii (pokles očekávaného skóre), jinak „Dobrou příležitost jsi měl…“. Jmenovaný tah dostane svůj bezprostřední následek. Pozdější obrat se přičte tahu, který ho způsobil, a když se stav mezitím několikrát změnil, příběh to řekne („Vedení se mezitím několikrát změnilo“). „Nevyužil“ znamená návrat stavu nejvýš do dvou půltahů. U rozhodujícího tahu příběh přenese z karty příčinu (`teaching.decision_cause`, např. co pěšec přestal krýt) a důvod lepší možnosti (`teaching.better_reason`). Verdikt výměny zopakuje, jen když výměna změnila stav ve směru verdiktu. Věta o přesnosti hry nesmí odporovat zlomům. „Hrál jsi přesně, jen jsi přehlédl mat“ zazní jen tehdy, když hráč nemá jinou ztrátu aspoň 0,2. Jinak příběh řekne „Většinou jsi hrál přesně, ale pár chyb tě stálo výhodu a přehlédl jsi i mat“. „Stála výhodu“ jen tehdy, když po chybě nezůstala ani malá výhoda (pod 0,57); jinak „jedna chyba ti výhodu zmenšila“. Stav po zahájení („Po 10. tahu…“) se měří až po skončení rozehrané výměny a materiál se neuvádí, když mu hodnocení odporuje (např. visí soupeřova figura). Rada patřící jinému tahu uvádí jeho číslo. Za matem už nenásleduje „A ještě“. Osnova: věta o partii, plány po zahájení, zlomy, jak se rozhodlo, poučení. „Koncovka“ zazní jen bez dam, při malém materiálu a zhruba od 20. tahu. Odstavec, který jmenuje konkrétní tah, nese kotvu `{paragraph, ply}`. Kotvy jsou chronologicky a bez duplicit. Klient z nich nabídne odkaz „Ukázat na šachovnici“ s aktivním stavem (`aria-pressed`), který použije běžnou navigaci na tah.
- **Formulace:** `tomchess.coach.formulate` rozdělí ověřený text na fakta s ID (`F1…`, kontext `C1…`, např. kdo táhl). Model fakta spojí do přirozených vět a ke každé větě vrátí ID faktů, ze kterých vychází (`{"klíč": [{"t": věta, "f": ["F1"]}]}`). Validátor kontroluje u každé věty:
  - pole, tahy, čísla, figury a strany jsou podmnožinou citovaných faktů,
  - každý druh tvrzení (vazba, vidlička, mat, šach, „musí/jediný“, příčina „protože/takže“, lepší a horší, známka, výhoda…) má oporu v citovaném faktu.

  U celé skupiny pak kontroluje, že zazněla povinná fakta a nepřekročil se počet vět. Neprošlá skupina dostane jednu opravu s důvody, potom se použije šablona. Druhé LLM jako rozhodčí se nepoužívá. Formuluje se příběh a nejvýš 12 klíčových momentů (dávky po 8, nejvýš 3 volání). Běžné tahy mají krátkou ověřenou šablonu.
- **Taktické důvody:** před běžným napadením dostane přednost nová hrozba matu v jednom tahu. Kód ji ověří při hypotetickém předání tahu, které se nepřehrává. Obranu bere z variant enginu a ověří, že po ní žádný okamžitý mat nezbývá. Bilance výměny zahrnuje celou odehranou řadu braní na daném poli. Rovná výměna neznamená vyrovnaný materiál, celkový stav se uvádí zvlášť. Změna hodnocení se popisuje jako změna („Stockfish hodnotí tvou pozici hůř než před tahem“), nikdy jako verdikt, kdo stojí lépe; ten vychází ze skutečného stavu. Když odehraná výměna stála materiál, ale hodnocení se změnilo jen málo a stav zůstal stejný, výklad řekne „zhruba stejně“ a případně dodá, že braná figura už byla napadená levnější figurou. Při výrazném zlepšení řekne jednou za výměnu „Přišel jsi o pěšce, přesto máš po výměně lepší vyhlídky než před ní“. Varianta enginu je ukázka, ne důkaz nutnosti: „vynucené“ a „musí“ platí jen pro potvrzený jediný tah, jinak výklad popíše, co se děje „ve variantě Stockfishe“. Téma „odstranění obránce“ vyžaduje skutečnou hrozbu a zisk ve variantě. U hypotetické výměny se materiál počítá podél varianty enginu až do klidné pozice. Tvrzení o dobírání se čte z původní legální varianty, ne z její zkrácené ukázky. Když výměna podél varianty není uzavřená, výklad neuvádí konečný součet ani „Stockfish nedobírá“. Řekne nanejvýš, že Stockfish dobírá až později, a kterým tahem. Otevřenou linii („jezdec zavíral řadu k věži“) výklad uvede, jen když na ní nestojí další figura a útočníka soupeř hned nedobere. Pokud znaménko bilance odporuje změně hodnocení, číslo se neuvádí. Případné další braní se ověřuje zvlášť včetně odpovědi, i když byla odehraná výměna rovná. Při rozpoznání vidličky i ústupu z ní se vedle krále počítají jen nekryté figury nebo figury cennější než útočník. Pokud lze útočníka ihned vzít, vidlička se nehlásí.
- **Ověřená tvrzení (LLM-3):** `tomchess.coach.claims` z pozic a variant spočítá celé české i anglické věty. Patří k nim materiál a struktura pěšců i na konci varianty, napadené, kryté a vázané figury, braní, vidlička, šach, mat, jediný legální tah a z enginu vynucený mat a jediný dobrý tah (druhý aspoň o „chybu“ horší). Pohyb vychází z obou polí a barvy táhnoucího. Návrat vyžaduje dřívější návštěvu **téže** figury, první vývin doloženou historii od základní pozice. Přesun z d8 na c8 je pohyb po základní řadě, nikoli návrat na ni.
- **Výklad:** model vybírá z `ověřenáTvrzení` / `verifiedClaims` odkazy typu `[T3]` na samostatné věty. Validátor `tomchess.coach.validate` dosadí jejich znění. Mimo citace připustí jen omezený slovník spojek a rad a přímo ověřené vzory. Na konkrétní desce přehraje tahy, ověří druh a barvu figur, braní, útok, krytí, šach i tvrzení „zabrání / dovolí“. Volný popis polohy či pohybu nestačí. Vyhlídky jsou citací se stranou a konkrétním půltahem, přesnost a počty citací pro danou partii. Výskyt čísla jinde v podkladech ho neopravňuje použít. Varianty pro přehrání pocházejí vždy z enginu.
- **Otázky (LLM-5):** `notation.parse_question` rozpozná číslo a stranu („3.d5“, „2…e6“, „2...e6“, „2..e6“), předchozí tahy („po/after“), pole, figury a témata jednotlivých částí otázky. Přesnou cestou (`questions.plan`, konkrétní pozice a požadovaná tvrzení) jdou jen otázky na zapsaný tah, pole či figuru a otázky na šach, mat a vynucenost. „Můj tah“ označuje hráčův tah na kartě rozboru nebo předchozí hráčův tah v odbočce, nikoli pozdější tah enginu. U dobrání se počítá i pozice před ním. Otázka „místo X zahrát Y“ („místo 10…f6 zahrát 10…d6“, „místo právě zahrané rošády“, „instead of my last move“) hodnotí Y v pozici před X za stranu, která se ptá, nikdy X ani tah druhé strany. Nelegální tah vysvětlí kód bez modelu: vazbu (kterou figurou a ke kterému králi), krále v šachu, neodvrácený šach nebo pravidla rošády, a přidá nejlepší tah enginu; odpověď má `checked.legal=false` a prázdné `variants`. Kromě správnosti se kontroluje, že odpověď skutečně obsahuje požadovaná tvrzení a u „proč“ i důvod vztažený k tahu. Nezobrazená citace nestačí.
- **Otázky v běžných slovech:** ostatní otázky („co když udělám rošádu“, „je to oběť“, „co mi hrozí“, „jaký je plán“, „můžu vzít pěšce“) i otázky, kterým přesná cesta nerozumí, zpracuje `tomchess.coach.asking` ve třech krocích:
  1. Model se strukturovaným výstupem (JSON schema) převede otázku na druh otázky a nejvýš tři varianty v SAN, buď z pozice na desce, nebo místo posledního tahu. Kód každou variantu přehraje a nelegální zahodí. Když model nepomůže, použije se deterministické čtení z `parse_question`.
  2. Stockfish spočítá každou variantu (a pokračuje za její konec; varianta nekončí, dokud strana na tahu může výhodně brát, a krátkou linii kód dopočítá), nejlepší tah, hrozbu soupeře (tah navíc pro soupeře) a u nekryté figury i to, proč ji soupeř nebere (jinak by ji výhodně vzal). Kód z toho odvodí ověřená tvrzení: známku prvního tahu, materiál podél varianty včetně „není to oběť“ / „na materiálu neztrácíš“ (u nedohrané výměny jen výhrada, žádný verdikt), techniky potvrzené variantou (vazba, napíchnutí, odtažný útok, vidlička), co tah kryl, zda tah odstraní hrozbu, proč nejde rošáda, vývin a stav pozice.
  3. Model odpoví tykáním, z pohledu hráče, ve 2–5 větách a jen z těchto faktů. Validátor v otevřeném režimu připustí vlastní slova, ale tahy, pole, čísla, známky, braní, útoky, „zabrání“ a srovnání stran ověří na desce a proti faktům. Ověří také, že strana, která podle textu bere nějakou figurou („soupeř bere dámou“), takovou figuru má, a že figura, která „se nemůže pohnout“, opravdu nemá legální tah. Odpověď na „je to oběť“ musí vysvětlit vazbu nebo vidličku z varianty, která o materiálu rozhoduje. Zamítnutou odpověď model dvakrát přepíše s důvody. Poslední záchrana je odpověď složená z ověřených faktů o dotazované variantě, nikdy holé „neumím“. Při výpadku modelu odpoví ze stejných faktů s poznámkou, ať se hráč za chvíli zeptá znovu; bez faktů navrhne konkrétní upřesnění. Varianta „Kdyby soupeř bral“ začíná v pozici otázky i s dotazovaným tahem, takže ji klient přehraje. Otázku mimo šachy trenér zdvořile odmítne.

  Dotazy běží na samostatném nasazení `AZURE_OPENAI_ASK_DEPLOYMENT` (jinak hlavní) s úsilím uvažování `AZURE_OPENAI_ASK_EFFORT` (výchozí `low`). Pro dotazy doporučujeme `gpt-6.2-sol`. Ve slepém A/B nad 28 otázkami začátečníka měl stejnou správnost jako `gpt-6.3-astra` a byl rychlejší a stabilnější: p50 5,3 s proti 8,1 s, při opakování 6 s proti 46 s. Model se mění jen konfigurací. Kontrakt `POST /api/games/{id}/coach/ask` (`ply`, `moves`, `question`) se nemění. Klient během čekání ukazuje „Trenér přemýšlí…“.
- **Srozumitelnost:** u dalších tahů v partii se uvádí skutečný předchozí tah, u odbočky první odlišný tah. Odbočka od partie říká, kdo by táhl jinak („Místo 1… d5 mohl černý odpovědět 1… c5 2. Jc3 e6“), a dostane vlastní variantu „Jiná možnost“ s tlačítkem Ukázat, pokud stejnou linii neukazuje jiná varianta. Varianty v textu se píší kompaktně jako v boxu: číslo jen před tahem bílého, „1… c5“ jen u prvního půltahu černého. Jsou-li tahy prakticky rovnocenné (rozbor dal zahranému tahu známku nejlepší), řekne to trenér jednou („1… Jf6 a 1… d5 jsou zhruba stejně dobré“) a výklad, odpověď i rozbor doporučují stejný tah. Při různorodé materiální nerovnováze se ukazuje přibližný čistý rozdíl v bodech (pěšec 1, jezdec a střelec 3, věž 5, dáma 9), nikoli hodnocení pozice; první zmínka v textu dodá „(1 bod ≈ 1 pěšec)“. Popis směru pohybu sám o sobě není důvodem. U jednoznačných otázek na legalitu, braní, šach a vynucenost je „ano/ne“ součástí ověřené úvodní věty. Totéž platí pro „zabrání / zastaví / dovolí / stihne“: rozhoduje legalita pozdějšího tahu po uvedené odpovědi („Ne, po 2… Jc6 může bílý pořád hrát 3. d5“) a odpověď nezačíná známkou ani druhou částí otázky. Legální braní se ověřuje pro konkrétní figuru; napadení pole samo nestačí.
- **Opakování a záloha:** zamítnutý komentář může model přepsat jednou, odpověď na otázku dvakrát. Následují celé ověřené věty, u otázky přímo k dotazu. V rozboru dostane neprošlá formulace jednu opravu a pak ověřenou šablonu. Při nedostupnosti modelu či překročení 45 s se šablona použije i pro zbytek dávek. `llm usage purpose=… model=… input_tokens=… output_tokens=…` rozlišuje `comment`, `ask`, jejich `-retry`, `review` a `review-retry` (formulace rozboru) a `explain` (vyžádaný tah). Výklad si ukládá souhrn v `llm` (volání, formulované a zamítnuté skupiny).
- **Angličtina (UI-10):** jazyk je v nastavení profilu (`language`: `cs` nebo `en`); nový i nepřihlášený hráč vidí češtinu. Fakta, varianty a známky na jazyku nezávisí. Pro otázky a komentáře převádí `english_facts` klíče, známky, důvody a tahy do angličtiny. Katalog pro rozbor vzniká rovnou ve zvoleném jazyce. Výklady i živé komentáře se ukládají odděleně podle jazyka. Anglické texty lekcí jsou v `data/lessons.en.json`; šachový obsah se bere vždy z `lessons.json`. Pro anglický účet klient přepne `lang` dokumentu a odkaz na `manifest-en.webmanifest`.
- Vyžádané výklady využívající model a dotazy počítá denní limit `LLM_DAILY_LIMIT` na hráče (výchozí 200). Živé komentáře model nevolají, a proto do limitu nespadají. Čtení uložených výsledků a automatické dávky do něj nespadají.

## 4. Toky dat

### 4.1 Přihlášení

```mermaid
sequenceDiagram
    participant K as Klient
    participant G as Google
    participant A as API
    participant D as Cosmos DB
    K->>A: GET /auth/login
    A-->>K: tlačítko Google Identity Services (redirect)
    K->>G: přihlášení přes Google
    G-->>K: formulář s credential a g_csrf_token
    K->>A: POST /auth/google/callback
    A->>A: ověří CSRF, ID token a povolenou adresu
    alt ověření úspěšné
        A->>D: najde nebo vytvoří hráče podle sub
        A-->>K: relační cookie a návrat na FRONTEND_ORIGIN
        K->>A: GET /api/me
        A-->>K: přihlášený hráč
    else neplatné údaje nebo nepovolená adresa
        A-->>K: odmítnutí bez relace
    end
```

1. Stránka `GET /auth/login` na původu API zobrazí tlačítko Google Identity Services (GIS) v režimu `redirect`, **bez Google client secretu** a bez výměny autorizačního kódu. Prohlížeč tak při návratu na stejný host může poslat i cookie `g_csrf_token`. Mezi povolenými JavaScript origins klienta OAuth musí být `https://api.sachy.tomasonline.net`. Přesné `login_uri` i povolené přesměrování je `https://api.sachy.tomasonline.net/auth/google/callback`.
2. Callback je formulářový `POST`, nikoli běžný zápis JSON. Server vyžaduje neprázdný `g_csrf_token` v cookie i v těle formuláře a ověří jejich shodu. Teprve poté [ověří ID token](https://developers.google.com/identity/gsi/web/guides/verify-google-id-token) z pole `credential`: podpis, `iss`, `aud` vůči `GOOGLE_CLIENT_ID`, `exp` a `email_verified`.
3. E-mail musí být v seznamu povolených. Při prvním přihlášení se hráč spáruje se svým `sub`. U adres, za které Google neručí (nejsou z Gmailu ani Google Workspace), návrh počítá s potvrzením prvního spárování vlastníkem aplikace.
4. Po úspěchu API nastaví relační cookie `HttpOnly`, `Secure`, `SameSite=Lax` a přesměruje na `FRONTEND_ORIGIN`. Web volá API přes `fetch` s `credentials: "include"`. CORS povolí pouze `FRONTEND_ORIGIN` s pověřeními. U běžných zápisů do API server kontroluje `Origin` a vyžaduje JSON. Tyto podmínky nenahrazují samostatnou ochranu callbacku GIS.
5. Po návratu klient ověří přihlášení přes `GET /api/me`. Odhlášení přes `POST /auth/logout` ukončí relaci TomChess.

### 4.2 Tah a hodiny

```mermaid
sequenceDiagram
    participant K as Klient
    participant A as API
    participant D as Cosmos DB
    participant B as Soupeř (Maia-3)
    K->>A: POST /api/games/{gameId}/moves
    A->>D: načte partii
    A->>A: ověří hráče, revizi, čas a legalitu
    A->>D: uloží tah, hodiny a revizi (If-Match)
    A-->>K: potvrzený stav po tahu hráče
    opt partie pokračuje a bot je na tahu
        K->>A: GET /api/games/{gameId}?after=revize&wait=3
        A->>B: pozice, historie a časový limit výpočtu
        B-->>A: tah
        A->>A: ověří tah a případné hodiny
        A->>D: uloží tah soupeře (If-Match)
        A-->>K: aktuální stav (při čekání nejdéle 3 s na bota)
    end
```

**Hodiny.** U hry bez času se neodečítá čas, nepřičítá přírůstek a nevyhodnocuje prohra na čas. Limit na výpočet tahu enginu platí i v tomto režimu. U časované partie server ukládá zbývající čas obou stran, stranu na tahu a okamžik `turnStartedAt`, kdy jí začaly běžet hodiny.

- Aktuální zůstatek strany na tahu: `zbývá − (teď − turnStartedAt)`.
- Hodiny počítá výhradně server: `spotřeba = čas přijetí tahu − turnStartedAt`. Čas přijetí zaznamená před čtením databáze. Souběžné pokusy o tentýž tah na stejné instanci sdílejí čas prvního přijetí. Čekání na databázi hráči čas neubere, ale výpadek sítě před doručením tahu hodiny nezastaví.
- Je-li spotřeba větší nebo rovna zbývajícímu času, partie skončila na čas. Jinak `zbývá = zbývá − spotřeba + přírůstek`, nastaví se nové `turnStartedAt` a hodiny se předají soupeři. Botovi se započítá přemýšlení, nikoliv dlouhá odstávka serveru.
- Vypršení času server vyhodnotí při dalším čtení nebo zápisu podle uložených časů. K vyhodnocení tedy není potřeba ani telefon, ani nepřetržitě běžící server. Remízu při nedostatku matovacího materiálu posoudí python-chess.

**Revize a idempotence.** Klient načte stav přes `GET /api/games/{gameId}`. V těle `POST /api/games/{gameId}/moves` pošle jedinečné `requestId`, očekávanou revizi `expectedRevision` a tah `uci`. Opakovaný požadavek dostane uložený výsledek, i když je už na tahu soupeř. Zastaralá revize vrátí aktuální stav. Dva souběžné tahy ke stejné revizi nemohou oba uspět.

**Výpadek přenosu.** Pokud do 2 s nedorazí celé potvrzení včetně těla, klient ukáže „Obnovuji spojení…“ a po 250 ms opakuje tentýž požadavek. Prodlevu postupně zdvojnásobí až na 10 s, limit samotného přenosu až na 15 s kvůli pomalému spojení. Dotaz na odpověď bota má na klientovi limit 6 s. Návrat online ukončí čekání mezi pokusy, odchod ze hry zruší další pokusy. V živém logu API jsou `move` (výsledek, počet pokusů o změnu, doba změny a celkem) a `bot_turn` (výsledek, doba enginu a celkem), bez identifikátorů a zápisu tahů.

**Obnova.** Pokud replika spadne po uložení tahu hráče, ale před tahem soupeře, další požadavek na partii zjistí chybějící tah a dopočítá ho. Opožděná odpověď enginu nesmí přepsat novější revizi ani ukončenou partii. Když engine selže, služba ohlásí chybu a hráči nepřipíše prohru.

### 4.3 Rozbor partie

```mermaid
flowchart TD
    E["Konec partie"] --> J["API: uložit výsledek<br/>a stav rozboru"]
    J --> Q["Storage Queue: analysis"]
    Q --> W["Event-driven ACA Job<br/>tomchess.worker"]
    W --> S1["Stockfish: rychlý průchod"]
    S1 --> S2["Hlubší výpočet<br/>u zlomů"]
    S2 --> M["Maia-3: tah člověka<br/>dané úrovně"]
    M --> F["Fakta: hodnocení, WDL,<br/>klasifikace, motivy, varianty"]
    F --> A["Uložit a zpřístupnit rozbor enginů"]
    A --> L["Katalog výkladů po dávkách<br/>GPT-6.2 Sol vybírá odkazy"]
    L --> V{"Platný odkaz pro tento tah?"}
    V -->|"ano"| S["Průběžně ukládat výklad<br/>do Cosmos DB"]
    V -->|"ne"| X["První ověřená možnost"]
    X --> S
    S --> P["Potvrdit zprávu<br/>ve frontě"]
```

1. Jakmile server vyhodnotí konec partie, automaticky zařadí rozbor do Azure Storage Queue `analysis`. Hráč nemusí otevřít přehrávač ani žádat o analýzu. Zpráva potřebuje odkaz na uloženou partii v příslušném oddílu a konečnou revizi, ne celý zápis nebo jména hráčů.
2. Zprávy ve frontě spustí [event-driven ACA Job](https://learn.microsoft.com/azure/container-apps/jobs). Škálovací pravidlo čte frontu přes spravovanou identitu. Úloha spustí `python -m tomchess.worker` ze stejného obrazu jako API, zpracuje čekající zprávy a po vyprázdnění fronty skončí. Souběh je omezený. Pro dokončení není nutná běžící replika API ani otevřená PWA.
3. Worker načte partii z Cosmos DB. Stockfish projde všechny pozice. Graf a klasifikace všech tahů jsou dostupné před dokončením výkladu. U velkých změn a nejasných pozic se výpočet prohloubí. Chybí-li zahraný tah mezi hlavními variantami, propočítá se samostatně. Maia-3 doplní pravděpodobný lidský tah, jehož důsledky opět vyhodnotí Stockfish.
4. Výběr tahů pro trenéra je nezávislý na třech `keyMoments` k procvičení. Z obou stran zahrne teoretické tahy, návnady a pasti, chyby a promarněné šance, významná silná rozhodnutí a vysvětlitelné nepřesnosti. Dávka obsahuje až deset půltahů, první také shrnutí. Model se použije nejvýše v prvních čtyřech dávkách, jen když je z čeho vybírat. Běžné a vynucené tahy i tahy čekající na výběr dostanou rovnou ověřený výklad bez dalšího volání.
5. Výsledky se ukládají do Cosmos DB. Zprávu worker odstraní až po trvalém zápisu výsledku. Klient načítá průběh a výsledek přes API. Pokud byl mezitím zavřený, dostane při návratu poslední uložený stav.

**Implementace (fáze 2).** Worker ukládá rozbor jako položku `analysis:{gameId}` s `version` (`ANALYSIS_VERSION`) a `gameRevision`. Po změně verze API při dalším čtení rozbor znovu zařadí. Stockfish počítá každou pozici s MultiPV 3 do hloubky `ANALYSIS_DEPTH` se stropem `ANALYSIS_MAX_TIME_S`; zahraný tah mimo hlavní varianty propočítá zvlášť (`root_moves`). Maia-3 na úrovni soupeře dodá tři nejčastější lidské tahy a pro nejčastější, pokud se liší od zahraného, i jeho variantu. Graf a klasifikace jsou hotové (`status: done`) dřív než výklad trenéra (`coach.status: pending` → `done`, `error` nebo `disabled`).

Výklad je samostatná položka `study:{gameId}:{gameRevision}:{analysisVersion}:{teachingVersion}:{lang}` v oddílu hráče. Worker a API se o přípravu dělí přes ETag a 120s rezervaci s identifikátorem vlastníka, obnovovanou po dávce. Klient při `missing` vyžádá jen otevřenou partii (`POST /coach/review`), při `pending` průběžně načítá hotové texty. Po přerušení a vypršení rezervace lze přípravu zopakovat, již uložené texty se přeskočí. Změna jazyka nebo verze výkladu nevyžaduje přepočet enginu ani hromadný přepis historie. Samotné přehrávání nevolá model.

Karta tahu `i` (číslováno od nuly) patří k pozici **po tahu** `positions[i+1]`. Stejnou pozici ukazuje deska, pruh a kurzor grafu. Jen opakovaný pokus a alternativy začínají před tahem, vyvrácení po něm. U desky klient spočítá rozdíl materiálu z aktuální FEN (1/3/3/5/9) a Vyhlídky z EP pro barvu hráče (pro černého `1 − EP bílého`). Otočení desky nemění pohled hráče. Mimo hlavní linii čeká na výpočet přesné odbočky, místo starého procenta ukáže pomlčku. Při konci na čas nebo vzdáním odlišuje hodnocení poslední pozice od výsledku.

Klasifikace vychází ze ztráty očekávaných bodů z pohledu táhnoucího. EP se od verze rozboru 4 počítá z hodnocení Stockfishe křivkou Lichess `1 / (1 + exp(−0,00368208 · cp))`, stejně v klientovi pro graf a ukazatel. Samotný podíl výher z WDL se jako Vyhlídky nezobrazuje.

| Třída | Podmínka |
|---|---|
| Vynucený | Jediný legální tah |
| Odvratitelný mat | Nejméně chyba, když po tahu soupeř matuje do dvou tahů a Stockfish u jiné možnosti takový vynucený mat nevidí. Platí i v už prohrané pozici, při opakovaném pokusu a při čtení uložených variant. |
| Teorie | Pozice z databáze zahájení, nejdéle do 40. půltahu |
| Hrubá chyba / chyba / nepřesnost | Ztráta ≥ 0,15 / 0,10 / 0,05 |
| Promarněná šance | Ztráta ≥ 0,10, po tahu stále EP ≥ 0,35 a soupeř předtím chyboval (EP ≥ 0,6) nebo šlo o mat |
| Brilantní | Ztráta ≤ 0,02, před tahem EP < 0,97 a po něm EP ≥ 0,45. První odpověď enginu musí vzít právě přesunutou figuru. Ani okamžité dobrání nesmí vyrovnat ztrátu aspoň 2 bodů materiálu a oběť se nesmí vrátit do 4 půltahů včetně dokončení výměny. |
| Skvělý | Jediný dobrý tah: druhá varianta horší aspoň o 0,15, nejde o prosté dobrání |
| Nejlepší / výborný / dobrý | Ztráta ≤ 0,005 / ≤ 0,02 / jinak |
| Šlo víc (`more`) | Tah stále vyhrává, ale vzdal nebo prodloužil ověřený mat nejvýš do tří tahů. Nikdy není „nejlepší“. |

Důvody (`reasons`) jsou kódy pro rozhraní a trenéra, např. `hanging_piece`, `allowed_fork`, `missed_mate`, `missed_material`. Přesnost tahu i partie počítá vzorec Lichess. Klíčové momenty jsou nejhorší chyby, promarněné šance a nejlepší tahy hráče.

**Rozhraní rozboru (fáze 2).** Všechna volání vyžadují dokončenou partii a odmítnou se (`409 rated_game_in_progress`), dokud hráč hraje jinou ostrou partii.

| Endpoint | Účel |
|---|---|
| `GET /api/games/{id}/analysis` | Stav a výsledek rozboru |
| `POST /api/games/{id}/evaluate` | Živé hodnocení odbočky `{ply, moves}` |
| `POST /api/games/{id}/try` | „Procvičit tah“: posouzení náhradního tahu `{ply, uci}` |
| `POST /api/games/{id}/hint` | Nápověda při volbě „Procvičit tah“ `{ply, level}` (VYU-7) |
| `GET /api/games/{id}/analysis` → `branchOpponent` | Soupeř alternativní hry: bot partie, u importu Maia nejbližší ratingu soupeře |
| `POST /api/games/{id}/branch/reply` | Tah soupeře v alternativní hře `{ply, moves}` → `{uci, san, fen, gameOver}`; nic neukládá |
| `POST /api/games/{id}/branch/comment` | Známka a krátký komentář tahu alternativní hry `{ply, moves, at, comments, confirm}` |
| `POST /api/games/{id}/coach/explain` | Čtení výkladu `{ply}` pro starší klienty, bez volání modelu |
| `POST /api/games/{id}/coach/ask` | Volný dotaz `{ply, moves, question}`; zmíněný tah server nejprve ověří a propočítá, otázku v běžných slovech převede na varianty a spočítá je Stockfishem |
| `POST /api/games/{id}/coach/review` | Spustí nebo obnoví přípravu výkladu na pozadí a vrátí aktuální stav |

**Návrh obnovy:** zápis do Cosmos DB a odeslání zprávy nejsou jedna transakce. Konečný výsledek proto uložit se stavem čekajícího rozboru a při selhání odeslání umožnit jeho opětovné zařazení. Pro opakované doručení použít klíč odvozený z partie, konečné revize, verzí enginů, modelu a zadání. Po pádu pokračovat od uloženého kroku. Opakování nesmí zdvojit položky profilu ani odměny.

### 4.4 Práce s konkrétní pozicí

Tyto interakce vyřizuje API na vyžádání, ne automatická fronta celé partie. Server ověří přístup, režim hry a výchozí pozici. **U rozehrané ostré partie odmítne hodnocení i rady**, nestačí skrýt ovládání v klientovi.

- **Alternativní hra:** tah odlišný od partie založí v klientovi odbočku `{ply, moves}`. Na tahu soupeře klient zavolá `branch/reply`. Server přehraje odbočku, ověří ji a odpoví stejným botem a úrovní jako v partii, u importu Maiou nejbližší ratingu soupeře. Pravidla i Maia dostanou celou historii od začátku. Nic se neukládá: originální zápis, výsledek, hodiny, rating, profil i rozbor zůstanou beze změny. Poslední alternativní hru si drží jen klient v `localStorage`. Opožděná odpověď ke starší odbočce se zahodí. Při probouzení serveru nebo krátkém výpadku klient dvakrát zopakuje dotaz a pak nabídne *Zkusit znovu*.
- **Hra za obě strany:** po vypnutí *Soupeř odpovídá* klient pro každou pozici volá `evaluate` a ukáže živé hodnocení a nejlepší pokračování. Výsledek patří ke konkrétní pozici; opožděná odpověď nesmí přepsat novější hodnocení.
- **Konec odbočky:** automatická remíza při pátém opakování nebo po 75 tazích bez tahu pěšcem či braní ukončí hru stejně jako mat nebo pat. Klient zohlední i výsledek `gameOver` ze serveru, který zná historii před výchozí pozicí. Odbočka smí mít nejvýše 1 000 půltahů včetně odpovědí bota. Na této hranici lze stále procházet tahy, číst známky, ptát se a vzít tah zpět.
- **Komentáře v alternativní hře:** `branch/comment` používá stejnou rychlou známku a text jako živý komentář v tréninku (`coach/live.py`). Předchozí komentáře posílá klient, protože odbočka na serveru neexistuje. Nečerpá `LLM_DAILY_LIMIT`.
- **Trenér:** výklad tahu, volný dotaz (nejvýše 400 znaků) i volitelný komentář po tahu v tréninku se vztahují k přesné pozici. U dotazu na jiný tah API nejprve ověří legalitu a získá propočet enginu. Dotaz zůstává u odeslané pozice. Pro přehrání rady klient hledá její výchozí FEN v odpovědi `{ply, moves}`, včetně dřívějších pozic odbočky a tahů upřesněných v dotazu. Doporučený vlastní tah ukáže šipkou před provedením, soupeřův rovnou přehraje. Šipky přehrávače pouze procházejí variantu, tah na desce zahájí hru. Zpět lze přejít i pomocí Escape. Po vypnutí živých komentářů hráč dál vidí známku tahu, ale trenér už během hry nic neříká.

**Implementace živých komentářů (fáze 3a).** Klient po přijetí hráčova tahu v tréninkové partii zavolá `POST /api/games/{id}/coach/comment {ply}`. Tah ani hodiny na komentář nečekají; klient zahodí odpověď, která patří ke starší pozici. Server odmítne volání mimo tréninkovou partii (`409 not_training`), u skončené partie (`409 game_not_active`) a u tahu bota (`422 invalid_ply`). Živý komentář model nevolá, a proto se nepočítá do `LLM_DAILY_LIMIT` a funguje i bez nastaveného modelu (kód `tomchess/coach/live.py`).

- **Známka do zhruba sekundy:** Stockfish rychle propočítá pozici před tahem (MultiPV 3, asi 0,45 s) a po něm (MultiPV 2, asi 0,35 s). Zahraný tah mimo varianty propočítá zvlášť. Z toho vznikne malý rozbor a známku určí stejná funkce `classify_move` jako v rozboru. Platí tedy stejná pravidla pro teorii (`book`), vynucené tahy, `miss` i `more` (vyhrávající tah, který minul ověřený krátký mat). Pro `miss` se ztráta soupeřova předchozího tahu bere z uloženého propočtu minulého komentáře.
- **Tři stavy rychlé známky:** konečná (vynucený tah nebo konec partie); předběžná se slovem a štítkem „předběžně“, jen když je znaménko jisté (teorie, první volba enginu s náskokem aspoň 0,02 před druhou variantou, tah, který dál matuje, nebo jasná chyba se ztrátou aspoň 0,115), vždy z propočtu hloubky aspoň 10; jinak čekající: neutrální „…“ s popiskem „Hodnotím…“, bez barvy a bez textu. `tentative` zůstává jako alias čekajícího stavu.
- **Jedna sdílená hodnota s rozborem:** nekonečná známka nese `final: false` a klient zavolá znovu s `{ply, confirm: true}`. Server propočítá pozici před tahem i po něm stejně jako worker rozboru (`ANALYSIS_DEPTH`, `ANALYSIS_MAX_TIME_S`, MultiPV 3) a celé výsledky uloží k tahu v `comments:{gameId}` jako `deep: {depth, maxTime, multipv, positions: {"<půltah>|<FEN>": {eval, lines}}}`. Pozice má jedinou hodnotu: první uložená vyhrává a další potvrzení ji znovu použije. Worker u tréninkové partie tyto hodnoty načte a `evaluate_positions(..., known=…)` je převezme místo vlastního propočtu, pokud sedí půltah, FEN, hloubka, čas i MultiPV. Hodnoty uložené během analýzy převezme dodatečně. Potvrzená živá známka a známka v rozboru tak vznikají ze stejných dat stejnou funkcí `classify_move` a nemůžou se lišit (vícevláknový Stockfish s hash tabulkou dva stejné výsledky nezaručí). Po konci partie server potvrzení odmítne; tah, jehož potvrzení nestihlo doběhnout, worker propočítá sám. Když potvrzení selže, odpověď nese `final: false, unconfirmed: true`, klient nechá odhad jako předběžný a jednou to zkusí znovu. Log `live grade confirmed` počítá potvrzení, která známku změnila nebo převrátila její znaménko (cíl 0).
- **Text jen ve významných chvílích:** nejvýš dvě věty, vždy ověřené (bod karty tahu z `teaching.card`, bez návyku). Vždy promluví u hrubé chyby, chyby, `miss`, `more` nebo minutého matu do tří tahů, u přehlédnuté figury zdarma a u dovoleného matu. Lehký komentář (nepřesnost s konkrétním mechanismem nebo upřímná pochvala za `great` a `brilliant`) zazní nejvýš jednou za tři vlastní tahy. Stejné téma se hned neopakuje. Bezprostřední mat a velká ztráta materiálu promluví vždy. Jinak přijde jen známka s prázdným textem.
- **Otázka, nápověda, řešení:** minutou šanci (mat do tří, materiál zdarma) ani taktiku, kterou tah soupeři dovolil, server neprozradí hned. Vrátí `prompt` s otázkou, nápovědou (kterou figurou začít nebo na kterou figuru se podívat) a řešením (`text`, `moves`, `san`, `fen`), které klient odkryje až na kliknutí. Řešení se popíše slovy („Dáma vezme pěšce na f7 a je to mat.“) a notace je pod ním jen navíc. Uvádí se jako „například“, protože rychlý a hloubkový propočet se mohou lišit. Každou figuru, pole a stranu, kterou otázka, nápověda nebo řešení jmenuje, kód před odesláním ověří na desce, ke které úloha patří (`names_fit`), figury popisuje podle pole na téhle desce, ne podle konce varianty. Když kontrola neprojde, použije se obecná nápověda, nebo jen notace. Bot mezitím obvykle odtáhne, proto otázka i nápověda říkají, ke které pozici patří („před tvým tahem“, „po tvém tahu“). Karta umí tuto pozici dočasně ukázat na desce. Nápověda označí jmenovaná pole kroužkem, řešení ukáže šipku. Stavový řádek se v náhledu řídí ukázanou pozicí jedním krátkým řádkem („Po tvém tahu · šach, hraje černý“, „Pozice před tvým tahem“) včetně šachu a jedním klikem se vrátí do hry. Tlačítka otázky (Nápověda, Ukázat řešení, Ukázat pozici / Zpět do hry) jsou v patičce karty mimo posuvnou část, takže nikdy nezmizí. Na širokém displeji při otevřené otázce ustoupí zápis partie a karta dostane celou výšku sloupce. Na telefonu (od výšky 700 px) zůstane při otevřené nápovědě, řešení nebo ukázané pozici nahoře přilepená jen deska se stavovým řádkem. Pruhy hráčů odjedou se stránkou. Karta po otevření dojede pod přilepený blok tak, aby byla vidět známka i tlačítka, a když se celá nevejde, má přednost právě otevřený box. Když se deska odlepí (návrat do hry nebo další tah), stránka se posune zpět tak, aby byla celá deska znovu vidět (`restoreBoardView`). Když soupeř levnější figurou vzal krytou figuru, řešení to řekne konkrétně („Pěšec z d7 vzal dámu. Střelec ji sice kryl, ale po dobrání bys dostal za dámu jen pěšce.“). Minutý mat, který zároveň stojí figuru, zmíní i ztracenou figuru.
- **Vypnuté komentáře:** odpověď dál nese známku a `tentative`, ale prázdný text a žádný `prompt`.
- **Mezipaměť:** položka `comments:{gameId}` (TTL 14 dní) drží výsledek pro každý půltah spolu s tahem, pozicí, jazykem a stavem komentářů. Po vrácení tahu a jiném tahu se tak výsledek nepoužije. Ukládá také propočet pozice po tahu (`afterEval`, `afterLines`), potvrzené propočty pro rozbor (`deep`) a druh a téma řeči (`kind`, `theme`), aby omezení četnosti platilo i po obnovení stránky.

### 4.5 Import partií

1. Hráč v aplikaci zadá své uživatelské jméno. Uloží se jen k jeho profilu.
2. API stáhne veřejné partie. Chess.com [Published-Data API](https://www.chess.com/news/view/published-data-api) je jen pro čtení a člení partie po měsících. Pro Lichess se použije [export partií uživatele](https://lichess.org/api).
3. Partie se deduplikují podle identifikátoru ve zdroji, zkontroluje se varianta, barva, tempo a dostupnost času. Importy se do `analysis` mají přidávat po omezených dávkách, aby nezahltily frontu čerstvě dohraných partií.
4. Pokud se API uspí během importu, po probuzení jej obnoví z uloženého průběhu. Již zařazené rozbory zpracuje ACA Job nezávisle na API.

**Implementace (fáze 3a).** Zatím jen chess.com, synchronně v jednom požadavku (nejvýš 300 nových partií, jinak `422 import_too_large`). Jméno se bere z požadavku nebo z nastavení `chesscomUsername`. Klient posílá `User-Agent` s odkazem na repozitář, žádá měsíční archivy postupně a odpovědi drží 10 minut v paměti.

| Endpoint | Účel |
|---|---|
| `POST /api/imports/preview` | `{source, username?, months}`: počet partií, nových partií, tempa a přeskočené (varianty, denní partie) |
| `POST /api/imports` | `{source, username?, months, timeClasses, analyse}`: uloží nové partie a nejnovějších `analyse` (0–50, výchozí 20) zařadí do rozboru |
| `GET /api/imports` | Stav posledního importu |
| `POST /api/games/{id}/analyse` | Dodatečně zařadí rozbor importované partie nebo rozboru, který selhal |

Partie se ukládá jako `game:cc-{uuid}` s `mode: imported`, odkazem na zdroj a časy z `%clk`. Deduplikaci zajišťuje identifikátor ze zdroje a seznam `ids` v položce `import:chesscom`, která drží i poslední rating hráče na chess.com podle tempa. Při rozboru importované partie Maia předpovídá lidské tahy na úrovni hráčova chess.com ratingu (400–1800). Importované partie nemění rating TomChess.

### 4.6 Profil a rating

**Rating TomChess (PROF-5).** Glicko-2 zvlášť pro každé tempo (bullet, blitz, rapid, classical podle odhadu délky `základ + 40 × přídavek`, bez času `untimed`). Start 600 ± 300, τ = 0,5, každá partie je samostatné období. Síla soupeře je `provisionalRating` stupně z `opponents.json` s RD 80. Je to vlastní škála TomChess: Maia 800 = 600 (startovní rating) a ostatní stupně se od ní liší o rozdíl Elo ze společného fitu obou turnajů botů v kalibraci (4 220 partií, `spikes/engine-calibration/ladder_v2_fit.py`). Kotva Maia 800 = 600 se při změně žebříčku nemění, a proto se dříve započtené partie nepřepočítávají. Partie nese kopii stupně z doby hry a nastavení, která v žebříčku zůstala, mají novou hodnotu v rozmezí nejistoty té staré (Maia 400: 277 → 265, Maia 1500: 752 → 768). Nejde o převod na rating chess.com. Počítají se jen dohrané ostré partie ze základní pozice, ne trénink, pokračování odjinud, zrušené ani importované partie. Zápis je idempotentní (seznam započtených partií v položce `rating`). Odhad je předběžný, dokud RD > 110 nebo hráč nemá aspoň 5 partií.

**Slabiny (PROF-4, PROF-6).** Worker po rozboru uloží položku `gamestat:{gameId}`: pro každý hráčův tah fázi partie, třídu, ztrátu, důvody, reálné šance a časovou tíseň (méně než max(20 s, 10 % základu) před tahem). Šance jsou to, co přinášel nejlepší tah: mat nejvýš na 3, zisk aspoň 2 pěšců materiálu (ne prosté dobrání) a případně vidlička. Položka nese i `tips`, tedy témata poučení ukázaných v rozboru. `GET /api/profile` z nich počítá podíly chyb vždy mezi skutečnými příležitostmi: přehlédnutý zisk či mat jako chyby mezi šancemi, dovolené motivy mezi tahy. Pod minimem vzorku (30 tahů, 5 šancí, 15 tahů v tísni) vrací `enough: false` a rozhraní ukáže „zatím málo příkladů“. Teorie a vynucené tahy se nepočítají. Chybějící statistiky z dřívějších rozborů API doplní při čtení profilu (nejvýš 30 najednou).

| Položka | Obsah |
|---|---|
| `rating` | Stav Glicko-2 po tempech, historie (100 bodů) a započtené partie |
| `gamestat:{gameId}` | Souhrn tahů jedné rozebrané partie pro profil |
| `import:chesscom` | Jméno, čas posledního importu, deduplikace, poslední chess.com rating |
| `comments:{gameId}` | Živé komentáře tréninkové partie (TTL 14 dní) |

### 4.7 Trénink a gamifikace

**Opakování vlastních chyb (VYU-1).** Worker po rozboru vytvoří položku `drill:{gameId}:{ply}` pro nejvýš tři nejhorší hráčovy chyby, hrubé chyby nebo promarněné šance v partii (bez vynucených tahů). Karta nese pozici, zahraný tah, motivy a hodnocení s variantami enginu z rozboru. Poprvé je na řadě den po partii, po úspěchu za 3, 7 a 14 dní, potom je zvládnutá. Neúspěch vrátí kartu na začátek (znovu za den). Pokus se hodnotí stejně jako „Procvičit tah“ v rozboru (`analysis/grade.py`): úspěch je tah se ztrátou menší než nepřesnost; tah mimo uložené varianty Stockfish dopočítá. Pokus o kartu, která ještě není na řadě, je jen procvičení a nemění plán ani body. Karty ze starších rozborů API doplní při otevření tréninku (nejvýš 20 partií najednou).

**Úlohy (VYU-2, PROF-3).** První tah úlohy hraje soupeř, hráč pak hledá pokračování. Server ověří každý tah proti řešení; jiný tah uzná, jen když hned matuje. První chyba úlohu ukončí a ukáže řešení. Rating a téma se ukážou až po konci. Rating úloh je samostatný Glicko-2 (start 800 ± 350, soupeřem je rating a RD úlohy). Mění ho a body dává jen první pokus o dosud neviděnou úlohu, takže opakování stejné odpovědi nic nepřinese (GAM-6). Neviděné úlohy se vybírají kolem ratingu hráče s rozšiřováním okna.

**Denní trénink (VYU-6, GAM-2, GAM-4).** Při prvním otevření dne (podle času Europe/Prague) vznikne plán: nejdřív až 5 karet na řadě (napřed karty s dnešním motivem, pak nejdéle čekající), potom 5 neviděných úloh na motiv dne a navíc volitelná pozice dne (viz níže). Motiv dne určí slabiny z profilu: chyby z partií za posledních 30 dní váží dvakrát víc než za 30 dní předtím, starší motivy jen málo, a motiv, jehož úlohy hráč opakovaně nevyřeší napoprvé (úspěšnost pod 60 % z aspoň 5 pokusů), je slabinou i bez chyby v partii. Druhá slabina, která je aspoň z poloviny tak silná, se s první střídá po dnech. Položka je hotová po pokusu bez ohledu na výsledek. Dokončení plánu přidá XP a prodlouží sérii; vynechaný den vynuluje jen aktuální sérii, ne nejlepší sérii ani další pokrok. Důkazem zlepšení motivu je úspěšnost prvního pokusu u neviděných úloh: posledních 20 proti 20 předchozím, od 5 pokusů.

**Nápověda (VYU-7).** Opakování chyb, úlohy, úlohy v lekcích a *Procvičit tah* v rozboru mají tlačítko *Nápověda*. První nápověda pojmenuje jen myšlenku (např. „Soupeřova dáma nestojí úplně bezpečně“), druhá i figuru a její pole, které deska zakroužkuje („Zamysli se nad svou věží na a1 – dokázala by ohrozit soupeřovu dámu?“), třetí krok ukáže řešení. `training/hints.py` odvodí motiv z prvního tahu ověřeného řešení (uložená varianta enginu, řešení úlohy) na šachovnici: mat, vynucený mat v linii, proměna, obrana proti hrozbě matu, výhodné braní, vidlička, útok na dámu, záchrana napadené figury, vazba na krále, odtažný šach, šach, zisk materiálu později v linii, braní, napadení nekryté nebo cennější figury, odvrácení šachu, klidný tah. Útok i vidlička se počítají jen tam, kam figura smí táhnout (vázaná figura šach dá, ale mimo linii vazby nic nebere); rošádu počítá s věží (šach dává věž), ale ukazuje na krále na výchozím poli, protože rošáda je tah králem; rošáda bez šachu nebo matu radí bezpečí krále. Výsledek „s nápovědou“ platí jen pro první pokus, opakování úlohy se tak neoznačuje. Text je šablona česky i anglicky, bez jazykového modelu. Úspěch s nápovědou se počítá zvlášť: úloha po nápovědě nemění rating v žádném směru a nepočítá se jako úspěch prvního pokusu (úspěch dá méně XP, chybný tah nebo vzdání se počítá jako neúspěch), karta chyby zůstane na svém kroku a vrátí se za stejný interval (méně XP), oprava v rozboru dá méně XP. Nápovědy se pamatují v `progress.hints` pro jednu úlohu, jedno opakování karty a jeden tah rozboru. Řešení na požádání úlohu ukončí jako nevyřešenou a kartu vrátí na začátek. Klient drží pro jednu pozici jen jeden rozpracovaný požadavek (tah, nebo řešení) a pozdní odpověď nápovědy patří k tahu, pro který byla vyžádána.

**Vysvětlení opravy (VYU-8).** Po verdiktu (pokus i *Ukázat řešení*) si klient zvlášť vyžádá `POST /api/drills/{id}/explain`, takže engine ani jazykový model verdikt nezdrží; do té doby ukazuje varianty z verdiktu. `training/explain.py` porovná ze stejné pozice nejlepší tah, pokus a tah z partie (pozice dne místo nich použije lákavý tah, role `tempting`); stejné tahy sloučí do jedné větve. Každou větev zkrátí podle výukové hodnoty: varianta končí na prvním klidném půltahu (bez šachu, rozběhnuté výměny, výhodného braní i jeho hrozby), který už má materiál, na kterém se známá varianta ustálí. Dočasná ztráta i její návrat jsou tedy vidět, další vyrovnaná výměna už ne; nejméně 2 půltahy, bez změny materiálu 4, mat do konce, nejvýš 16. Když známá varianta končí šachy, ale materiál se v ní od klidného půltahu už aspoň 4 půltahy nemění, končí na tom půltahu. Když by ustálený řez vyšel delší než 10 půltahů, končí varianta hned po tahu, kterým hráč získal materiál, který už do konce známé varianty nevrátí (další zisky jsou jen navíc). Pozdní pointa se ale neuřízne: když se materiál začne měnit do 10. půltahu, nebo se v delší variantě vrátí materiál ztracený do 10. půltahu, varianta jde až k ustálení (nejvýš 16 půltahů, včetně nutné odpovědi). Naopak když je pointa vidět už do 10. půltahu a dál se materiál mění jen stejným směrem, varianta skončí na posledním klidném půltahu do 10. Varianta, která se neustálí ani po prodloužení, se ukáže jen do posledního klidného půltahu do 8 (výjimečně 10) půltahů (důvod `open`) a text pak místo konečného materiálu řekne hodnocení počítače. U tahu, který podle počítače vede k horší pozici, končí varianta na prvním klidném půltahu po odpovědi soupeře, pokud do něj hráč nic neztratil a materiál získává až později: to, co soupeř potom dá, mu kupuje hru a pointou to není (ztráta, i dočasná, se nikdy neskryje). Když uložená varianta skončí neustálená (nebo před ohlášeným matem, případně ustálená se ztrátou materiálu, kterou hodnocení počítače převyšuje aspoň o pěšce – vrátí se tedy nejspíš později), Stockfish ji ve stejné větvi prodlouží: nejvýš 2 kola, hloubka 14, 0,6 s na kolo, 1,5 s na větev a 3,5 s na celé porovnání. Z ověřených faktů (materiál na začátku, na konci a nejníž, ztráta, která se vrátí – „jen na chvíli“ jen když se vrátí stejný materiál, u větve, která výhodu ztratí, se dočasný pokles nepopisuje, jinak oběť, která se vyplatí, případně s odlákaným strážcem –, proměna pěšce, holí králové nebo pat na konci, hodnocení počítače po tahu v kategoriích pro začátečníky z očekávaného výsledku nebo matu – mat pro tebe, vyhraná, lepší, zhruba vyrovnaná, horší, prohraná pozice, mat proti tobě –, soupeřova odpověď a co napadá, motiv nejlepšího tahu z `training/hints.py`, kompenzace, správný nápad ve špatném pořadí – pokus je pozdějším tahem hráče v nejlepší variantě; text pak porovná skutečné odpovědi obou variant: pole, kam napadená figura ustoupí a které v pokusu soupeř obsadí nebo zablokuje, a figuru, kterou soupeřova odpověď v pokusu kryje –, blízké alternativy do 3 % očekávaného výsledku) složí kód krátký text v jazyce účtu: nadpis, text ke každé větvi a radu na příště. Když tah získá materiál, ale hodnocení klesne do horší kategorie (výhra se ztratí, propásne mat), text to řekne („Pěšce sice získáš, ale výhra se ztratí…“); rada vychází z tohoto rozdílu (propásnutý mat, chamtivost – jen když pokus bere materiál hned prvním tahem –, závod pěšců – i když nejlepší tah jen posune volného pěšce –, oběť a odlákání, dvojí útok, pořadí tahů), obecná až nakonec. Jazykový model (rychlá úroveň, nejvýš 10 s, z denního limitu kouče) smí text jen přeformulovat; co neprojde kontrolou `coach/formulate.py` nebo ztratí, o čí tah jde (tah z partie, lákavý tah), zůstane v původním znění. Linii pokusu a tahu z partie dopočítá Stockfish jednou a spolu s hotovým textem pro jazyk a pokus je uloží na kartu (`teach`, nejvýš 8 linií a 6 textů). XP, plán ani nápovědy vysvětlení nemění. Verdikt pokusu i řešení ukazuje varianty zkrácené stejným pravidlem, jen bez prodloužení; *Procvičit tah* v rozboru a ostatní režimy dál končí po 8 půltazích.

**Pozice dne (VYU-9).** Nahrazuje dřívější denní úlohu (pole `dailyPuzzle`, `dailyPuzzleDone`, XP `dailyPuzzle:{den}` a režim `daily` zůstávají). `training/potd.py` vybírá z banky úloh: dny se slabinou (motivy slabiny dne) se střídají s dny pestrosti, které rotují kategorie oběť, otrávená figura (lákavý tah je braní, které Stockfish vyvrátí), obrana, tichý tah, dvojí úder, odlákání a koncovka; kategorie bez kandidátů se přeskočí. Cílová obtížnost je rating úloh + posun (začíná na +50, úspěch bez nápovědy ho zvedne, nápověda nechá, neúspěch nebo řešení sníží; rozsah 0 až +250 a rozsah banky). Při založení plánu se hned vybere levná náhradní úloha (téma a rating) a na pozadí (jedna úloha na hráče najednou) se ohodnotí asi 10 kandidátů s řešením aspoň o dvou vlastních tazích: Maia na úrovni hráče dá pravděpodobnost lákavého tahu a řešení, Stockfish ověří, že první tah řešení je nejlepší nebo v malém rozdílu (jinak kandidát vypadne), a změří rozdíl očekávaného výsledku mezi řešením a lákavým tahem. Vyhrává největší poučný rozdíl mezi lákavým a správným tahem; důvod výběru (kategorie, lákavý tah, pravděpodobnosti, rozdíl) a linie Stockfishe se uloží do `daily.position`. `GET /api/training/position` počká na přípravu nejvýš pár sekund, jinak vydá náhradní úlohu; po otevření se pozice už nezmění. Zadání (`prompt`) popíše jen tah soupeře (braní, šach, napadení, jinak tah figurou) a neutrální výzvu, téma ani řešení nezmíní. Po pokusu `POST /api/training/position/explain` předá `training/explain.py` ověřenou linii řešení, lákavý tah (role `tempting`) a hráčův chybný první tah; text s přeformulováním jazykovým modelem (denní limit kouče) se uloží pro jazyk a pokus. Kategorie se ukáže jen s oporou v tématech úlohy (otrávená figura jen s ověřeným důvodem výběru); napadení v zadání respektuje vazbu jako nápovědy. Chybný tah po správném začátku se uloží spolu se správnými tahy před ním (`prefix`); lekce pak porovná nejlepší tah a pokus z pozice chyby (nejlepší větev pokryje celý zbytek řešení, takže přehrávaná deska zůstane, kde byla) a lákavý tah ponechá ze začátku. Bez enginů se pozice vybere jen podle témat; lekce pak ukáže řešení z databáze bez hodnocení a neuloží se, kouč vrátí 503 a nic si nevymýšlí. Plán dne z verze 0.5 (jen `dailyPuzzle`) se při čtení jednou převede na pozici dne se stejnou úlohou, stavem a body; neznámý výsledek si nedomýšlí. *Zkusit jinak* (`/reply`) odpovídá nejdřív ověřenými tahy Stockfishe, jinak botem Maia podle ratingu; *Zeptat se trenéra* (`/ask`) použije kouče nad dočasnou partií z výchozí pozice. Nic z toho se neukládá do partií, ratingu ani statistik; během ostré partie vracejí 409.

**Závod (GAM-4).** `rush:{id}` (TTL 2 dny) na 3 nebo 5 minut. Konec určují serverové `endsAt` (+2 s tolerance) a tři chyby; úlohy začínají kolem 500 a s každým vyřešením přitvrdí o 50. Závod nemění rating úloh, ale jeho úlohy si označí jako viděné, takže pozdější pokus o ně už rating ani body za první pokus nepřinese. Body: 2 XP za vyřešenou úlohu, nejvýš 30.

**XP, úrovně a odznaky (GAM-1, GAM-3, GAM-6).** Každé ocenění má identifikátor události (`game:{id}`, `review:{id}`, `fix:{id}:{ply}`, `drill:{id}:{termín}`, `puzzle:{id}`, `daily:{den}`, `dailyPuzzle:{den}`, `rush:{id}`) a započítá se jen jednou. Úroveň L vyžaduje 50 · L · (L − 1) XP.

| Událost | XP |
|---|---|
| Dohraná ostrá / tréninková partie | 10 / 5, výhra +5 |
| Otevřený rozbor (i prohrané partie) | 15 |
| Samostatná oprava vlastní chyby v rozboru | 10 |
| Karta vlastní chyby vyřešená v termínu | 10 |
| Úloha vyřešená / nevyřešená na první pokus | 8 / 2 |
| Dokončený denní trénink / pozice dne | 25 / 10 |

Odznaky: první rozbor, první úloha, první mat, 10 opravených karet, 50 úloh, sedmidenní série, 10 denních tréninků, 10 úloh v závodě. Veřejný žebříček neexistuje.

| Endpoint | Účel |
|---|---|
| `GET /api/training` | Denní plán, karty na řadě, rating úloh, motivy, XP, série a rekordy závodu |
| `GET /api/progress` | XP, úroveň, série a odznaky |
| `GET /api/drills/{id}`, `POST /api/drills/{id}/attempt` | Karta vlastní chyby a pokus `{uci}` |
| `GET /api/puzzles/next?motif=`, `GET /api/puzzles/{id}?mode=` | Další neviděná úloha (volitelně na motiv) a úloha podle id |
| `POST /api/puzzles/{id}/move` | Tah `{moves, uci, mode, rushId?}`; `moves` jsou dosud zahrané tahy řešení po úvodním tahu soupeře |
| `POST /api/drills/{id}/hint`, `POST /api/drills/{id}/reveal` | Nápověda `{level}` a řešení karty (VYU-7) |
| `POST /api/drills/{id}/explain` | Vysvětlení `{uci?}` (pokus; bez něj po řešení) s variantami zkrácenými podle výukové hodnoty (VYU-8); před pokusem o kartu na řadě 409 |
| `POST /api/puzzles/{id}/hint`, `POST /api/puzzles/{id}/reveal` | Nápověda `{moves, level, mode}` a řešení od aktuálního tahu; v závodě ne |
| `GET /api/training/position` | Pozice dne: úloha (režim `daily`), zadání `{lead, ask}`, po pokusu výsledek, chybný tah, správné tahy před ním (`prefix`) a téma (VYU-9) |
| `POST /api/training/position/explain`, `/reply`, `/ask` | Lekce po pokusu (před ním 409), odpověď soupeře `{moves}` a otázka kouči `{moves, question}`; nic se neukládá |
| `POST /api/rush`, `GET /api/rush/{id}` | Start závodu `{minutes}` a jeho stav; běžící závod vrací i aktuální úlohu, takže obnovená stránka pokračuje ve stejném běhu (id si karta drží v sessionStorage) |

| Položka | Obsah |
|---|---|
| `progress` | XP, započtené události, počítadla, odznaky, série, rating úloh, viděné úlohy, pokusy po motivech, denní plán, rekordy závodu |
| `drill:{gameId}:{ply}` | Karta vlastní chyby, její termín a uložené vysvětlení (`teach`) |
| `rush:{id}` | Průběh závodu (TTL 2 dny) |

### 4.8 Lekce (VYU-3, VYU-4, VYU-5)

Katalog má tři kurzy: **Zahájení** (repertoár bílými 1.e4 s italskou hrou, černými 1…e5 proti 1.e4 a 1…d5 proti 1.d4, anglické a Rétiho hře), **Maty** (mat jedním a dvěma tahy, poslední řada, slabá pole f7 a f2, mat dámou a věží) a **Koncovky** (opozice, pěšcový průlom, Lucenova pozice, Philidorova obrana). Každý tah repertoáru nese účel, odbočky soupeře nesou názvy z chess-openings.

| Krok | Jak se hodnotí |
|---|---|
| Najdi tah (`find`) | Stockfish (hloubka 18, nejvýš 3 s, MultiPV 5, výsledek v paměti procesu) a stejné hodnocení jako „Procvičit tah“. Kroky s `mate` uznají jen mat. Vysvětlení se ukáže po odpovědi. |
| Úlohy (`puzzles`) | Úlohy z databáze Lichess na témata kroku kolem ratingu hráče, se stejným ratingem a body jako běžné úlohy. Krok je hotový po stanoveném počtu vyřešených. |
| Cíl (`goal`) | Partie proti tablebase: dát mat, proměnit pěšce nebo udržet remízu. Server po každém tahu ověří, že hráč neprohospodařil výsledek (výhru, resp. remízu); soupeř hraje nejlepší obranu, mezi remízovými tahy vybere Stockfish ten nejtěžší. Pokus ukončí jen přesný verdikt tablebase nebo fakt na šachovnici: mat, pat, mrtvá remíza, vyčerpaný limit tahů, útočník bez matového materiálu (remíza udržena), pěšec mimo dosah osamělého krále obránce (pravidlo čtverce) nebo nová dáma či věž, kterou osamělý král nevezme (obrana selhala). Odhad Stockfishe ani hranice z osmikamenových tabulek pokus neukončí, jen vedou obránce. Proměna i dokončená obrana se počítají jako úspěch jen s přesným verdiktem tablebase. Bez něj pokus skončí jako neověřený (`undecided`), bez splnění kroku a bez XP. Výsledek proměny jmenuje skutečnou figuru. Mat a proměna mají limit tahů, obrana počet tahů soupeře. Po obnovení stránky se otevře krok s rozehraným pokusem. |
| Repertoár | „Projít“ ukáže každou linii s účelem tahů a panel Maia s odhadem nejčastějších lidských tahů (Maia-3, stupeň 800) a s tím, zda je repertoár pokrývá. „Procvičit“ (`practice`) vybere linii s nejmenším počtem čistých průchodů a soupeř v něm hraje tahy této linie, Maia netáhne. Tah mimo linii se nezapočítá, aplikace ukáže tah linie („V této linii hrajeme…“) a neoznačí ho za šachovou chybu. Rozehraná linie se po obnovení stránky vrátí do režimu Procvičit. |

Pokus o cíl nebo procvičení je `lessonrun:{id}` (TTL 2 dny). Tah `{uci, ply}` je idempotentní: stejný tah na stejném půltahu vrátí uloženou odpověď, jiný půltah `409 stale_run`, ukončený pokus `409 run_finished`. Nápověda ukáže nejlepší tah z tablebase, resp. očekávaný tah repertoáru, a zapíše se do pokusu. Dokončení kroku a lekce se zapisuje do `progress.lessons` idempotentně podle identifikátoru pokusu.

Body: krok 5 XP (`lessonStep:{lekce}:{krok}`), lekce 20 XP a zvládnutý repertoár 30 XP (`lesson:{lekce}`, repertoár je zvládnutý po čistém průchodu všemi liniemi). Odznaky „první lekce“ a „zvládnuté zahájení“.

| Endpoint | Účel |
|---|---|
| `GET /api/lessons`, `GET /api/lessons/{id}` | Katalog s pokrokem a detail lekce (kroky, linie, strom repertoáru) |
| `POST /api/lessons/{id}/steps/{step}/move` | Odpověď `{uci}` v kroku „najdi tah“ |
| `GET /api/lessons/{id}/steps/{step}/puzzle`, `POST /api/lessons/{id}/steps/{step}/puzzles/{pid}/move` | Další úloha kroku a tah `{moves, uci}` |
| `POST /api/lessons/{id}/steps/{step}/run`, `POST /api/lessons/{id}/practice` | Nový pokus o cíl a nové procvičení repertoáru |
| `GET /api/lesson-runs/{id}`, `POST /api/lesson-runs/{id}/move`, `POST /api/lesson-runs/{id}/hint` | Stav pokusu, tah `{uci, ply}` a nápověda |
| `GET /api/lessons/{id}/human?node=` | Nejčastější lidské tahy v uzlu repertoáru |

## 5. Nasazení

**Volba regionu:** pro ACA (API i Job), Cosmos DB, frontu a registr je zvolen společný region **Germany West Central**, protože každý tah čte a zapisuje stav partie. API i worker se napojí na stávající hlavní prostředek Azure AI Foundry bez ohledu na jeho region. Foundry se kvůli tomu nepřesouvá ani nenahrazuje. Static Web Apps obsah distribuuje globálně.

**Stav:** šablony v `infra/` a workflow `.github/workflows/deploy.yml` popsané v této kapitole jsou v `main` od #9 (původně commit `0b074d4` relace Azure nasazení). První vydání z `main` podle nového workflow 20. 12. 2026 prošlo. Šablony do Azure nasazuje správce. Že prostředí takto skutečně běží, ověřují kontroly v [roadmapě](roadmap.md#f0-průzkumy-a-příprava). Názvy proměnných prostředí aplikace a schéma Cosmos DB se proti předchozímu prostředí nezměnily.

| Prostředek | Poznámka |
|---|---|
| Static Web App, plán Free | Web a PWA, doména `sachy.tomasonline.net` |
| Virtuální síť | Podsíť delegovaná pro prostředí Container Apps a podsíť pro privátní endpointy |
| Vyhrazené prostředí Container Apps (Consumption, externí vstup) a kontejnerová aplikace | API a enginy, doména `api.sachy.tomasonline.net`, port 8000, `GET /healthz` |
| Azure Storage Queue a ACA Job | Fronta `analysis`, úloha spouštěná podle fronty bez vlastního vstupu, příkaz `python -m tomchess.worker` |
| Azure Container Registry (ACR), Basic | Privátní registr s ověřením a bez administrátorského účtu. API i worker stahují stejnou verzi obrazu přes spravovanou identitu. Registr není za privátním endpointem. |
| Cosmos DB for NoSQL, serverless | Kontejner `items`, přístup jen přes Entra ID, klíče vypnuté |
| Dva privátní endpointy a privátní DNS zóny | Cosmos DB (skupina `Sql`, zóna `privatelink.documents.azure.com`) a fronta (skupina `queue`, zóna `privatelink.queue.core.windows.net`). Zóny jsou propojené s virtuální sítí. |
| Spravované síťové prostředky ACA | Nejsou v šablonách. Platforma je zakládá ve vlastní spravované skupině prostředků a nemají se měnit. Pro externí prostředí typu workload profiles ve vlastní síti se [podle dokumentace](https://learn.microsoft.com/azure/container-apps/custom-virtual-networks#managed-resources) účtuje jeden Standard Load Balancer a dvě statické veřejné IPv4 Standard (vstup a výstup). Podle ARM je ve spravované skupině vidět load balancer se dvěma pravidly a jedna příchozí statická IP. |
| Hlavní prostředek Foundry s nasazením GPT-6.2 Sol | Existující sdílená služba, projekt potřebuje jen právo volat model |

Application Insights a pracovní prostor Log Analytics jsou zatím jen plán ([kapitola 10](#10-pozorovatelnost)). Šablony v `infra/` je nezakládají a prostředí ACA v nich nemá nastavený cíl logů.

### Síť a přístup k datům

- **Vstup:** prostředí Container Apps je vyhrazené pro TomChess a napojené do vlastní virtuální sítě. Vstup je externí, z internetu je dostupné jen API. ACA Job vstup nemá.
- **Data:** Cosmos DB i účet úložiště s frontou mají vypnutý veřejný síťový přístup i místní ověření (klíče Cosmos DB, sdílený klíč úložiště). Pracovat s nimi lze jen přes Entra ID a jen z virtuální sítě přes privátní endpoint. Pravidlo škálování ACA Job čte délku fronty také spravovanou identitou, bez připojovacího řetězce.
- **Překlad názvů:** aplikace a SDK používají běžné názvy služeb (`*.documents.azure.com`, `*.queue.core.windows.net`). Uvnitř sítě je privátní DNS zóna přeloží na adresu endpointu. Názvy `privatelink` do konfigurace nepatří.
- **Veřejné služby:** Foundry a ACR zůstávají na veřejných endpointech a ověřují spravovanou identitu. Na veřejném endpointu bude i plánované Application Insights. API navíc odchozím HTTPS volá veřejné API chess.com (import partií) a tablebase Lichess (lekce koncovek), proto výstup do internetu nesmí být omezený jen na Azure.
- **Důsledek pro provoz:** data nejde číst z vlastního počítače přes internet. Připojení ověřuje `python -m tomchess.selftest` uvnitř prostředí (viz [Konfigurace](#konfigurace)).
- **Návrat:** předchozí prostředí bez vlastní sítě bylo po ověření nového a se souhlasem vlastníka 20. 12. 2026 odstraněno včetně identit, rolí a proměnných `ACR_NAME` a `AZURE_CLIENT_ID`. Verze se vrací novým vydáním, prostředí se obnovuje nasazením šablon ([infra/README.md](../infra/README.md)). Názvy a adresy prostředí jsou mimo Git.

### Infrastruktura a vydání

- **Infrastruktura jako kód:** Bicep definuje prostředky včetně sítě, databáze, kontejneru a oprávnění. Šablony nasazuje správce, ne CI: workflow nesmí měnit přiřazení rolí ani DNS a šablony jen překládá kvůli kontrole. Identifikátory prostředí se předávají mimo Git.
- **Proměnné GitHub Actions:** jen proměnné repozitáře bez přihlašovacích údajů. Workflow `deploy.yml` čte `AZURE_DEPLOY_CLIENT_ID` (nasazovací identita pro OIDC, odlišná od běhové identity aplikace), `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `AZURE_RESOURCE_GROUP`, `AZURE_ACR_NAME`, `API_BASE` a `GOOGLE_CLIENT_ID`. Federované přihlášení přes OIDC platí jen pro větev `main`.
- **Obraz:** návrh počítá s binárním Stockfishem a váhami Maia-3 přímo v obrazu. Studený start ověří [průzkum](roadmap.md#otevřené-otázky-a-průzkumy); alternativou k PyTorch je ONNX Runtime.

**Postup vydání** po pushi do `main` (`deploy.yml`):

1. Workflow počká, až pro stejný commit (SHA) projde `ci.yml`. Jinak vydání skončí.
2. Sestaví web s `VITE_API_BASE` a `VITE_GOOGLE_CLIENT_ID` z proměnných a obraz podle `backend/Dockerfile` s kontextem `backend/`, označený SHA commitu.
3. Pokud mezitím `main` postoupil, vydání odmítne, takže starší commit nepřepíše novější. Souběžná vydání se řadí za sebe.
4. Přihlásí se přes OIDC, nahraje obraz do ACR a stejnou verzi nasadí nejdřív do ACA Job, potom do API.
5. Počká na připravenou novou revizi API a ověří, že zůstalo škálování `minReplicas: 0`, `maxReplicas: 1` a `cooldownPeriod: 1200`.
6. Na vygenerované doméně aplikace i na `api.sachy.tomasonline.net` ověří `GET /healthz` (`status: ok` a `version` shodná se souborem `VERSION`) a připravenost enginů přes `GET /api/ready?wait=25` (`ready: true`, `state: ready`).
7. Teprve potom načte nasazovací token SWA z Azure Resource Manageru (ARM), ihned jej zamaskuje v protokolu běhu a nahraje `frontend/dist`. Token se neukládá do GitHub Secrets.

Když kontrola v krocích 5 nebo 6 selže, web zůstane na předchozí verzi. Revizi API workflow automaticky nevrací.

**Verzování.** Vydání se číslují podle [sémantického verzování](https://semver.org/lang/cs/) `MAJOR.MINOR.PATCH`. Jediným zdrojem je soubor `VERSION` v kořeni repozitáře. Kopie nesou `frontend/package.json` (s `package-lock.json`), protože Vite ji při sestavení vloží do webu jako `__APP_VERSION__`, a `backend/tomchess/__init__.py` (`__version__`), protože obraz API vidí jen adresář `backend/`. Shodu všech kopií hlídá job `version` v `ci.yml` (`.github/scripts/check_version.py`) a test API. API vrací verzi v `GET /healthz` i v `GET /api/me` (`source.version` vedle `source.revision`). *Nastavení → O aplikaci* ukáže „Verze X.Y.Z“ a pod ní revizi. Když se verze webu a API liší, například během nasazování, ukáže obě. Po úspěšném nasazení z `main` se nasazený commit označí tagem `vX.Y.Z` a k němu se vydá GitHub Release s poznámkami k vydání. CI při pushi tagu ověří, že tag odpovídá souboru `VERSION`.

### DNS a certifikáty

| Záznam | Typ | Cíl |
|---|---|---|
| `sachy` | CNAME | Výchozí název Static Web App |
| `api.sachy` | CNAME | Vygenerovaná doména kontejnerové aplikace |
| `asuid.api.sachy` | TXT | Ověřovací kód domény z ACA |

Pro [spravovaný certifikát ACA](https://learn.microsoft.com/azure/container-apps/custom-domains-managed-certificates) musí CNAME ukazovat přímo na doménu aplikace, ne přes prostředníka, například proxy. Pokud má kořenová doména záznam CAA, musí povolit `digicert.com`. Aplikace nesmí být při vydání a obnově certifikátu zastavená. Že obnovu nepřeruší škálování na nulu, ověříme při první obnově.

### Konfigurace

Veřejný kontrakt určuje názvy proměnných a účel. Skutečné adresy prostředků, identifikátory a tajemství se předávají mimo Git. Proměnné s prefixem `VITE_` jsou po sestavení viditelné v prohlížeči.

| Proměnná | Typ | Význam |
|---|---|---|
| `VITE_API_BASE`, `VITE_GOOGLE_CLIENT_ID` | Sestavení webu | Veřejná adresa API a identifikátor webového klienta OAuth |
| `GOOGLE_CLIENT_ID`, `FRONTEND_ORIGIN` | API | Publikum ID tokenu, povolený původ webu a cíl návratu po přihlášení |
| `ALLOWED_EMAILS` | Tajemství API | Seznam povolených adres oddělených čárkami |
| `SESSION_SECRET` | Tajemství API | Klíč pro podpis relací TomChess, nikoli tajemství Google OAuth |
| `AZURE_CLIENT_ID` | Azure | Výběr uživatelem přiřazené spravované identity |
| `COSMOS_ENDPOINT`, `COSMOS_DATABASE` | API a worker | Adresa Cosmos DB a název databáze |
| `STORAGE_ACCOUNT_URL`, `ANALYSIS_QUEUE` | API a worker | Endpoint služby **Queue** (nikoli Blob) a název fronty (`ANALYSIS_QUEUE=analysis`) |
| `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_DEPLOYMENT` | API a worker | Endpoint a název nasazení modelu ve Foundry |
| `AZURE_OPENAI_REVIEW_DEPLOYMENT` | API a worker (volitelné) | Nasazení pro formulaci rozboru (jinak hlavní) |
| `AZURE_OPENAI_ASK_DEPLOYMENT`, `AZURE_OPENAI_ASK_EFFORT` | API (volitelné) | Nasazení a úsilí uvažování (`low`) pro volné otázky na trenéra (jinak hlavní nasazení) |
| `AZURE_OPENAI_FAST_DEPLOYMENT`, `AZURE_OPENAI_DEEP_DEPLOYMENT` | API a worker (volitelné) | Jen pro kompatibilitu kontroly nasazení; živé komentáře model nevolají |
| `PUBLIC_API_URL` | API | Veřejná adresa API pro návrat z Google za TLS terminací |
| `CHESSCOM_LINKS` | Tajemství API (volitelné) | `email=uživatel;…` předvyplní propojení profilu chess.com při prvním přihlášení |
| `ANALYSIS_DEPTH`, `ANALYSIS_MAX_TIME_S`, `ANALYSIS_THREADS`, `WORKER_MAX_RUNTIME_S` | Worker (volitelné) | Hloubka a časový strop rozboru na pozici, vlákna Stockfishe (0 = všechna jádra) a strop běhu úlohy |
| `LLM_DAILY_LIMIT` | API (volitelné) | Denní počet volání trenéra na hráče (výchozí 200) |
| `TABLEBASE_URL` | API (volitelné) | Služba tablebase pro lekce koncovek (výchozí `https://tablebase.lichess.ovh/standard`); API potřebuje odchozí HTTPS |

**Ověření nasazení:** stejný obraz obsahuje `python -m tomchess.selftest [engines] [cosmos] [queue] [llm] [tablebase]`. Kontrola načte Maia-3 a Stockfish a zahraje tah, zapíše a smaže zkušební položku v Cosmos DB, přečte vlastnosti fronty, od každého nastaveného nasazení modelu vyžaduje neprázdnou českou odpověď a z tablebase načte známou koncovku s očekávanými vyhrávajícími tahy. Vypisuje jeden řádek JSON na kontrolu a při chybě skončí nenulovým kódem.

## 6. Škálování a nečinnost

Herní API se má škálovat na nulu až po zhruba 20 minutách skutečné nečinnosti, ne během aktivní hry. Toto pravidlo se nevztahuje na ACA Job: jeho spuštění řídí fronta `analysis`.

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

Při aktivní hře, rozboru, lekci nebo tréninku (`kind: training`) posílá klient přibližně každých 60 s přes vstup ACA autentizovaný `POST /api/heartbeat`. Server ověří oprávnění hráče a stav příslušné partie, rozboru nebo lekce. Heartbeat sám není interakcí hráče, nenahrazuje tah a nepřidává čas.

| Situace | Klient | Server |
|---|---|---|
| Otevření aplikace | Ihned zavolá `GET /api/ready` a ukáže „Připravuji soupeře“. | Vrátí připravenost enginů. Hodiny nové partie počkají na soupeře. `GET /healthz` ověřuje jen běh procesu, ne připravenost hrát. |
| Časovaná partie, stránka viditelná | Heartbeat po celou dobu hry, i při delším přemýšlení. | Ověří, že partie trvá a hodiny nevypršely. |
| Partie bez času, stránka viditelná | Heartbeat po zahájení či obnovení hry a dokud hráč v posledních 5 minutách pracoval s deskou (např. vybral figuru nebo zahrál tah). Při odložení ihned skončí. | Ověří, že partie je rozehraná a není odložená. Nečinnost není důvodem k ukončení partie. |
| Rozbor nebo lekce | Heartbeat i dotazy na průběh jen při viditelné stránce a interakci v posledních 5 minutách. | Ověří, že hráč má k danému rozboru nebo lekci přístup. |
| Domovská stránka, skrytá karta, uspaný telefon nebo konec hry | Žádný heartbeat pro hru. | Stav zůstává v databázi. Opožděný heartbeat nesmí obnovit odloženou ani ukončenou hru. |

**Uspání Androidu nerozhoduje o partii.** Po návratu klient načte potvrzený stav ze serveru a obnoví heartbeat jen pro aktivní hru. V časované partii server dopočítá zbývající čas a případný výsledek z uložených časových razítek. Ve hře bez času lze i po uspání API pokračovat ze stejné uložené pozice. Pětiminutové okno interakce řídí jen odesílání požadavků; prodlevu ACA měříme od posledního požadavku na vstupu.

**Proč server nepinguje sám sebe.** Kdyby server posílal požadavky na vlastní veřejnou adresu, nahradil by skutečný signál od hráče vlastním. Chyba v podmínce by pak službu udržovala vzhůru neomezeně. Server proto jen rozhoduje, zda heartbeat od klienta ještě platí.

**Měření, ne záruka.** Jestli platforma uspí repliku přibližně po 1 200 s, ověříme podle metrik počtu replik, ne dotazováním API, které by ho probudilo. Scénáře měření jsou v [roadmapě](roadmap.md#f0-průzkumy-a-příprava). Otevřenou otázkou zůstává, zda se jako aktivita počítá otevřený WebSocket. Je to důležité pro hru s přáteli.

## 7. Bezpečnost a soukromí

- **Oprávnění:** každý dotaz na partii, rozbor, profil nebo lekci ověří, že patří přihlášenému hráči (u hry s přáteli účastníkovi).
- **Síť a data:** z internetu je dostupné jen API. Cosmos DB a fronta mají vypnutý veřejný přístup i klíče a obsluhují jen spravovanou identitu přes privátní endpoint ve virtuální síti ([kapitola 5](#síť-a-přístup-k-datům)).
- **Nasazení:** GitHub Actions nemá uložená tajemství Azure. Přihlašuje se přes OIDC jen z `main`, samostatnou nasazovací identitou bez práva měnit role nebo DNS.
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
| [Tablebase Lichess](https://github.com/lichess-org/lila-tablebase) | Veřejná služba (kód AGPL-3.0) | Volá se za běhu, tabulky nejsou součástí obrazu |
| Sady figur, zvuky | Ověřit | Každou sadu evidovat zvlášť |

Kód pod GPL-3.0 lze s AGPL-3.0 kombinovat. Podle čl. 13 AGPL musí provozovatel upravené verze nabídnout uživatelům přes síť odpovídající zdrojový kód. Aplikace má proto odkazovat na přesnou nasazenou verzi zdroje. Odkaz na kontejnerový obraz v ACR není náhradou zdrojového kódu.

## 9. Odhad nákladů

**Jde o model, ne o vyúčtování.** Sazby jsou maloobchodní ceny z [Azure Retail Prices API](https://learn.microsoft.com/rest/api/cost-management/retail-prices/azure-retail-prices) v USD bez slev, závazků a daní, ověřené 20. 12. 2026. Regionální sazby platí pro Germany West Central, globální pro všechny regiony. Skutečnou částku ukáže až Cost Management po celém měsíci provozu. Spotřebu (data přes load balancer a privátní endpointy, dotazy DNS, logy a tokeny modelu) model počítá jen tam, kde to výslovně uvádí. Ceny se mohou změnit, před rozhodnutím je ověřte znovu.

| Položka | Sazba |
|---|---|
| ACA, aktivní vCPU | 0,000024 USD za vCPU-s |
| ACA, aktivní paměť | 0,000003 USD za GiB-s |
| ACA, požadavky | 0,40 USD za milion |
| ACA, [bezplatný grant](https://learn.microsoft.com/azure/container-apps/billing) | 180 000 vCPU-s a 360 000 GiB-s měsíčně na předplatné, sdílené s ostatními aplikacemi v něm |
| Cosmos DB serverless | 0,305 USD za milion RU, úložiště 0,25 USD za GB měsíčně |
| Log Analytics (jen pro plánovanou telemetrii) | Prvních 5 GB měsíčně bez poplatku, potom 2,99 USD za GB |
| Static Web Apps Free | 0 USD |
| [Load Balancer](https://azure.microsoft.com/pricing/details/load-balancer/) Standard | 0,025 USD za hodinu (měřič „Included LB Rules and Outbound Rules“, prvních pět pravidel), zpracovaná data 0,005 USD za GB |
| [Statická veřejná IPv4](https://azure.microsoft.com/pricing/details/ip-addresses/) Standard | 0,005 USD za hodinu za adresu |
| [Privátní endpoint](https://azure.microsoft.com/pricing/details/private-link/) Standard | 0,01 USD za hodinu, zpracovaná data 0,01 USD za GB na vstupu i výstupu |
| [Privátní DNS zóna](https://azure.microsoft.com/pricing/details/dns/) | 0,50 USD za zónu měsíčně, dotazy 0,40 USD za milion |
| [ACR](https://azure.microsoft.com/pricing/details/container-registry/) Basic | 0,1666 USD za den (Basic Registry Unit) |

**Pevné měsíční náklady cílového prostředí i při nule replik** (730 hodin):

| Položka | Výpočet | USD měsíčně |
|---|---|---:|
| Standard Load Balancer prostředí ACA | 730 × 0,025 | 18,25 |
| Dvě statické veřejné IPv4 prostředí ACA (vstup a výstup) | 2 × 730 × 0,005 | 7,30 |
| Dva privátní endpointy | 2 × 730 × 0,01 | 14,60 |
| Dvě privátní DNS zóny | 2 × 0,50 | 1,00 |
| **Mezisoučet sítě** | | **41,15** |
| Registr ACR Basic | 0,1666 × 730 / 24 | 5,07 |
| **Celkem pevně** | | **přibližně 46,22** |

Load balancer a obě IP vycházejí z [dokumentace spravovaných prostředků ACA](https://learn.microsoft.com/azure/container-apps/custom-virtual-networks#managed-resources), ne z faktury. Virtuální síť sama poplatek nemá.

**Mimo model:** nic. Předchozí prostředí včetně druhého registru ACR Basic bylo 20. 12. 2026 odstraněno a dál se neúčtuje.

**Modelový měsíc pro herní API:** 60 sezení po 45 minutách používání a 20 minutách dobíhání, tedy 65 minut a celkem 234 000 s běhu repliky 2 vCPU / 4 GiB.

| Položka | S grantem | Bez grantu |
|---|---:|---:|
| vCPU: 468 000 vCPU-s | 6,91 USD | 11,23 USD |
| Paměť: 936 000 GiB-s | 1,73 USD | 2,81 USD |
| Požadavky, Cosmos DB (pod 1 milion RU a pod 1 GB), logy | méně než 1 USD | méně než 1 USD |
| **Mezisoučet uvedených položek** | **přibližně 9–10 USD** | **přibližně 15 USD** |

Dobíhání po každém sezení tvoří zhruba 30 % doby běhu API. **Nejde o cenu celého nasazení.** S pevnými náklady sítě a registru vychází modelový měsíc na **přibližně 55–61 USD**. K tomu přibude úložiště a operace fronty, doba běhu úloh ACA podle jejich vCPU a paměti, zpracovaná data přes load balancer a privátní endpointy a spotřeba modelu. Worker nemá dvacetiminutové dobíhání API. Ve F0 změříme čas a tokeny na rozbor a dotaz. Při součtu neuplatníme sdílený grant dvakrát. Tento model překračuje původní nákladový cíl [NF-10](requirements.md#4-nefunkční-požadavky). Nový rozpočet zatím schválený není.

## 10. Pozorovatelnost

**Plán, zatím nezavedený:** OpenTelemetry bude posílat data do Application Insights se vzorkováním. Šablony v `infra/` Application Insights ani Log Analytics nezakládají a aplikace telemetrii zatím neodesílá. Do té doby jsou k dispozici jen metriky platformy Azure, například počet replik. Sledovat chceme:

- délku studeného startu a dobu do připravenosti enginů,
- odezvu potvrzení tahu a tahu soupeře (p50 a p95),
- počet čekajících zpráv, dobu do spuštění úlohy, délku rozboru, opakování a selhání,
- tokeny a odhad ceny jazykového modelu,
- počet tvrzení odmítnutých validací,
- počet replik v čase (metrika platformy) pro ověření škálování na nulu.

## 11. Budoucí rozšíření

- **Hra s přáteli:** WebSocket přes vstup ACA. S jednou replikou není potřeba sdílená zpráva mezi replikami. Při více replikách by bylo nutné doplnit službu pro publikování zpráv. Server bude zavírat nečinná spojení, aby otevřená karta nebránila uspání.
- **Hra bez připojení:** [frontend maiachess.com](https://github.com/CSSLab/maia-platform-frontend) (GPL-3.0) ukazuje, že Maia (přes onnxruntime-web) i Stockfish (WebAssembly) mohou běžet přímo v prohlížeči. Je to možnost pro tréninkový režim bez připojení. Hodnocené partie a rating zůstanou na serveru.
- **Další jazyky** rozhraní a výkladu; čeština a angličtina (UI-10) jsou hotové.
