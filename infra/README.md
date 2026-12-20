# TomChess v Azure

Šablony nasazuje správce, ne CI. Nasazení z `main` nemá oprávnění nastavovat RBAC ani měnit DNS. Příkazy níže jsou pro PowerShell s přihlášenými `az` a `gh` v kořeni repozitáře. `$subscription`, `$group`, `$foundryGroup`, `$foundryAccount`, `$dnsGroup` a `$zone` označují cílové prostředky. Skupina aplikace musí existovat.

Parametr `location` (výchozí `germanywestcentral`) určuje region ACA, sítě, Cosmos DB Serverless, Storage Queue, ACR a obou spravovaných identit nezávisle na umístění skupiny. Použijte ho ve všech šablonách shodně. **Změna regionu nekopíruje data ani nepřesouvá existující aplikaci.** Web běží na globální Static Web Apps, modely v existujícím Foundry. Šablona modely nezakládá.

Externí prostředí ACA s profilem Consumption používá delegovanou podsíť `apps` ve vlastní VNet. API přijímá požadavky přes veřejný HTTPS ingress. Cosmos (`Sql`) a Storage (`queue`) mají vypnutý veřejný přístup a sdílené klíče. Provoz jde přes dva privátní endpointy v podsíti `endpoints` a privátní DNS zóny připojené k VNet. SDK i škálovací pravidlo používají běžné názvy služeb, nikoli domény `privatelink`. Přístup k datům vyžaduje identitu runtime. Síťové prostředky a registr se účtují i při nulovém počtu replik.

## První nasazení

1. Ověřte dostupnost serverless Cosmos a oprávnění k přidělování rolí i u existujícího Foundry. Kapacitu ACA lze před vytvořením placených endpointů ověřit samostatným nasazením `environment.bicep`. `main.bicep` používá stejný modul. Použijte skutečný prefix OIDC repozitáře (u nových repozitářů obsahuje neměnná ID).

```powershell
$location = 'germanywestcentral'
az deployment group create --subscription $subscription -g $group -n environment `
  --template-file .\infra\environment.bicep --parameters "location=$location" -o none
if ($LASTEXITCODE) { throw 'Prostředí ACA se nepodařilo vytvořit.' }
$prefix = gh api 'repos/{owner}/{repo}/actions/oidc/customization/sub' --jq .sub_claim_prefix
$base = az deployment group create --subscription $subscription -g $group -n foundation `
  --template-file .\infra\main.bicep --parameters "location=$location" "githubSubjectPrefix=$prefix" `
  "foundryGroup=$foundryGroup" "foundryAccount=$foundryAccount" `
  --query properties.outputs | ConvertFrom-Json
```

2. Zkontrolujte stav `Approved` obou endpointů a privátní záznamy pro databázi a frontu. Do registru nahrajte image sestavený z adresáře `backend` s tagem commitu a argumentem `SOURCE_REVISION` nastaveným na stejný SHA.

3. Nasaďte `infra/runtime.bicep` do stejné skupiny. Parametry `image`, `frontendOrigin`, `publicApiUrl`, `googleClientId`, `openAIEndpoint` jsou úplná adresa image, HTTPS origin webu a API bez koncových lomítek, veřejné ID OAuth a endpoint Azure OpenAI hlavního účtu. `publicApiUrl` musí odpovídat `API_BASE`, aby se OAuth callback neodvozoval z interního požadavku za TLS terminací. Modely musí být na účtu již nasazené. `allowedEmails`, `sessionSecret` a `chesscomLinks` předejte zabezpečenými parametry ARM (například odkazy na Key Vault ve vlastním souboru parametrů mimo repozitář). Použijte náhodný klíč alespoň 32 bajtů. Nevypisujte hodnoty do konzole ani do historie příkazů. Worker nemá přístup k proměnným přihlášení.

4. Před změnou DNS ověřte, že cílové záznamy nikomu jinému nepatří. Pro první vydání certifikátu ponechte `apiDomain` i `certificateId` prázdné.

```powershell
$runtime = az deployment group create --subscription $subscription -g $group -n runtime `
  --template-file .\infra\runtime.bicep --parameters "@$privateParameters" "location=$location" `
  --query properties.outputs | ConvertFrom-Json
az deployment group create --subscription $subscription -g $dnsGroup -n tomchess-dns `
  --template-file .\infra\dns.bicep --parameters "zoneName=$zone" `
  "frontendHost=$($base.frontendHost.value)" "apiHost=$($runtime.apiHost.value)" `
  "verificationId=$($runtime.verificationId.value)"
