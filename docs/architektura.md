# Architektura

**O pozici, čase a výsledku rozhoduje server.** Web i jeho instalovaná verze pro Android používají stejné herní API. Enginy poběží na CPU v klasických Azure Container Apps (ACA), nikoli v telefonu. Jde o návrh pro [TomChess](../README.md), ne o popis existujícího nasazení.

```mermaid
flowchart LR
    SWA["Azure Static Web Apps"] -->|Web a PWA| Client["Prohlížeč / Android"]
    Client -->|Přímé HTTPS| API["Herní API v ACA"]
    API <-->|UCI| Bot["Maia-3 nebo Stockfish v ACA"]
    API <-->|Partie a profil| DB[("Trvalé úložiště")]
    API -->|Dokončená partie| Queue["Fronta rozborů"]
    Queue --> Job["ACA Job se Stockfishem"]
    Job <-->|Pozice a výsledky| DB
    Job <-->|Ověřené varianty a výklad| AI["Azure AI Foundry"]
```

## Klient, přímé API a přístup

Azure Static Web Apps (SWA) bude doručovat web na `sachy.tomasonline.net`. Klient se připojí **přímo k samostatnému vstupu ACA** přes HTTPS, později případně přes WSS. [Integrované API SWA](https://learn.microsoft.com/azure/static-web-apps/apis-overview) nepodporuje WebSocket a omezuje požadavek na 45 sekund. [Vstup ACA](https://learn.microsoft.com/azure/container-apps/ingress-overview) WebSocket podporuje. Rozbor přesto nečeká v otevřeném HTTP požadavku.

Pro API zajistit TLS a povolit v CORS jen zamýšlený původ webu. Při navazování WebSocketu ověřit původ i relaci. Oprávnění se kontroluje na serveru při každém přístupu k partii, lekci, profilu nebo analýze. PWA může pro práci bez sítě ukládat veřejné součásti aplikace, ne soukromé odpovědi API do sdílené mezipaměti.

1. Server [ověří Google ID token](https://developers.google.com/identity/gsi/web/guides/verify-google-id-token): podpis, vydavatele, cílové publikum a expiraci. Přihlášení samo o sobě nenahrazuje pozvánku.
2. Pozvánku spojí s ověřenou identitou. Pokud Google neručí za vlastnictví dané e-mailové adresy, musí ji hráč prokázat zvlášť. Stabilním identifikátorem je `sub`, nikoli měnitelná adresa.
3. Server vytvoří zabezpečenou relaci s ochranou proti CSRF. Odebrání přístupu zneplatní i dosavadní relace. Přihlášení musí fungovat také při návratu z prohlížeče do instalované PWA.

## Tah, hodiny a obnova

Trvalé úložiště musí podporovat podmíněný zápis podle revize. Kandidátem je Azure Cosmos DB v režimu serverless. Záznam partie obsahuje počáteční pozici, historii tahů, hráče a barvy, nastavení soupeře a tempa, revizi, zbývající časy, stranu na tahu, okamžik spuštění jejích hodin a případný výsledek. Zobrazený odpočet v klientovi je orientační.

1. Klient odešle identifikátor partie, očekávanou revizi, jedinečný identifikátor požadavku a tah. Po ověření přístupu server rozezná opakování stejného požadavku a vrátí jeho uložený výsledek, i když už je na tahu soupeř. Při konfliktu revize vrátí aktuální stav.
2. U nového tahu server ověří stranu na tahu, [hodiny a pravidla](produkt.md). Tah, čas, novou revizi, případný výsledek a záznam o zpracování požadavku uloží atomicky. Dva souběžné tahy ke stejné revizi nemohou oba uspět.
3. Je-li na tahu počítač, API předá výchozí pozici a posloupnost tahů místnímu procesu enginu přes UCI. Výpočet má časový limit. Server zkontroluje legalitu odpovědi i platnost revize a uloží tah stejným postupem. Klient nemá přímý přístup k UCI ani k libovolným výpočtům.
4. Při pádu repliky lze ze záznamu poznat, že bot ještě neodpověděl, a práci obnovit. Opožděná odpověď nesmí změnit novější revizi ani ukončenou partii. Při nedostupnosti enginu služba ohlásí chybu, nepřipíše hráči prohru za vlastní selhání.
5. Po probuzení telefonu nebo otevření hry na jiném zařízení klient načte potvrzený stav. Server odvodí skutečný zůstatek z uložených časů a uplynulé doby, včetně případného konce na čas. Nevyžaduje běžící časovač v Androidu, trvalé připojení ani stejnou repliku.

## Škálování na nulu po nečinnosti

Cílem je udržet službu dostupnou během živé hry a po zhruba **20 minutách nečinnosti** uvolnit poslední repliku. Pro první měření nastavíme `minReplicas: 0` a `cooldownPeriod: 1200` (sekundy). [Schéma ACA](https://learn.microsoft.com/azure/templates/microsoft.app/2025-07-01/containerapps#scale) tuto prodlevu umožňuje. Podle [pravidel škálování](https://learn.microsoft.com/azure/container-apps/scale-app) se týká přechodu z poslední repliky na nulu, nikoli každého snížení počtu replik. **Přesný čas vypnutí není zaručený.**

| Situace | Signál aktivity a jeho konec |
|---|---|
| Otevření hry | Klient probudí API. Hodiny počkají na připravenost soupeře. |
| Viditelná časovaná partie | Přibližně jednou za minutu odešle klient malý autentizovaný požadavek (heartbeat) přes vstup ACA. Server ověří, že hra stále běží. Heartbeat není tah, nepřidává čas a neprodlužuje platnost partie. |
| Časovaná hra na pozadí | Android může odesílání zastavit. Server eviduje aktivitu nejvýše do vypršení běžících hodin. Pouze platný tah stanoví nový termín. Pro udržení repliky nezávisle na klientovi ověříme samostatné pravidlo škálování nad frontou s jednou obnovovanou zprávou na partii a expirací podle tohoto termínu. |
| Konec nebo pád | Při ukončení hry zastavit heartbeat a odstranit signál z fronty. Po pádu zanikne neobnovený signál sám. Výsledek partie nezávisí na přítomnosti zprávy ve frontě. |
| Trénink bez hodin, studium a rozbor | Při nečinnosti uložit a odložit trénink. Aktivitu při studiu obnovit jen při skutečné interakci. Domovská stránka, zapomenutá záložka ani dohraná partie nesmějí službu udržovat vzhůru. |

Volání `localhost` uvnitř kontejneru neprokazuje provoz na vstupu ACA. Naopak nesouvisející HTTP požadavek může uspání oddálit. Proto při [měření](etapy.md) oddělíme poslední herní aktivitu, poslední požadavek na vstupu, zánik signálu ve frontě a skutečný přechod na nulu. Stav hry musí být obnovitelný i tehdy, když škálování neproběhne podle očekávání.

## Rozbor mimo časovanou hru

Po skončení partie se uloží požadavek na [rozbor](rozbor.md) navázaný na konečnou revizi. Navrhujeme samostatnou frontu a [událostí spouštěnou úlohu ACA](https://learn.microsoft.com/azure/container-apps/jobs) s vlastním procesem Stockfishe, rozpočtem CPU a omezeným souběhem. Nejde o frontu signalizující živou hru. Rozbor může doběhnout po zavření telefonu i při nulovém počtu replik herního API.

Úloha ukládá mezivýsledky a pro český komentář volá GPT-6.2 Sol v Azure AI Foundry přes spravovanou identitu. Přístupové údaje ani konfigurace nasazení nepatří do klienta nebo repozitáře. Opakované zpracování nesmí zdvojit chyby, lekce ani odměny v [profilu](trenink.md).
