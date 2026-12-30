# TomChess v Azure

Šablony nasazuje správce v režimu **Incremental**. GitHub Actions vydávají jen obraz a web, nespravují síť, role ani DNS. Názvy skupin, profil Front Door, identifikátory a chráněné parametry patří mimo veřejný repozitář. Ve všech příkazech vyberte cílové předplatné výslovně.

## Cílové prostředí

- V Germany West Central běží API v [ACA Express](https://learn.microsoft.com/azure/container-apps/express-overview) a jeden event-driven Job na Consumption. Obě prostředí používají výchozí síť Azure, tentýž obraz `linux/amd64` a stejnou běhovou UAMI. Express nepodporuje Jobs ani vlastní škálování podle fronty.
- Front Door Standard ve stávajícím profilu s časovým limitem 120 s zajišťuje vlastní doménu a TLS. TomChess má vlastní endpoint, trasu, doménu, skupinu a jeden origin. Bez cache, vazby na výchozí doménu Front Door a pravidelných sond. Origin přijímá HTTPS i přímo, jméno v certifikátu se ověřuje. Autorizaci vždy vynucuje API.
- Cosmos DB for NoSQL Serverless a Queue Storage mají `publicNetworkAccess: SecuredByPerimeter`, klíče vypnuté, žádné síťové výjimky a `bypass: None`. Storage má navíc `defaultAction: Deny`. [Enforced NSP](https://learn.microsoft.com/azure/private-link/network-security-perimeter-transition) povoluje příchozí přístup jen z předplatného nasazení; stále jsou nutné datové role. [Podpora Cosmos DB je v preview](https://learn.microsoft.com/azure/cosmos-db/how-to-configure-nsp), mimo jiné s omezením bodové obnovy. [Queue Storage](https://learn.microsoft.com/azure/storage/common/storage-network-security-perimeter) používá HTTPS a stejnou identitu včetně škálování.

## Nová instalace

Pro prázdnou skupinu použijte `main.bicep` (zakládá i data, role a web). Nepoužívejte ho pro přepnutí existující instalace. Parametry všech šablon `location` musí odpovídat. Změna regionu ani skupiny není migrace dat.

```powershell
$prefix = gh api 'repos/{owner}/{repo}/actions/oidc/customization/sub' --jq .sub_claim_prefix
az deployment group create --subscription $subscription -g $group -n foundation `
  --template-file .\infra\main.bicep --parameters "githubSubjectPrefix=$prefix" `
  "foundryGroup=$foundryGroup" "foundryAccount=$foundryAccount" -o none
```

Šablona nevytváří modely ve stávajícím Foundry. Nahrajte do ACR ověřený obraz z `backend` se shodným tagem a argumentem `SOURCE_REVISION` podle SHA. `runtime.bicep` se nasazuje zvlášť pro `target=api` a `target=worker`. Parametry `image`, HTTPS `frontendOrigin`, `publicApiUrl` bez koncového lomítka, `googleClientId`, `openAIEndpoint` a názvy modelů musí odpovídat konfiguraci webu a Foundry. `allowedEmails`, `sessionSecret` a `chesscomLinks` předejte zabezpečenými parametry ARM, ne v příkazové řádce nebo výstupech. Pro novou instalaci použijte náhodné tajemství nejméně 32 bajtů; pro worker předejte místo údajů přihlášení prázdné řetězce. Web a jeho vlastní doménu nakonfigurujte v SWA odděleně.

## Přechod se zachováním dat

1. V oddělené laboratoři ověřte zákaz bez pravidla (403) a povolení pouze přes pravidlo předplatného, skutečné klienty Cosmos a Queue, zahřátí enginů z nuly a celý tok syntetické partie přes KEDA až po trvalý rozbor a prázdnou frontu. Nepoužívejte produkční účty ani reálné hráče.
2. Zastavte souběžná vydání. U původního API a Jobu ověřte shodu obrazu s nasazeným SHA, vazby UAMI, původní CNAME, TTL, certifikát, stav záloh a privátních endpointů. Periodická záloha po 4 h s retencí 8 h není bodová obnova. Neměňte schéma, položky ani frontu. Přes původní síť pořiďte jen počty dokumentů, partií, profilů a rozborů pomocí `SELECT VALUE COUNT(1)`. Zvlášť počítejte aktivní partie a čekající/běžící rozbory, čtěte jen metadata fronty a stav exekucí. Při aktivitě nebo nejistotě nepřepínejte.
3. Nasaďte `compute.bicep` a `runtime.bicep` s `target=api` nad stávající skupinou. Zachovejte původní chráněné hodnoty včetně podpisu relací, Google klienta, adres, odkazů, Foundry a běhové identity. Nepředávejte tajemství do logů ani do workeru. `PUBLIC_API_URL` určuje veřejnou adresu `/auth/google/callback`, nikoli jméno originu.
4. Do skupiny stávajícího profilu nasaďte `frontdoor.bicep` s `profileName`, `apiDomain` a `originHost` (FQDN Express). Z `validationProperties.validationToken` nové domény předejte `validationToken` do `dns.bicep` ve skupině zóny s `zoneName`. Šablona zapisuje pouze TXT `_dnsauth.api.sachy`. Ověřte, že záznam nekoliduje. Nechte původní CNAME, TXT `asuid`, certifikát ACA a web beze změny. Vyčkejte na `Approved` a ověřte certifikát i trasu přes `curl --connect-to` se skutečným veřejným jménem v TLS a Host.
5. Nasaďte `perimeter.bicep` nad stejnými účty s vypnutým veřejným přístupem. Ověřte obě asociace `Enforced`, žádné potíže s aplikací pravidel a jediné příchozí pravidlo. Změňte pouze `properties.publicNetworkAccess` na `SecuredByPerimeter` pomocí PATCH, nikdy `Enabled`. Zkontrolujte nezměněné zásady a původní privátní cestu. Privátní endpointy pravidla NSP neomezují.
6. Bezprostředně před předáním opakujte kontroly z bodu 2. Na původním Jobu použijte `POST .../suspend?api-version=2026-07-01`. Potvrďte `Suspended`, žádný rozpracovaný běh ani zprávu a teprve pak nasaďte `runtime.bicep` s `target=worker`. Ověřte nový Job `Ready`, typ Event, 0–1 běh, `azure-queue`, UAMI, `queueLength=1`, interval 30 s. Jednorázové kontrolní spuštění čte pouze agregace a hloubku fronty; nespouštějte proti živým datům zapisující selftest. Porovnejte stejné počty přes veřejná jména chráněná NSP a přes původní privátní cestu.
7. Na novém vstupu ověřte platné TLS, CORS, `/api/ready?wait=25`, `/auth/login` a přesnou adresu callbacku, odmítnutí nepřihlášeného `/api/me` a stejné nastavení relací. Skutečnou relaci a přihlášení ověřuje hráč, nikoli sonda. Při splnění podmínek změňte pouze `api.sachy` (CNAME, s kontrolou původního ETag a TTL 300) na `endpointHost`. Během doběhu DNS musí fungovat obě cesty. Znovu ověřte HTTPS, enginy, odezvu z nuly, počty a frontu.

**Návrat:** při regresi obnovte přesný původní CNAME. Před obnovením původního Jobu pozastavte nový, vyčkejte na dokončení exekucí, zkontrolujte frontu, potom použijte `POST .../resume?api-version=2026-07-01` a ověřte `Ready`. Nikdy nespouštějte oba konzumenty zároveň. Zastavte vydávání do nových cílů. Neobnovujte starou kopii dat. Původní infrastrukturu včetně `environment.bicep` a `endpoint.bicep` ponechte pro návrat. Hlídejte platnost původního certifikátu: bez přímého CNAME nelze spoléhat na automatickou obnovu. Ponechané síťové prostředky se dál účtují.

## Vydání aplikace

Proměnné Actions: `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `AZURE_RESOURCE_GROUP`, `AZURE_DEPLOY_CLIENT_ID` (nasazovací identita, ne běhová), `AZURE_ACR_NAME`, `GOOGLE_CLIENT_ID` a `API_BASE`. OIDC jen z `main`. Správce předem přidělí role na konkrétní nové cíle. CI zkontroluje verzi, web, backend a obraz. Workflow **Azure** vyžaduje úspěšné CI pro stejný SHA na `main`, ověřuje prostředí Express, škálování 0–1 a Job, nasadí shodný obraz a teprve po ověření verze a enginů na obou adresách publikuje SWA.

Express nemusí vrátit `latestReadyRevisionName` ani `cooldownPeriod`. Měřte skutečné repliky přes ARM bez požadavků na API. V izolovaném testu usnulo přibližně za šest minut; heartbeat po 60 s má smysl jen na viditelné stránce při interakci v posledních pěti minutách, i při hře na čas.
