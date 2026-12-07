param location string = resourceGroup().location
param prefix string = 'eag'
param registryName string
param environmentName string
param identityName string
param apimName string
param imageTag string = '0.1.0'
@secure()
@minLength(32)
param backendSecret string
resource acr 'Microsoft.ContainerRegistry/registries@2023-07-01' existing = { name: registryName }
resource env 'Microsoft.App/managedEnvironments@2024-03-01' existing = { name: environmentName }
resource pullIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' existing = { name: identityName }
resource apim 'Microsoft.ApiManagement/service@2024-05-01' existing = { name: apimName }
resource app 'Microsoft.App/containerApps@2024-03-01' = {
  name: '${prefix}-api'
  location: location
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: { '${pullIdentity.id}': {} }
  }
  properties: {
    managedEnvironmentId: env.id
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: { external: true, targetPort: 8080, allowInsecure: false }
      registries: [{ server: acr.properties.loginServer, identity: pullIdentity.id }]
      secrets: [{ name: 'backend-key', value: backendSecret }]
    }
    template: {
      containers: [{
        name: 'enterprise-api'
        image: '${acr.properties.loginServer}/enterprise-api:${imageTag}'
        resources: { cpu: json('0.25'), memory: '0.5Gi' }
        env: [{ name: 'BackendSecret', secretRef: 'backend-key' }]
        probes: [{ type: 'Readiness', httpGet: { path: '/health', port: 8080 }, initialDelaySeconds: 2, periodSeconds: 5 }]
      }]
      scale: { minReplicas: 0, maxReplicas: 2 }
    }
  }
}
resource key 'Microsoft.ApiManagement/service/namedValues@2024-05-01' = {
  parent: apim
  name: 'enterprise-backend-key'
  properties: { displayName: 'enterprise-backend-key', secret: true, value: backendSecret }
}
resource api 'Microsoft.ApiManagement/service/apis@2024-05-01' = {
  parent: apim
  name: 'enterprise-data'
  properties: {
    displayName: 'Enterprise Data API'
    path: 'enterprise'
    protocols: ['https']
    subscriptionRequired: true
    serviceUrl: 'https://${app.properties.configuration.ingress.fqdn}'
    format: 'openapi+json'
    value: loadTextContent('../apim/openapi.json')
  }
}
resource policy 'Microsoft.ApiManagement/service/apis/policies@2024-05-01' = {
  parent: api
  name: 'policy'
  properties: { format: 'rawxml', value: loadTextContent('../apim/policy.xml') }
  dependsOn: [key]
}
resource agentSubscription 'Microsoft.ApiManagement/service/subscriptions@2024-05-01' = {
  parent: apim
  name: 'enterprise-agent'
  properties: {
    displayName: 'Enterprise Agent v0.1'
    scope: '/apis/enterprise-data'
    state: 'active'
    allowTracing: false
  }
  dependsOn: [api]
}
output gatewayUrl string = '${apim.properties.gatewayUrl}/enterprise'
output backendUrl string = 'https://${app.properties.configuration.ingress.fqdn}'
output subscriptionName string = agentSubscription.name
