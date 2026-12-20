param location string = 'germanywestcentral'
param image string
param frontendOrigin string
param publicApiUrl string
param googleClientId string
param openAIEndpoint string
param openAIDeployment string = 'gpt-6.2-sol'
param fastDeployment string = 'gpt-6-luna'
param deepDeployment string = 'gpt-6.3-astra'
param apiDomain string = ''
param certificateId string = ''
@secure()
param allowedEmails string
@secure()
param sessionSecret string
@secure()
param chesscomLinks string

resource environment 'Microsoft.App/managedEnvironments@2025-07-01' existing = {
  name: 'tomchess-vnet-${location}'
}

resource runtime 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' existing = {
  name: 'tomchess-runtime-${location}'
}

resource deploy 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' existing = {
  name: 'tomchess-deploy-${location}'
}

var suffix = uniqueString(resourceGroup().id, location)
resource registry 'Microsoft.ContainerRegistry/registries@2023-07-01' existing = {
  name: 'tomchess${suffix}'
}

resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' existing = {
  name: 'tomchess${suffix}'
}

resource cosmos 'Microsoft.DocumentDB/databaseAccounts@2024-11-15' existing = {
  name: 'tomchess-${location}-${uniqueString(resourceGroup().id)}'
}

var identity = {
  type: 'UserAssigned'
  userAssignedIdentities: {
    '${runtime.id}': {}
  }
}
var registries = [
  { server: registry.properties.loginServer, identity: runtime.id }
]
var resources = { cpu: 2, memory: '4Gi' }
var sharedEnv = [
  { name: 'AZURE_CLIENT_ID', value: runtime.properties.clientId }
  { name: 'COSMOS_ENDPOINT', value: cosmos.properties.documentEndpoint }
  { name: 'COSMOS_DATABASE', value: 'tomchess' }
  { name: 'STORAGE_ACCOUNT_URL', value: storage.properties.primaryEndpoints.queue }
  { name: 'ANALYSIS_QUEUE', value: 'analysis' }
  { name: 'AZURE_OPENAI_ENDPOINT', value: openAIEndpoint }
  { name: 'AZURE_OPENAI_DEPLOYMENT', value: openAIDeployment }
  { name: 'AZURE_OPENAI_FAST_DEPLOYMENT', value: fastDeployment }
  { name: 'AZURE_OPENAI_DEEP_DEPLOYMENT', value: deepDeployment }
]

resource api 'Microsoft.App/containerApps@2025-07-01' = {
  name: 'tomchess-api-vnet'
  location: location
  identity: identity
  properties: {
    environmentId: environment.id
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: {
        external: true
        targetPort: 8000
        transport: 'auto'
        allowInsecure: false
        customDomains: empty(apiDomain) ? [] : [
          { name: apiDomain, bindingType: 'SniEnabled', certificateId: certificateId }
        ]
      }
      registries: registries
      secrets: [
        { name: 'allowed-emails', value: allowedEmails }
        { name: 'session-secret', value: sessionSecret }
        { name: 'chesscom-links', value: chesscomLinks }
      ]
    }
    template: {
      containers: [
        {
          name: 'api'
          image: image
          resources: resources
          env: concat(sharedEnv, [
            { name: 'FRONTEND_ORIGIN', value: frontendOrigin }
            { name: 'PUBLIC_API_URL', value: publicApiUrl }
            { name: 'GOOGLE_CLIENT_ID', value: googleClientId }
            { name: 'ALLOWED_EMAILS', secretRef: 'allowed-emails' }
            { name: 'SESSION_SECRET', secretRef: 'session-secret' }
            { name: 'CHESSCOM_LINKS', secretRef: 'chesscom-links' }
          ])
        }
      ]
      scale: {
        minReplicas: 0
        maxReplicas: 1
        cooldownPeriod: 1200
        rules: [
          { name: 'http', http: { metadata: { concurrentRequests: '1' } } }
        ]
      }
    }
  }
}

resource worker 'Microsoft.App/jobs@2025-07-01' = {
  name: 'tomchess-worker-vnet'
  location: location
  identity: identity
  properties: {
    environmentId: environment.id
    workloadProfileName: 'Consumption'
    configuration: {
      registries: registries
      triggerType: 'Event'
      replicaTimeout: 1800
      replicaRetryLimit: 1
      eventTriggerConfig: {
        parallelism: 1
        replicaCompletionCount: 1
        scale: {
          minExecutions: 0
          maxExecutions: 1
          pollingInterval: 30
          rules: [
            {
              name: 'analysis'
              type: 'azure-queue'
              identity: runtime.id
              metadata: {
                accountName: storage.name
                queueName: 'analysis'
                queueLength: '1'
              }
            }
          ]
        }
      }
    }
    template: {
      containers: [
        {
          name: 'worker'
          image: image
          command: ['python', '-m', 'tomchess.worker']
          env: sharedEnv
          resources: resources
        }
      ]
    }
  }
}

resource apiDeploy 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: api
  name: guid(api.id, deploy.id, 'update')
  properties: {
    principalId: deploy.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '358470bc-b998-42bd-ab17-a7e34c199c0f')
  }
}

resource jobDeploy 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: worker
  name: guid(worker.id, deploy.id, 'update')
  properties: {
    principalId: deploy.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '4e3d2b60-56ae-4dc6-a233-09c8e5a82e68')
  }
}

resource identityOperator 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: runtime
  name: guid(runtime.id, deploy.id, 'assign')
  properties: {
    principalId: deploy.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', 'f1a07417-d97a-45cb-824c-7a7467783830')
  }
}

resource environmentReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: environment
  name: guid(environment.id, deploy.id, 'read')
  properties: {
    principalId: deploy.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '1b32c00b-7eff-4c22-93e6-93d11d72d2d8')
  }
}

output apiHost string = api.properties.configuration.ingress.fqdn
output verificationId string = api.properties.customDomainVerificationId
