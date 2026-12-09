// The review app on Azure Container Apps with PostgreSQL Flexible Server (B1ms, billed while it runs).
// Deploy: see "Deployment" in the README.

param location string = resourceGroup().location

@description('Container image, e.g. ghcr.io/deimos2002/eu-tenders-response-agents:<commit sha>.')
param image string

@description('Resource id of an existing Container Apps environment.')
param environmentId string

@secure()
@minLength(24)
@description('Letters and digits only: it goes into a connection URL.')
param dbPassword string

@secure()
@minLength(32)
param approvalSecret string

@secure()
@description('Empty: the app shows recorded runs only.')
param openaiApiKey string = ''

@description('Live agent runs per UTC day, about $0.012 each.')
param dailyLiveRuns int = 10

resource db 'Microsoft.DBforPostgreSQL/flexibleServers@2024-08-01' = {
  name: 'tenders-db-${uniqueString(resourceGroup().id)}'
  location: location
  sku: { name: 'Standard_B1ms', tier: 'Burstable' }
  properties: {
    version: '16'
    administratorLogin: 'tenders'
    administratorLoginPassword: dbPassword
    storage: { storageSizeGB: 32 }
    backup: { backupRetentionDays: 7 }
  }
}

// shortcut: any Azure address can reach the server, so TLS and the password protect it. Use a private network
// before storing real bids.
resource azureOnly 'Microsoft.DBforPostgreSQL/flexibleServers/firewallRules@2024-08-01' = {
  parent: db
  name: 'azure-services'
  properties: { startIpAddress: '0.0.0.0', endIpAddress: '0.0.0.0' }
}

resource app 'Microsoft.App/containerApps@2024-03-01' = {
  name: 'tenders-demo'
  location: location
  dependsOn: [ azureOnly ]
  properties: {
    managedEnvironmentId: environmentId
    configuration: {
      ingress: { external: true, targetPort: 8000, allowInsecure: false }
      secrets: concat([
        {
          name: 'database-url'
          value: 'postgresql://tenders:${dbPassword}@${db.properties.fullyQualifiedDomainName}/postgres?sslmode=require'
        }
        { name: 'approval-secret', value: approvalSecret }
      ], empty(openaiApiKey) ? [] : [ { name: 'openai-api-key', value: openaiApiKey } ])
    }
    template: {
      containers: [
        {
          name: 'app'
          image: image
          resources: { cpu: json('0.5'), memory: '1Gi' }
          env: concat([
            { name: 'DATABASE_URL', secretRef: 'database-url' }
            { name: 'TW_APPROVAL_SECRET', secretRef: 'approval-secret' }
            { name: 'TW_DAILY_LIVE_RUNS', value: empty(openaiApiKey) ? '0' : string(dailyLiveRuns) }
          ], empty(openaiApiKey) ? [] : [ { name: 'OPENAI_API_KEY', secretRef: 'openai-api-key' } ])
          probes: [ { type: 'Readiness', httpGet: { path: '/api/health', port: 8000 }, periodSeconds: 30 } ]
        }
      ]
      scale: { minReplicas: 1, maxReplicas: 1 } // live runs belong to one process (tw/web.py)
    }
  }
}

output url string = 'https://${app.properties.configuration.ingress.fqdn}'
