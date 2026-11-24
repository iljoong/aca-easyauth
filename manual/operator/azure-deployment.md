# Azure 배포 운영 매뉴얼

## 사전 준비

- 처음 설치할 때는 배포 전용 리소스 그룹을 만든 뒤, 그 안에 Container Apps 환경을 준비합니다. 앱과 환경은 같은 Azure 지역이어야 합니다. 이 환경에는 앱 포트에 직접 연결할 수 있는 신뢰하지 않는 워크로드를 두지 않습니다.
- 기존 ACR과 사용자 할당 관리 ID를 준비합니다. 관리 ID에 레지스트리의 `AcrPull` 권한을 부여합니다. ABAC 모드인 ACR에서는 대상 저장소의 `Container Registry Repository Reader` 역할을 사용합니다. ACR의 ARM 대상 토큰 인증도 허용해야 합니다.
- Azure 리소스와 Entra 앱을 구성할 권한, Azure CLI 및 Bicep이 필요합니다. 아래 예시는 PowerShell에서 저장소 루트를 기준으로 실행합니다.
- Microsoft Entra에서 **단일 테넌트** 앱을 등록합니다. 앱의 Web 인증 설정에서 ID 토큰을 사용하도록 구성합니다. 앱 역할은 허용 멤버 유형 **Users/Groups**, 값 **`Admin`**으로 생성하고 Enterprise applications에서 테스트 계정에 할당합니다. 그룹 클레임은 **Security groups**, **Group ID** 형식으로 설정합니다. Group 게시판은 별도로 지정한 보안 그룹의 개체 ID를 사용합니다.
- 프로필에서 이메일을 보여주려면 앱 등록의 **토큰 구성 → 선택적 클레임 추가 → ID → email**에서 이메일을 요청합니다. Entra가 이메일을 제공하지 않는 계정은 `제공되지 않음`으로 표시됩니다.
- Entra 앱의 클라이언트 비밀을 **Key Vault**에 저장하고 관리 ID에 해당 비밀 읽기 권한을 부여합니다. RBAC 방식의 Vault에서는 `Key Vault Secrets User`를 사용합니다. 템플릿에는 비밀 값이 아닌 비밀 URI만 전달합니다. Vault 방화벽이나 프라이빗 엔드포인트를 사용한다면 Container Apps 환경에서 Vault에 접근할 수 있어야 합니다.
- Token store용 전용 Storage 계정 이름을 준비합니다(`AZURE_TOKEN_STORE_ACCOUNT`, 전역 고유, 소문자·숫자 3~24자). 아래 Storage 배포 및 SAS 준비를 앱 배포보다 먼저 완료합니다. 공유 Storage 계정에 이 템플릿을 적용하지 않습니다.

## Blob token store 준비

루트 `.env`가 없다면 `Copy-Item .env.example .env`로 복사합니다. 기존 파일은 덮어쓰지 않고 새 입력을 추가합니다. `TOKEN_STORE_SAS_SECRET_URI`는 아래 SAS 저장 후 채웁니다. 이 절차는 리소스 그룹에 Storage 계정 생성 권한이 있는 배포 담당자가 실행하며, 공유 CLI의 기본 구독은 바꾸지 않습니다.

```powershell
$config = Get-Content .env -Raw | ConvertFrom-StringData
$tenant = az account show --subscription $config.AZURE_SUBSCRIPTION_ID --query tenantId -o tsv
if ($LASTEXITCODE -ne 0 -or $tenant -ne $config.AZURE_TENANT_ID) {
  throw 'Azure 구독과 대상 Entra 테넌트가 일치하지 않습니다.'
}
$storageTarget = @('--subscription', $config.AZURE_SUBSCRIPTION_ID,
  '--resource-group', $config.AZURE_RESOURCE_GROUP,
  '--template-file', 'infra\token-store.bicep')
$storageParameters = @(
  "storageAccountName=$($config.AZURE_TOKEN_STORE_ACCOUNT)"
  "location=$($config.AZURE_LOCATION)"
)
az deployment group what-if @storageTarget --name easyauth-token-store --parameters @storageParameters
# 전용 계정과 비공개 컨테이너 생성만 표시되는지 확인한 뒤 실행합니다.
az deployment group create @storageTarget --name easyauth-token-store --parameters @storageParameters `
  --query properties.outputs -o json
