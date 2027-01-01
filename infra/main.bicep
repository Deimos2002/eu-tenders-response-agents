// The review app on Azure Container Apps with an external PostgreSQL database (Neon's free plan is enough).
// Deploy: see "Deployment" in the README.

@description('Region of the Container Apps environment; the resource group can be elsewhere.')
param location string

@description('Container image, e.g. ghcr.io/deimos2002/eu-tenders-response-agents:<commit sha>.')
param image string

@description('Resource id of an existing Container Apps environment.')
param environmentId string

@secure()
@description('postgresql://user:password@host/database?sslmode=require')
param databaseUrl string

@secure()
@description('A new value per deployment is fine: the app issues and checks each token within one request.')
param approvalSecret string = newGuid()

@secure()
@description('Key of the Azure OpenAI resource. Empty: the app shows recorded runs only.')
param azureOpenaiApiKey string = ''

@description('https://<resource>.openai.azure.com/openai/v1; the deployment is called gpt-5-mini.')
param azureOpenaiBaseUrl string = ''

@description('Live agent runs per UTC day, about $0.012 each.')
param dailyLiveRuns int = 10

resource app 'Microsoft.App/containerApps@2024-03-01' = {
  name: 'tenders-demo'
  location: location
  properties: {
    managedEnvironmentId: environmentId
    configuration: {
      ingress: { external: true, targetPort: 8000, allowInsecure: false }
      secrets: concat([
        { name: 'database-url', value: databaseUrl }
        { name: 'approval-secret', value: approvalSecret }
      ], empty(azureOpenaiApiKey) ? [] : [ { name: 'azure-openai-api-key', value: azureOpenaiApiKey } ])
    }
    template: {
      containers: [
        {
          name: 'app'
          image: image
          resources: { cpu: json('0.25'), memory: '0.5Gi' }
          env: concat([
            { name: 'DATABASE_URL', secretRef: 'database-url' }
            { name: 'TW_APPROVAL_SECRET', secretRef: 'approval-secret' }
            { name: 'TW_DAILY_LIVE_RUNS', value: empty(azureOpenaiApiKey) ? '0' : string(dailyLiveRuns) }
          ], empty(azureOpenaiApiKey) ? [] : [
            { name: 'AZURE_OPENAI_BASE_URL', value: azureOpenaiBaseUrl }
            { name: 'AZURE_OPENAI_API_KEY', secretRef: 'azure-openai-api-key' }
          ])
          // The page, not /api/health: a query every 30 seconds would keep a scale-to-zero database awake.
          probes: [ { type: 'Readiness', httpGet: { path: '/', port: 8000 }, periodSeconds: 30 } ]
        }
      ]
      scale: { minReplicas: 0, maxReplicas: 1 } // sleeps when unused; live runs belong to one process (tw/web.py)
    }
  }
}

output url string = 'https://${app.properties.configuration.ingress.fqdn}'
