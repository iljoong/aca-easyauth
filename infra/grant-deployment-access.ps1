#Requires -Version 7.0
[CmdletBinding(SupportsShouldProcess)]
param(
    [Parameter(Mandatory)]
    [guid]$SubscriptionId,
    [Parameter(Mandatory)]
    [guid]$TenantId,
    [Parameter(Mandatory)]
    [guid]$VmPrincipalId,
    [string]$ResourceGroup = 'safeaca-kr',
    [string]$SharedResourceGroup = 'safeaca-shared',
    [string]$RegistryName = 'iksdpdevops',
    [string]$RuntimeIdentityName = 'iksdpdevops-pull',
    [string]$VaultName = 'safeaca-manage-kv',
    [switch]$GrantDeploymentContributor,
    [switch]$GrantEntraAppRegistration
)

$ErrorActionPreference = 'Stop'

function Invoke-AzJson {
    param([string[]]$Arguments)
    $result = & az @Arguments --subscription $SubscriptionId --only-show-errors --output json
    if ($LASTEXITCODE -ne 0) {
        throw "Azure CLI command failed: $($Arguments[0..1] -join ' ')"
    }
    if ($result) {
        ($result -join "`n") | ConvertFrom-Json
    }
}

function Grant-AzureRole {
    param([string]$PrincipalId, [string]$Role, [string]$Scope)
    $existing = Invoke-AzJson @(
        'role', 'assignment', 'list', '--scope', $Scope,
        '--assignee-object-id', $PrincipalId, '--role', $Role
    )
    if ($existing | Where-Object { $_.scope -eq $Scope }) {
        Write-Verbose "Already assigned: $Role on $Scope"
        return
    }
    if ($PSCmdlet.ShouldProcess("$PrincipalId at $Scope", "Assign Azure role $Role")) {
        Invoke-AzJson @(
            'role', 'assignment', 'create', '--scope', $Scope, '--role', $Role,
            '--assignee-object-id', $PrincipalId, '--assignee-principal-type', 'ServicePrincipal'
        ) | Out-Null
    }
}

$account = Invoke-AzJson @('account', 'show')
if ($account.tenantId -ne $TenantId.ToString()) {
    throw 'The Azure subscription belongs to a different Entra tenant.'
}
$group = Invoke-AzJson @('group', 'show', '-n', $ResourceGroup)
$registry = Invoke-AzJson @('acr', 'show', '-g', $SharedResourceGroup, '-n', $RegistryName)
$identity = Invoke-AzJson @('identity', 'show', '-g', $SharedResourceGroup, '-n', $RuntimeIdentityName)
$vault = Invoke-AzJson @('keyvault', 'show', '-g', $ResourceGroup, '-n', $VaultName)
if ($registry.roleAssignmentMode -ne 'LegacyRegistryPermissions') {
    throw 'This script is for a registry in RBAC-only mode, not an ABAC-enabled registry.'
}
if ($vault.properties.enableRbacAuthorization -ne $true) {
    throw 'The target vault must use Azure RBAC.'
}
if ($VmPrincipalId.ToString() -eq $identity.principalId) {
    throw 'Specify the VM deployment identity, not the Container Apps runtime identity.'
}

if ($GrantDeploymentContributor) {
    Grant-AzureRole $VmPrincipalId 'Contributor' $group.id
}
Grant-AzureRole $VmPrincipalId 'AcrPush' $registry.id
Grant-AzureRole $VmPrincipalId 'Managed Identity Operator' $identity.id
Grant-AzureRole $VmPrincipalId 'Key Vault Secrets Officer' $vault.id
Grant-AzureRole $identity.principalId 'AcrPull' $registry.id
Grant-AzureRole $identity.principalId 'Key Vault Secrets User' $vault.id

if ($GrantEntraAppRegistration -and $PSCmdlet.ShouldProcess(
    $VmPrincipalId.ToString(), 'Grant Microsoft Graph Application.ReadWrite.OwnedBy'
)) {
    Connect-MgGraph -TenantId $TenantId -ContextScope Process `
        -Scopes 'Application.Read.All', 'AppRoleAssignment.ReadWrite.All' -NoWelcome
    $graph = Get-MgServicePrincipal -Filter "appId eq '00000003-0000-0000-c000-000000000000'"
    $role = $graph.AppRoles | Where-Object {
        $_.Value -eq 'Application.ReadWrite.OwnedBy' -and $_.IsEnabled -and
        $_.AllowedMemberTypes -contains 'Application'
    }
    if (!$role -or @($role).Count -ne 1) {
        throw 'Microsoft Graph application role was not found.'
    }
    $assigned = Get-MgServicePrincipalAppRoleAssignment -ServicePrincipalId $VmPrincipalId -All |
        Where-Object { $_.ResourceId -eq $graph.Id -and $_.AppRoleId -eq $role.Id }
    if (!$assigned) {
        New-MgServicePrincipalAppRoleAssignment -ServicePrincipalId $VmPrincipalId -BodyParameter @{
            principalId = $VmPrincipalId
            resourceId = $graph.Id
            appRoleId = $role.Id
        } | Out-Null
    }
}
