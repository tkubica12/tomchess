# Požadavky

**Stav:** specifikace k realizaci, 20. 12. 2026. Popisuje cílový stav, ne hotovou aplikaci. Technické řešení je v [architektuře](architecture.md), pořadí realizace v [roadmapě](roadmap.md).

## 1. Cíl a uživatelé

TomChess je osobní šachová aplikace pro hru a výuku na webu a na Androidu. Inspiruje se službou chess.com, ale není její kopií. Je přizpůsobená malému okruhu začátečníků, kteří se chtějí rychle zlepšit.

**Měřítko úspěchu:** po partii hráč umí vysvětlit jednu důležitou chybu, najde lepší tah bez nápovědy a později pozná stejný motiv v jiné pozici. Aplikace proto propojuje čtyři kroky: **zahrát → pochopit → zkusit znovu → zopakovat později**.

| Kdo | Co z toho plyne |
|---|---|
| Vlastník a malý okruh pozvaných (rodina, přátelé) | Přihlášení jen přes Google a jen pro adresy ze seznamu povolených. Seznam je výhradně v konfiguraci nasazení, nikdy v repozitáři. |
| Začátečníci, zhruba 400–800 bodů v rapidu na chess.com | Obtížnost musí začínat velmi nízko a stoupat po malých krocích. Výklad musí být srozumitelný bez šachové terminologie. |
| Česky mluvící hráči | Rozhraní i výklad ve výchozím nastavení česky, v nastavení profilu lze přepnout na angličtinu (UI-10). Texty jsou připravené na další jazyky. |

### Priority

- **MVP:** nutné pro první použitelnou verzi (fáze F1 v [roadmapě](roadmap.md)).
- **F2–F5:** pozdější fáze: F2 profil a rating, F3 výuka, F4 gamifikace, F5 hra s přáteli.
- **Podmíněně:** o zařazení rozhodne uvedený průzkum.
- **Schválený plán:** rozhodnuto, pořadí je uvedené přímo u požadavku.

## 2. Hlavní scénáře

1. **První partie na telefonu.** Hráč otevře `sachy.tomasonline.net` v Chromu na Androidu, přihlásí se přes Google a přidá si aplikaci na plochu. Zvolí *Hrát 10+5* proti nejslabšímu soupeři a dohraje partii prsty.
2. **Návrat po uspání telefonu.** Uprostřed partie zamkne telefon. Po návratu aplikace načte ze serveru pozici a čas; hodiny mezitím běžely. Pokud čas mezitím vypršel, uvidí výsledek.
3. **Rozbor po partii.** Hned po konci vidí zápis a přehrávač. Rozbor se spustí automaticky i bez otevření přehrávače. Hodnocení a varianty nečekají na trenéra. Ten připraví shrnutí a výklad významných tahů obou stran, nezávisle na nejvýše třech klíčových momentech k procvičení. Výklad s radou se zobrazí rovnou i u běžného tahu. Hráč může zkusit lepší tah nebo se zeptat na vlastní nápad.
4. **Denní trénink.** Na deset minut zopakuje pozici ze své dřívější chyby a vyřeší dvě úlohy na motiv, který mu nejde. Body získá za samostatné řešení.
5. **Import historie.** Zadá své uživatelské jméno na chess.com nebo Lichess. Aplikace stáhne veřejné partie, rozebere je a ukáže první souhrn slabin s vyznačenou nejistotou.
6. **Hra s přítelem (F5).** Vyzve pozvaného hráče k partii 10+5. Po výpadku spojení oba vidí stejnou pozici a čas.
7. **Co kdybych zahrál jinak?** Hráč se v rozboru vrátí před chybu a táhne přímo na šachovnici jinak než v partii. Tím začne alternativní hra: soupeř odpoví a hraje se dál, dokud hráč nezvolí *Zpět k rozboru*. Trenér známkuje jeho tahy jako v tréninku. Původní partie zůstane beze změny a alternativní hru lze později dohrát.

## 3. Funkční požadavky

### 3.1 Přístup a účet

Požadavky AUTH a HTTPS v NF-5 platí pro hostovanou službu. Samostatný Docker Compose na `http://localhost:8080` má jediný místní profil bez přihlášení. Musí odmítnout cizí Host a Origin, chránit zápisy proti CSRF a uchovat data po obnově kontejnerů bez přístupu ke cloudovým partiím.

