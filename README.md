# TomChess

Osobní šachová aplikace pro hru a výuku na webu a na Androidu. Hráč si zahraje proti počítači, který táhne jako člověk jeho úrovně ([Maia-3](https://github.com/CSSLab/maia3)). Po partii si ji přehraje s českým výkladem trenéra a trénuje přesně to, co mu nejde.

**Stav: specifikace.** Repozitář zatím obsahuje požadavky, architekturu a plán. Aplikace ještě není implementovaná.

## Dokumentace

| Dokument | Obsah |
|---|---|
| [Požadavky](docs/requirements.md) | Cíl a uživatelé, hlavní scénáře, funkční a nefunkční požadavky s prioritami, co je mimo rozsah |
| [Architektura](docs/architecture.md) | Komponenty, toky dat, nasazení v Azure, škálování na nulu, bezpečnost, licence a odhad nákladů |
| [Roadmapa](docs/roadmap.md) | Fáze od MVP po hru s přáteli, podmínky dokončení a otevřené otázky |

## Hlavní rozhodnutí

- Web a instalovatelná PWA pro Android. Přihlášení jen přes Google a jen pro pozvané hráče.
- Web v Azure Static Web Apps na `sachy.tomasonline.net`. API a šachové enginy (Maia-3, Stockfish) v Azure Container Apps na `api.sachy.tomasonline.net`, s uspáním po zhruba 20 minutách nečinnosti.
- O pozici, hodinách (výchozí tempo 10+5) a výsledku rozhoduje vždy server.
- Výklad píše GPT-6.2 Sol z Azure AI Foundry. Model šachy nepočítá, jen vysvětluje fakta z enginů a každou variantu ověřuje kód.

## Soukromí

Repozitář je veřejný. Nepatří do něj jména ani e-maily hráčů, jejich uživatelská jména na šachových serverech, seznam povolených adres ani identifikátory prostředků Azure. Ty patří výhradně do konfigurace a tajemství nasazení.

## Licence

Copyright (C) 2026 Tomáš Kubica

TomChess je svobodný software: můžete jej šířit a upravovat za podmínek [GNU Affero General Public License verze 3](LICENSE) (`AGPL-3.0-only`), jak ji vydala Free Software Foundation. Program je šířen bez jakékoli záruky, podrobnosti uvádí licence.

AGPL-3.0 vychází z použitých součástí: Maia-3 je pod AGPL-3.0, Stockfish a chessground pod GPL-3.0. Podle čl. 13 licence musí provozovatel upravené verze nabídnout svým uživatelům přes síť odpovídající zdrojový kód. Proto aplikace odkazuje na zdrojový kód nasazené verze. Licence dalších součástí uvádí [architektura](docs/architecture.md#8-licence).
