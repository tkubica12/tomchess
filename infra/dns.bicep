param zoneName string
param webLabel string = 'sachy'
@secure()
param validationToken string

resource zone 'Microsoft.Network/dnsZones@2018-05-01' existing = {
  name: zoneName
}

resource validation 'Microsoft.Network/dnsZones/TXT@2018-05-01' = {
  parent: zone
  name: '_dnsauth.api.${webLabel}'
  properties: {
    TTL: 300
    TXTRecords: [
      { value: [validationToken] }
    ]
  }
}