| ID | Požadavek | Priorita |
|---|---|---|
| AUTH-1 | Přihlášení výhradně přes Google na webu i v nainstalované PWA. | MVP |
| AUTH-2 | Přístup jen pro adresy ze seznamu povolených e-mailů. Seznam je v konfiguraci nebo tajemstvích nasazení, nikdy ve zdrojovém kódu, testech ani dokumentaci. Nepovolený účet dostane srozumitelné odmítnutí. | MVP |
| AUTH-3 | Server ověří podpis, vydavatele, publikum a expiraci tokenu Google a vyžaduje ověřený e-mail. Hráč je trvale identifikován neměnným Google `sub`, e-mail slouží jen k prvnímu spárování s povolenou adresou. | MVP |
| AUTH-4 | Každý hráč vidí jen vlastní partie, rozbory, profil a trénink. Odebrání ze seznamu zablokuje další přístup včetně existujících relací. | MVP |
| AUTH-5 | Odhlášení. Export vlastních dat (PGN a JSON) a smazání účtu včetně odvozeného profilu. | MVP: odhlášení, F2: export a smazání |

### 3.2 Hra a hodiny

| ID | Požadavek | Priorita |
|---|---|---|
| HRA-1 | Hra proti počítači s volbou barvy (bílé, černé, náhodně), soupeře, obtížnosti a tempa. Plné nastavení předvyplní poslední ostrou volbu, napoprvé ostrou partii 10+5 s losem barvy proti výchozímu soupeři. Rychlý start na úvodní obrazovce je vždy ostrá partie 10+5 s losem barvy proti soupeři z poslední ostré partie a uložené nastavení nemění. Rozehranou partii nabídne jako první volbu. | MVP |
| HRA-2 | Výchozí tempo 10+5: 600 s pro každou stranu a 5 s přírůstek za každý dokončený tah. Navíc hra bez času a další tempa. | MVP: 10+5 a bez času, F2: další tempa |
| HRA-3 | Hodiny počítá jen server. Čas začne běžet až po připravení partie i soupeře, ne během probouzení služby. Tah za 12 s na začátku partie ponechá 9:53. Přírůstek se přičte právě jednou; neplatný nebo opakovaně doručený tah čas nemění. Soupeři se počítá i doba výpočtu. | MVP |
| HRA-4 | Přepnutí aplikace, zamknutí telefonu ani výpadek sítě hodiny nezastaví. Po návratu klient převezme stav ze serveru. | MVP |
| HRA-5 | Úplná pravidla: rošáda, braní mimochodem, proměna na všechny čtyři figury, mat, pat, trojí opakování a pravidlo 50 tahů (na žádost), automatická remíza po pětinásobném opakování nebo 75 tazích, nedostatečný materiál, vzdání. Po vypršení času je remíza, pokud soupeř nemůže dát mat žádnou posloupností legálních tahů. | MVP |
| HRA-6 | V ostré partii (**Hrát**) není do konce hry dostupná žádná pomoc: hodnocení, doporučené tahy, rozbor, komentář, dotazy trenérovi ani vracení tahů. **Trénovat** dovolí vrátit tah, zapnout či vypnout živý komentář a hrát z odbočky. Trénink se do herního ratingu nepočítá. | MVP: oba režimy, F3: postupná nápověda |
| HRA-7 | Rozehranou partii lze otevřít na jiném zařízení. Hru bez času lze odložit a později obnovit. | MVP |
| HRA-8 | Partie se ukládá jako PGN. U časované partie se po každém tahu uloží i zbývající čas, aby šlo později vyhodnotit časovou tíseň. | MVP |

### 3.3 Soupeři a obtížnost

