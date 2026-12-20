# TomChess

Osobní šachová aplikace pro hru a výuku na webu a na Androidu. Hráč si zahraje proti počítači, který táhne jako člověk jeho úrovně ([Maia-3](https://github.com/CSSLab/maia3)). Po partii si ji přehraje s českým výkladem trenéra a trénuje přesně to, co mu nejde.

**Stav dokumentace: specifikace.** Popisuje cílové chování a dohodnutá rozhraní, nikoli výsledky ověření nasazené aplikace.

## Dokumentace

| Dokument | Obsah |
|---|---|
| [Požadavky](docs/requirements.md) | Cíl a uživatelé, hlavní scénáře, funkční a nefunkční požadavky s prioritami, co je mimo rozsah |
| [Architektura](docs/architecture.md) | Komponenty, toky dat, nasazení v Azure, škálování na nulu, bezpečnost, licence a odhad nákladů |
| [Roadmapa](docs/roadmap.md) | Fáze od MVP po hru s přáteli, podmínky dokončení a otevřené otázky |

## Hlavní rozhodnutí

- Web a instalovatelná PWA pro Android. Přihlášení jen přes Google a jen pro pozvané hráče. Výchozím jazykem je čeština, volitelná angličtina je schválený plán.
- Web v Azure Static Web Apps na `sachy.tomasonline.net`. API a šachové enginy (Maia-3, Stockfish) v Azure Container Apps na `api.sachy.tomasonline.net`. Cílem je uspání API po zhruba 20 minutách nečinnosti. V cílovém produkčním prostředí budou databáze a fronta dostupné jen z vlastní virtuální sítě aplikace přes privátní endpointy ([stav nasazení](docs/architecture.md#5-nasazení)).
- O pozici, hodinách (výchozí tempo 10+5) a výsledku rozhoduje vždy server.
- Po každé partii se rozbor automaticky zařadí do fronty `analysis`. Samostatná úloha ACA ho zpracuje i po zavření aplikace. GPT-6.2 Sol z Azure AI Foundry vysvětluje fakta z enginů, každou variantu ověřuje kód.
- V rozboru můžeš táhnout za obě barvy s živým hodnocením, ze zvolené pozice začít trénink proti botovi nebo se zeptat trenéra. V ostré partii žádné rady nedostaneš, při tréninku můžeš průběžné komentáře vypnout.
- Trénink staví na tvých chybách: pozice před vlastní chybou se vrací po 1, 3, 7 a 14 dnech, denní plán přidá úlohy z [databáze Lichess](https://database.lichess.org/) (CC0) na motiv, ve kterém chybuješ nejčastěji. Úlohy mají vlastní rating, k tomu denní úloha, závod na 3 nebo 5 minut, XP, úrovně, série a odznaky bez veřejného žebříčku.
- Lekce: repertoár zahájení za obě barvy s účelem každého tahu a nejčastějšími lidskými odbočkami, maty a koncovky. Řešení ověřuje Stockfish a koncovky [tablebase Lichess](https://tablebase.lichess.ovh/).

## Vývoj

| Část | Kde | Lokální spuštění |
|---|---|---|
| API, worker, self-test | `backend/` (Python 3.12+, FastAPI, python-chess, PyTorch) | `pip install -r requirements-dev.txt` a PyTorch pro CPU, pak `uvicorn tomchess.main:app --port 8000 --env-file .env` podle `backend/.env.example`. Testy: `python -m pytest` |
| Web a PWA | `frontend/` (React, TypeScript, Vite, chessground) | `npm ci`, `npm run dev` (port 5173), testy `npm test`, sestavení `npm run build` |

Bez `COSMOS_ENDPOINT` a `STORAGE_ACCOUNT_URL` drží API data v paměti (případně v souboru `LOCAL_DATA_FILE`) a rozbor zpracuje přímo v procesu. `ENGINE_MODE=fake` nahradí enginy deterministickou náhradou pro testy. CI (`.github/workflows/ci.yml`) spouští testy obou částí, sestavení webu a kontrolu obrazu se skutečnými enginy.

## Soukromí

Repozitář je veřejný. Nepatří do něj jména ani e-maily hráčů, jejich uživatelská jména na šachových serverech, seznam povolených adres ani identifikátory prostředků Azure. Ty patří výhradně do konfigurace a tajemství nasazení.

## Licence

Copyright (C) 2026 Tomáš Kubica

TomChess je svobodný software: můžete jej šířit a upravovat za podmínek [GNU Affero General Public License verze 3](LICENSE) (`AGPL-3.0-only`), jak ji vydala Free Software Foundation. Program je šířen bez jakékoli záruky, podrobnosti uvádí licence.

AGPL-3.0 vychází z použitých součástí: Maia-3 je pod AGPL-3.0, Stockfish a chessground pod GPL-3.0. Podle čl. 13 licence musí provozovatel upravené verze nabídnout svým uživatelům přes síť odpovídající zdrojový kód. Proto aplikace odkazuje na zdrojový kód nasazené verze. Licence dalších součástí uvádí [architektura](docs/architecture.md#8-licence).
