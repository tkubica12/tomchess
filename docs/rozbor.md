# Rozbor partie

Po skončení [partie](produkt.md) je hned dostupný zápis a přehrávač, i když ještě chybí graf nebo český komentář. Pro první průchod vybereme **nejvýše tři okamžiky**: dobré rozhodnutí, promarněnou příležitost a situaci k procvičení. Nevymýšlíme chybu jen proto, aby byly tři. Hráč se může vrátit i ke kterémukoli dalšímu tahu.

## Od grafu k vlastnímu řešení

Klepnutí na zlom v grafu nastaví desku **před rozhodnutí**. Hráč si může nejprve skrýt řešení a zkusit vlastní tah. Potom ze stejné pozice porovná tři možnosti:

| Větev | Co znamená |
|---|---|
| Moje hra | Skutečný průběh partie, nikoli dopočítané pokračování. |
| Lepší pokračování | Varianta Stockfishe s vysvětlením, co se oproti partii změní. Při srovnatelných možnostech neoznačíme jedinou za správnou. |
| Běžný lidský tah | Předpověď modelu [Maia-3](https://github.com/CSSLab/maia3), ne hlasování skutečných hráčů ani nutně nejsilnější tah. |

Shodné tahy není potřeba zobrazovat dvakrát. Každou větev lze krokovat, automaticky přehrát, odbočit z ní vlastním tahem a jedním klepnutím se vrátit do partie. Doporučený rozsah je 3–5 dvojic tahů, při dřívějším konci méně. Odbočky žádný tah původní partie nepřepíšou.

Trenér pojmenuje hrozbu, rozhodující odpověď a pravidlo pro příště. Vysvětlí také, co se hráči povedlo. Volba **Zkusit znovu** vrátí původní pozici bez šipek. Nápověda nabídne nejprve otázku, pak motiv a nakonec konkrétní tah. Přijme i jinou dostatečně dobrou obranu.

### Příklad: proč útok na dámu nestačí

Po `1. e4 e5 2. Bc4 Nc6 3. Qh5` je na tahu černý. Než uvidí řešení, dostane otázku: **„Co bílý udělá, když můj útok úplně ignoruje?“**

- `3...Nf6? 4. Qxf7#` — jezdec napadne dámu, ale ta dává mat. Střelec z c4 kryje f7, takže král dámu nemůže vzít.
- `3...g6 4. Qf3 Nf6` — černý nejprve přeruší útok dámy na f7. Po nové hrozbě z f3 jezdec vstoupí do dráhy dámy.

Jde o ilustrační pozici, nikoli o záznam hráče nebo tvrzení, že uvedená obrana je jediná nejlepší. Do [tréninku](trenink.md) se přenese motiv: před vlastním útokem zkontroluj bezprostřední hrozbu soupeře.

## Co měří graf

**Hodnocení pozice** se vždy zobrazuje z pohledu bílého, i po otočení desky. Kladné hodnoty zvýhodňují bílého. Vynucený mat se ukazuje jako mat, ne jako extrémní počet setin pěšce.

**Bílý / remíza / černý** jsou tři složky [modelu WDL Stockfishe](https://github.com/official-stockfish/WDL_model). Výstup enginu převedeme na společnou perspektivu: u hodnocení z pohledu černého se obrátí znaménko skóre a prohodí výhra s prohrou, remíza zůstává. Model popisuje výsledky hry enginů za podmínek kalibrace, nikoli pravděpodobnost výhry daného člověka. Ani pravděpodobnost, že člověk zvolí určitý tah, není jeho šancí vyhrát. Praktické šance hráčů lze přidat až po ověření na nezávislém vzorku.

**Kvalita rozhodnutí** porovnává nejlepší a zahraný tah ze stejné pozice, pro stejného hráče a při stejném výpočetním rozpočtu. Vyjádříme ji ztrátou očekávaného bodu z pohledu hráče na tahu. Výhra má hodnotu 1, remíza 0,5 a prohra 0.

| Pokračování | Výhra | Remíza | Prohra | Očekávaný počet bodů |
|---|---:|---:|---:|---:|
| Nejlepší nalezené | 60 % | 30 % | 10 % | 0,75 |
| Zahrané | 30 % | 40 % | 30 % | 0,50 |

Rozdíl je **0,25 bodu**, nikoli pokles pravděpodobnosti výhry o 25 procentních bodů. Vynucený tah a přehlédnutý mat označíme zvlášť. Při nestabilním hodnocení prohloubíme propočet nebo vynecháme kategorický soud.

## Jak kontrolovat výklad jazykového modelu

1. [Úloha rozboru](architektura.md) přehraje historii od počáteční pozice. Stockfish nejprve projde celou partii, při výrazné změně či nejasnosti prohloubí výpočet. Chybí-li hráčův tah v hlavních variantách, propočítá jej zvlášť. Pro rozbor se nepoužije oslabené nastavení soupeře.
2. Maia může ze skutečné historie navrhnout lidský tah. Jeho důsledky vyhodnotí stejně jako u ostatních tahů Stockfish. U každé varianty uložíme výchozí pozici, tahy, perspektivu, verzi enginu a rozpočet výpočtu.
3. GPT-6.2 Sol dostane jen ověřené pozice, varianty s identifikátory, doložené změny a nezbytný souhrn dovedností. Vrací české vysvětlení a otázky s odkazy na existující pozice a větve. Zápis tahů vytváří šachová knihovna. Výsledky, procenta ani nové tahy se nepřebírají z volného textu.
4. Před zobrazením zkontrolujeme odkazy a přehrajeme každý tah z odpovídající pozice. Nelegální větev odmítneme. Samotná legalita nedokládá tvrzení o šachu, matu, materiálu nebo hrozbě. Co nelze ověřit na pozici a propočítaných pokračováních, v komentáři vynecháme.
5. Nedostupný model nesmí zablokovat přehrávač, graf ani ověřené větve. Výklad označíme jako nedostupný a umožníme nový pokus. Klíč rozboru zahrne partii, konečnou revizi a verze enginů, modelu a zadání pro trenéra. Úspěšné kroky se při opakování nezahazují. Počet volání omezíme zejména u hromadných importů.
