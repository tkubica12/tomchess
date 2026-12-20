# TomChess

**Stav: specifikace.** Repozitář zatím obsahuje zadání a návrh architektury, nikoli spustitelnou aplikaci.

TomChess má pomoci hráči pochopit jednu důležitou chybu z vlastní partie, najít lepší tah bez nápovědy a příště rozpoznat stejný motiv v jiné pozici.

Pozvaný hráč si zahraje proti počítači, standardně **10+5**. Web si bude moci nainstalovat i na Android jako PWA. Maia-3 má napodobit lidské rozhodování, Stockfish propočítá varianty a trenér vysvětlí rozdíly česky. Z vybraných pozic vzniknou osobní lekce.

## Dokumentace

| Dokument | Co popisuje |
|---|---|
| [Produkt a ovládání](docs/produkt.md) | Průběh partie, dotyk, myš, klávesnici a hodiny |
| [Architektura](docs/architektura.md) | Přihlášení, API a enginy v Azure, obnovu hry a škálování na nulu |
| [Rozbor partie](docs/rozbor.md) | Hratelné větve, graf hodnocení a kontrolu výkladu jazykového modelu |
| [Trénink a profil](docs/trenink.md) | Osobní lekce, odhad síly, import partií a ochranu dat |
| [Etapy a přejímka](docs/etapy.md) | Pořadí realizace a ověřitelné podmínky dokončení |

## Licence

Copyright (c) 2026 Tomáš Kubica. TomChess je dostupný pod [GNU Affero General Public License v3](LICENSE) (`AGPL-3.0-only`).

Volba licence zohledňuje zamýšlené použití modelu [Maia-3](https://github.com/CSSLab/maia3) (kód pod AGPL v3), enginu [Stockfish](https://github.com/official-stockfish/Stockfish) a knihovny [Chessground](https://github.com/lichess-org/chessground) (oba pod GPL v3). Licence modelových vah, grafiky i jednotlivých závislostí se posuzují samostatně.

Podle článku 13 musí provozovatel upravené verze nabídnout jejím uživatelům přes síť odpovídající zdrojový kód. Soukromá data hráčů ani přístupové údaje do něj nepatří.
