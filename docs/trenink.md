# Trénink a profil

Cílem není naučit se nazpaměť tah z [rozboru](rozbor.md). Hráč má později najít stejný motiv v jiné pozici bez pomoci. Proto profil vede tři oddělené ukazatele.

| Ukazatel | Z čeho vychází | Co nesmí zkreslit výsledek |
|---|---|---|
| Herní síla | Samostatné partie v TomChess, odděleně podle tempa. Zpočátku hrubý odhad s viditelnou nejistotou. | Trénink s nápovědou, importované výsledky a opakování známé pozice. Nejde o oficiální Elo FIDE ani rating jiné služby. |
| Řešení úloh | Obtížnost úlohy, samostatnost řešení a správnost pokračování. | Správné odkliknutí již zobrazeného řešení se nepočítá jako samostatný úspěch. |
| Zvládnutí motivu | Podíl chyb na skutečných příležitostech a úspěch při pozdějším řešení. | Prostý počet chyb bez kontextu nebo závěr z příliš malého vzorku. |

Tři přehlédnuté vidličky ze čtyř příležitostí vyžadují jiný trénink než tři ze čtyřiceti. U každého motivu evidujeme příležitosti, chyby, jejich závažnost, fázi partie, dostupný údaj o zbývajícím čase a pozdější řešení bez pomoci. Při nedostatku dat zobrazíme „zatím málo příkladů“. Profil vychází z doložitelných situací, nepředstírá znalost hráčových úmyslů.

## Krátká denní lekce

Nejdřív přijde na řadu opakování, potom nový motiv. Po vlastní chybě hráč znovu vyřeší původní pozici a později se setká s jiným příkladem. Výchozí návrh intervalů je 1, 3, 7 a 14 dní. Chyba přiblíží další opakování. Posun obtížnosti soupeře zůstává [volbou hráče](produkt.md).

| Oblast | Příklad lekce | Jak poznat zlepšení |
|---|---|---|
| Zahájení | Repertoár za obě barvy, účel tahu a častá odchylka soupeře. | Hráč najde plán i po jiné odpovědi. |
| Maty a obrana | Mat jedním nebo dvěma tahy, slabá pole f2/f7, poslední řada, mat věží nebo dámou. | Najde mat i obranu ve změněné pozici. |
| Taktika a koncovky | Nekrytá figura, vazba, vidlička, přetížení, pěšcový průlom a opozice. | Zvolí správné pokračování, nejen první tah. |
| Vlastní partie | Chyba z poslední hry a dosud neviděná pozice se stejným motivem. | V dalších hrách klesá podíl chyb na příležitostech. |

Body a odznaky odmění i rozbor prohrané partie a samostatnou opravu. Opakované potvrzení stejné odpovědi ani nové doručení stejné analýzy nepřidá další odměnu. Série dní je dobrovolná, bez veřejného žebříčku. Vynechaný den nemaže zvládnuté dovednosti.

## Import partií a soukromí

Hráč výslovně zvolí import z Chess.com nebo dodá soubor PGN. Před uložením uvidí rozsah importu. Opakovaný import týchž partií nesmí vytvářet kopie ani násobit záznamy v profilu.

Ověříme variantu šachu, barvu hráče, posloupnost tahů, tempo a dostupnost časů. Chybějící čas znamená neznámý údaj, nikoli nulu. Partie s různým tempem se vyhodnocují odděleně. Import pomáhá hledat slabá místa, ale nemění herní rating TomChess.

Hráč může historii exportovat nebo smazat včetně odvozeného profilu. Importované záznamy, jména, adresy a údaje o pozvánkách nepatří do veřejného repozitáře, telemetrie ani zadání pro trenéra. [Přístup k datům](architektura.md) se kontroluje zvlášť pro každého hráče.
