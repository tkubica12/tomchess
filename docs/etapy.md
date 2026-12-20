# Etapy a přejímka

První výuková verze [TomChess](../README.md) končí etapou 2. Nestačí partii jen dohrát: hráč musí umět popsat jednu chybu, přehrát si lepší pokračování a zkusit ho bez pomoci. Následující body jsou podmínky dokončení, ne výsledky již provedených měření.

## 0. Ověřit proveditelnost

- **Enginy:** na CPU v ACA porovnat odezvu, paměť a nároky při souběhu partie a rozboru. Začít s [Maia-3 5M](https://github.com/CSSLab/maia3); její vstupní Elo nepovažovat za změřenou sílu soupeře. Na stejných výchozích pozicích za obě barvy ověřit, že stupně dávají smysl i začátečníkům. Oslabený Stockfish zařadit jen podle výsledků.
- **Licence:** před distribucí ověřit konkrétní verze enginů, váhy modelů, knihovnu šachovnice, grafiku figur a podmínky zpřístupnění odpovídajícího zdrojového kódu.
- **Síť a identita:** ověřit DNS a TLS pro web a přímé API, návrat z přihlášení přes Google do Android PWA a odmítnutí uživatele bez platné pozvánky.
- **Náklady:** změřit dobu a cenu rozboru jedné partie včetně českého komentáře. Zvlášť vyčíslit opakované zpracování a hromadný import.

### Měření škálování ACA

Měřit na konkrétní revizi s [navrženými pravidly škálování](architektura.md). Zaznamenat poslední herní aktivitu, poslední požadavek na vstupu, konec signálu živé hry a počet replik v čase. Během čekání sledovat metriky platformy, nikoli dotazovat herní API a tím ho probouzet.

| Scénář | Očekávaný výsledek |
|---|---|
| Aktivní hra delší než 20 minut | Po úvodním probuzení nemá tah čekat na studený start. Ověřit doručování heartbeatu i odezvu při souběžném rozboru. |
| Zamknutý telefon bez heartbeatu | Do vypršení hodin zůstane živá hra rozpoznatelná bez klienta. Po návratu odpovídá pozice i čas uloženým tahům a uplynulé době. Ověřit návrat před limitem i po něm. |
| Konec hry, vypršení času nebo odložený trénink | Signály aktivity skončí. Bez dalšího provozu změřit skutečnou dobu do nuly vůči cíli **1 200 s** a zaznamenat odchylku. Nejde o garanci přesného okamžiku vypnutí. |
| Pád repliky během tahu | Obnova neztratí potvrzený tah, nepřičte podruhé čas a neuloží dvojí odpověď bota. Opuštěný signál vyprší. |
| Zavřený klient a žádná replika herního API | Již zařazený rozbor doběhne a po dalším otevření je dostupný. |

## 1. Odehrát a obnovit partii

Na telefonu šířky 360 CSS px i na desktopu lze [hrát](produkt.md) bez vodorovného posouvání stránky. Ověřit tažení, výběr dvou polí i klávesnici, rošádu, braní mimochodem a všechny čtyři proměny. Pozvaný hráč dokončí 10+5 i trénink bez času a získá správný výsledek a zápis.

Přepnutí zařízení a výpadek spojení během odesílání tahu nezmění výsledek ani hodiny. Neplatný, opožděný a duplicitní tah nepřidá hráči čas. Hráč neuvidí cizí profil nebo rozbor ani po zadání přímého odkazu.

## 2. Pochopit chybu a zkusit to znovu

Hráč v [rozboru](rozbor.md) otevře pozici před chybou, porovná skutečnou a lepší větev, přečte si české vysvětlení a samostatně zkusí obranu. Otočení desky nezmění význam grafu. Nelegální pokračování ani nepodložený výrok trenéra se nezobrazí. Při výpadku jazykového modelu fungují zápis, graf a ověřené varianty.

## 3. Sledovat dlouhodobý pokrok

[Profil](trenink.md) odliší malý vzorek, různá tempa a hru s nápovědou. Opakovaný import nepřidá další partii, chybu ani body. Trénink nabídne neznámou pozici se stejným motivem a zaznamená, zda ji hráč zvládl samostatně. Ověřit export a smazání historie i odvozených údajů.

## 4. Hrát s pozvanými přáteli

Po obnovení spojení uvidí obě strany stejnou potvrzenou pozici, časy a případný výsledek. Ani jedna strana nemá v průběhu partie přístup k jejímu rozboru nebo nápovědě.
