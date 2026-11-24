targetScope = 'resourceGroup'

@description('Name of the new Container App.')
@minLength(2)
@maxLength(32)
param appName string

@description('Name of an existing Container Apps environment in this resource group.')
param environmentName string

@description('Azure region of the existing Container Apps environment.')
param location string

@description('Full resource ID of an existing user-assigned managed identity with registry pull and Key Vault secret read permissions.')
param identityResourceId string

@description('ACR login server, without a scheme.')
param registryServer string

@description('Full image reference, including its registry and an immutable version tag or digest.')
param image string

@description('Application (client) ID of the single-tenant Microsoft Entra app registration.')
param entraClientId string

@description('Directory (tenant) ID of the Microsoft Entra app registration.')
param entraTenantId string

@description('Object ID of the Microsoft Entra security group for the Group board.')
param entraGroupId string

@description('HTTPS Key Vault secret URI (no secret value), optionally with a version.')
param entraClientSecretUri string

@description('HTTPS Key Vault secret URI containing the private token-store container SAS URL, not the SAS value.')
@minLength(1)
param tokenStoreSasSecretUri string

@description('Set true only after a bootstrap deployment has enabled and verified the Easy Auth configuration.')
param enablePublicAccess bool = false

resource environment 'Microsoft.App/managedEnvironments@2025-01-01' existing = {
  name: environmentName
}

var publicOrigin = 'https://${appName}.${environment.properties.defaultDomain}'
var clientSecretName = 'entra-client-secret'
var tokenStoreSecretName = 'token-store-sas'

resource app 'Microsoft.App/containerApps@2025-01-01' = {
  name: appName
  location: location
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${identityResourceId}': {}
    }
  }
  properties: {
    managedEnvironmentId: environment.id
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: {
        external: enablePublicAccess
        allowInsecure: false
        targetPort: 8000
        transport: 'auto'
      }
      registries: [
        {
          server: registryServer
          identity: identityResourceId
        }
      ]
      secrets: [
        {
          name: clientSecretName
          keyVaultUrl: entraClientSecretUri
          identity: identityResourceId
        }
        {
          name: tokenStoreSecretName
          keyVaultUrl: tokenStoreSasSecretUri
          identity: identityResourceId
        }
      ]
    }
    template: {
      containers: [
        {
          name: 'demo'
          image: image
          env: [
            {
              name: 'EASY_AUTH_TRUST_HEADERS'
              value: enablePublicAccess ? '1' : '0'
            }
            {
              name: 'ENTRA_GROUP_ID'
              value: entraGroupId
            }
            {
              name: 'APP_PUBLIC_ORIGIN'
              value: publicOrigin
            }
          ]
          resources: {
            cpu: json('0.25')
            memory: '0.5Gi'
          }
        }
      ]
      scale: {
        minReplicas: 1
        maxReplicas: 1
      }
    }
  }
}

resource auth 'Microsoft.App/containerApps/authConfigs@2025-01-01' = {
  parent: app
  name: 'current'
  properties: {
    platform: {
      enabled: true
    }
    globalValidation: {
      unauthenticatedClientAction: 'AllowAnonymous'
    }
    httpSettings: {
      requireHttps: true
    }
    identityProviders: {
      azureActiveDirectory: {
        enabled: true
        registration: {
          clientId: entraClientId
          clientSecretSettingName: clientSecretName
          openIdIssuer: uri(az.environment().authentication.loginEndpoint, '${entraTenantId}/v2.0')
        }
        validation: {
          allowedAudiences: [
            entraClientId
          ]
        }
      }
    }
    login: {
      tokenStore: {
        enabled: true
        azureBlobStorage: {
          sasUrlSettingName: tokenStoreSecretName
        }
      }
    }
  }
}

output appUrl string = enablePublicAccess ? 'https://${app.properties.configuration.ingress.fqdn}' : ''
output entraRedirectUri string = '${publicOrigin}/.auth/login/aad/callback'
