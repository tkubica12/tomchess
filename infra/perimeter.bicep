param location string = 'germanywestcentral'

resource cosmos 'Microsoft.DocumentDB/databaseAccounts@2024-11-15' existing = {
  name: 'tomchess-${location}-${uniqueString(resourceGroup().id)}'
}

resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' existing = {
  name: 'tomchess${uniqueString(resourceGroup().id, location)}'
}

resource perimeter 'Microsoft.Network/networkSecurityPerimeters@2025-01-01' = {
  name: 'tomchess-data-${location}'
  location: location
  properties: {}
}

resource profile 'Microsoft.Network/networkSecurityPerimeters/profiles@2025-01-01' = {
  parent: perimeter
  name: 'runtime'
  properties: {}
}

resource inbound 'Microsoft.Network/networkSecurityPerimeters/profiles/accessRules@2025-01-01' = {
  parent: profile
  name: 'same-subscription'
  properties: {
    direction: 'Inbound'
    subscriptions: [
      { id: subscription().id }
    ]
  }
}

resource associations 'Microsoft.Network/networkSecurityPerimeters/resourceAssociations@2025-01-01' = [for target in [
  { name: 'cosmos', id: cosmos.id }
  { name: 'queue', id: storage.id }
]: {
  parent: perimeter
  name: target.name
  properties: {
    accessMode: 'Enforced'
    profile: { id: profile.id }
    privateLinkResource: { id: target.id }
  }
  dependsOn: [inbound]
}]
