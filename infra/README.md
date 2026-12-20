# TomChess v Azure

Šablony nasazuje správce, ne CI. Nasazení z `main` nemá oprávnění nastavovat RBAC ani měnit DNS. Příkazy níže jsou pro PowerShell s přihlášenými `az` a `gh` v kořeni repozitáře. `$subscription`, `$group`, `$foundryGroup`, `$foundryAccount`, `$dnsGroup` a `$zone` označují cílové prostředky. Skupina aplikace musí existovat; její umístění určuje region úložiště, registru a identit. `computeLocation` musí být v obou šablonách stejné, protože určuje také serverless účet Cosmos. **Změna regionu nevytváří kopii dat.**

## První nasazení

1. Ověřte kapacitu pro ACA i serverless Cosmos a oprávnění k přidělování rolí také u existujícího Foundry. Použijte skutečný prefix OIDC repozitáře (u nových repozitářů obsahuje neměnná ID).

```powershell
$prefix = gh api 'repos/{owner}/{repo}/actions/oidc/customization/sub' --jq .sub_claim_prefix
$base = az deployment group create --subscription $subscription -g $group -n foundation `
  --template-file .\infra\main.bicep --parameters "githubSubjectPrefix=$prefix" `
  "foundryGroup=$foundryGroup" "foundryAccount=$foundryAccount" `
  --query properties.outputs | ConvertFrom-Json
```

2. Do registru nahrajte image sestavený z adresáře `backend` s tagem commitu. Před prvním vydáním lze použít prázdný HTTP server na portu 8000 se stejnou cestou k image v ACR. Do fronty do té doby neposílejte zprávy.

3. Nasaďte `infra/runtime.bicep` do stejné skupiny. Parametry `image`, `frontendOrigin`, `publicApiUrl`, `googleClientId`, `openAIEndpoint` jsou úplná adresa image, HTTPS origin webu a API bez koncových lomítek, veřejné ID OAuth a endpoint Azure OpenAI hlavního účtu. `publicApiUrl` musí odpovídat `API_BASE`, aby se OAuth callback neodvozoval z interního požadavku za TLS terminací. Modely musí být na účtu již nasazené. `allowedEmails`, `sessionSecret` a `chesscomLinks` předejte zabezpečenými parametry ARM (například odkazy na Key Vault ve vlastním souboru parametrů mimo repozitář). Použijte náhodný klíč alespoň 32 bajtů. Nevypisujte hodnoty do konzole ani do historie příkazů. Worker nemá přístup k proměnným přihlášení.

4. Před změnou DNS ověřte, že cílové záznamy nikomu jinému nepatří. Pro první vydání certifikátu ponechte `apiDomain` i `certificateId` prázdné.

```powershell
$runtime = az deployment group create --subscription $subscription -g $group -n runtime `
  --template-file .\infra\runtime.bicep --parameters "@$privateParameters" `
  --query properties.outputs | ConvertFrom-Json
az deployment group create --subscription $subscription -g $dnsGroup -n tomchess-dns `
  --template-file .\infra\dns.bicep --parameters "zoneName=$zone" `
  "frontendHost=$($base.frontendHost.value)" "apiHost=$($runtime.apiHost.value)" `
  "verificationId=$($runtime.verificationId.value)"
az staticwebapp hostname set --subscription $subscription -g $group -n tomchess-web --hostname "sachy.$zone"
az containerapp hostname add --subscription $subscription -g $group -n tomchess-api --hostname "api.sachy.$zone"
az containerapp hostname bind --subscription $subscription -g $group -n tomchess-api `
  --hostname "api.sachy.$zone" --environment tomchess-germanywestcentral --validation-method CNAME
```

Při dalším nasazení `runtime.bicep` předejte také `apiDomain`, aktuální `certificateId` z `az containerapp hostname list`, aktuální image a původní chráněné hodnoty. Jinak zrušíte vazbu certifikátu, vrátíte starý image nebo zneplatníte relace.

## Vydání aplikace

Nastavte proměnné GitHub Actions `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `AZURE_RESOURCE_GROUP`, `AZURE_CLIENT_ID` (výstup `deployClientId`, nikoli identita API), `ACR_NAME` (výstup `registryName`), `GOOGLE_CLIENT_ID` a `API_BASE` (HTTPS origin API bez koncového lomítka). Nepřidávejte do GitHubu žádné přihlašovací údaje. Token pro SWA získá workflow při nasazení z Azure. Přihlášení přes OIDC je omezené na `main`.

Workflow **Azure** ověřuje šablony v PR. Po změně aplikace na `main` nebo ručním spuštění nad `main` sestaví web a jeden image pro API i job, ověří připravenost API a vydá `frontend/dist`. Při vydání samotné infrastruktury bez zdrojů aplikace ověří pouze přístup. Pro návrat verze vraťte změnu aplikace přes PR a znovu nasaďte.

Po vydání ověřte `/healthz`, `/auth/login` a krátký test ve workeru. V Azure Monitor sledujte `Requests` a `Replicas` s minutovým intervalem. Aktivitu simulujte přes veřejný ingress; během měření nečinnosti neposílejte ani HTTP sondy. Zkontrolujte i skutečný počet replik, protože chybějící metrika nemusí znamenat nulu.
