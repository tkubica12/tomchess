targetScope = 'resourceGroup'

param location string = 'germanywestcentral'
param foundryGroup string
param foundryAccount string
@description('sub_claim_prefix returned by GitHub actions/oidc/customization/sub')
param githubSubjectPrefix string

var suffix = uniqueString(resourceGroup().id, location)

module compute 'environment.bicep' = {
  name: 'tomchess-environment'
  params: { location: location }
}

resource runtime 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: 'tomchess-runtime-${location}'
  location: location
}

resource deploy 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: 'tomchess-deploy-${location}'
  location: location
}

resource mainBranch 'Microsoft.ManagedIdentity/userAssignedIdentities/federatedIdentityCredentials@2023-01-31' = {
  parent: deploy
  name: 'github-main'
  properties: {
    issuer: 'https://token.actions.githubusercontent.com'
    audiences: ['api://AzureADTokenExchange']
    subject: '${githubSubjectPrefix}:ref:refs/heads/main'
  }
}

resource registry 'Microsoft.ContainerRegistry/registries@2023-07-01' = {
  name: 'tomchess${suffix}'
  location: location
  dependsOn: [compute]
  sku: { name: 'Basic' }
  properties: { adminUserEnabled: false }
}

resource registryRoles 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for role in [
  { identity: runtime.id, role: '7f951dda-4ed3-4680-a7ca-43fe172d538d' } // AcrPull
  { identity: deploy.id, role: '8311e382-0749-4cb8-b61a-304f252e45ec' } // AcrPush
]: {
  name: guid(registry.id, role.identity, role.role)
  scope: registry
  properties: {
    principalId: role.identity == runtime.id ? runtime.properties.principalId : deploy.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', role.role)
  }
}]

resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: 'tomchess${suffix}'
  location: location
  dependsOn: [compute]
  kind: 'StorageV2'
  sku: { name: 'Standard_LRS' }
  properties: {
    minimumTlsVersion: 'TLS1_2'
    supportsHttpsTrafficOnly: true
    allowBlobPublicAccess: false
    allowSharedKeyAccess: false
    publicNetworkAccess: 'Disabled'
    networkAcls: {
      bypass: 'None'
      defaultAction: 'Deny'
      ipRules: []
    }
  }
}

resource queueService 'Microsoft.Storage/storageAccounts/queueServices@2023-05-01' existing = {
  parent: storage
  name: 'default'
}

resource queue 'Microsoft.Storage/storageAccounts/queueServices/queues@2023-05-01' = {
  parent: queueService
  name: 'analysis'
}

resource queueContributor 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: storage
  name: guid(storage.id, runtime.id, 'queue')
  properties: {
    principalId: runtime.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '974c5e8b-45b9-4653-ba55-5f855dd0fb88')
  }
}

resource cosmos 'Microsoft.DocumentDB/databaseAccounts@2024-11-15' = {
  name: 'tomchess-${location}-${uniqueString(resourceGroup().id)}'
  location: location
  // Do not allocate a serverless account until compute capacity is confirmed.
  dependsOn: [compute]
  kind: 'GlobalDocumentDB'
  properties: {
    databaseAccountOfferType: 'Standard'
    locations: [
      { locationName: location, failoverPriority: 0 }
    ]
    capabilities: [
      { name: 'EnableServerless' }
    ]
    disableLocalAuth: true
    publicNetworkAccess: 'Disabled'
    ipRules: []
  }
}

module endpoints 'endpoint.bicep' = [for service in [
  { group: 'Sql', id: cosmos.id, zone: 'privatelink.documents.azure.com' }
  { group: 'queue', id: storage.id, zone: 'privatelink.queue.${az.environment().suffixes.storage}' }
]: {
  name: 'tomchess-${service.group}'
  params: {
    location: location
    networkId: compute.outputs.networkId
    group: service.group
    serviceId: service.id
    zoneName: service.zone
  }
}]

resource database 'Microsoft.DocumentDB/databaseAccounts/sqlDatabases@2024-11-15' = {
  name: 'tomchess'
  parent: cosmos
  properties: {
    resource: { id: 'tomchess' }
  }
}

resource data 'Microsoft.DocumentDB/databaseAccounts/sqlDatabases/containers@2024-11-15' = {
  name: 'items'
  parent: database
  properties: {
    resource: {
      id: 'items'
      partitionKey: {
        paths: ['/userId']
        kind: 'Hash'
        version: 2
      }
      defaultTtl: -1
    }
  }
}

resource cosmosContributor 'Microsoft.DocumentDB/databaseAccounts/sqlRoleAssignments@2024-11-15' = {
  parent: cosmos
  name: guid(database.id, runtime.id, 'sql')
  properties: {
    principalId: runtime.properties.principalId
    roleDefinitionId: '${cosmos.id}/sqlRoleDefinitions/00000000-0000-0000-0000-000000000002'
    scope: '${cosmos.id}/dbs/${database.name}'
  }
}

module inference 'inference.bicep' = {
  scope: resourceGroup(foundryGroup)
  name: 'tomchess-inference'
  params: {
    account: foundryAccount
    principalId: runtime.properties.principalId
  }
}

resource frontend 'Microsoft.Web/staticSites@2024-04-01' = {
  name: 'tomchess-web'
  // Keep the existing global site's management region.
  location: 'westeurope'
  sku: { name: 'Free', tier: 'Free' }
  properties: {
    provider: 'Custom'
    allowConfigFileUpdates: true
  }
}

resource sitePublisher 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: frontend
  name: guid(frontend.id, deploy.id, 'publish')
  properties: {
    principalId: deploy.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', 'b24988ac-6180-42a0-ab88-20f7382dd24c')
  }
}

output registryName string = registry.name
output environmentName string = compute.outputs.environmentName
output storageName string = storage.name
output cosmosName string = cosmos.name
output frontendHost string = frontend.properties.defaultHostname
output deployClientId string = deploy.properties.clientId
