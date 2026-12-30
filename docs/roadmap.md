# Roadmapa

**Stav:** plán k 20. 12. 2026. Každá fáze má cíl, rozsah podle identifikátorů z [požadavků](requirements.md) a podmínky dokončení. Hodnoty v podmínkách jsou cíle k ověření, ne naměřené výsledky.

```mermaid
flowchart LR
    F0["F0 Průzkumy"] --> F1["F1 MVP:<br/>hra a rozbor"]
    F1 --> F2["F2 Profil<br/>a rating"]
    F2 --> F3["F3 Výuka"]
    F3 --> F4["F4 Gamifikace"]
    F4 --> F5["F5 Hra<br/>s přáteli"]
```

Průzkumy z F0 mohou běžet souběžně se začátkem F1. Do produkce se ale MVP nasadí až s jejich výsledky.

## F0: Průzkumy a příprava

| Průzkum | Výstup |
|---|---|
| Kalibrace obtížnosti | Hotovo (`spikes/engine-calibration/`). Žebříček v2 v `opponents.json`: Maia-3 5M (`SelfElo` 400–2500, vyšší stupně s nižší `Temperature` a `TopP`) a nahoře omezený Stockfish. Na úroveň začátečníků Stockfish nejde (BOT-2). Po zhruba pěti partiích na stupeň ověřit odhady na skutečných hráčích. |
| Studený start ACA | Dne 30. 12. 2026 ze stejného počítače na veřejné adrese se stejným obrazem: od nuly replik do `ready` za 31,67 s na klasické ACA a 8,17 s na Express přes Front Door (cíl NF-2 pod 30 s). Na již navázaném spojení trvaly tři další požadavky na připravenost 292–297 ms přímo na klasickou ACA a 410–423 ms přes Front Door. Jde o jednotlivá měření, ne p95 ani odezvu tahu. |
| Škálování na nulu | Express v izolovaném testu 30. 12. 2026: ze skutečné nuly do `ready` 7,33 a 7,53 s přímo na vstupu. Usnutí zhruba za 6 minut. Scénáře pro heartbeat jsou níže. |
| Google OAuth klient | Ověřit GIS v režimu `redirect` bez Google client secretu. V Google Console má být mezi **Authorized JavaScript origins** také `https://api.sachy.tomasonline.net`, odkud se načítá tlačítko. Do **Authorized redirect URIs** patří přesně `https://api.sachy.tomasonline.net/auth/google/callback`. Při formulářovém `POST /auth/google/callback` ověřit dostupnost cookie `g_csrf_token` i návrat do instalované PWA. |
| DNS a certifikáty | Záznamy pro web a API a vydaný spravovaný certifikát pro `api.sachy.tomasonline.net`. |
| Data a zpracování na pozadí | Porovnat Bicep s [kontraktem Cosmos DB](architecture.md#34-úložiště). Ověřit přístup API i workeru k `items` a frontě `analysis` bez klíčů. Ověřit, že zpráva ve frontě spustí ACA Job ze stejného obrazu jako API. |
| Síť a přístup k datům | Izolovaně ověřeno: bez povoleného předplatného oba požadavky skončily 403. S pravidlem v Enforced NSP bez vlastní sítě proběhl zápis a čtení syntetické partie, spuštění Jobu z nuly, uložení rozboru i vyprázdnění fronty. V produkci se agregované počty přes původní privátní cestu a NSP shodovaly; API i Job ověřily přístup ke stávajícím datům a frontě. |
| Vydání | Na vydáních z `main` podle `deploy.yml` ověřit čekání na `ci.yml` pro stejné SHA, odmítnutí zastaralého commitu a kontrolu připravenosti enginů před nasazením webu ([postup](architecture.md#infrastruktura-a-vydání)). |
| Regiony a odezva | Ověřit společné umístění ACA a Cosmos DB v regionu Germany West Central. Změřit odezvu tahu včetně čtení a zápisu do databáze odděleně od délky volání trenéra. |
| Náklady prostředí | Po prvním celém měsíci porovnat [model pevných nákladů](architecture.md#9-odhad-nákladů) s Cost Management, odděleně od ponechaného předchozího prostředí. Vlastník rozhodne o rozporu s NF-10. |
| Nasazení a náklady modelu | Na stávajícím hlavním Foundry ověřit [model, verzi a typ nasazení](architecture.md#36-jazykový-model) i volání z API a workeru přes spravovanou identitu bez klíčů. Změřit počet tokenů a cenu jednoho rozboru na vzorku partií a stanovit denní limity (LLM-7). |
| Licence | Potvrzená licence vah Maia-3, vybraných sad figur a zvuků. |

### Scénáře měření škálování

Při měření se zaznamenává poslední herní aktivita, poslední požadavek na vstupu a počet replik v čase. Během čekání se sledují metriky platformy, API se nedotazuje.

| Scénář | Očekávaný výsledek |
|---|---|
| Časovaná partie delší než 20 minut | Při viditelné stránce a nedávné aktivitě chodí heartbeat i při souběžném rozboru. Po 5 minutách bez interakce ustane, hodiny běží dál. |
| Aktivní hra bez času: 30 minut na viditelné desce, každé 4 minuty vybrat figuru bez odeslání tahu | Na vstup chodí jen `POST /api/heartbeat` přibližně každých 60 s. Replika se neuspí, pozice a revize se nezmění a další tah nevyvolá studený start. |
| Hru bez času ponechat otevřenou bez interakce, poté scénář zopakovat s výslovným odložením | Po 5 minutách bez interakce heartbeat ustane, při odložení ihned. Po probuzení lze pokračovat z uložené pozice bez prohry na čas. |
| Zamčený telefon uprostřed časované partie | Po návratu před vypršením času i po něm odpovídá pozice a čas uloženým tahům a uplynulé době. |
| Konec partie, odložený trénink, zavřená karta | Heartbeat skončí. Změřit dobu od posledního požadavku do nuly replik bez dalších sond. |
| Pád repliky během tahu soupeře | Žádný ztracený ani zdvojený tah, přírůstek se nepřičte dvakrát. |
| Zavření aplikace hned po partii a samostatný test se zprávou ve frontě při nule replik API | ACA Job načte partii, dokončí rozbor a uloží jej bez probuzení API. Výsledek je při příštím otevření dostupný. |
| Přerušení workeru a opakované doručení stejné zprávy | Vznikne jeden rozbor konečné revize. Profil ani odměny se po opakování nezapočítají dvakrát. |

## F1: MVP – hra a rozbor

**Cíl:** pozvaný hráč odehraje partii 10+5 proti Maie na telefonu i počítači a po partii pochopí jednu svou chybu z českého výkladu.

**Rozsah:** AUTH-1 až AUTH-4, odhlášení z AUTH-5, HRA-1 až HRA-8 (části MVP), BOT-1, BOT-3, BOT-4, BOT-2 podle výsledku kalibrace, UI-1 až UI-7, UI-9, ROZ-1 až ROZ-6 (části MVP), ROZ-9, ROZ-10, LLM-1 až LLM-8 a všechny nefunkční požadavky.

**Hotovo, když:**

- Pozvaný hráč se přihlásí přes Google na počítači i v PWA na Androidu. Nepovolená adresa, neplatný ID token, chybějící nebo neshodný CSRF token nevytvoří relaci. Cizí partie není dostupná ani přes přímý odkaz.
- Partii 10+5 i bez času lze dohrát na telefonu šířky 360 CSS px i na počítači, včetně rošády, braní mimochodem a všech proměn, a to bez vodorovného posouvání.
- Tah za 12 s na začátku partie ponechá 9:53. Duplicitní ani opožděný tah nepřidá čas. Po třech minutách zamčeného telefonu sedí čas a vypršení času během uspání dá správný výsledek.
- Po skončení partie se automaticky zařadí rozbor. Zápis a přehrávač jsou dostupné ihned, graf a klíčové momenty u partie o 40 tazích do 3 minut. Každý tah obou stran má hodnocení. Sada vzorových pozic pokryje všech deset známek z ROZ-3.
- Jiný tah na šachovnici rozboru spustí alternativní hru: soupeřův bot odpovídá, dokud se hráč nevrátí k rozboru. Po vypnutí *Soupeř odpovídá* lze hrát za obě barvy s hodnocením a nejlepším pokračováním po každém tahu. Zápis, výsledek i rozbor původní partie zůstanou beze změny.
- Trenér odpovídá stručně, česky a hráči tyká. Výklad významných tahů připraví předem, u ostatních se hned zobrazí ověřená rada bez volání modelu. Výklad i odpovědi na volné otázky vycházejí z ověřených variant zvolené pozice. Bez předčítání.
- V tréninku lze živé komentáře po tahu vypnout i znovu zapnout. V ostré partii až do konce odmítne pomoc i samotné API.
- Na sadě ručně zkontrolovaných partií se nezobrazí žádná nelegální varianta ani neověřené tvrzení. Při výpadku modelu funguje přehrávač, graf i varianty.
- Během 30minutového sezení nenastane studený start. Měření škálování z F0 se zopakuje na produkční revizi.
- Aplikace odkazuje na zdrojový kód nasazené verze. Repozitář neobsahuje osobní údaje ani hodnoty konfigurace.

## F2: Profil hráče a rating

**Cíl:** aplikace hráče zná: ukáže jeho rating, slabá místa a vývoj, včetně starších partií z chess.com a Lichess.

**Rozsah:** PROF-1, PROF-2, PROF-4 až PROF-6, IMP-1 až IMP-5, ROZ-6 (úroveň podle ratingu), ROZ-7, ROZ-8, HRA-2 (další tempa), UI-8, AUTH-5 (export a smazání).

**Hotovo, když:**

- Rating Glicko-2 se po každé hodnocené partii aktualizuje a zobrazuje s nejistotou, odděleně podle tempa.
- Opakovaný import nepřidá žádnou partii, chybu ani body podruhé. Chybějící časy jsou vedené jako neznámé.
- Přehled slabých míst uvádí počet příležitostí a u malého vzorku to výslovně řekne.
- U importovaných partií fungují tytéž odbočky, dotazy a kontroly jako u partií hraných v aplikaci.
- Hráč si stáhne svá data a smaže účet včetně odvozeného profilu.

## F3: Výuka

**Cíl:** krátký denní trénink zaměřený na hráčovy chyby, který prokazatelně snižuje jejich podíl v dalších partiích.

**Rozsah:** VYU-1 až VYU-6, PROF-3 a postupná nápověda z HRA-6.

**Hotovo, když:**

- Pozice z vlastních chyb se vracejí v intervalech a po neúspěchu dříve.
- Úlohy z databáze Lichess odpovídají ratingu a slabým tématům hráče.
- Lekce zahájení, matů a koncovek mají ověřená řešení, koncovky podle tabulek Syzygy.
- Zlepšení se měří v dosud neviděných pozicích se stejným motivem.

## F4: Gamifikace

**Cíl:** motivovat k pravidelnému tréninku a k práci s chybami, ne jen k vyhrávání.

**Rozsah:** GAM-1 až GAM-6, BOT-5, sady figur, desek a haptika z UI-4.

**Hotovo, když:**

- Body přinášejí i rozbor prohry a samostatná oprava chyby. Opakované odkliknutí stejné odpovědi nepřinese nic.
- Série je dobrovolná a vynechaný den nemaže pokrok.
- Soupeři s osobností se odemykají postupně podle obtížnosti.

## F5: Hra s přáteli

**Cíl:** pozvaní hráči spolu hrají online se stejnými pravidly a hodinami jako proti počítači.

**Rozsah:** PVP-1 až PVP-4.

**Hotovo, když:**

- Po obnovení spojení obě strany vidí stejnou pozici, časy i výsledek.
- Během partie nemá žádná strana přístup k rozboru, nápovědě ani enginu.
- Je změřeno, jak otevřená spojení WebSocket ovlivňují škálování na nulu, a nečinná spojení se zavírají.

## Později nebo ke zvážení

- **Hra bez připojení:** Maia a Stockfish v prohlížeči podle vzoru maiachess.com pro trénink bez připojení.
- **Další jazyky** rozhraní a výkladu. Volitelná angličtina (UI-10) je hotová: jedno nastavení v profilu přepne rozhraní, zápis, trenéra, rozbory i lekce a ověření šachových faktů platí v obou jazycích.
- **Nativní obal aplikace pro Android** jen v případě, že PWA narazí na zásadní omezení.

## Otevřené otázky a průzkumy

| # | Otázka | Proč je důležitá | Jak ověříme | Fáze |
|---|---|---|---|---|
| 1 | Jak nízko jde obtížnost Maia-3 a hraje oslabený Stockfish přirozeně? | Hráči začínají na 400–800 bodech v rapidu na chess.com. | Samostatný průzkum kalibrace ve složce `spikes/engine-calibration/` | F0 |
| 2 | Jak dlouhý je studený start ACA s Maia-3 a Stockfishem? | Ovlivní první dojem i NF-2. | Měření různých obrazů (PyTorch a ONNX Runtime) | F0 |
| 3 | Jak dlouho po posledním požadavku Express usne a počítá se otevřený WebSocket jako aktivita? | Na tom stojí úspora i hra s přáteli. | Scénáře měření v F0, WebSocket v F5 | F0, F5 |
| 4 | Lze Maia-3 spustit v prohlížeči telefonu? | Možnost tréninku bez připojení a nižší zátěže serveru | Export do ONNX a test výkonu na telefonu | Po F3 |
| 5 | Vrátí se hráč z GIS do nainstalované PWA s platnou relací? | Tlačítko i callback běží na původu API, web na jiném původu. | Ověřit formulář, cookie a přesměrování na telefonu | F0 |
| 6 | Kolik stojí jeden rozbor jazykovým modelem? | Rozhoduje o limitech a rozsahu výkladu. | Měření tokenů na vzorku partií | F0 |
| 7 | Jaký souběh úloh rozboru zvládne služba bez prodlev v živé hře? | API a samostatný ACA Job sdílejí datové služby a limity modelu. | Měřit odezvu tahů, délku fronty a čas do dokončení při více rozborech | F1 |
| 8 | Hostovat tabulky Syzygy, nebo použít veřejnou službu? | Úložiště a jeho cena proti závislosti na cizí službě | Rozhodnuto: veřejná tablebase Lichess s mezipamětí a záložním Stockfishem, viz [architektura](architecture.md#35-výukový-obsah) | F3 |
| 9 | Jak spolehlivě detektory rozpoznají motivy v partiích začátečníků? | Profil slabých míst musí být důvěryhodný. | Ruční kontrola vzorku partií | F2 |
| 10 | Lze odhadnout vztah ratingu TomChess a rapidu na chess.com? | Hráči chtějí srovnání s tím, co znají. | Importované partie s ratingem v čase | F2 |
| 11 | Chtějí hráči soukromé srovnání v rámci pozvaného okruhu? | Veřejný žebříček je mimo rozsah, soukromý je otázkou motivace. | Rozhodnutí vlastníka | F4 |
| 12 | Jaká je licence vah Maia-3, sad figur a zvuků? | Podmínka zveřejnění obrazu | Ověření u autorů a ve zdrojích | F0 |
| 13 | Platí cíl NF-10, nebo se pro privátní síť schválí vyšší rozpočet? | Model pevných nákladů cílového prostředí (přibližně 46 USD měsíčně) cíl překračuje. | Rozhodnutí vlastníka po porovnání s Cost Management | F0 |
| 14 | Co s uloženým výkladem po změně jazyka v profilu? | Nový výklad v druhém jazyce spotřebuje volání modelu a ovlivní mezipaměť i limity (LLM-7). | Rozhodnuto: výklady se ukládají odděleně podle jazyka, výklad v druhém jazyce vznikne až na vyžádání, bez hromadného přepočtu starších partií | Po F3 |