if ($LASTEXITCODE -ne 0) { throw 'Token store Storage 배포에 실패했습니다.' }
```

템플릿은 HTTPS 공개 네트워크 엔드포인트를 허용하지만 계정의 `allowBlobPublicAccess=false`와 컨테이너의 `publicAccess=None`으로 익명 Blob 접근을 차단합니다. 출력에는 계정 이름과 SAS 없는 컨테이너 URL만 포함합니다. 이 공개 네트워크 설정을 Key Vault 방화벽에 적용하지 않습니다.

1. Azure Portal에서 새 Storage 계정의 **Containers → easyauth-tokens → Generate SAS**를 엽니다. 컨테이너 범위, **Read·Write·Delete**, **HTTPS only**, 시작 시각과 만료 시각을 설정합니다. 데모 기준으로 30일 이하의 유효 기간을 권장하며 만료 전 갱신 일정을 잡습니다. 계정 키로 서명하는 서비스 SAS를 사용합니다. 사용자 위임 SAS를 선택하면 최대 7일 제한 및 별도 갱신 일정이 필요합니다.
2. 생성한 **Blob SAS URL 전체**를 기존 Key Vault의 새 비밀(예: `easyauth-token-store-sas`) 값에 직접 저장합니다. SAS 토큰 문자열만 저장하지 않습니다. 생성·저장은 Storage SAS 발급 권한과 Vault 비밀 쓰기 권한이 있는 운영자가 수행합니다. 값을 소스, `.env`, 셸 명령 인자, 로그나 이슈에 복사하지 않고 Portal의 비밀 입력란에만 붙여 넣습니다.
3. 새 비밀의 **버전이 포함된 Secret Identifier(HTTPS URI)**만 `.env`의 `TOKEN_STORE_SAS_SECRET_URI`에 넣습니다. 앱 런타임 관리 ID가 이 비밀을 읽을 수 있는지 확인합니다. SAS 만료 시각과 비밀 만료 시각을 맞추고, 갱신 담당자와 일정을 운영 기록에 남깁니다.

SAS는 Easy Auth에만 연결되며 앱 컨테이너의 환경 변수에는 주입하지 않습니다. 앱은 토큰을 화면에 표시하거나 `/.auth/me`를 호출하지 않습니다. 다만 Easy Auth 자체의 `/.auth/me`는 로그인한 본인의 토큰을 반환할 수 있으므로 **브라우저에서 토큰 접근을 완전히 차단한 구성은 아닙니다**. 해당 요구가 있다면 플랫폼 경로를 통제하는 별도 프록시 경계를 설계해야 합니다.

## 이미지 빌드와 배포

루트에 `.env`가 없다면 `Copy-Item .env.example .env`로 [템플릿](../../.env.example)을 복사하고 빈 값을 채웁니다. 기존 `.env`가 있으면 덮어쓰지 않습니다. 템플릿에는 기본 배포에 필요한 입력만 있으며, 배포 결과를 기록하는 값이나 선택 사항인 VM 권한 부여 설정은 포함하지 않습니다. `.env`는 Git과 컨테이너 빌드에서 제외되며, 클라이언트 비밀 값 대신 Key Vault 비밀 URI만 저장합니다. Azure 명령마다 구독을 지정하므로 공유 CLI의 기본 구독은 바꾸지 않습니다.

`az acr build`는 로컬 Docker 데몬 없이 이미지를 빌드합니다. 매번 새 `AZURE_IMAGE_TAG`를 `easyauth-demo:고유태그` 형식으로 지정하고, 배포에는 빌드 결과의 다이제스트를 사용합니다. 아래 예시는 PowerShell 7에서 실행하며, `.env`나 로컬 자격 증명이 업로드되지 않도록 필요한 파일만 임시 빌드 컨텍스트에 복사합니다.

```powershell
$config = Get-Content .env -Raw | ConvertFrom-StringData
$subscription = $config.AZURE_SUBSCRIPTION_ID
$tenant = az account show --subscription $subscription --query tenantId -o tsv
if ($LASTEXITCODE -ne 0 -or $tenant -ne $config.AZURE_TENANT_ID) {
  throw 'Azure 구독과 대상 Entra 테넌트가 일치하지 않습니다.'
}
$rg = $config.AZURE_RESOURCE_GROUP
$app = $config.AZURE_CONTAINER_APP_NAME
$acr = $config.AZURE_CONTAINER_REGISTRY
$tag = $config.AZURE_IMAGE_TAG
$registry = az acr show --subscription $subscription --name $acr --query loginServer -o tsv
if ($LASTEXITCODE -ne 0 -or -not $registry) { throw 'ACR을 확인할 수 없습니다.' }
$context = New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid()))
try {
  $appContext = New-Item -ItemType Directory -Path (Join-Path $context.FullName 'src\app')
  Copy-Item Dockerfile, requirements.txt, .dockerignore -Destination $context.FullName -ErrorAction Stop
  Copy-Item src\app\*.py -Destination $appContext.FullName -ErrorAction Stop
  Copy-Item src\app\static, src\app\prototype-assets -Destination $appContext.FullName -Recurse -ErrorAction Stop
  az acr build --subscription $subscription --registry $acr --image $tag --file Dockerfile $context.FullName
  if ($LASTEXITCODE -ne 0) { throw 'ACR 빌드에 실패했습니다.' }
} finally {
  Remove-Item -LiteralPath $context.FullName -Recurse -Force
}
$digest = az acr repository show --subscription $subscription --name $acr --image $tag --query digest -o tsv
if ($LASTEXITCODE -ne 0 -or $digest -notmatch '^sha256:[0-9a-f]{64}$') {
  throw '빌드 다이제스트가 없습니다.'
}
$repository = ($tag -split ':', 2)[0]
$imageRef = "$registry/$repository@$digest"

