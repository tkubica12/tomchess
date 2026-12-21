# Product

<!-- impeccable:product-schema 1 -->

> Záznam vznikl z výslovného zadání uživatele a z dokumentace v `docs/` bez dalšího rozhovoru,
> protože uživatel předal vývoj s plnou autonomií „bez dalších dotazů“. Odvozené údaje jsou
> označené *(odvozeno)*.

## Platform

web

Instalovatelná PWA pro desktop i Android (ne nativní aplikace). Ovládání myší i prsty je
rovnocenné.

## Users

- Autor aplikace a malý okruh pozvaných hráčů (allowlist e-mailů, přihlášení Googlem).
- Úroveň zhruba 400–800 chess.com rapid: začátečníci až mírně pokročilí, kteří se chtějí
  zlepšovat, ne jen hrát.
- Situace *(odvozeno)*: večerní partie 10+5 u počítače nebo na telefonu v klidu doma,
  krátké lekce a rozbor po partii; občas tréninková partie bez času.

## Product Purpose

Vlastní výukový a herní šachový software: hrát proti lidsky hrajícímu soupeři (Maia-3) s
progresivní obtížností, po každé partii dostat automatický rozbor (Stockfish + výklad trenéra
z LLM), pochopit vlastní chyby a systematicky se zlepšovat. Úspěch = uživatel rozumí, proč tah
byl chyba, a jeho slabiny se v čase zmenšují.

## Positioning

- Soupeř hraje jako člověk dané úrovně (Maia-3), ne jako oslabený Stockfish; obtížnost jde i
  pod běžný rozsah Maii.
- Trenér vysvětluje jen fakta spočítaná enginem; každá zobrazená varianta je ověřená kódem.
- Systém zná konkrétního hráče: jeho chyby, slabá místa a historii včetně importu z chess.com.
- Inspirace chess.com, ale ne klon: optimalizováno pro potřeby jednoho hráče a jeho přátel.

## Operating Context

- Výchozí tempo 10+5 se serverovými hodinami; trénink bez času; další tempa volitelně.
- Ostrá partie: žádná nápověda ani hodnocení do konce hry.
- Tréninková partie: krátký vypínatelný živý komentář trenéra po každém tahu.
- Backend v Azure Container Apps se scale-to-zero: aplikace musí ukázat probouzení
  („probouzím soupeře“) a hodiny nesmí běžet dřív, než je soupeř připravený.
- Rozbor běží automaticky po každé partii; přehrávání s grafem hodnocení, vyhlídkami, materiálem, klasifikací tahů,
  odbočkami a dotazy na trenéra.

## Capabilities and Constraints

- Výchozí češtinu lze v Nastavení přepnout na angličtinu (bez dalšího kroku v úvodu). Tykání (anglicky „you“). Jeden srozumitelný výklad s radou pro příště, delší zápis variant až na vyžádání.
- Hodnocení tahů česky v plné škále (brilantní, skvělý, nejlepší, výborný, dobrý, teorie,
  nepřesnost, chyba, hrubá chyba, promarněná šance).
- Bez předčítání hlasem v 1. verzi.
- Gamifikace je součástí (etapa 3).
- Repo je veřejné (AGPL-3.0): žádné e-maily, přezdívky ani tajemství v kódu; odkaz na zdrojový
  kód v „O aplikaci“.
- PvP s přáteli později; architektura je na to připravená.

## Brand Commitments

- Název: TomChess.
- Uživatel požaduje „perfektní moderní grafický design“ a jednoduché hraní myší i prsty.

## Evidence on Hand

- Logo: kartotéční karta se žlutou záložkou a červenou linkou hlavičky, na ní jezdec vlastní
  kresby celý uvnitř karty (obrys v barvě karty ho odděluje od linky), na grafitové dlaždici
  #1b222c, stejné jako pozadí maskovatelné ikony. Jediný zdroj je `public/favicon.svg` (PWA ikony
  z něj generuje `npm run icons`); komponenta `Logo` je jeho dvojče v pevných barvách.
- Fotografie ani reference zatím neexistují; nevymýšlet hodnocení, uživatele ani statistiky.
- Figury: volně licencovaná sada cburnett (GPL-2.0+) dodávaná s chessground *(odvozeno)*.

## Product Principles

1. Partie je posvátná: tah myší i prstem musí být spolehlivý, hodiny férové a stav nikdy
   neztracený (obnova po výpadku i na jiném zařízení).
2. Pravda z enginu, výklad od trenéra: nic, co UI tvrdí o pozici, nesmí být vymyšlené.
3. Učit, ne soudit: chyby se vysvětlují konkrétně a vedou k procvičení.
4. Klid během hry, bohatost po hře: ostrá partie bez rozptylování, rozbor a výuka plné detailu.

## Accessibility & Inclusion

- Ovládání dotykem i myší rovnocenné; cíle dotyku nejméně 44 px *(odvozeno)*.
- Kontrast textu WCAG AA a respektování `prefers-reduced-motion` *(odvozeno)*.
