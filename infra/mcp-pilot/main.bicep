targetScope = 'subscription'

@description('Region of the isolated pilot and its resource group.')
param location string = 'westeurope'

@description('Dedicated resource group for the temporary MCP pilot.')
param pilotResourceGroupName string = 'rg-eag-mcp-pilot'

@description('Publisher contact for the API Management lab.')
param publisherEmail string

resource pilotGroup 'Microsoft.Resources/resourceGroups@2024-03-01' = {
  name: pilotResourceGroupName
  location: location
  tags: {
    workload: 'enterprise-agent-gateway'
    purpose: 'mcp-pilot'
  }
}

module gateway './gateway.bicep' = {
  name: 'eag-mcp-pilot-gateway'
  scope: pilotGroup
  params: {
    location: location
    publisherEmail: publisherEmail
  }
}

output apimName string = gateway.outputs.apimName