$parameters = @(
  "appName=$app"
  "environmentName=$($config.AZURE_CONTAINER_APPS_ENVIRONMENT)"
  "location=$($config.AZURE_LOCATION)"
  "identityResourceId=$($config.AZURE_RUNTIME_IDENTITY_ID)"
  "registryServer=$registry"
  "image=$imageRef"
  "entraClientId=$($config.ENTRA_CLIENT_ID)"
  "entraTenantId=$tenant"
  "entraGroupId=$($config.ENTRA_GROUP_ID)"
  "entraClientSecretUri=$($config.ENTRA_CLIENT_SECRET_URI)"
  "tokenStoreSasSecretUri=$($config.TOKEN_STORE_SAS_SECRET_URI)"
)

$target = @('--subscription', $subscription, '--resource-group', $rg,
  '--template-file', 'infra\main.bicep')
```

신규 설치는 기본값(`enablePublicAccess=false`)으로 시작합니다. 이미 공개된 환경을 갱신할 때는 이 초기 배포를 건너뛰세요. 예상한 변경만 표시됐다면 배포하고, 출력의 `entraRedirectUri`를 Entra 앱의 Web 리디렉션 URI에 등록합니다. 이 단계에서는 외부 인그레스가 꺼져 있고 앱이 신원 헤더를 신뢰하지 않습니다.

```powershell
az deployment group what-if @target --name easyauth-bootstrap --parameters @parameters
# 예상한 변경만 표시될 때 실행합니다.
az deployment group create @target --name easyauth-bootstrap --parameters @parameters `
  --query properties.outputs -o json
$appId = az containerapp show --subscription $subscription -g $rg -n $app --query id -o tsv
az resource show --subscription $subscription --ids "$appId/authConfigs/current" --api-version 2025-01-01 `
  --query 'properties.{enabled:platform.enabled,action:globalValidation.unauthenticatedClientAction,provider:identityProviders.azureActiveDirectory.enabled,tokenStore:login.tokenStore.enabled,sasSecret:login.tokenStore.azureBlobStorage.sasUrlSettingName}' -o json
```

`enabled: true`, `action: "AllowAnonymous"`, `provider: true`, `tokenStore: true`, `sasSecret: "token-store-sas"`와 올바른 Web 리디렉션 URI가 확인된 뒤에만 공개합니다. Entra 앱 등록에서 대상 테넌트 및 클라이언트 ID가 `.env`와 일치하고 콜백 주소가 `entraRedirectUri` 출력과 정확히 일치하는지 확인하세요. `AllowAnonymous`는 익명 요청이 홈·Manual에 도달하도록 허용하며, 보호 페이지와 API 접근은 앱에서 검사합니다. 이미 공개한 앱을 갱신할 때는 인증을 유지한 채 아래 공개 배포를 사용합니다.

```powershell
az deployment group what-if @target --name easyauth-public --parameters @parameters enablePublicAccess=true
# 예상한 변경만 표시될 때 실행합니다.
az deployment group create @target --name easyauth-public --parameters @parameters enablePublicAccess=true `
  --query properties.outputs -o json
```