az staticwebapp hostname set --subscription $subscription -g $group -n tomchess-web --hostname "sachy.$zone"
az containerapp hostname add --subscription $subscription -g $group -n tomchess-api-vnet --hostname "api.sachy.$zone"
az containerapp hostname bind --subscription $subscription -g $group -n tomchess-api-vnet `
  --hostname "api.sachy.$zone" --environment $base.environmentName.value --validation-method CNAME
```

Při dalším nasazení `runtime.bicep` předejte také `apiDomain`, aktuální `certificateId` z `az containerapp hostname list`, aktuální image a původní chráněné hodnoty. Jinak zrušíte vazbu certifikátu, vrátíte starý image nebo zneplatníte relace.

## Vydání aplikace

Nastavte proměnné GitHub Actions `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `AZURE_RESOURCE_GROUP`, `AZURE_DEPLOY_CLIENT_ID` (výstup `deployClientId`, nikoli identita API), `AZURE_ACR_NAME` (výstup `registryName`), `GOOGLE_CLIENT_ID` a `API_BASE` (HTTPS origin API bez koncového lomítka). Nepřidávejte do GitHubu žádné přihlašovací údaje. Token pro SWA získá workflow při nasazení z Azure. Přihlášení přes OIDC je omezené na `main`.

Workflow **Azure** ověřuje šablony v PR. Automatické i ruční vydání čeká na úspěšný běh **CI** pro `push` do `main` se stejným SHA. Po neúspěchu nejdřív opravte nebo zopakujte odpovídající CI, pak spusťte vydání aktuálního `main`. Starší commit nelze vydat přes novější.

Workflow sestaví web a jeden image pro `tomchess-api-vnet` a `tomchess-worker-vnet`. Před publikováním `frontend/dist` ověří obě verze, nastavení škálování, `/healthz` a připravenost enginů přes `/api/ready` na přímém i veřejném hostiteli. Pro návrat verze vraťte změnu aplikace přes PR a znovu nasaďte.

## Přechod na vlastní síť a ověření

1. Před přepnutím porovnejte aktuální vydání s `main` a stav dat i front. Použijte stejný image (ověřte digest v obou ACR), původní chráněné hodnoty a samostatnou cílovou frontu, ne dva konzumenty jedné fronty. Pokud existují data k přenosu, nejprve zastavte zápisy a zajistěte jejich migraci. Pro nové cíle nastavte nové proměnné registru a nasazovací identity ještě před změnou workflow; původní proměnné tím zůstanou použitelné pro návrat.
2. Spusťte jednorázovou exekuci jobu s příkazem `python -m tomchess.selftest` místo `python -m tomchess.worker` bez změny definice jobu. Zkontrolujte enginy, zápis, čtení a smazání sondy v `tomchess/items` (`/userId`, `defaultTtl: -1`), frontu a odpovědi všech modelů. Selftest frontu jen čte. Ověřte i automatické spuštění jobu zprávou v `analysis` pro syntetickou ukončenou partii v nové testovací partition. Po dokončení zkontrolujte rozbor i komentář trenéra a odstraňte pouze položky sondy.
3. Koordinujte přepnutí mezi vydáními. Ponechte web a jeho DNS beze změny. Uložte původní CNAME, TXT a vazbu certifikátu pro návrat. Aktualizujte jen ověření `asuid.api` pod doménou webu, pokud se změnilo, a přímý CNAME API. V novém prostředí přidejte hostitele a vydejte certifikát podle příkazů výše. Vystavení vyžaduje přímý CNAME a může trvat několik minut. Po změně ověřte HTTPS, `/api/ready`, `/auth/login`, přesnou HTTPS adresu `/auth/google/callback` a odmítnutí nepřihlášeného `/api/me`. Skutečné přihlášení ověřuje uživatel.
4. Při neúspěchu přepnutí obnovte původní DNS a cíle workflow. Nevracejte provoz na neaktuální data ani na prostředí, které nesplňuje síťové zásady. Původní prostředky nemažte, dokud není návrat vyloučen.
5. Po vyloučení návratu ověřte, že na původní prostředky neodkazuje žádný aktivní workload, image, DNS záznam ani workflow. Pak smažte původní aplikace a joby, jejich prostředí a certifikáty. Odeberte role původních identit včetně role na Foundry a datových rolí Cosmos DB (`az cosmosdb sql role assignment list`), které na aktivním účtu zůstávají i po smazání identity. Nakonec smažte identity, registr, úložiště, databáze a nepoužité sítě a z GitHubu odstraňte proměnné, které `deploy.yml` nečte. Původní prostředí bez vlastní sítě bylo takto odstraněno 20. 12. 2026.

V Azure Monitor sledujte `Requests` a `Replicas` s minutovým intervalem. Aktivita přes HTTPS ingress má držet repliku; při měření 20 minut nečinnosti neposílejte ani HTTP sondy. Zkontrolujte i skutečný počet replik, protože chybějící metrika nemusí znamenat nulu.