| ID | Požadavek | Priorita |
|---|---|---|
| BOT-1 | Hlavním soupeřem je [Maia-3](https://github.com/CSSLab/maia3). Je trénovaná na předpovídání tahů lidí dané úrovně, a proto hraje přirozeněji než oslabený klasický engine. | MVP |
| BOT-2 | Stockfish jako alternativní soupeř, pokud ho lze oslabit na úroveň začátečníků bez nepřirozených tahů. Kalibrace ukázala, že to nejde, proto začátečníkům hraje jen Maia. Omezený Stockfish je nejvyšší stupeň pro hráče, kteří chtějí přesnějšího soupeře. | MVP: jen nejvyšší stupeň |
| BOT-3 | Stupnice obtížnosti od úrovně úplného začátečníka po soupeře, který je výzvou i pro mírně pokročilé hráče. Každý vyšší stupeň je znatelně silnější. Každý stupeň má změřený odhad síly s nejistotou. Mapování stupňů na nastavení enginů určí průzkum kalibrace. | MVP |
| BOT-4 | Obtížnost se během partie nemění. Po partii smí aplikace navrhnout posun o stupeň, rozhoduje hráč. | MVP |
| BOT-5 | Soupeři s osobností: jméno, avatar, herní styl, odemykání. | F4 |

### 3.4 Šachovnice, ovládání a vzhled

| ID | Požadavek | Priorita |
|---|---|---|
| UI-1 | Jedna responzivní aplikace pro telefon na výšku i desktop, na Androidu instalovatelná jako PWA. Na šířce 360 CSS px se stránka vodorovně neposouvá. | MVP |
| UI-2 | Tah tažením i dvěma klepnutími nebo kliknutími. Puštění mimo desku tah zruší. Tažená figura je mírně nad prstem a stránka se během tažení neposouvá. | MVP |
| UI-3 | Výběr, legální cíle, poslední tah a šach se liší tvarem i barvou. Proměna nabízí všechny čtyři figury. Vzdání vyžaduje potvrzení, běžný tah ne. | MVP |
| UI-4 | Moderní čistý vzhled se světlým a tmavým režimem, plynulými animacemi a zvuky tahů. Později další sady figur a desek a volitelná haptická odezva na telefonu. | MVP: jeden motiv a zvuky, F4: sady a haptika |
| UI-5 | Na telefonu dominuje šachovnice: soupeř s hodinami nad ní, hráč s hodinami pod ní, historie a trenér ve vysouvacím panelu. Příchod komentáře nemění rozměr desky. | MVP |
| UI-6 | Přístupnost: ovládací prvky mimo desku alespoň 44 × 44 CSS px, ovládání klávesnicí, popis tahu a stavu pro čtečku obrazovky, respektování omezeného pohybu, dostatečný kontrast. | MVP |
| UI-7 | Při výpadku spojení zobrazí „Obnovuji spojení“ a odliší nepotvrzený tah. Po obnovení převezme stav ze serveru. | MVP |
| UI-8 | Volitelný tah předem (premove), ve výchozím stavu vypnutý. | F2 |
| UI-9 | Rozhraní česky. Všechny texty jsou v katalogu překladů, formát čísel a dat odpovídá jazyku. | MVP |
| UI-10 | **Volitelná angličtina.** Výchozím jazykem zůstává čeština. Jedno nastavení v profilu hráče přepne zároveň rozhraní, zápis tahů (české značky figur K, D, V, S, J, nebo anglické K, Q, R, B, N), výklad trenéra, texty rozborů a lekce. Ověřování šachových faktů (LLM-2, LLM-3) platí v obou jazycích stejně a varianty i známky jsou na jazyku nezávislé. Výklady se ukládají odděleně podle jazyka. Výklad starší partie v druhém jazyce vznikne až na vyžádání, bez hromadného přepočtu. Nový i nepřihlášený hráč vidí češtinu. | Po F3 |

### 3.5 Rozbor partie

| ID | Požadavek | Priorita |
|---|---|---|
| ROZ-1 | Po každé dokončené partii se automaticky zadá rozbor. Doběhne i po zavření aplikace. Ihned je dostupný zápis a přehrávač (vpřed, vzad, skok na tah), během zpracování je vidět průběh. Na mobilu se zápis posouvá se stránkou v obou směrech, klepnutí na tah vrátí hráče k desce. Na počítači se dlouhý zápis posouvá samostatně a sleduje vybraný tah. | MVP |
| ROZ-2 | Po výběru tahu ukazuje deska pozici po něm. Vyhlídky vyjadřují stejné hodnocení Stockfishe jako pruh a bod grafu, z pohledu hráče (mat 100 nebo 0 %). Zvlášť se ukazuje rozdíl materiálu. Obě hodnoty sledují i odbočky, otočení desky je nemění. V odbočce křivka zachová průběh partie, samostatný bod u kurzoru a popisek pro čtečku sledují právě zobrazenou pozici. Detail přes *?* vysvětlí výpočet i šipky. | MVP |
| ROZ-3 | Hodnocení každého tahu obou stran, nejen vybraných momentů: **brilantní, skvělý, nejlepší, výborný, dobrý, teorie, nepřesnost, chyba, hrubá chyba, promarněná šance**. Zobrazit důvod, přesnost jednotlivých tahů i partie a zvlášť označit vynucený tah či přehlédnutý mat. Viz [výpočty](#5-pojmy-a-výpočty). | MVP |
| ROZ-4 | Nejvýše tři klíčové momenty pro první průchod: povedené rozhodnutí, promarněná příležitost a situace k procvičení, pokud v partii skutečně nastaly. Ostatní tahy zůstanou dostupné. | MVP |
| ROZ-5 | *Procvičit tah* v *Klíčových chvílích* vrátí desku **před** rozhodnutí a skryje řešení. U vlastní nepřesnosti, chyby, hrubé chyby nebo promarněné šance je stejná volba i pod standardně sbaleným *Přehrát varianty*. Hráč může využít nápovědu, dostane hodnocení a po neúspěchu může *Zkusit znovu*. Uznává se i jiný dostatečně dobrý tah. | MVP |
| ROZ-6 | Přepínač větví ze stejné pozice: **Moje hra / Lepší pokračování / Tah člověka mé úrovně**. Poslední je předpověď Maie pro zvolenou úroveň, ne hlasování skutečných hráčů. Shodné tahy se nezdvojují. Každou větev lze krokovat i animovat 3–5 tahů dopředu a jedním klepnutím se vrátit do partie. | MVP, F2: přizpůsobení podle ratingu |
| ROZ-7 | Praktickou šanci z Maia-3 bez spolehlivé kalibrace pro začátečníky nezobrazujeme. Maia předpovídá tahy, nikoli výsledek hráče. | Odloženo |
| ROZ-8 | Stejný rozbor i pro importované partie. | F2 |
| ROZ-9 | **Alternativní hra:** v kterékoli pozici rozboru hráč táhne na šachovnici jinak než v partii, tažením i klepnutím. Od toho místa vznikne alternativní hra a soupeřův bot ze stejné partie odpovídá (u importu úroveň Maia nejbližší ratingu soupeře). Tah soupeřovou figurou znamená „co kdyby soupeř zahrál X“. Tah shodný s partií jen posune rozbor. Spodní navigace ukáže, že jde o alternativní hru, a nabídne *Zpět k rozboru* na místo odbočení. Hra je bez hodin a nepočítá se do ratingu, statistik ani profilu. Lze brát tahy zpět a procházet je. Poslední alternativní hru lze v prohlížeči dohrát. | MVP |
| ROZ-10 | **Hra za obě strany:** v alternativní hře lze vypnout *Soupeř odpovídá*. Hráč pak táhne za obě barvy a po každém tahu vidí hodnocení a nejlepší pokračování. Známky tahů, krátké komentáře trenéra a volný dotaz platí pro aktuální pozici alternativní hry. | MVP |

### 3.6 Trenér s jazykovým modelem

| ID | Požadavek | Priorita |
|---|---|---|
| LLM-1 | Jeden výklad na tah: co se povedlo nebo pokazilo, důsledek a přenositelná rada k danému motivu. Ve výchozí češtině tyká (UI-10). U teorie vysvětlí přínos i riziko v dané pozici. Odliší partii od hypotetické odpovědi, delší zápis se otevře až přes *Přehrát varianty*. Souhrn popíše začátek, silné i slabé stránky obou hráčů, doložený zlom, skutečný konec a plán pro příště. | MVP |
| LLM-2 | **Jazykový model šachy nepočítá.** Dostává jen strukturovaná fakta z enginů: hodnocení, WDL, nejlepší varianty, klasifikace tahů, taktické motivy a pravděpodobnosti tahů z Maie. Odkazuje na ně identifikátory. Tahy, výsledky ani čísla nesmí pocházet z volného textu modelu. | MVP |
| LLM-3 | Šachová fakta spočítá kód a model je jen vysvětluje. Materiál, struktura pěšců, napadené, kryté a vázané figury, pohyb, braní, šach, mat a vynucený tah vycházejí z desky v příslušném půltahu. Návrat a první vývin vyžadují historii figury. Model vybírá celé ověřené věty. Mimo citace projde jen omezený slovník a ověřené vzory. Procenta, skóre a počty jsou přípustné pouze citací pro příslušný tah nebo partii. Kód ověří varianty, hodnocení a tvrzení, že tah jinému zabrání (ten je pak nelegální nebo podle enginu jasně horší). Nelegální varianta se nikdy nezobrazí. Zamítnutou odpověď model přepíše podle důvodů zamítnutí, pak dostane hráč raději krátký výklad z ověřených tvrzení než ořezané torzo nebo syrový odkaz. | MVP |
| LLM-4 | Při výpadku modelu zůstane přehrávač, graf a ověřené varianty. Rozpracovaný výklad doplní kód z ověřených vět. Přerušenou přípravu lze obnovit bez přepočítání hotových tahů. | MVP |
| LLM-5 | V rozboru lze položit volnou otázku ke konkrétní pozici z partie nebo alternativní hry, například „Proč ne Jf3?“, „Co když udělám rošádu?“, „Je to oběť?“, „Co mi hrozí?“, „Jaký je tady plán?“ nebo „Můžu vzít pěšce?“. Server rozliší tah a stranu (3.d5, 2…e6, 2...e6, „po e6“), ověří legalitu a propočítá tah enginem. U otázky „místo X zahrát Y“ hodnotí Y; u nelegálního tahu vysvětlí proč (např. vazba). Otázku v běžných slovech, včetně hypotéz, nejdřív převede model na konkrétní tahy a varianty, Stockfish je spočítá a model odpoví nad spočtenými fakty. Kromě správnosti ověří, že odpověď pokrývá jednotlivé části otázky o daném tahu, poli či figuře. Otázka ano/ne začíná přímou odpovědí, i u „zabrání / dovolí“ (rozhoduje legalita pozdějšího tahu) a u dvojité otázky. Také záložní odpověď vychází z dotazu, včetně pozice před tahem a po něm, a skládá se ze spočtených faktů o dotazované variantě, nikdy jen „neumím“. Otázku mimo šachy trenér zdvořile odmítne. Odpověď se váže k původnímu dotazu i po přechodu na jinou pozici. | MVP |
| LLM-6 | Do modelu nejdou jména, e-maily ani účty hráčů, jen pozice, fakta z enginů a anonymní souhrn dovedností. | MVP |
| LLM-7 | Limit volání na hráče a den, mezipaměť výkladů podle verze rozboru a zadání a nižší priorita pro hromadný import. | MVP |
| LLM-8 | V tréninkové partii trenér po každém tahu krátce okomentuje situaci. Živé hodnocení je označeno jako rychlý odhad; hlubší rozbor po partii se může lišit. Hráč může živé komentáře kdykoli vypnout a znovu zapnout. Tah nečeká na výklad. V ostré partii nejsou komentáře dostupné vůbec. | MVP |

### 3.7 Profil hráče a rating

| ID | Požadavek | Priorita |
|---|---|---|
| PROF-1 | Herní rating TomChess metodou Glicko-2 z partií proti kalibrovaným soupeřům, odděleně podle tempa a s viditelnou nejistotou. Nejde o oficiální Elo FIDE ani rating chess.com. | F2 |
| PROF-2 | Hrubý odhad výkonu v jednotlivé partii z přesnosti a ztráty očekávaných bodů jako doplňkový údaj. | F2 |
| PROF-3 | Samostatný rating úloh. | F3 |
| PROF-4 | Slabá místa podle fáze partie, taktického motivu, časové tísně a zahájení. Vždy jako podíl chyb na skutečných příležitostech; u malého vzorku se zobrazí „zatím málo příkladů“. Profil vychází z doložitelných situací, ne z domněnek o úmyslu hráče. | F2 |
| PROF-5 | Hra s nápovědou, importované výsledky ani opakování známé pozice nezvyšují herní rating. | F2 |
| PROF-6 | Přehled pokroku v čase: rating, přesnost a nejčastější chyby. | F2 |

### 3.8 Výuka a trénink

| ID | Požadavek | Priorita |
|---|---|---|
| VYU-1 | Úlohy z vlastních chyb: pozice před chybou se opakuje v rostoucích intervalech, výchozí 1, 3, 7 a 14 dní. Po neúspěchu se interval zkrátí. | F3, v MVP jen *Procvičit tah* v rozboru |
| VYU-2 | Taktické úlohy z [databáze Lichess](https://database.lichess.org/) (CC0) vybrané podle ratingu a témat, ve kterých hráč chybuje. | F3 |
| VYU-3 | Zahájení: účel tahů obou stran, odbočky a volba plánu ve střední hře. Nejvýš pět vlastních rozhodnutí v části. Průchod i samostatné procvičení stejné větve se ukládají po každém kroku. Názvy a kódy podle [lichess-org/chess-openings](https://github.com/lichess-org/chess-openings) (CC0). | 0.8 |
| VYU-4 | Maty a obrana: mat jedním až třemi tahy, slabá pole f2 a f7, mat na poslední řadě, základní maty věží a dámou. U matu třetím tahem nejprve ukaž síť, pak nech hráče najít nejlepší obranu, vyřešit celý mat a pokračovat podle úspěšnosti. | 0.8 |
| VYU-5 | Koncovky: opozice, pěšcový průlom a základní věžové koncovky. Správnost řešení ověří tabulky Syzygy. | F3 |
| VYU-10 | Jak se rozhodnout: dvojice podobných pozic pro výměny a napětí, propočet braní, vazbu, odkrytí, mezitah, jezdce a střelce, řetězy a dvojpěšce. Hráč volí podle konkrétního cíle a přehraje si oba plány s průběžnou materiální bilancí. | 0.8 |
| VYU-6 | Krátký denní trénink: nejdřív opakování, potom nový motiv. Zlepšení se dokládá úspěchem v dosud neviděné pozici se stejným motivem, ne zapamatováním tahu. | F3 |
| VYU-7 | Nápověda na kliknutí v opakování chyb, úlohách a při volbě *Procvičit tah*: nejdřív myšlenka bez tahu, potom figura, nakonec řešení. Nápověda se odvozuje kódem z ověřeného řešení. Úspěch s nápovědou se počítá odděleně od samostatného: méně XP, úloha po nápovědě nemění rating (ani při neúspěchu), karta nepostoupí. | 0.5 |
| VYU-8 | Vysvětlení opravy chyby po pokusu i po *Ukázat řešení*: ze stejné výchozí pozice porovná nejlepší tah, hráčův pokus a tah z partie – co hráč získá nebo ztratí (i jen dočasně, obětí, která se vyplatí, za kompenzaci, nebo „všechno ztrácí, tohle nejméně“), jak pak podle počítače stojí (výhra, remíza, mat; i když materiál klame – „pěšce sice získáš, ale výhra se ztratí“), čím soupeř hned odpoví a jak to příště poznat. Pozná správný nápad ve špatném pořadí a řekne konkrétně, co se pořadím změní (třeba které pole soupeřova odpověď zabere a čím už druhá napadená figura nemůže ustoupit); blízké alternativy nevydává za jediný tah. Každá přehrávaná varianta končí podle výukové hodnoty, až je její pointa vidět (ne uprostřed výměny, na šachu ani těsně před klíčovou odpovědí, i když se dočasně ztracený materiál vrátí až později); když uložená varianta nestačí, Stockfish ji ve stejné větvi omezeně prodlouží, a co se neustálí, se ukáže v délce čitelné na mobilu s hodnocením počítače místo konečného materiálu. Text říká jen to, co ukazuje přehrávaná varianta, česky i anglicky, s minimem notace. Ostatní režimy délku variant nemění. | 0.6 |
| VYU-9 | Pozice dne: volitelná minilekce na 2–5 minut místo samostatné denní úlohy. Skutečná pozice z databáze Lichess (CC0), kde se nejlepší tah liší od tahu, který hráče jeho síly láká: lákavý tah určí Maia, obě varianty ověří Stockfish. Témata se střídají (slabina hráče, oběť, otrávená figura, obrana, tichý tah, dvojí úder, odlákání, koncovka – podle toho, co je k dispozici), obtížnost mírně roste s úspěšností bez nápovědy. Zadání vychází jen z posledního tahu soupeře a nic neprozradí. Řeší se jako běžná úloha (nápověda, řešení, rating a XP jako u denní úlohy); po úspěchu i neúspěchu krátce vysvětlí, proč řešení funguje, proč lákavý tah ne a jak to příště poznat, a teprve pak řekne téma (jen s oporou v tématech úlohy nebo ověřeným důvodem). Chyba po správném začátku se vysvětlí v pozici, kde nastala, i po novém načtení. Lákavý tah je předpověď Maia, ne změřený podíl hráčů. Bez Stockfishe lekce ukáže jen řešení z databáze bez hodnocení a zkusí to později znovu. Dnešní plán z dřívější verze se převede beze ztráty stavu. *Zkusit jinak* proti hrajícímu soupeři a *Zeptat se trenéra* nic neukládají a rating nemění. Česky i anglicky. | 0.6 |

### 3.9 Gamifikace

| ID | Požadavek | Priorita |
|---|---|---|
| GAM-1 | Body zkušeností (XP) a úrovně. Body i za rozbor prohrané partie a samostatnou opravu chyby, ne jen za výhry. | F4 |
| GAM-2 | Dobrovolná denní série. Vynechaný den nemaže naučený pokrok. | F4 |
| GAM-3 | Odznaky za milníky, například první mat, deset opravených chyb nebo zvládnuté zahájení. | F4 |
| GAM-4 | Denní úloha a závod v řešení úloh na čas (3 nebo 5 minut). | F4 |
| GAM-5 | Odemykání soupeřů s osobností (BOT-5). | F4 |
| GAM-6 | Žádný veřejný žebříček. Opakované odkliknutí stejné odpovědi nepřinese další body. | F4 |

### 3.10 Import historie

| ID | Požadavek | Priorita |
|---|---|---|
| IMP-1 | Import veřejných partií z chess.com ([Published-Data API](https://www.chess.com/news/view/published-data-api)) a [Lichess](https://lichess.org/api) po zadání uživatelského jména v aplikaci, případně nahrání souboru PGN. | F2 |
| IMP-2 | Uživatelská jména a stažené partie se ukládají jen k profilu hráče v databázi, nikdy do repozitáře, telemetrie ani zadání pro model. | F2 |
| IMP-3 | Před uložením náhled rozsahu (počet partií, období, tempa). Opakovaný import partie neduplikuje. | F2 |
| IMP-4 | Kontrola varianty (jen standardní šachy), barvy hráče, tempa a dostupnosti času. Chybějící čas je „neznámý“, ne nula. Partie s jiným tempem se vyhodnocují odděleně. | F2 |
| IMP-5 | Importované partie ovlivní analýzu slabých míst, ne herní rating TomChess. | F2 |

### 3.11 Hra s přáteli

| ID | Požadavek | Priorita |
|---|---|---|
| PVP-1 | Výzva pozvanému hráči k partii s volbou tempa. | F5 |
| PVP-2 | Živá hra přes WebSocket. Server je jediným zdrojem pravdy o pozici a hodinách; po obnovení spojení obě strany vidí totéž. | F5 |
| PVP-3 | Během partie nemá žádná strana přístup k rozboru, nápovědě ani enginu. | F5 |
| PVP-4 | Nabídka remízy, vzdání a odveta. | F5 |

## 4. Nefunkční požadavky

Číselné hodnoty jsou cíle k ověření v [průzkumech](roadmap.md#otevřené-otázky-a-průzkumy), ne naměřené výsledky.

| ID | Oblast | Požadavek | Priorita |
|---|---|---|---|
| NF-1 | Odezva | Při běžící službě potvrzení tahu hráče do 300 ms (p95, bez započtení sítě) a tah soupeře obvykle do 2 s. Tažení figury plynulé i na běžném telefonu. | MVP |
| NF-2 | Studený start | Otevření aplikace okamžitě probudí API. Cíl je méně než 30 s do připravenosti soupeře. Hodiny do té doby neběží a klient ukazuje průběh. | MVP |
| NF-3 | Úspora | API má 0–1 repliku. Heartbeat po 60 s jen na viditelné stránce při interakci v posledních 5 minutách, i u partie na čas. Odložená hra, nečinná karta ani síťové sondy API nebudí. Prodlevu od posledního požadavku do nuly řídí Express (naměřeno zhruba 6 minut, bez záruky). Samotný výpočet rozboru na pozadí API nepotřebuje. Viz [pravidla aktivity](architecture.md#heartbeat-a-vnitřní-kontrola). | MVP |
| NF-4 | Spolehlivost | Stav partie nikdy neexistuje jen v paměti. Každý tah se ukládá atomicky s revizí a příjem tahů je idempotentní. Po pádu instance se partie obnoví a selhání soupeře neznamená prohru hráče. | MVP |
| NF-5 | Bezpečnost | Jen HTTPS. Ověření tokenu Google na serveru, relace v cookie `HttpOnly` a `Secure`, ochrana proti CSRF, CORS jen pro web aplikace a kontrola oprávnění u každého objektu. Přístup ke službám Azure přes spravovanou identitu bez klíčů. Databáze a fronta nejsou dostupné z internetu. Žádná tajemství v repozitáři. | MVP |
| NF-6 | Soukromí | Veřejný repozitář neobsahuje jména, e-maily, uživatelská jména na šachových serverech, seznam povolených adres ani identifikátory prostředků Azure. Telemetrie používá jen interní identifikátory. | MVP |
| NF-7 | Přístupnost | WCAG 2.2 AA pro ovládací prvky mimo šachovnici: kontrast, ovládání klávesnicí, popisky. | MVP |
| NF-8 | Prostředí | Aktuální Chrome na Androidu (prohlížeč i nainstalovaná PWA) a aktuální Chrome, Edge, Firefox a Safari na desktopu. iOS není cílovou platformou, ale web na něm nesmí být nepoužitelný. | MVP |
| NF-9 | Lokalizace | Čeština jako výchozí jazyk. Výklad modelu v jazyce rozhraní podle nastavení v profilu (UI-10). | MVP |
| NF-10 | Náklady | Provoz pro malý okruh v řádu jednotek až nízkých desítek USD měsíčně bez jazykového modelu. Náklady modelu se měří a omezují limity (LLM-7). Původní síť ponechaná pro návrat má dál pevné náklady; oddělit je od nového provozu a podílu na sdílené Front Door. Viz [odhad](architecture.md#9-odhad-nákladů). | MVP |
| NF-11 | Licence | Projekt je pod AGPL-3.0. Aplikace v nabídce *O aplikaci* odkazuje na zdrojový kód přesně nasazené verze, jak vyžaduje čl. 13 licence. Licence závislostí, modelových vah, figur a zvuků se evidují. | MVP |
| NF-12 | Pozorovatelnost | Metriky odezvy tahů a soupeře, studených startů, délky rozboru, spotřeby a ceny modelu a odmítnutých tvrzení validace. Logy bez osobních údajů. | MVP |

## 5. Pojmy a výpočty

| Pojem | Definice |
|---|---|
| Hodnocení | Výstup Stockfishe v setinách pěšce, vždy z pohledu bílého bez ohledu na otočení desky. Kladná hodnota zvýhodňuje bílého. |
| WDL | Pravděpodobnosti výhry, remízy a prohry z [modelu WDL Stockfishe](https://github.com/official-stockfish/WDL_model). Popisují výsledky her enginů za podmínek kalibrace, ne šanci konkrétního člověka. |
| Očekávaný bod | Z pohledu hráče na tahu, výhra má hodnotu 1, remíza 0,5 a prohra 0. Pro známky, přesnost, graf a „vyhlídky“ se počítá z hodnocení křivkou Lichess `E = 1 / (1 + exp(−0,00368208 · cp))` (cp omezené na ±1000, mat 1 nebo 0). WDL Stockfishe je kolem vyrovnané pozice příliš strmé: pokles z +0,95 na +0,24 by stál 0,20 bodu (hrubá chyba), na křivce Lichess 0,065 (nepřesnost). |
| Ztráta tahu | `ΔE = E(nejlepší tah) − E(zahraný tah)` ze stejné pozice, pro stejného hráče a při stejném výpočetním rozpočtu. |
| Klasifikace | Výchozí prahy: nepřesnost od 0,05, chyba od 0,10 a hrubá chyba od 0,15 bodu. Odpovídají [prahům Lichess](https://github.com/lichess-org/lila/blob/master/modules/tree/src/main/Advice.scala) 0,1, 0,2 a 0,3 na škále šancí −1 až 1. TomChess je stejně jako Lichess počítá z hodnocení v pěšcích. |
| Přesnost tahu | Podle [vzorce Lichess](https://lichess.org/page/accuracy): `103,1668 · exp(−0,04354 · (W_před − W_po)) − 3,1669`, kde `W = 100 · E`. Čísla se blíží Lichess, se chess.com nejsou srovnatelná. |

**Jak číst známky:** samotná ztráta bodu nerozliší všech deset kategorií. Nejlepší tah určí výpočet, výborný a dobrý se liší odchylkou od něj. Pro známky *skvělý* a *brilantní* musí být doložený zvláštní důvod, například jediná záchrana nebo korektní oběť. *Teorie* vyžaduje shodu se známou variantou zahájení a *promarněná šance* doloženou nevyužitou příležitost. Přesná pravidla a přednost překrývajících se kategorií ověříme na vzorových pozicích. Známky nepřiděluje jazykový model.

**Příklad čtení pozice:** hraješ černými, materiál je vyrovnaný a Stockfish hodnotí pozici na −33 centipěšců z pohledu bílého. Vidíš materiál **0** a **Vyhlídky 53 %**. Stojíš o něco lépe. Neznamená to, že ve 53 partiích ze sta vyhraješ.

**Příklad výkladu (ilustrační, ne partie hráče):** po `1. e4 e5 2. Bc4 Nc6 3. Qh5` je na tahu černý. Trenér se zeptá: „Co ti hrozí na f7, když napadneš dámu?“ Přes *Přehrát varianty* může hráč porovnat:

- `3...Nf6? 4. Qxf7#`: jezdec sice napadne dámu, ale ta dá mat. Střelec z c4 kryje f7, takže král dámu nemůže vzít.
- `3...g6 4. Qf3 Nf6`: černý nejdřív přeruší útok dámy na f7. Po nové hrozbě z f3 jezdec na f6 zastoupí dámě cestu.

Do tréninku se přenese motiv: před vlastním útokem zkontroluj bezprostřední hrozbu soupeře. Uvedená obrana není bez měření označena za jedinou nejlepší.

## 6. Mimo rozsah první verze

- Nativní aplikace pro Android nebo iOS. PWA stačí a přehodnotí se jen při zásadním problému.
- Veřejná registrace, hledání náhodných soupeřů, turnaje, veřejné žebříčky a chat mezi hráči.
- Hlasové předčítání výkladu (TTS). Trenér odpovídá textem; zvuky tahů jsou samostatná funkce.
- Hra bez připojení k internetu. Možná později s Maiou a Stockfishem v prohlížeči, viz [roadmapa](roadmap.md#později-nebo-ke-zvážení).
- Varianty šachu jako Chess960 a import nestandardních partií.
- Detekce podvádění, placené funkce a reklamy.
- Věrná kopie rozhraní nebo obsahu chess.com.
