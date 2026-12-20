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
| Kalibrace obtížnosti | Probíhá samostatně ve složce `spikes/engine-calibration/`. Výstupem je stupnice obtížnosti s nastavením Maia-3 (a případně Stockfishe) a odhadem síly s nejistotou. Současně rozhodne, zda nabízet Stockfish jako soupeře (BOT-2). |
| Studený start ACA | Doba od prvního požadavku do připravenosti soupeře pro obraz s Maia-3 a Stockfishem. Porovnání PyTorch a ONNX Runtime a velikosti obrazu. Cíl je méně než 30 s (NF-2). |
| Škálování na nulu | Změřené chování nastavení `cooldownPeriod: 1200` a heartbeatu ve scénářích níže. |
| Google OAuth klient | Webový klient OAuth s povoleným původem `https://sachy.tomasonline.net` (a místním vývojovým původem), rozhodnutí o stavu publikování obrazovky souhlasu a ověřené přihlášení v nainstalované PWA na Androidu včetně návratu z prohlížeče. |
| DNS a certifikáty | Záznamy pro web a API a vydaný spravovaný certifikát pro `api.sachy.tomasonline.net`. |
| Nasazení a náklady modelu | Ověřit shodu s [cílovým modelem, verzí a typem nasazení](architecture.md#36-jazykový-model) a volání z ACA přes spravovanou identitu bez klíčů. Změřit počet tokenů a cenu jednoho rozboru na vzorku partií a stanovit denní limity (LLM-7). |
| Licence | Potvrzená licence vah Maia-3, vybraných sad figur a zvuků. |

### Scénáře měření škálování

Při měření se zaznamenává poslední herní aktivita, poslední požadavek na vstupu a počet replik v čase. Během čekání se sledují metriky platformy, API se nedotazuje.

| Scénář | Očekávaný výsledek |
|---|---|
| Časovaná partie delší než 20 minut | Po úvodním probuzení žádný studený start. Heartbeat chodí i při souběžném rozboru. |
| Aktivní hra bez času: 30 minut na viditelné desce, každé 4 minuty vybrat figuru bez odeslání tahu | Na vstup chodí jen `POST /activity` přibližně každých 60 s. Replika se neuspí, pozice a revize se nezmění a další tah nevyvolá studený start. |
| Hru bez času ponechat otevřenou bez interakce, poté scénář zopakovat s výslovným odložením | Po 5 minutách bez interakce heartbeat ustane, při odložení ihned. Bez dalšího provozu změřit dobu od posledního požadavku do nuly replik vůči cíli 1 200 s. Po probuzení lze pokračovat z uložené pozice bez prohry na čas. |
| Zamčený telefon uprostřed časované partie | Po návratu před vypršením času i po něm odpovídá pozice a čas uloženým tahům a uplynulé době. |
| Konec partie, odložený trénink, zavřená karta | Heartbeat skončí. Skutečná doba do nuly replik se porovná s cílem 1 200 s a zaznamená se odchylka. |
| Pád repliky během tahu soupeře | Žádný ztracený ani zdvojený tah, přírůstek se nepřičte dvakrát. |
| Rozbor rozpracovaný při uspání | Po dalším spuštění rozbor pokračuje a doběhne. |

## F1: MVP – hra a rozbor

**Cíl:** pozvaný hráč odehraje partii 10+5 proti Maie na telefonu i počítači a po partii pochopí jednu svou chybu z českého výkladu.

**Rozsah:** AUTH-1 až AUTH-4, odhlášení z AUTH-5, HRA-1 až HRA-8 (části MVP), BOT-1, BOT-3, BOT-4, BOT-2 podle výsledku kalibrace, UI-1 až UI-7, UI-9, ROZ-1 až ROZ-6 (části MVP), LLM-1 až LLM-4, LLM-6, LLM-7 a všechny nefunkční požadavky.

**Hotovo, když:**

- Pozvaný hráč se přihlásí přes Google na počítači i v PWA na Androidu. Nepozvaného aplikace odmítne. Cizí partie není dostupná ani přes přímý odkaz.
- Partii 10+5 i bez času lze dohrát na telefonu šířky 360 CSS px i na počítači, včetně rošády, braní mimochodem a všech proměn, a to bez vodorovného posouvání.
- Tah za 12 s na začátku partie ponechá 9:53. Duplicitní ani opožděný tah nepřidá čas. Po třech minutách zamčeného telefonu sedí čas a vypršení času během uspání dá správný výsledek.
- Zápis a přehrávač jsou dostupné hned po partii, graf a klíčové momenty u partie o 40 tazích do 3 minut.
- Na sadě ručně zkontrolovaných partií se nezobrazí žádná nelegální varianta ani neověřené tvrzení. Při výpadku modelu funguje přehrávač, graf i varianty.
- Během 30minutového sezení nenastane studený start. Měření škálování z F0 se zopakuje na produkční revizi.
- Aplikace odkazuje na zdrojový kód nasazené verze. Repozitář neobsahuje osobní údaje ani hodnoty konfigurace.

## F2: Profil hráče a rating

**Cíl:** aplikace hráče zná: ukáže jeho rating, slabá místa a vývoj, včetně starších partií z chess.com a Lichess.

**Rozsah:** PROF-1, PROF-2, PROF-4 až PROF-6, IMP-1 až IMP-5, ROZ-6 (tah člověka mé úrovně), ROZ-7, ROZ-8, LLM-5, HRA-2 (další tempa), UI-8, AUTH-5 (export a smazání).

**Hotovo, když:**

- Rating Glicko-2 se po každé hodnocené partii aktualizuje a zobrazuje s nejistotou, odděleně podle tempa.
- Opakovaný import nepřidá žádnou partii, chybu ani body podruhé. Chybějící časy jsou vedené jako neznámé.
- Přehled slabých míst uvádí počet příležitostí a u malého vzorku to výslovně řekne.
- Odpověď trenéra na otázku k pozici vychází z výpočtu enginu a projde validací.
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
- **Rozbor jako samostatný ACA Job**, pokud to vyžádá měření (viz [architektura](architecture.md#43-rozbor-partie)).
- **Další jazyky** rozhraní a výkladu.
- **Nativní obal aplikace pro Android** jen v případě, že PWA narazí na zásadní omezení.

## Otevřené otázky a průzkumy

| # | Otázka | Proč je důležitá | Jak ověříme | Fáze |
|---|---|---|---|---|
| 1 | Jak nízko jde obtížnost Maia-3 a hraje oslabený Stockfish přirozeně? | Hráči začínají na 400–800 bodech v rapidu na chess.com. | Samostatný průzkum kalibrace ve složce `spikes/engine-calibration/` | F0 |
| 2 | Jak dlouhý je studený start ACA s Maia-3 a Stockfishem? | Ovlivní první dojem i NF-2. | Měření různých obrazů (PyTorch a ONNX Runtime) | F0 |
| 3 | Dodrží platforma prodlevu 1 200 s a počítá se otevřený WebSocket jako aktivita? | Na tom stojí úspora i hra s přáteli. | Scénáře měření v F0, WebSocket v F5 | F0, F5 |
| 4 | Lze Maia-3 spustit v prohlížeči telefonu? | Možnost tréninku bez připojení a nižší zátěže serveru | Export do ONNX a test výkonu na telefonu | Po F3 |
| 5 | Jak nastavit klienta Google OAuth a obrazovku souhlasu? | Bez toho se nikdo nepřihlásí, zvláště v nainstalované PWA. | Test v PWA na Androidu | F0 |
| 6 | Kolik stojí jeden rozbor jazykovým modelem? | Rozhoduje o limitech a rozsahu výkladu. | Měření tokenů na vzorku partií | F0 |
| 7 | Zpomaluje rozbor tahy soupeře v jedné replice? | Rozhodne o oddělení rozboru do ACA Job. | Zátěžový test souběhu partie a rozboru | F1 |
| 8 | Hostovat tabulky Syzygy, nebo použít veřejnou službu? | Úložiště a jeho cena proti závislosti na cizí službě | Porovnání ceny, odezvy a podmínek použití | F3 |
| 9 | Jak spolehlivě detektory rozpoznají motivy v partiích začátečníků? | Profil slabých míst musí být důvěryhodný. | Ruční kontrola vzorku partií | F2 |
| 10 | Lze odhadnout vztah ratingu TomChess a rapidu na chess.com? | Hráči chtějí srovnání s tím, co znají. | Importované partie s ratingem v čase | F2 |
| 11 | Chtějí hráči soukromé srovnání v rámci pozvaného okruhu? | Veřejný žebříček je mimo rozsah, soukromý je otázkou motivace. | Rozhodnutí vlastníka | F4 |
| 12 | Jaká je licence vah Maia-3, sad figur a zvuků? | Podmínka zveřejnění obrazu | Ověření u autorů a ve zdrojích | F0 |