출력의 `appUrl`을 접속 주소로 사용합니다. 아래 스모크 테스트까지 통과하면 필요에 따라 적용된 다이제스트 참조, 배포 이름, 공개 여부를 `.env`에 기록할 수 있습니다. 기록용 키(`AZURE_IMAGE`, `AZURE_DEPLOYMENT_NAME`, `ENABLE_PUBLIC_ACCESS`)는 배포 명령의 입력으로 읽지 않습니다. 이 템플릿은 기본 ACA 호스트 이름을 사용합니다. 사용자 지정 도메인은 Entra 콜백과 `APP_PUBLIC_ORIGIN`을 그 도메인으로 함께 변경해야 합니다.

## 스모크 테스트와 운영

1. 로그아웃 상태에서 홈(`/`, `/public`)과 `/manual`은 열리고, Admin·Group 페이지는 로그인으로 이동하며, `/api/public`이 `401`인지 확인합니다. Manual의 상세 보기에서 로컬 모의 PNG와 Microsoft Learn 링크를 확인합니다.
2. 새 세션으로 로그인해 프로필 이름·이메일과 기본적으로 접힌 JSON을 확인합니다. 값이 없는 이메일은 `제공되지 않음`으로 표시되며 토큰과 쿠키는 노출하지 않습니다. [권한표](../../docs/specs/access-matrix.md)의 각 계정 유형으로 Admin·Group URL과 읽기·쓰기 API를 직접 확인합니다. 역할이나 그룹을 변경한 뒤에는 앱에서 로그아웃하고 다시 로그인합니다.
3. 서로 다른 계정으로 본인 게시물만 수정·삭제할 수 있는지 확인합니다. 로그아웃 후 보호 페이지를 다시 엽니다.
4. Azure Portal에서 Storage 계정의 익명 Blob 접근이 꺼져 있고 `easyauth-tokens`의 접근 수준이 **Private**인지 확인합니다. 인증 정보와 SAS 없이 컨테이너 또는 Blob에 접근하면 데이터가 반환되지 않아야 합니다. 읽기 권한이 있는 운영자는 새 로그인 전후 Blob 생성·갱신 메타데이터를 확인하되 Blob 내용이나 실제 사용자 식별자를 로그·스크린샷에 남기지 않습니다. 앱의 프로필과 브라우저 네트워크 요청에는 SAS나 앱이 조회한 토큰이 없어야 합니다.

문제가 발생하면 `az containerapp logs show --subscription $subscription -g $rg -n $app --type system --tail 50`으로 이미지 풀과 시작 오류를 먼저 확인합니다. 로그인은 Entra의 Web 콜백, 테넌트, 클라이언트 ID, Key Vault 비밀 접근 권한을 확인합니다. Token store 오류는 SAS 만료·HTTPS·컨테이너 URL·읽기/쓰기/삭제 권한과 관리 ID의 SAS 비밀 읽기 권한을 확인합니다. 쓰기만 거부되는 경우 앱의 HTTPS 주소가 `APP_PUBLIC_ORIGIN`과 정확히 일치하는지 확인합니다. 콘솔이나 이슈에 SAS URL, 토큰, 세션 쿠키, 실제 클레임을 붙여 넣지 않습니다.

데모는 단일 레플리카와 단일 Waitress 프로세스로 실행합니다. 앱 재시작이나 이미지 갱신 시 메모리 게시물은 초기화됩니다. UI 갱신을 되돌릴 때는 이전 정상 이미지의 다이제스트로 `image` 파라미터만 교체한 뒤 공개 배포의 `what-if`부터 다시 실행합니다. 이전 이미지로 되돌려도 메모리 게시물은 복원되지 않습니다. 비밀 교체 시 Key Vault에 새 Entra 비밀을 등록하고 필요하면 새 버전 URI로 재배포한 뒤 로그인까지 확인한 후 이전 비밀을 폐기합니다.

### SAS 만료 전 갱신

같은 비공개 컨테이너에 새 SAS를 발급하고 Key Vault 비밀의 새 버전에 저장합니다. `.env`의 `TOKEN_STORE_SAS_SECRET_URI`를 새 버전 URI로 바꾸고 `$config` 및 `$parameters`를 다시 읽은 뒤, 기존 공개 앱은 `enablePublicAccess=true`로 `what-if`와 배포를 수행합니다. SAS 값은 명령 인자로 넘기지 않습니다. 새 세션의 로그인과 Blob 저장 동작을 확인한 뒤 이전 SAS를 폐기합니다. 기존 이미지로 롤백할 때도 유효한 SAS 비밀 참조를 유지합니다.

서비스 SAS는 Key Vault 비밀을 삭제하는 것만으로 무효화되지 않습니다. 만료로 폐기하거나 서명한 Storage 계정 키를 교체해야 합니다. 계정 키 교체는 그 키로 발급한 다른 SAS도 무효화하므로 새 SAS가 다른 키로 서명됐는지 및 영향 범위를 확인한 뒤 실행합니다.

