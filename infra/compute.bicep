param location string = 'germanywestcentral'

resource express 'Microsoft.App/managedEnvironments@2026-07-01' = {
  name: 'tomchess-express-${location}'
  location: location
  properties: {
    environmentMode: 'Express'
  }
}

resource jobs 'Microsoft.App/managedEnvironments@2026-07-01' = {
  name: 'tomchess-jobs-${location}'
  location: location
  properties: {
    environmentMode: 'WorkloadProfiles'
    workloadProfiles: [
      { name: 'Consumption', workloadProfileType: 'Consumption' }
    ]
  }
}

output environmentName string = express.name
output jobEnvironmentName string = jobs.name
