# Kalibrace obtížnosti soupeřů (spike)

Stav: prosinec 2026. Jde o měření pro rozhodnutí, jak nastavit soupeře v TomChess.
Nejde o implementaci aplikace.

Data hráčů v repozitáři nejsou. Je tu jen souhrn hráčů A a B, bez přezdívek, partií, pozic
a odkazů. Hodnocení „Elo“ u enginů jsou **nastavení enginů**. Nejsou to ratingy na Chess.com.

## Shrnutí

- **Aktualizace 22. 12. 2026:** aplikace používá strmější [žebříček v2](#žebříček-v2-22-12-2026).
  Stupně 1–3 jsou Maia 400 / 800 / 1500 s `T` = 1, stupně 4–7 Maia s nižší teplotou
  a `TopP` 0,9, stupeň 8 Stockfish `Skill Level` 6. Tabulka „Doporučený žebříček“ níže
  popisuje původní návrh.
- **Maia‑3 jde níž než oba hráči.** Šlo o stejné pozice z jejich partií. Maia‑3 5M
  s teplotou 1 udělala při `SelfElo` 0 / 400 / 600 / 800 / 1000 průměrně
  27 / 20 / 15 / 12 / 10 hrubých chyb na 100 tahů. Hráči na stejných pozicích udělali 10,3.
- **Stockfish 19 nejde dost nízko.** Nejslabší nastavení je `UCI_Elo` 1320, což je totéž
  co `Skill Level` 0. Udělá 5,8–6,7 hrubé chyby na 100 tahů. Rozpočet uzlů na tom nic
  nemění. V turnaji botů byl silnější než Maia‑3 s `SelfElo` 1500. Jeho tahy jsou méně
  „lidské“: lidský model jim dává průměrnou pravděpodobnost 0,21–0,23, tahům hráčů 0,36.
- **Hráči na škále Maia‑3.** Podle toho, jak dobře Maia předpovídá jejich tahy:

  | Hráč | Chess.com rapid | `SelfElo` Maia‑3 |
  |---|---:|---:|
  | A | 722, v analyzovaných partiích medián 779 | 1000 |
  | B v roce 2026 | ~455 | 700 |
  | B v letech 2022–2025 | ~155 | 500 |

  Podle počtu hrubých chyb hrají A a B 2026 silněji: A jako 1400–1600, B 2026 jako
  850–1100. U B z let 2022–2025 se obě metody shodují. Podrobnosti jsou v části
  [Kde jsou hráči](#kde-jsou-hráči-na-škále-maia3).
- **Hlavní ovladač je `SelfElo`.** Mezi 0 a 800 mění sílu výrazně. Nad 1000 už jen málo.
  V přímých zápasech po 20 partiích vyhrál silnější stupeň takto:

  | Zápas | Body silnějšího |
  |---|---:|
  | 400 proti 600 | 92,5 % |
  | 600 proti 800 | 87,5 % |
  | 800 proti 1000 | 67,5 % |
  | 1000 proti 1200 | 65 % |

  `OppoElo` má jen malý vliv. Modely 23M a 79M dávají téměř stejné odhady jako 5M
  a předpovídají tahy hráčů nejvýš o 3 procentní body lépe. Model 79M je přitom
  7–13× pomalejší. Model 5M tedy stačí.
- **Teplota a `TopP` jsou doplňkové ovladače.** `T` = 0 vždy hraje nejpravděpodobnější tah.
  Podle výchozí úrovně tím přidá zhruba 300–1000 bodů `SelfElo`, ale bot pak hraje
  deterministicky. `T` > 1 bota oslabí. `TopP` 0,8 ho posílí zhruba o 100–700 `SelfElo`
  a zachová pestrost tahů.
- **Pozor na výchozí volby upstream programu.** Spouštěče `maia3-5m` a další hrají
  s `T` = 0, tedy výrazně silněji a pořád stejně. Program `maia3-uci` bez volby
  `--use-uci-history` nevidí předchozí tahy, a hraje proto asi o 50–120 `SelfElo` slabší
  a méně lidsky. Žebříček níže platí pro `T` = 1 a skutečnou historii partie.
- **Doporučení:** Postavit žebříček na Maie‑3 5M s `T` = 1 a stupni `SelfElo`
  400 / 600 / 800 / 1000 / 1500 / 1800. Stockfish 19 používat vždy jako analytika.
  Jako soupeře ho nabízet jen jako „nelidského sparing partnera“ zhruba na úrovni
  Maia 1500–1800, ne jako začátečnický stupeň.
- **Výkon na CPU:** Maia‑3 5M přes ONNX Runtime, bez PyTorch:
  - 12–18 ms na tah (medián), 105 MB RAM;
  - model má 20 MB, wheel ONNX Runtime pro Linux 26,5 MB;
  - výstup se shoduje s PyTorch.

  Linuxový PyTorch ze schváleného zdroje stahuje závislosti CUDA. Komprimovaně má přes
  1,5 GB. Verze jen pro CPU je jen na `download.pytorch.org` a po instalaci má 718 MB.
  Pro ACA proto doporučujeme ONNX Runtime. Stockfish s oslabeným nastavením
  potřebuje 8–14 ms na tah. Rozbor s 200 000 uzly trvá asi 0,5 s na pozici a vlákno.

## Doporučený žebříček

Všechny stupně Maia‑3 používají model 5M, `Temperature` = 1, `TopP` = 1, skutečnou
historii partie a `OppoElo` 800. Odhad ratingu na Chess.com kombinuje dvě převodní
křivky z části [Kde jsou hráči](#kde-jsou-hráči-na-škále-maia3). Dolní mez vychází
z chybovosti, horní z věrohodnosti tahů. Kotvy jsou tři: B z let 2022–2025 (~155),
B v roce 2026 (~455) a A (~780).

| Stupeň | Nastavení | Elo v turnaji botů vůči Maia 1000 (90% interval) | Hrubé chyby na 100 tahů | Odhad Chess.com rapid | Jistota odhadu |
|---|---|---:|---:|---|---|
| 1 | Maia‑3, `SelfElo` 400 | −387 (−440 až −341) | 19,9 | pod 150 | nízká, pod nejslabším pozorovaným hráčem |
| 2 | Maia‑3, `SelfElo` 600 | −219 (−268 až −174) | 14,6 | 250–300 | střední, mezi kotvami ~155 a ~455 |
| 3 | Maia‑3, `SelfElo` 800 | −64 (−105 až −22) | 11,6 | 400–550 | střední, B v roce 2026 |
| 4 | Maia‑3, `SelfElo` 1000 | 0 | 10,3 | 500–800 | nízká až střední, A má jen 6 partií 10+5 |
| 5 | Maia‑3, `SelfElo` 1500 | +88 (44 až 143) | 8,6 | 800–1300 | nízká, extrapolace |
| 6 | Maia‑3, `SelfElo` 1800 | +168 (120 až 215) | 7,0 | 950–1600 | nízká, extrapolace |
| Sparring | Stockfish 19, `UCI_Elo` 1320, 2 000 uzlů | +108 (63 až 155) | 6,6 | síla zhruba stupně 5–6 | styl hry není lidský |

Poznámky k tabulce:

- Sloupec s hrubými chybami platí pro 756 stejných pozic z partií hráčů.
- Mezi stupni 1–3 jsou velké skoky. Mezi stupni 4–6 malé.
- Mezistupně `SelfElo` 500 a 700 dávají na stejných pozicích 17,0 a 12,8 hrubé chyby
  na 100 tahů. V turnaji botů měřeny nebyly. Krok 600 → 800 je velký: silnější stupeň
  uhrál 87,5 % bodů. Mezistupeň 700 proto může pomoci.
- Pokud bude potřeba jemnější krok nad stupněm 4, lze použít `SelfElo` 1000 a `TopP` 0,8.
  Na stejných pozicích to dává 7,8 hrubé chyby na 100 tahů. To odpovídá zhruba
  `SelfElo` 1700 při `T` = 1. V turnaji botů toto nastavení měřeno nebylo.

Úrovně pro jednotlivé hráče, pokud hrají jako Maia na odhadnuté úrovni:

| Úroveň | Hráč B (2026, `SelfElo` 700–1100) | Hráč A (`SelfElo` 1000–1600) |
|---|---|---|
| Na rozehrání | stupeň 2 | stupeň 3 |
| Vyrovnaná hra | stupeň 3 | stupeň 4, případně 5 |
| Výzva | stupeň 4 | stupeň 6 nebo Stockfish |

Odhad bodového zisku hráče podle přímých zápasů botů, 20 partií na dvojici:

| Hráč | Soupeř | Odhad bodů hráče |
|---|---|---:|
| B | stupeň 2 | 70–85 % |
| B | stupeň 4 | 25–35 % |
| A | stupeň 3 | 65–80 % |
| A | stupeň 6 nebo Stockfish 1320 | 30–40 % |

Jde o odhad z partií botů, ne o výsledky proti lidem. Konečné nastavení je potřeba
ověřit skutečnými partiemi 10+5. Pak sílu upravovat mezi partiemi tak, aby
vyrovnaná úroveň dávala hráči 40–60 % bodů.

## Žebříček v2 (22. 12. 2026)

Výchozí stupeň 5 v0.2.0 (`maia-800`, „Vyrovnaná hra“) byl pro hráče na úrovni A moc snadný.
Cíl v2: síle hráče A má odpovídat stupeň 2 nebo 3, vyšší stupně mají být výzvou a úroveň 1
má zůstat mírná pro úplné začátečníky.

### Proč byl stupeň 5 slabý

S kalibrací to v rozporu není. Kalibrace odhadla, že A uhraje proti Maia 800 65–80 %
bodů a vyrovnanou hru mu dá až `SelfElo` 1000–1500 (tabulka výše).
Aplikace však udělala z Maia 800 výchozí „Vyrovnanou hru“, a to odpovídá hráči B.
Druhý důvod je horní polovina žebříčku s `T` = 1. Je stlačená: mezi Maia 1000 a 1800 je
jen 215 bodů Elo (společný fit níže). Vzorkování s `T` = 1 totiž nechá i Maiu 1800 udělat
7 hrubých chyb na 100 tahů, lidé na stejných pozicích udělali 10,3. Nejsilnější stupeň
v0.2.0 tak byl pro A jen o málo silnější než on.

### Ovladače pro silnější stupně

Stejných 756 pozic jako výše, `OppoElo` 800 (`ladder_v2_positions.py`). „Lidskost“ je
průměrná pravděpodobnost tahu podle Maia‑3 5M na 1000, „nejčastější tah“ je průměrná
pravděpodobnost nejpravděpodobnějšího tahu po teplotě a `TopP`.

| Nastavení | Hrubé chyby na 100 tahů | ACPL | Lidskost | Nejčastější tah |
|---|---:|---:|---:|---:|
| Hráči (všechny partie) | 10,3 | 95,6 | 0,356 | – |
| Maia 1000, `T` 1 | 10,3 | 92,4 | 0,363 | 0,50 |
| Maia 1800, `T` 1 | 7,0 | 67,4 | 0,354 | 0,51 |
| Maia 1300, `T` 0,7, `TopP` 0,9 | 6,2 | 60,0 | 0,459 | 0,73 |
| Maia 1500, `T` 0,5, `TopP` 0,9 | 5,0 | 50,3 | 0,477 | 0,84 |
| Maia 2000, `T` 0,5, `TopP` 0,9 | 3,3 | 34,5 | 0,440 | 0,85 |
| Maia 2500, `T` 0,3, `TopP` 0,9 | 3,2 | 31,4 | 0,419 | 0,94 |
| Maia 2500, `T` 0 | 3,2 | 31,5 | 0,424 | 1,00 |
| Stockfish `Skill Level` 2, 5 000 uzlů | 4,8 | 52,8 | 0,223 | – |
| Stockfish `Skill Level` 4, 10 000 uzlů | 2,7 | 38,4 | 0,234 | – |
| Stockfish `Skill Level` 6, 20 000 uzlů | 1,4 | 32,2 | 0,235 | – |

Nižší teplota a `TopP` 0,9 odstraní náhodné hrubé chyby a tahy jsou přitom lidštější
než s `T` = 1. Maia‑3 se nad `SelfElo` 2000 zastaví zhruba na 3 hrubých chybách na 100 tahů.
Silnějšího soupeře dá jen Stockfish.

### Turnaj botů v2

16 botů, každá dvojice 10 zahájení × 2 barvy, 2 400 partií (`bot_games.py --preset v2`).
Zahájení tvoří čtyři půltahy Maia 1500 s `T` = 1. Šest nastavení hrálo i v prvním turnaji
(1 820 partií), proto oba turnaje počítá jeden Bradley‑Terryho fit (`ladder_v2_fit.py`,
4 220 partií, 300 bootstrapů). Maia 800 vyšla v obou turnajích samostatně stejně: −64 bodů
vůči Maia 1000.

| Bot | Elo vůči Maia 1000 | Škála TomChess (Maia 800 = 600) | 90% interval |
|---|---:|---:|---|
| Maia 400 | −400 | 265 | 229–295 |
| Maia 800 | −65 | 600 | kotva |
| Maia 1000 | 0 | 665 | 629–700 |
| Maia 1500 | +103 | 768 | 732–803 |
| Stockfish `UCI_Elo` 1320, 2 000 uzlů | +135 | 800 | 765–832 |
| Maia 1000, `T` 0,7 | +157 | 822 | 783–865 |
| Maia 1800 | +215 | 879 | 849–912 |
| Maia 1300, `T` 0,7, `TopP` 0,9 | +247 | 911 | 868–951 |
| Stockfish `Skill Level` 2, 5 000 uzlů | +365 | 1 029 | 983–1 069 |
| Maia 1500, `T` 0,5, `TopP` 0,9 | +372 | 1 037 | 996–1 076 |
| Maia 1800, `T` 0,5, `TopP` 0,9 | +458 | 1 123 | 1 084–1 168 |
| Maia 2000, `T` 0,5, `TopP` 0,9 | +497 | 1 162 | 1 121–1 201 |
| Stockfish `Skill Level` 4, 10 000 uzlů | +539 | 1 204 | 1 157–1 253 |
| Maia 2200, `T` 0,5, `TopP` 0,9 | +566 | 1 230 | 1 182–1 276 |
| Maia 2500, `T` 0,3, `TopP` 0,9 | +611 | 1 275 | 1 228–1 328 |
| Stockfish `Skill Level` 6, 20 000 uzlů | +701 | 1 366 | 1 316–1 416 |

### Nový žebříček

![Žebříček před a po](results/ladder_v2.png)

| Stupeň | v0.2.0 | Škála | v2 | Škála | Očekávané body A (775) |
|---:|---|---:|---|---:|---:|
| 1 | Maia 400 | 277 | Maia 400 | 265 | 95 % |
| 2 | Maia 500 | 361 | Maia 800 (výchozí) | 600 | 73 % |
| 3 | Maia 600 | 445 | Maia 1500 | 768 | 51 % |
| 4 | Maia 700 | 522 | Maia 1300, `T` 0,7, `TopP` 0,9 | 911 | 31 % |
| 5 | Maia 800 (výchozí) | 600 | Maia 1500, `T` 0,5, `TopP` 0,9 | 1 037 | 18 % |
| 6 | Maia 1000 | 664 | Maia 2000, `T` 0,5, `TopP` 0,9 | 1 162 | 10 % |
| 7 | Maia 1500 | 752 | Maia 2500, `T` 0,3, `TopP` 0,9 | 1 275 | 5 % |
| 8 | Maia 1800 | 832 | Stockfish `Skill Level` 6, 20 000 uzlů | 1 366 | 3 % |

- Kroky mezi stupni 2–8 jsou 168, 143, 126, 125, 113 a 91 bodů. Silnější stupeň tak čeká
  62–73 % bodů, dříve nad stupněm 5 jen 59–62 %.
- Mezi stupni 1 a 2 je skok 335 bodů. Za stupeň 2 pro hráče A a „vyrovnanou hru“ pro B
  (Maia 800) se platí tím, že pro úplné začátečníky zbyl jen stupeň 1.
- Stupně 4–7 hrají první čtyři půltahy s `T` = 1 a `TopP` 1 (`openingPlies`). Bez toho
  odpovídaly na stejné zahájení pořád stejně, v ukázkové pozici 15 × z 15 stejným tahem.
  S tím mají 4–6 různých odpovědí na 1. e4. Odpovídá to i podmínkám turnaje.
- Stockfish nahoře je o 91 bodů silnější než nejsilnější Maia. Jeho chyby nevypadají lidsky
  (lidskost 0,235), ale jako vrcholový stupeň to nevadí.
- V aplikaci hrají všechny stupně za 40–70 ms (Maia), Stockfish za 70–115 ms (medián).

Jistota: pořadí a velikost kroků mezi boty jsou spolehlivé (intervaly kolem ±40 bodů).
Převod na lidskou sílu je nejistý. Síla A (775) je střed odhadu z kalibrace (65–80 % bodů
proti Maia 800, tedy 710–840) a turnaje botů mohou škálu proti lidem stlačovat.
Po zhruba pěti partiích na stupeň je potřeba žebříček
ověřit.

## Data

| Profil | Partie | Rozhodnutí | Medián vlastního ratingu | Poznámka |
|---|---:|---:|---:|---|
| A · Chess.com, celkem | 8 | 266 | 779 | 6× 10+5 (2026), 1× 10+0 a 1× 20+0 (2023) |
| A · Chess.com, 10+5 | 6 | 190 | 779 | současná úroveň |
| B · Chess.com, celkem | 82 | 2 099 | 205 | 9× 10+5, 72× 10+0, 1× 20+0 |
| B · Chess.com, 10+5 | 9 | 381 | 455 | jen prosinec 2026 |
| B · Chess.com, 10+0 | 72 | 1 679 | 192 | 50 her z roku 2022, 20 z roku 2026 |
| B · Chess.com, 2026 | 29 | 970 | 455 | současná úroveň, 10+0 i 10+5 |
| B · Chess.com, 2022–2025 | 53 | 1 129 | ~155 | rating 100–240 |
| B · Lichess, rapid | 5 | 129 | 1 260 | provizorní rating, jen informativně |

Jak byla data připravena:

- **Zdroj:** veřejné měsíční archivy Chess.com a export her z Lichess. Použity byly
  jen hodnocené standardní rapid partie s PGN.
- **Počty:** shodují se s předchozím průzkumem. A má 8 záznamů, B 82. Z toho je 6 a 9
  partií 10+5.
- **Duplicity:** 2 partie jsou společné pro A i B. Každý hráč z nich přispívá jen svými
  tahy. Další duplicity ani neplatné PGN se nenašly. Celkem jde o 93 jedinečných partií.
- **Lichess:** profil B má 104 partií, ale jen 13 hodnocených a z nich 5 rapid. Rating
  rapid 1066 je provizorní, proto ho výpočty nepoužívají jako kotvu.
- **Tempo a období:** u hráče B nelze tempo oddělit od období. Partie 10+0 jsou převážně
  z roku 2022, kdy měl B rating 100–240. Proto má B samostatný profil pro rok 2026.
  Celkový profil B směšuje dvě úrovně.
- **Časová tíseň:** hodiny jsou u všech tahů. Pod 60 s klesl jen hráč A, a to ve 2 tazích.
  B neměl nikdy méně než 87 s. Chyby tedy nevznikají v časové tísni.
- **Vynechané tahy:** tahy s jediným legálním tahem se nepočítají nikde.

## Metoda

Každý tah, lidský i engine, hodnotí **referenční Stockfish 19**. Používá 200 000 uzlů
a 1 vlákno, takže rozdíly dělá tah, ne hloubka rozboru. Kategorie chyb jsou stejné
jako na Lichess:

- **Šance na výhru** se počítá jako `2 / (1 + exp(−0,00368208 · cp)) − 1`.
- **Nepřesnost, chyba a hrubá chyba** znamenají pokles šancí o ≥ 0,1 / 0,2 / 0,3.
  To je 5 / 10 / 15 procentních bodů pravděpodobnosti výhry.
- **Maty** se hodnotí pravidly `MateAdvice` z Lichess.
- **ACPL** je průměrná ztráta v centipěšcích. Hodnocení se omezuje na ±1000.

Použité postupy:

1. **Profil hráče.** Počty chyb na 100 tahů a ACPL podle tempa, období a fáze partie.
   Intervaly spolehlivosti jsou bootstrap přes celé partie.
2. **Stejné pozice.** Vzorek obsahuje 756 rozhodnutí, nejvýše 350 na profil. Stockfish
   ohodnotil **všechny legální tahy** v každé pozici, celkem 20 462 tahů.
   - Maia: výsledek je přesná střední hodnota přes rozdělení jejích tahů, bez náhodného
     šumu.
   - Stockfish: 4 vzorky na pozici.
   - Bot tak dostane přesně stejné zadání jako člověk: pozici a historii **před**
     skutečným tahem.
   - Modely 23M a 79M a režim bez historie prošly stejnými testy. Na stejných pozicích
     ale jen s menším výběrem hodnot `SelfElo`.
3. **Věrohodnost tahů.** Pro `SelfElo` 0–2500 po 100 bodech se spočítá průměrný
   logaritmus pravděpodobnosti, kterou Maia dává skutečnému tahu hráče. Počítá se ze
   všech 2 494 rozhodnutí. Maximum odhaduje, na jaké úrovni hráč hraje „podobně“.
   Interval je bootstrap přes partie. Pro kontrolu se zvlášť počítá nejnovějších 30 %
   partií.
4. **Turnaj botů.** 14 hráčů hrálo každý s každým, celkem 1 820 partií.
   - Každá dvojice odehrála 10 zahájení, každé oběma barvami.
   - Zahájení tvoří první 4 půltahy, které náhodně vybrala Maia 1500.
   - Výsledky převádí na relativní Elo model Bradley–Terry s kotvou Maia 1000 = 0.
     Jako slabá apriorní informace slouží 1 virtuální remíza na dvojici. Interval je
     bootstrap.
   - Partie trvaly v mediánu 50–60 půltahů a 86 % skončilo matem. Žádná partie
     nenarazila na limit délky.

## Výsledky

### Profily hráčů

Hodnotil referenční Stockfish 19 se 200 000 uzly. Nepřesnosti, chyby a hrubé chyby
jsou na 100 tahů.

| Profil | Tahů | ACPL (90% interval) | Nepřesnosti | Chyby | Hrubé chyby (90% interval) | Nejlepší tah |
|---|---:|---|---:|---:|---|---:|
| A, celkem | 266 | 100,7 (77,8–130,5) | 13,2 | 7,9 | 10,9 (8,1–15,2) | 35 % |
| A, 10+5 | 190 | 107,9 (83,7–144,4) | 11,1 | 10,0 | 12,6 (9,2–19,1) | 33 % |
| B, celkem | 2 099 | 105,3 (93,8–118,3) | 10,6 | 5,3 | 11,7 (10,2–13,4) | 26 % |
| B, 2026 | 970 | 71,1 (59,2–83,8) | 8,4 | 4,5 | 8,7 (6,8–10,8) | 32 % |
| B, 2022–2025 | 1 129 | 134,6 (117,8–154,2) | 12,5 | 5,9 | 14,3 (12,1–16,9) | 21 % |
| B, 10+5 | 381 | 62,0 (52,9–73,4) | 7,1 | 5,5 | 6,6 (5,3–7,7) | 34 % |
| B, 10+0 | 1 679 | 115,8 (101,1–130,3) | 11,3 | 5,3 | 12,8 (10,9–14,8) | 24 % |
| B, Lichess | 129 | 62,7 (48,5–86,1) | 14,7 | 6,2 | 5,4 (3,1–9,1) | 29 % |

Hráč B se mezi lety 2022 a 2026 výrazně zlepšil. Počet hrubých chyb klesl ze 14,3 na 8,7.
Hráč A má i přes vyšší rating více hrubých chyb než B v roce 2026. Důvodem může být
silnější soupeř: v partiích 10+5 mají soupeři A medián 766, soupeři B 453. Roli hraje
i malý vzorek, jen 6 partií. Podrobnosti po fázích partie jsou v
[`results/human_profiles.json`](results/human_profiles.json).

### Maia‑3: rozsah, nejnižší síla a ovladače

**Rozsah.** Upstream UCI přijímá `SelfElo` i `OppoElo` v rozsahu 0–5000.
Model kóduje hodnocení plynulou lineární kombinací dvou naučených vektorů.
Číslo neznamená rating na Chess.com. Hodnoty pod úrovní trénovacích dat jsou extrapolace.

**Nejnižší síla.** Při `SelfElo` 0 hraje Maia jen o málo lépe než náhodné tahy.

- Proti náhodnému hráči uhraje 60 % bodů.
- V turnaji botů má −488 Elo, náhodný hráč −591.
- Z výchozí pozice hraje 1.a4 v 6,5 % případů.

Kontrolní pozice je léčka 1.e4 e5 2.Bc4 Nc6 3.Qh5 Nf6??. Pravděpodobnost matu 4.Qxf7#
podle `SelfElo` ([`maia_spot_check.py`](maia_spot_check.py)):

| `SelfElo` | 0 | 200 | 400 | 600 | 800 | 1000 | 1500 |
|---|---:|---:|---:|---:|---:|---:|---:|
| P(Qxf7#) | 0,12 | 0,20 | 0,54 | 0,87 | 0,89 | 0,84 | 0,86 |

![Hrubé chyby podle SelfElo](results/blunders_vs_elo.png)

Levý graf ukazuje všech 756 pozic. Pravý graf ukazuje Maiu na pozicích jednotlivých
profilů. Vodorovná čára je počet hrubých chyb samotného hráče na týchž pozicích.
Průsečík s křivkou je odhad „podle chybovosti“ v části
[Kde jsou hráči](#kde-jsou-hráči-na-škále-maia3).

**`SelfElo` na stejných pozicích.** Model 5M, `OppoElo` 800, `T` = 1:

| `SelfElo` | Hrubé chyby / 100 | ACPL | Shoda s lidským modelem |
|---|---:|---:|---:|
| 0 | 27,2 | 236 | 0,16 |
| 200 | 24,7 | 214 | 0,19 |
| 400 | 19,9 | 174 | 0,24 |
| 600 | 14,6 | 130 | 0,31 |
| 800 | 11,6 | 103 | 0,35 |
| 1000 | 10,3 | 92 | 0,36 |
| 1200 | 9,7 | 88 | 0,36 |
| 1500 | 8,6 | 80 | 0,36 |
| 1800 | 7,0 | 67 | 0,35 |
| 2000 | 6,1 | 60 | 0,35 |
| lidé | 10,3 | 96 | 0,36 |

„Shoda s lidským modelem“ je průměrná pravděpodobnost zvoleného tahu podle Maia‑3 5M
na úrovni 1000. Tato míra Maiu přirozeně zvýhodňuje. Spolehlivě ale ukazuje, že tahy
Stockfishe jsou méně lidské.

**`OppoElo`.** Rozdíl mezi `OppoElo` 800 a `OppoElo` = `SelfElo` je nejvýš 1,3 hrubé chyby
na 100 tahů. Nad 1000 hraje Maia při stejném `OppoElo` o něco silněji. Doporučení:
nastavit `OppoElo` na odhadovanou úroveň hráče.

![Teplota a TopP](results/maia_temperature_topp.png)

**Teplota a `TopP`.** Hrubé chyby na 100 tahů:

| `SelfElo` | T = 0 | T = 0,85 | T = 1 | T = 1,15 | T = 1,3 | TopP 0,95 | TopP 0,8 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 400 | 12,7 | 18,4 | 19,9 | 21,2 | 22,4 | 18,9 | 16,9 |
| 600 | 8,9 | 13,3 | 14,6 | 16,0 | 17,3 | 13,5 | 11,5 |
| 800 | 7,7 | 10,5 | 11,6 | 12,7 | 13,9 | 10,5 | 9,1 |
| 1000 | 7,0 | 9,3 | 10,3 | 11,4 | 12,5 | 9,2 | 7,8 |
| 1200 | 6,3 | 8,7 | 9,7 | 10,8 | 12,0 | 8,6 | 6,8 |

Co z toho plyne:

- `T` = 0 zvyšuje sílu nejvíc. V turnaji botů měla Maia 800 s `T` = 0 +143 Elo, tedy víc
  než Maia 1500 s `T` = 1. Takový bot ale v dané pozici hraje vždy stejně.
- `T` = 1,3 sílu sníží zhruba o 100–400 `SelfElo`. Čím vyšší výchozí úroveň, tím víc.
- `TopP` 0,8 odřízne nepravděpodobné tahy. Bota posílí o 100–700 `SelfElo`, nejvíc na
  vyšších úrovních.
- Pro hlavní obtížnost proto doporučujeme `T` = 1 a měnit `SelfElo`.

**23M a 79M proti 5M.** Větší modely hrají na stejných pozicích téměř stejně a hráče
umístí na škále stejně, nejvýš o 100 bodů jinak. Předpověď tahů hráčů zlepší jen málo.
Model 79M byl měřen skriptem [`maia3_extra.py`](maia3_extra.py), výsledky jsou v
[`results/maia3_extra.json`](results/maia3_extra.json).

Hrubé chyby na 100 tahů na stejných 756 pozicích, `OppoElo` 800, `T` = 1:

| `SelfElo` | 0 | 400 | 600 | 800 | 1000 | 1500 | 1800 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 5M | 27,2 | 19,9 | 14,6 | 11,6 | 10,3 | 8,6 | 7,0 |
| 23M | – | 18,9 | – | 11,5 | – | 8,9 | – |
| 79M | 25,1 | 18,8 | 14,2 | 11,5 | 10,6 | 9,0 | 8,0 |

Odhad hráčů podle věrohodnosti tahů a shoda nejpravděpodobnějšího tahu:

| Profil | 5M | 23M | 79M |
|---|---|---|---|
| A, celkem | 1000 · 57,5 % | 1000 · 58,3 % | 1000 · 58,3 % |
| B, 2026 | 700 · 54,8 % | 800 · 54,5 % | 800 · 55,1 % |
| B, 2022–2025 | 500 · 38,4 % | 500 · 41,4 % | 500 · 40,8 % |
| B, Lichess | 700 · 48,1 % | 700 · 48,1 % | 700 · 48,1 % |

- 79M má mírně plošší křivku: na dně o 1–2 hrubé chyby méně, nahoře o 0,4–1 víc.
- Podle chybovosti vychází A u 79M na ~1550, B 2026 na ~770 a B z let 2022–2025 na ~500.
  U 5M je to 1510, 840 a 500.
- Shoda tahů se zlepší o −0,5 až +2,4 procentního bodu, podobně jako u 23M.
- Model 79M je přitom 7–13× pomalejší a potřebuje 3–4× víc paměti. Viz
  [Výkon](#výkon-paměť-a-velikost-podklad-pro-aca).
- Pro TomChess tedy stačí 5M. Větší model nepřinese viditelně lidštější hru.

**Historie partie a výchozí volby upstream UCI.** Maia‑3 dostává kromě aktuální pozice
i 7 předchozích. Upstream program `maia3-uci` je ale bez volby `--use-uci-history`
nepoužívá: místo nich opakuje aktuální pozici. Spouštěče `maia3-5m`, `maia3-23m`
a `maia3-79m` navíc přidávají `--temperature 0`. Oba výchozí stavy mění kalibraci.

Model 5M bez historie, ostatní nastavení stejná:

| `SelfElo` | 0 | 400 | 600 | 800 | 1000 | 1500 | 1800 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Hrubé chyby / 100, s historií | 27,2 | 19,9 | 14,6 | 11,6 | 10,3 | 8,6 | 7,0 |
| Hrubé chyby / 100, bez historie | 29,4 | 22,6 | 16,1 | 12,2 | 10,7 | 9,1 | 7,3 |
| Odpovídá `SelfElo` s historií | 0 | ~300 | ~540 | ~750 | ~900 | ~1380 | ~1750 |

- Bez historie je Maia slabší, zhruba o 50–120 `SelfElo`.
- Hůř předpovídá tahy hráčů, o 3,4–6,5 procentního bodu. Například u A klesne shoda
  z 57,5 % na 53,0 %, u B 2026 z 54,8 % na 50,1 %.
- Odhady hráčů zůstanou do 100 bodů stejné.
- Žebříček v této zprávě platí **s historií a s `T` = 1**. Backend má proto Maii
  posílat celou partii: buď vlastním kódováním jako
  [`maia3_encoding.py`](maia3_encoding.py), nebo přes `maia3-uci --use-uci-history`
  a příkaz `position startpos moves …`. Teplotu nastavit výslovně.

### Kde jsou hráči na škále Maia‑3

![Věrohodnost tahů hráčů](results/maia_likelihood.png)

Sloupce:

- **Věrohodnost:** `SelfElo` s nejvyšší věrohodností skutečných tahů hráče, s 90% intervalem.
- **Hrubé chyby:** `SelfElo`, při kterém má Maia na stejných pozicích stejný počet hrubých
  chyb jako hráč.
- **ACPL:** totéž pro ACPL.
- **Shoda tahu:** jak často Maia na nejlepší úrovni zvolí jako nejpravděpodobnější
  přesně tah hráče.

| Profil | Medián ratingu | Věrohodnost | Hrubé chyby | ACPL | Shoda tahu |
|---|---:|---|---:|---:|---:|
| A, celkem | 779 | 1000 (900–1000) | 1510 | 1610 | 57,5 % |
| A, 10+5 | 779 | 1000 (900–1000) | 1430 | 1620 | 57,9 % |
| B, 2026 | 455 | 700 (700–800) | 840 | 1120 | 54,8 % |
| B, 2022–2025 | ~155 | 500 (400–500) | 500 | 480 | 38,4 % |
| B, 10+5 | 455 | 800 (700–900) | 980 | 1100 | 55,1 % |
| B, celkem | 205 | 600 (500–600) | 620 | 640 | 44,4 % |
| B, Lichess | 1 260 | 700 (600–800) | 1860 | 1020 | 48,1 % |

Hodnoty jsou pro Maia‑3 5M s `OppoElo` = `SelfElo`. Pro `OppoElo` 800 i pro modely 23M
a 79M vychází věrohodnost stejně, nejvýš o 100 bodů jinak. Modely 23M a 79M dávají B 2026
hodnotu 800.

Shoda s chybovostí se počítá jen na vzorku pozic profilu: 163 pozic u B 2026, 198 u B
v letech 2022–2025. Na tomto vzorku má B 2026 10,4 hrubé chyby na 100 tahů. Na všech
970 tazích je to 8,7. Výsledky jsou v
[`results/summary.json`](results/summary.json) a
[`results/maia_likelihood.json`](results/maia_likelihood.json).

Jak to číst:

- Věrohodnost dává stejné pořadí hráčů jako jejich rating: ~155 → 500, ~455 → 700,
  ~780 → 1000. Shoduje se i s vývojem: B v novějších partiích vychází výš než ve
  starších.
- U hráče B v letech 2022–2025 se všechny tři metody shodují na 500.
- U A a B 2026 vychází podle chybovosti vyšší `SelfElo` než podle věrohodnosti:
  - A: věrohodnost 1000, hrubé chyby 1430–1510, ACPL 1610.
  - B 2026: věrohodnost 700, hrubé chyby 840, ACPL 1120.

  Hráči tedy volí tahy jako Maia na nižší úrovni, ale hrubých chyb dělají méně.
  Chybovost má široký interval. Křivka chyb je nad 1000 plochá, takže malá změna počtu
  chyb znamená velký posun `SelfElo`.
- V turnaji botů je rozdíl mezi Maia 1000 a 1500 jen 88 Elo. Rozpor obou metod tedy
  odpovídá zhruba jednomu stupni žebříčku.

### Stockfish 19

Ověřeno spuštěním `sf_19`: `UCI_Elo` má rozsah 1320–3190 a `Skill Level` rozsah 0–20.

Jak Stockfish oslabuje hru (zdrojový kód `search.h` a `search.cpp`):

- `UCI_Elo` se převádí na úroveň vzorcem
  `clamp(((37,2473·e − 40,8525)·e + 22,2943)·e − 0,311438, 0, 19)`,
  kde `e = (Elo − 1320) / 1870`. **`UCI_Elo` 1320 je tedy přesně `Skill Level` 0.**
- Oslabený Stockfish počítá nejméně 4 varianty (`MultiPV`).
- Tah vybere jednou, v hloubce `1 + úroveň`, náhodně podle vzorce se slabostí
  `120 − 2·úroveň`.
- Proto omezení uzlů na nejnižší úrovni nic nemění. Totéž platí pro `movetime`: hloubku 1
  Stockfish dosáhne i za 10 ms (ověřeno níže).
- Škála `UCI_Elo` je ukotvená k žebříčku enginů CCRL Blitz, ne k lidským ratingům.

Výsledky na stejných pozicích, 4 vzorky na pozici:

| Nastavení | Hrubé chyby / 100 | Chyby / 100 | ACPL | Shoda s lidským modelem |
|---|---:|---:|---:|---:|
| `UCI_Elo` 1320, 2 000 uzlů | 6,6 | 4,8 | 69 | 0,22 |
| `Skill Level` 0, 100 uzlů | 6,2 | 3,6 | 64 | 0,23 |
| `Skill Level` 0, 500 uzlů | 6,7 | 4,6 | 70 | 0,21 |
| `Skill Level` 0, 2 000 uzlů | 6,0 | 3,9 | 67 | 0,21 |
| `Skill Level` 0, 20 000 uzlů | 5,8 | 4,2 | 63 | 0,22 |
| `Skill Level` 0, `movetime` 10 ms | 6,1 | 4,5 | 67 | – |
| `Skill Level` 0, `movetime` 100 ms | 6,4 | 4,2 | 68 | – |
| `UCI_Elo` 1320, `movetime` 100 ms | 5,9 | 4,2 | 65 | – |
| `Skill Level` 3, 2 000 uzlů | 3,2 | 2,8 | 41 | 0,25 |
| `Skill Level` 6, 5 000 uzlů | 2,0 | 1,6 | 32 | 0,24 |
| plná síla, 1 uzel nebo hloubka 1 | 3,0 | 2,5 | 38 | 0,30 |
| plná síla, 100 uzlů | 2,5 | 2,2 | 37 | 0,29 |
| lidé | 10,3 | 6,6 | 96 | 0,36 |
| Maia‑3 1000 | 10,3 | 5,4 | 92 | 0,36 |

Závěry:

- Nejslabší Stockfish udělá zhruba polovinu hrubých chyb hráčů. Odpovídá Maie
  kolem `SelfElo` 1800–2000.
- Je nejméně lidský ze všech nastavení. Silné tahy střídá s náhodnými chybami, a ty se
  podobají lidským méně než tahy Maii na stejné síle.
- Plná síla s 1 uzlem dělá jen 3 hrubé chyby na 100 tahů. „Skill 0“ je tedy slabší než
  hledání do hloubky 1, ale ne dost slabý.
- Ani časový limit sílu nesníží. `movetime` 10 ms i 100 ms dává při `Skill Level` 0 stejně
  hrubých chyb jako limit uzlů (řádky z [`sf_movetime.py`](sf_movetime.py), také 4 vzorky
  na pozici). Pro server je lepší limit uzlů. Nezávisí na rychlosti CPU ani na zátěži
  a 2 000 uzlů stojí jen kolem 14 ms.
- Pro TomChess: Stockfish jako **analytik vždy**. Jako soupeř jen pro stupeň Výzva
  u hráče A nebo jako volitelný „počítačový sparing“.

### Maia‑2 (volitelné srovnání)

Model: Maia‑2 rapid, balíček `maia2` 0.11.0, 23,3 M parametrů.

- **Úrovně Elo:** model používá pásma. Nejnižší je „pod 1100“, pak následují pásma po
  100 bodech do 2000. **Níž než „pod 1100“ jít nemůže.**
- **Na stejných pozicích:** pásmo pod 1100 udělá 11,4 hrubé chyby na 100 tahů. Pásmo 1100
  udělá 9,4, pásmo 1500 8,1.
- **Odhad hráčů:** B padne do nejnižšího pásma, A do pásma 1100.
- **Předpověď tahů:** Maia‑2 předpoví tahy hráčů hůř. U A trefí 50 % tahů, Maia‑3 58 %.
  U B 35 %, Maia‑3 44 %. Maia‑2 nepracuje s historií partie.
- **Zahájení:** chová se podivně. Na úrovni 1000 z výchozí pozice hraje 1.Jf3 ve 33 %,
  1.Jc3 ve 23 % a 1.Jh3 v 8 % případů.

Maia‑2 tedy pro TomChess nemá výhodu.

### Turnaj botů

![Turnaj botů](results/bot_tournament.png)

| Bot | Elo vůči Maia 1000 | 90% interval | Body |
|---|---:|---|---:|
| Náhodný legální tah | −591 | −649 až −549 | 7 % |
| Maia‑3 0 | −488 | −542 až −439 | 13 % |
| Maia‑3 200 | −451 | −499 až −405 | 16 % |
| Maia‑3 400 | −387 | −440 až −341 | 20 % |
| Maia‑3 600 | −219 | −268 až −174 | 34 % |
| Maia‑3 800 | −64 | −105 až −22 | 49 % |
| Maia‑3 1000 | 0 | kotva | 56 % |
| Maia‑3 1200 | +9 | −44 až 55 | 57 % |
| Maia‑3 1500 | +88 | 44 až 143 | 65 % |
| Stockfish `UCI_Elo` 1320 | +108 | 63 až 155 | 67 % |
| Maia‑3 800, T = 0 | +143 | 100 až 201 | 71 % |
| Maia‑3 1800 | +168 | 120 až 215 | 74 % |
| Stockfish plná síla, 1 uzel | +285 | 234 až 341 | 84 % |
| Stockfish plná síla, hloubka 1 | +309 | 264 až 366 | 86 % |

Stockfish 1320 uhrál proti Maie:

| Soupeř | Body Stockfishe |
|---|---:|
| Maia 600 | 95 % |
| Maia 800 | 80 % |
| Maia 1000 | 70 % |
| Maia 1500 | 60 % |
| Maia 1800 | 25 % |

Škála Elo mezi boty není škála Chess.com. Podle věrohodnosti tahů odpovídají B 2026
a A Maie 700 a 1000. V turnaji je mezi Maia 800 a 1000 jen 64 Elo, kdežto na Chess.com
se oba hráči liší asi o 320 bodů. Škála turnaje je tedy proti lidským ratingům
stlačená, nebo jsou odhady hráčů posunuté. Tato data to nerozliší. Turnaj proto
slouží k ověření pořadí a velikosti kroků. Odhad ratingu na Chess.com stojí na
srovnání s tahy hráčů.

### Výkon, paměť a velikost (podklad pro ACA)

Měřeno skriptem [`bench.py`](bench.py), výsledky jsou v
[`results/bench.json`](results/bench.json).

Podmínky měření:

- **Stroj:** Intel Core i7‑13800H, 20 logických jader, 64 GB RAM, Windows 11, Python 3.13.
- **Zátěž:** stroj byl sdílený, s cizí zátěží kolem 20 %. Mezi dvěma běhy se latence
  lišila až o 30 %.
- **Izolace:** každé měření běželo v novém procesu.
- **Vzorek:** 120 různých pozic z partií Maia proti Maia, bez dat hráčů.
- **Výběr tahu:** Maia vybírá tah vzorkováním. Latence zahrnuje kódování historie
  a výběr tahu.

**Maia‑3:**

| Varianta | Vlákna | Import knihoven | Načtení modelu a 1. tah | RAM (RSS) | Tah p50 | Tah p95 |
|---|---:|---:|---:|---:|---:|---:|
| 5M, PyTorch | 1 | 4,2 s | 0,26 s | 258 MB | 45 ms | 72 ms |
| 5M, PyTorch | 2 | 3,7 s | 0,18 s | 258 MB | 32 ms | 51 ms |
| 5M, ONNX Runtime | 1 | 0,5 s | 0,41 s | 105 MB | 18 ms | 39 ms |
| 5M, ONNX Runtime | 2 | 0,5 s | 0,31 s | 105 MB | 12 ms | 14 ms |
| 23M, PyTorch | 1 | 3,8 s | 0,30 s | 394 MB | 77 ms | 144 ms |
| 23M, PyTorch | 2 | 3,2 s | 0,44 s | 395 MB | 62 ms | 95 ms |
| 23M, ONNX Runtime | 1 | 0,6 s | 0,69 s | 174 MB | 96 ms | 152 ms |
| 23M, ONNX Runtime | 2 | 0,6 s | 0,62 s | 174 MB | 55 ms | 96 ms |
| 79M, PyTorch | 1 | 3,3 s | 1,46 s | 827 MB | 303 ms | 485 ms |
| 79M, PyTorch | 2 | 4,1 s | 1,25 s | 827 MB | 204 ms | 301 ms |
| 79M, ONNX Runtime | 1 | 0,5 s | 1,15 s | 386 MB | 215 ms | 363 ms |
| 79M, ONNX Runtime | 2 | 0,7 s | 1,09 s | 387 MB | 162 ms | 254 ms |

Model 79M byl změřen samostatně (`bench.py --sizes 79m --maia-only`), za stejných
podmínek. Na tah potřebuje 7–13× víc času a 3–4× víc paměti než 5M.

**Export do ONNX:**

- Postup je ve funkci `export_onnx` v `bench.py`: opset 17, `RMSNorm` rozepsaný ručně.
- Vstupy: `tokens` (b × 64 × 96, float32), `self_elo` a `oppo_elo` (int64).
- Na 64 pozicích je největší rozdíl logitů proti PyTorch 2·10⁻⁵ u 5M a 23M a 6·10⁻⁵
  u 79M. Pořadí nejlepšího tahu je vždy stejné.
- Proces s ONNX Runtime PyTorch vůbec nenačte. Kódování pozic je v samostatném modulu
  [`maia3_encoding.py`](maia3_encoding.py).

**Stockfish 19:** 1 vlákno, `Hash` 16 MB. Latence obsahuje i režii UCI přes python‑chess.

| Nastavení | Start | RAM (RSS) | Tah p50 | Tah p95 |
|---|---:|---:|---:|---:|
| `UCI_Elo` 1320, 2 000 uzlů | 0,35 s | 216 MB | 14 ms | 22 ms |
| plná síla, 1 uzel | 0,56 s | 183 MB | 10 ms | 18 ms |
| plná síla, hloubka 1 | 0,41 s | 183 MB | 8 ms | 15 ms |
| rozbor, 200 000 uzlů | 0,49 s | 247 MB | 508 ms | 802 ms |
| rozbor, 1 000 000 uzlů | 0,44 s | 249 MB | 2 722 ms | 3 652 ms |

**Velikosti:**

| Komponenta | Velikost |
|---|---|
| Checkpoint Maia‑3 5M (`.pt`) / ONNX | 20 MB / 20 MB |
| Checkpoint Maia‑3 23M (`.pt`) / ONNX | 87,5 MB / 86,8 MB |
| Checkpoint Maia‑3 79M (`.pt`) / ONNX | 301 MB / 297 MB |
| Stockfish 19, Windows universal, včetně vestavěné sítě NNUE | 98 MB |
| Nainstalovaný torch 2.15 pro Windows (CPU) | 477 MB, další závislosti 34 MB |
| Nainstalovaný onnxruntime 1.32 / numpy / python‑chess | 48 / 42 / 1,4 MB |
| Wheel torch 2.15.0 pro Linux x86_64, schválený zdroj | 514 MB + závislosti CUDA |
| Wheel torch 2.15.0+cpu pro Linux x86_64, `download.pytorch.org` | 200 MB, po instalaci 718 MB |
| Wheel onnxruntime 1.32.0 pro Linux x86_64, schválený zdroj | 26,5 MB |

Linuxový wheel torch na schváleném zdroji PyPI má povinné závislosti CUDA. Komprimované
mají nejméně 992 MB:

| Balíček | Velikost |
|---|---:|
| `nvidia-cudnn-cu13` | 495 MB |
| `nvidia-nccl-cu13` | 206 MB |
| `nvidia-cusparselt-cu13` | 162 MB |
| `nvidia-nvshmem-cu13` | 129 MB |

K tomu přibývají `cuda-toolkit` a `triton`, které se nepodařilo dohledat a nejsou
v součtu.

**PyTorch jen pro CPU.** Samostatné CPU wheely jsou jen na `download.pytorch.org`, který
na tomto stroji není schválený zdroj balíčků. Nic se z něj proto neinstalovalo. Velikost
po instalaci jsme zjistili z metadat: skript přečetl jen centrální adresář ZIP (1,2 MB),
kde jsou nekomprimované velikosti všech souborů.

| Wheel torch 2.15.0+cpu, cp313 | Ke stažení | Po instalaci | Největší soubor |
|---|---:|---:|---|
| Linux x86_64 (`manylinux_2_28`) | 199,8 MB | 717,8 MB | `libtorch_cpu.so`, 420 MB |
| Windows x64, pro kontrolu | 120,8 MB | 461,7 MB | `torch_cpu.dll`, 295 MB |

Hodnota pro Windows sedí s naměřenou lokální instalací 477 MB, kde jsou navíc soubory
`__pycache__`. Linuxový PyTorch jen pro CPU tedy zabere v obrazu kolem 750 MB i se
závislostmi. Použít ho lze jen se schválenou výjimkou nebo přes schválený zdroj, který
CPU wheely zrcadlí.

**Důsledek pro ACA:**

- Runtime obraz s ONNX Runtime + numpy + python‑chess + `maia3_encoding.py` + modelem
  5M v ONNX potřebuje kolem 110 MB balíčků a modelu, nad rámec základního obrazu
  Pythonu. S PyTorch jen pro CPU by to bylo kolem 800 MB. S PyTorch ze schváleného
  zdroje přes 1,5 GB jen ke stažení.
- Export do ONNX proběhne jednou při sestavení, kde PyTorch nevadí.
- Na tah stačí 1 vlákno. Jádra ACA budou nejspíš pomalejší než tento notebook, takže
  časy je potřeba ověřit na cílové platformě.
- Rozbor Stockfishem s 200 000 uzly stojí asi 0,5 s na pozici a vlákno. Rozbor partie
  se 40 tahy hráče tedy trvá asi 20 s na jednom vlákně. Pro interaktivní rozbor snížit
  rozpočet nebo rozdělit práci mezi více vláken.

## Převod Chess.com ↔ Lichess

Maia se učila na partiích z Lichess. Pro orientaci jsme převzali tabulku
[ChessGoals](https://chessgoals.com/rating-comparison/), aktualizovanou v červenci 2026:

| Chess.com rapid | Lichess rapid |
|---:|---:|
| 815 | 1290 |
| 905 | 1360 |
| 995 | 1425 |
| 1085 | 1490 |

- Pásma jsou ±115 bodů Chess.com a ±90 bodů Lichess.
- Pod 815 bodů Chess.com tabulka data nemá.
- Lineární extrapolace `Lichess ≈ 1290 + 0,74 · (Chess.com − 815)` dává:

  | Hráč | Chess.com rapid | Lichess rapid |
  |---|---:|---:|
  | A | 722 | ~1220 |
  | B | 455 | ~1020 |

Provizorní rating B na Lichess 1066 je s tím v souladu.

Na škále Maia‑3 vycházejí hráči podle věrohodnosti tahů zhruba o 220–320 bodů níž než
podle převedeného ratingu z Lichess. `SelfElo` tedy není rating z Lichess, a už vůbec ne
z Chess.com.

## Omezení

- **Malé vzorky.**
  - A má v současném tempu jen 6 partií a 190 rozhodnutí.
  - B má v roce 2026 29 partií a v tempu 10+5 jen 9.
  - Intervaly jsou široké. Odhady pro stupně 5–6 a Sparring jsou extrapolace.
- **Žádné partie proti lidem.** Odhadovaný bodový zisk je z partií botů proti botům.
- **Neplatná je i jednoduchá rovnice „chyby = rating“.**
  - Počet chyb závisí na soupeři: A hraje proti silnějším lidem.
  - Závisí i na typu pozic.
  - Na pozicích hráče A dělá Maia 1000 13,6 hrubé chyby na 100 tahů, na pozicích
    hráče B 8,6.
- **Kategorie chyb** vycházejí z jednoho referenčního rozboru (200 000 uzlů). Sporné
  pozice nebyly přepočítány hlubším rozborem.
- **Port Maia‑3.** Upstream UCI nebyl spuštěn, protože instalace z GitHubu je na tomto
  stroji zakázaná. Port ale načítá váhy striktně a dává věrohodnou shodu s tahy hráčů
  (38–58 %). Přesto nejde o bajtově ověřenou shodu s upstream implementací.

## Licence a původ

- [`maia3_port.py`](maia3_port.py) a [`maia3_encoding.py`](maia3_encoding.py) jsou
  odvozeny z
  [CSSLab/maia3 @ 1e13597](https://github.com/CSSLab/maia3/tree/1e13597c42d4858b7cfd7cfdae01e297263364b2).
  Proto zůstávají pod **GNU AGPL v3**, ne pod licencí MIT tohoto repozitáře.
- Váhy pocházejí z Hugging Face v pevně daných revizích:
  - [Maia3‑5M @ b6559de](https://huggingface.co/UofTCSSLab/Maia3-5M/tree/b6559de2398d7140b985f28fd2c19fb5e47ddabe)
  - [Maia3‑23M @ 51a0145](https://huggingface.co/UofTCSSLab/Maia3-23M/tree/51a0145a8178046f7de23119160b136672deeb2b)
  - [Maia3‑79M @ a107d6c](https://huggingface.co/UofTCSSLab/Maia3-79M/tree/a107d6ceb7b298cb04ae1da4edffe2939858b894)

  Načítají se s `weights_only=True` a `strict=True`.
- **Pro aplikaci:** pokud TomChess poběží jako síťová služba s Maia‑3, platí článek 13
  AGPL. Uživatelům je pak nutné nabídnout zdrojový kód. Licenci vah ověřit před
  distribucí.
- Stockfish 19 je pod GPL v3. Tento spike ho používá jako samostatný program přes UCI.
- Maia‑2 je pod licencí MIT. Spike ji použil jen pro srovnání v samostatném prostředí.

## Reprodukce

Prostředí:

- Python 3.13.
- Závislosti z [`requirements.txt`](requirements.txt) ze schváleného interního zdroje balíčků.
- Stockfish 19 v `tools/stockfish/`, nebo cesta v proměnné `STOCKFISH_PATH`.
- Váhy se stáhnou automaticky do `models/`.

```powershell
cd spikes/engine-calibration
uv venv .venv; uv pip install -r requirements.txt --python .venv\Scripts\python.exe
$env:TOMCHESS_PLAYER_A = "<chess.com A>"; $env:TOMCHESS_PLAYER_B = "<chess.com B>"; $env:TOMCHESS_LICHESS_B = "<lichess B>"
$env:PYTHONIOENCODING = "utf-8"; $env:HF_HUB_DISABLE_SYMLINKS_WARNING = "1"
.venv\Scripts\python fetch_games.py           # data/games.jsonl (soukromé)
.venv\Scripts\python analyze_humans.py        # results/human_profiles.json
.venv\Scripts\python bot_positions.py --build # ohodnotí všechny legální tahy ve vzorku pozic
.venv\Scripts\python bot_positions.py --analyze
.venv\Scripts\python maia3_extra.py           # model 79M a režim bez historie
.venv\Scripts\python sf_movetime.py           # Stockfish s časovým limitem
.venv\Scripts\python bot_games.py             # turnaj botů
.venv\Scripts\python ladder_v2_positions.py   # žebříček v2: kandidáti na stejných pozicích
.venv\Scripts\python bot_games.py --preset v2 --tag ladder_v2   # žebříček v2: turnaj 16 botů
.venv\Scripts\python ladder_v2_fit.py         # společný fit obou turnajů, results/ladder_v2.png
.venv\Scripts\python summarize.py
.venv\Scripts\python maia_spot_check.py
.venv\Scripts\python bench.py                 # spouštět na nevytíženém stroji
.venv\Scripts\python bench.py --sizes 79m --maia-only
.venv\Scripts\python wheel_size.py            # velikost CPU wheelů torch jen z metadat
.venv\Scripts\python make_charts.py
# volitelně Maia-2 v samostatném prostředí (pinuje torch 2.8 a chess 1.11):
tools\venv-maia2\Scripts\python maia2_compare.py
```

Adresáře `data/`, `models/`, `tools/` a `.venv/` jsou v `.gitignore`. Do repozitáře jdou
jen skripty a souhrnné výsledky v `results/`.

## Zdroje

- **Stockfish:**
  - [vydání sf_19](https://github.com/official-stockfish/Stockfish/releases/tag/sf_19)
  - [`search.h`](https://github.com/official-stockfish/Stockfish/blob/sf_19/src/search.h)
  - [`search.cpp`](https://github.com/official-stockfish/Stockfish/blob/sf_19/src/search.cpp)
  - [`engine.cpp`](https://github.com/official-stockfish/Stockfish/blob/sf_19/src/engine.cpp)
- **Lichess:**
  - [`eval.scala` (scalachess)](https://github.com/lichess-org/scalachess/blob/master/core/src/main/scala/eval.scala)
  - [`Advice.scala` (lila)](https://github.com/lichess-org/lila/blob/master/modules/tree/src/main/Advice.scala)
- **Maia‑3:**
  - [CSSLab/maia3 @ 1e13597](https://github.com/CSSLab/maia3/tree/1e13597c42d4858b7cfd7cfdae01e297263364b2)
  - [`maia3/uci.py`](https://github.com/CSSLab/maia3/blob/1e13597c42d4858b7cfd7cfdae01e297263364b2/maia3/uci.py),
    [`maia3/__main__.py`](https://github.com/CSSLab/maia3/blob/1e13597c42d4858b7cfd7cfdae01e297263364b2/maia3/__main__.py)
    a [`maia3/model_registry.py`](https://github.com/CSSLab/maia3/blob/1e13597c42d4858b7cfd7cfdae01e297263364b2/maia3/model_registry.py)
    (výchozí volby, spouštěče a konfigurace modelů)
  - [Chessformer, ICLR 2026](https://arxiv.org/abs/2605.19091)
  - [karta modelu 5M](https://huggingface.co/UofTCSSLab/Maia3-5M)
- **Maia‑2:** [CSSLab/maia2](https://github.com/CSSLab/maia2) a balíček `maia2` 0.11.0.
- **Převod ratingů:** [ChessGoals Rating Comparison](https://chessgoals.com/rating-comparison/),
  aktualizace červenec 2026.
- **PyTorch jen pro CPU:** [index `download.pytorch.org/whl/cpu/torch`](https://download.pytorch.org/whl/cpu/torch/),
  jen metadata wheelů 2.15.0+cpu.
- **Data partií:** [Chess.com Published Data API](https://www.chess.com/news/view/published-data-api)
  a [Lichess API](https://lichess.org/api).