참고: [Container Apps token store](https://learn.microsoft.com/azure/container-apps/token-store), [Container Apps에서 Entra 인증 구성](https://learn.microsoft.com/azure/container-apps/authentication-azure-active-directory), [Key Vault 비밀 참조](https://learn.microsoft.com/azure/container-apps/manage-secrets), [관리 ID로 ACR 이미지 풀](https://learn.microsoft.com/azure/container-apps/managed-identity-image-pull).

## 선택 사항: VM 관리 ID에 배포 권한 부여

[권한 부여 스크립트](../../infra/grant-deployment-access.ps1)는 VM 관리 ID가 배포를 실행할 때만 사용합니다. 이 경우에만 `.env`에 `AZURE_RUNTIME_IDENTITY_NAME`과 `AZURE_KEY_VAULT`를 추가합니다. Azure 역할 할당 권한이 있는 관리자가 실행합니다. `VmPrincipalId`는 VM 배포용 관리 ID의 **개체 ID(principal ID)**이며, 클라이언트 ID나 앱 런타임 관리 ID가 아닙니다. 스크립트의 기본 이름은 기존 환경용이므로 새 환경에서 다음과 같이 대상 값을 모두 지정합니다.

```powershell
$config = Get-Content .env -Raw | ConvertFrom-StringData
# 시스템 할당 관리 ID라면 아래 명령으로 확인합니다.
$vmPrincipalId = az vm show --subscription $config.AZURE_SUBSCRIPTION_ID `
  --ids '<vm-resource-id>' --query identity.principalId -o tsv
# 사용자 할당 ID라면 az identity show --subscription $config.AZURE_SUBSCRIPTION_ID --ids '<identity-resource-id>' --query principalId -o tsv

$grant = @{
  SubscriptionId = $config.AZURE_SUBSCRIPTION_ID
  TenantId = $config.AZURE_TENANT_ID
  VmPrincipalId = $vmPrincipalId
  ResourceGroup = $config.AZURE_RESOURCE_GROUP
  SharedResourceGroup = $config.AZURE_RESOURCE_GROUP # ACR과 런타임 ID가 같은 그룹에 있는 경우
  RegistryName = $config.AZURE_CONTAINER_REGISTRY
  RuntimeIdentityName = $config.AZURE_RUNTIME_IDENTITY_NAME
  VaultName = $config.AZURE_KEY_VAULT
}
.\infra\grant-deployment-access.ps1 @grant -WhatIf
.\infra\grant-deployment-access.ps1 @grant
```

스크립트는 RBAC 전용 모드의 ACR과 RBAC 방식의 Key Vault에 사용합니다. VM ID에 ACR의 `AcrPush`, 런타임 ID 리소스의 `Managed Identity Operator`, Vault의 `Key Vault Secrets Officer`를 부여합니다. 런타임 ID에는 ACR의 `AcrPull`과 Vault의 `Key Vault Secrets User`를 부여합니다. VM ID에 대상 리소스 그룹의 배포 권한이 없다면 `-GrantDeploymentContributor`를 추가합니다. 배포 ID에는 Azure 역할을 다른 주체에게 부여할 권한을 주지 않습니다.

VM에서 Entra 앱 등록을 자동화할 때만 `-GrantEntraAppRegistration`을 추가합니다. 실행 관리자에게 Microsoft Graph 권한 동의가 가능한 Entra 관리자 역할(예: Privileged Role Administrator)과 PowerShell 모듈 `Microsoft.Graph.Authentication`, `Microsoft.Graph.Applications`가 필요합니다. 이 옵션은 VM에 `Application.ReadWrite.OwnedBy`만 부여합니다. `Admin` 역할의 사용자 할당 및 테스트 그룹 선택은 Entra 관리자가 별도로 처리합니다. 관리자가 앱을 직접 등록한다면 이 옵션은 필요하지 않습니다. 관리 ID 토큰에 새 역할이 반영되기까지 시간이 걸릴 수 있습니다.

Vault 방화벽이 접근을 차단하는 경우 비밀을 저장할 관리 경로와 Container Apps가 비밀을 읽을 경로를 승인한 뒤에만 허용 규칙을 추가합니다. 사설 연결 또는 확인된 egress IP 허용 목록을 사용하고, 권한을 부여했다는 이유로 방화벽을 전체 공개로 바꾸지 않습니다.
