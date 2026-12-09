param location string
param publisherEmail string

resource apim 'Microsoft.ApiManagement/service@2024-05-01' = {
  name: 'eag-mcp-${uniqueString(resourceGroup().id)}'
  location: location
  sku: {
    name: 'Developer'
    capacity: 1
  }
  properties: {
    publisherEmail: publisherEmail
    publisherName: 'Enterprise Agent Gateway MCP Pilot'
  }
  tags: {
    workload: 'enterprise-agent-gateway'
    purpose: 'mcp-pilot'
  }
}

output apimName string = apim.name
