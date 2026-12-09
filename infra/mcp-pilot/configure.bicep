@description('HTTPS endpoint of the existing Container Apps lab backend.')
param backendUrl string

@secure()
@minLength(32)
param backendSecret string

@secure()
@minLength(32)
param restToolKey string

var restApiName = 'enterprise-data'
var mcpApiName = 'enterprise-mcp'
var tools = [
  { name: 'search_customers', description: 'Rechercher le client par son nom et récupérer son identifiant.' }
  { name: 'get_customer_revenue', description: 'Lire le chiffre d’affaires et son année pour le client.' }
  { name: 'get_customer_orders', description: 'Lister les commandes du client et leur statut.' }
  { name: 'get_unpaid_invoices', description: 'Lister les factures impayées du client et leurs montants.' }
]
var backendPolicy = loadTextContent('../../apim/policy.xml')
var mcpPolicyText = loadTextContent('mcp-policy.xml')

resource apim 'Microsoft.ApiManagement/service@2024-05-01' existing = {
  name: 'eag-mcp-${uniqueString(resourceGroup().id)}'
}

resource namedValue 'Microsoft.ApiManagement/service/namedValues@2024-05-01' = {
  parent: apim
  name: 'enterprise-backend-key'
  properties: { displayName: 'enterprise-backend-key', secret: true, value: backendSecret }
}

resource restApi 'Microsoft.ApiManagement/service/apis@2024-05-01' = {
  parent: apim
  name: restApiName
  properties: {
    displayName: 'Enterprise Data REST Backend'
    path: 'enterprise'
    serviceUrl: backendUrl
    format: 'openapi+json'
    value: loadTextContent('../../apim/openapi.json')
    protocols: ['https']
    subscriptionRequired: true
  }
}

resource restPolicy 'Microsoft.ApiManagement/service/apis/policies@2024-05-01' = {
  parent: restApi
  name: 'policy'
  properties: { format: 'rawxml', value: backendPolicy }
  dependsOn: [namedValue]
}

resource restToolSubscription 'Microsoft.ApiManagement/service/subscriptions@2024-05-01' = {
  parent: apim
  name: 'enterprise-mcp-rest'
  properties: {
    displayName: 'Enterprise MCP internal REST subscription'
    scope: '/apis/${restApi.name}'
    state: 'active'
    allowTracing: false
    primaryKey: restToolKey
  }
}

resource restToolNamedValue 'Microsoft.ApiManagement/service/namedValues@2024-05-01' = {
  parent: apim
  name: 'enterprise-mcp-rest-key'
  properties: { displayName: 'enterprise-mcp-rest-key', secret: true, value: restToolKey }
}

resource mcpServer 'Microsoft.ApiManagement/service/apis@2025-09-01-preview' = {
  parent: apim
  name: mcpApiName
  properties: {
    type: 'mcp'
    displayName: 'Enterprise Data MCP Pilot'
    path: mcpApiName
    protocols: ['https']
    subscriptionRequired: true
  }
}

resource mcpPolicy 'Microsoft.ApiManagement/service/apis/policies@2025-09-01-preview' = {
  parent: mcpServer
  name: 'policy'
  properties: { format: 'rawxml', value: mcpPolicyText }
  dependsOn: [restToolSubscription, restToolNamedValue]
}

// Attaching a tool updates the MCP server, so these writes must be sequential.
@batchSize(1)
resource mcpTools 'Microsoft.ApiManagement/service/apis/tools@2025-09-01-preview' = [for tool in tools: {
  parent: mcpServer
  name: tool.name
  properties: {
    displayName: tool.name
    description: tool.description
    // Match the operation IDs imported by the pilot APIM instance.
    operationId: '${restApi.id}/operations/${tool.name}'
  }
  dependsOn: [restPolicy, mcpPolicy]
}]

resource pilotSubscription 'Microsoft.ApiManagement/service/subscriptions@2024-05-01' = {
  parent: apim
  name: 'enterprise-mcp-pilot'
  properties: {
    displayName: 'Enterprise MCP pilot'
    scope: '/apis/${mcpServer.name}'
    state: 'active'
    allowTracing: false
  }
}

output mcpUrl string = '${apim.properties.gatewayUrl}/${mcpApiName}/mcp'
