# Produkt a ovládání

[TomChess](../README.md) je určený malému okruhu pozvaných hráčů. Každý se přihlásí přes Google a má vlastní soukromý profil. Rozhraní i výklad budou česky, texty připravené na překlad.

První verze nabídne hru proti počítači. Stejný responzivní web půjde na Androidu nainstalovat jako progresivní webovou aplikaci (PWA). Pro hru s enginem je nutné připojení. Nativní klient, veřejná herní síť a hraní bez připojení nejsou cílem první verze. Hra s pozvanými přáteli přijde později.

## Od otevření aplikace k prvnímu tahu

Pokud je partie rozehraná, první volba je **Pokračovat v partii**. Jinak hráč uvidí **Hrát 10+5** a jeden doporučený trénink. Barvu, soupeře, obtížnost a tempo může změnit na stejném místě. Aplikace si zapamatuje poslední nastavení.

| Režim | Během hry | Vliv na odhad herní síly |
|---|---|---|
| Hrát | Bez rad, hodnocení pozice, naznačení nejlepšího tahu a vracení tahů. Rozbor se odemkne až po skončení. | Započítá se pouze samostatná hra v odpovídajícím tempu. |
| Trénovat | Lze hrát bez hodin, žádat o postupnou nápovědu, vrátit tah a pokračovat z vlastní odbočky. | Výsledek nemění herní rating. Procvičený motiv se zapíše do profilu. |

Přednost má Maia-3 jako soupeř, který volí tahy podobně jako lidé. Oslabený Stockfish nabídneme začátečníkům jen tehdy, pokud se při [kalibraci](etapy.md) osvědčí. Hráč vybírá z postupně těžších úrovní. V rozehrané partii se obtížnost nemění. Po skončení může aplikace navrhnout posun o stupeň, který hráč potvrdí.

## Šachovnice

Na telefonu na výšku je nad deskou soupeř s hodinami, pod ní hráč s hodinami, informace o tom, kdo je na tahu, a hlavní akce. Historie a trenér se otevírají ve vysouvacím panelu. Na široké obrazovce je deska vlevo a panel vedle ní. Příchod komentáře nesmí změnit velikost ani polohu polí.

- **Tah:** figurou lze táhnout nebo postupně vybrat výchozí a cílové pole. Výběr jiné vlastní figury změní výběr, puštění mimo desku tah zruší. Při tažení se figura zobrazí mírně nad prstem. Posun stránky se zablokuje pouze po dobu manipulace s figurou.
- **Zpětná vazba:** výběr, možné cíle, poslední tah a šach se liší tvarem i barvou. Při proměně si hráč vybere dámu, věž, střelce nebo jezdce. Vzdání vyžaduje potvrzení, běžný tah ne.
- **Přístupnost:** čitelné figury, klidné barvy, velké hodiny a ovládací prvky mimo pole alespoň 44 × 44 CSS px. Hru lze ovládat klávesnicí, čtečka oznámí tah a stav hry. Aplikace respektuje omezení pohybu. Otočení desky nemění význam grafu.
- **Ztráta spojení:** aplikace zobrazí „Obnovuji spojení“ a odliší nepotvrzený tah od uloženého. Po návratu převezme pozici, historii a oba časy ze serveru. Hráč nemusí hádat, zda má tah zopakovat.

## Hodiny a výsledek

Výchozí rapid **10+5** znamená pro každou stranu 600 sekund a 5 sekund navíc za každý platný tah. Hráč může zvolit i jiné tempo. Čas začne běžet až po přípravě partie a soupeře, nikoli během probouzení služby.

Server při přijetí tahu odečte čas strávený přemýšlením. Pokud čas ještě nevypršel a tah je platný, přičte právě jednou přírůstek a předá tah soupeři. Po prvním tahu za 12 sekund zbývá **9:53**. Neplatný ani opakovaně doručený tah nepřidá čas. Botovi se počítá i doba, kdy vybírá tah.

Přepnutí aplikace, zamknutí telefonu ani výpadek sítě hodiny nezastaví. Při vypršení času je výsledkem remíza, pokud soupeř nemůže dát mat žádnou posloupností legálních tahů; jinak soupeř vyhrává. Hru bez hodin lze odložit a obnovit bez běžícího serveru.

Pravidla musí rozlišit mat, pat, vzdání, mrtvou pozici, remízu na nárok a automatickou remízu. Pro opakování pozic musí [server uchovat historii](architektura.md), ne jen aktuální rozestavení figur.

## Po partii

Hráč ihned dostane zápis a přehrávač. [Rozbor](rozbor.md) mu umožní porovnat zahraný tah s obranou, kterou přehlédl, a vyzkoušet ji bez pomoci. [Osobní trénink](trenink.md) později nabídne jinou pozici se stejným motivem.
