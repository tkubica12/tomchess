param zoneName string
param webLabel string = 'sachy'
param frontendHost string
param apiHost string
param verificationId string

resource zone 'Microsoft.Network/dnsZones@2018-05-01' existing = {
  name: zoneName
}

resource validation 'Microsoft.Network/dnsZones/TXT@2018-05-01' = {
  parent: zone
  name: 'asuid.api.${webLabel}'
  properties: {
    TTL: 300
    TXTRecords: [
      { value: [verificationId] }
    ]
  }
}

resource web 'Microsoft.Network/dnsZones/CNAME@2018-05-01' = {
  parent: zone
  name: webLabel
  properties: {
    TTL: 300
    CNAMERecord: { cname: frontendHost }
  }
}

resource api 'Microsoft.Network/dnsZones/CNAME@2018-05-01' = {
  parent: zone
  name: 'api.${webLabel}'
  properties: {
    TTL: 300
    CNAMERecord: { cname: apiHost }
  }
  dependsOn: [validation]
}
