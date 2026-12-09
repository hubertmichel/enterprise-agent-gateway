@description('HTTPS endpoint of the existing Container Apps lab backend.')
param backendUrl string

@secure()
@minLength(32)
param backendSecret string

@secure()
@minLength(32)
param restToolKey string

type CustomerId = 'C001' | 'C002' | 'C003'

@sealed()
type EntraIdentity = {
  @minLength(36)
  @maxLength(36)
  tenantId: string
  @minLength(36)
  @maxLength(36)
  appId: string
  @minLength(36)
  @maxLength(36)
  projectClientId: string
  customerId: CustomerId?
}

@description('Identity settings for the dedicated Entra MCP endpoint. Omit to use the v0.2 subscription key endpoint.')
param entraIdentity EntraIdentity?

var useEntra = entraIdentity != null
var customerId = entraIdentity.?customerId ?? ''
var useCustomerScope = !empty(customerId)
var customerSuffix = toLower(customerId)
var customerPrefix = 'enterprise-customer-${customerSuffix}'
var restApiName = useCustomerScope ? 'enterprise-data-customer-${customerSuffix}' : 'enterprise-data'
var restPath = useCustomerScope ? customerPrefix : 'enterprise'
var mcpApiName = useCustomerScope ? 'enterprise-mcp-customer-${customerSuffix}' : (useEntra ? 'enterprise-mcp-entra' : 'enterprise-mcp')
var backendKeyName = useCustomerScope ? '${customerPrefix}-backend-key' : 'enterprise-backend-key'
var restSubscriptionName = useCustomerScope ? '${customerPrefix}-rest' : 'enterprise-mcp-rest'
var restKeyName = useCustomerScope ? '${customerPrefix}-rest-key' : 'enterprise-mcp-rest-key'
var identityPrefix = useCustomerScope ? customerPrefix : 'enterprise-mcp-entra'
var tools = [
  { name: 'search_customers', description: 'Rechercher le client par son nom et récupérer son identifiant.' }
  { name: 'get_customer_revenue', description: 'Lire le chiffre d’affaires et son année pour le client.' }
  { name: 'get_customer_orders', description: 'Lister les commandes du client et leur statut.' }
  { name: 'get_unpaid_invoices', description: 'Lister les factures impayées du client et leurs montants.' }
]
var sourceSpec = loadJsonContent('../../apim/openapi.json')
var customerSpec = {
  openapi: sourceSpec.openapi
  info: {
    title: 'Enterprise Data Customer API'
    version: sourceSpec.info.version
  }
  paths: {
    '/customers': sourceSpec.paths['/customers']
    '/customers/{id}/revenue': sourceSpec.paths['/customers/{id}/revenue']
    '/customers/{id}/orders': sourceSpec.paths['/customers/{id}/orders']
    '/invoices/unpaid': sourceSpec.paths['/invoices/unpaid']
  }
}
// Render the chosen customer directly into both policies and namespace the named-value references.
var scopedRestPolicy = replace(
  replace(loadTextContent('customer-rest-policy.xml'), '{{enterprise-customer-id}}', customerId),
  '{{enterprise-customer-',
  '{{${customerPrefix}-'
)
var backendPolicy = useCustomerScope ? scopedRestPolicy : loadTextContent('../../apim/policy.xml')
var baseMcpPolicy = useEntra ? loadTextContent('mcp-entra-policy.xml') : loadTextContent('mcp-policy.xml')
var scopedMcpPolicy = replace(
  replace(loadTextContent('mcp-customer-policy.xml'), '{{enterprise-customer-id}}', customerId),
  '{{enterprise-customer-',
  '{{${customerPrefix}-'
)
var mcpPolicyText = useCustomerScope ? scopedMcpPolicy : baseMcpPolicy
var identitySettings = useEntra ? [
  { name: '${identityPrefix}-tenant', value: toLower(entraIdentity.?tenantId ?? '') }
  { name: '${identityPrefix}-app', value: toLower(entraIdentity.?appId ?? '') }
  { name: '${identityPrefix}-client', value: toLower(entraIdentity.?projectClientId ?? '') }
] : []

resource apim 'Microsoft.ApiManagement/service@2024-05-01' existing = {
  name: 'eag-mcp-${uniqueString(resourceGroup().id)}'
}

resource namedValue 'Microsoft.ApiManagement/service/namedValues@2024-05-01' = {
  parent: apim
  name: backendKeyName
  properties: { displayName: backendKeyName, secret: true, value: backendSecret }
}

resource restApi 'Microsoft.ApiManagement/service/apis@2024-05-01' = {
  parent: apim
  name: restApiName
  properties: {
    displayName: useCustomerScope ? 'Enterprise Data Customer REST Backend' : 'Enterprise Data REST Backend'
    path: restPath
    serviceUrl: backendUrl
    format: 'openapi+json'
    value: useCustomerScope ? string(customerSpec) : loadTextContent('../../apim/openapi.json')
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
  name: restSubscriptionName
  properties: {
    displayName: useCustomerScope ? 'Enterprise Customer MCP internal REST subscription' : 'Enterprise MCP internal REST subscription'
    scope: '/apis/${restApi.name}'
    state: 'active'
    allowTracing: false
    primaryKey: restToolKey
  }
}

resource restToolNamedValue 'Microsoft.ApiManagement/service/namedValues@2024-05-01' = {
  parent: apim
  name: restKeyName
  properties: { displayName: restKeyName, secret: true, value: restToolKey }
}

resource entraNamedValues 'Microsoft.ApiManagement/service/namedValues@2024-05-01' = [for setting in identitySettings: {
  parent: apim
  name: setting.name
  properties: { displayName: setting.name, secret: false, value: setting.value }
}]

resource mcpServer 'Microsoft.ApiManagement/service/apis@2025-09-01-preview' = {
  parent: apim
  name: mcpApiName
  properties: {
    type: 'mcp'
    displayName: useCustomerScope ? 'Enterprise Data MCP Customer Pilot' : (useEntra ? 'Enterprise Data MCP Entra Pilot' : 'Enterprise Data MCP Pilot')
    path: mcpApiName
    protocols: ['https']
    subscriptionRequired: !useEntra
  }
}

resource mcpPolicy 'Microsoft.ApiManagement/service/apis/policies@2025-09-01-preview' = {
  parent: mcpServer
  name: 'policy'
  properties: { format: 'rawxml', value: mcpPolicyText }
  dependsOn: [restToolSubscription, restToolNamedValue, entraNamedValues]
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

resource pilotSubscription 'Microsoft.ApiManagement/service/subscriptions@2024-05-01' = if (!useEntra) {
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
