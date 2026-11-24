# Azure Container Apps Easy Auth 데모

Azure Container Apps의 기본 제공 인증(Easy Auth)으로 Microsoft Entra ID에 로그인하고, 앱이 사용자·앱 역할·그룹에 따라 읽기와 쓰기를 어떻게 제한하는지 보여주는 데모입니다. Python 3.13으로 로그인·로그아웃 링크, 내 프로필, 게시판과 API의 서버 측 인가를 구현했습니다. Azure 배포 방법은 [운영 매뉴얼](manual/operator/azure-deployment.md)을 참고하세요.

## 로컬 실행

저장소 루트에서 실행합니다. 추가 패키지는 필요하지 않습니다.

```powershell
python -m src.app.main
```

`http://127.0.0.1:8000/`에서 홈을, `/manual`에서 6단계 설정 가이드를 볼 수 있습니다. 로컬에서는 Easy Auth가 동작하지 않으므로 로그인·로그아웃 링크는 Azure에서만 작동하고, `/profile`은 `401`을 반환합니다.

```powershell
python -m unittest discover -s src\tests -v
```

Azure에서는 프로덕션 WSGI 서버로 `src.app.main:application`을 실행합니다. `EASY_AUTH_TRUST_HEADERS=1`은 Easy Auth가 활성화된 HTTPS 인그레스를 모든 요청이 거치며 앱 서버를 우회할 수 없는 경우에만 설정합니다. WSGI 서버 또는 앞단 프록시는 신원 헤더로 정규화될 수 있는 밑줄 포함 요청 헤더를 차단해야 합니다. 로컬 개발 서버는 이 환경 변수와 무관하게 신원 헤더를 사용하지 않습니다.

| 환경 변수 | 용도 |
| --- | --- |
| `ENTRA_GROUP_ID` | Group 구역을 허용할 Entra 그룹의 개체 ID. 없거나 잘못된 값이면 Group 접근을 거부합니다. |
| `APP_PUBLIC_ORIGIN` | 데모의 공개 HTTPS 출처(예: `https://demo.example.com`, 끝에 `/` 없음). 브라우저 폼과 API에서 상태를 바꾸는 요청의 `Origin`이 이 값과 정확히 일치해야 합니다. 설정하지 않으면 쓰기를 거부합니다. |

게시물은 **프로세스 메모리**에만 저장합니다. 데모에서 같은 게시물을 보려면 Azure 레플리카와 WSGI 워커를 각각 1개로 실행해야 하며, 재시작하거나 새 리비전으로 전환하면 게시물이 사라집니다.

## 데모 범위

| 구역 | 읽기 대상 | 작성 대상 |
| --- | --- | --- |
| Public 게시판 API | 로그인한 모든 사용자(익명 제외) | 로그인 사용자 대상 |
| Admin | Entra 앱 역할 `Admin` 보유자 | `Admin` 보유자 대상 |
| Group | 설정한 Entra 그룹의 구성원 | 해당 그룹 구성원 대상 |

수정·삭제는 해당 구역의 작성 권한을 현재 가지고 있는 게시물 작성자만 할 수 있습니다. 각 구역의 읽기와 쓰기는 서버에서 별도로 검사하며, `Admin` 역할만으로 Group 권한을 부여하지 않습니다. 계정별 기대 결과와 예외 처리는 [권한 명세](docs/specs/access-matrix.md)를 참고하세요.

홈(`/`, `/public`)과 설정 가이드(`/manual`)는 로그인 없이 읽을 수 있습니다. 홈에는 게시판 입력 화면이 없으며, Admin·Group 페이지에는 권한이 있는 사용자에게만 가상 설정과 그룹 자료를 표시합니다. 가상 설정과 체크리스트 상태는 저장되지 않습니다. 상단 테마 전환은 브라우저에 표시 모드만 저장합니다.

Manual의 접힌 상세 설명에는 단계별 모의 PNG와 해당 Microsoft Learn 화면 링크가 있습니다. 공식 이미지를 복사하지 않으며, 문서·이미지·테마에 추가 런타임 패키지는 필요하지 않습니다. [비교용 UI 프로토타입](src/app/easyauth-ui-prototype.html)은 실제 인증이나 Azure 설정에 연결되지 않으며 운영 이미지에 포함하지 않습니다.

프로필에는 Easy Auth에서 전달한 `name`, `email`을 Full name, Email로 표시합니다. 해당 값이 없으면 `제공되지 않음`을 표시합니다. 접힌 JSON 미리보기는 `name`, `email`, `oid`, `tid`, `roles`, `groups`만 포함하며, `/.auth/me`를 호출하거나 원본 응답·토큰·세션 쿠키를 표시하지 않습니다.

Azure 배포에서는 **Easy Auth token store**를 Azure Blob Storage에 연결합니다. `infra/token-store.bicep`은 공개 네트워크 엔드포인트와 비공개 컨테이너를 만들며, 익명 Blob 접근은 차단합니다. 컨테이너 SAS URL은 Key Vault에 저장하고 Easy Auth만 비밀 참조로 사용합니다. 앱 환경 변수나 UI에는 SAS·토큰을 추가하지 않습니다. 단, 플랫폼의 `/.auth/me`는 로그인한 본인의 토큰을 반환할 수 있으며 이 템플릿은 그 경로를 차단하지 않습니다. SAS 준비와 만료 전 갱신은 [운영 매뉴얼](manual/operator/azure-deployment.md)을 따릅니다.

게시판 JSON API는 `GET`·`POST /api/{구역}`과 `GET`·`PUT`·`DELETE /api/{구역}/{id}`를 제공합니다. 작성·수정 본문에는 `body`만 보냅니다(앞뒤 공백을 제거한 뒤 최대 1,000자). 읽기 권한만 있더라도 게시물을 볼 수 있지만, 쓰려면 신원을 확인할 수 있는 `tid`와 `oid`가 모두 필요합니다. Admin·Group 페이지의 접힌 게시판 권한 예제는 같은 정책을 사용합니다.

## 데모 시나리오

1. **권한 매트릭스:** 일반 사용자, 관리자, 그룹 구성원, 관리자이면서 그룹 구성원인 계정으로 읽기와 쓰기의 성공·거부를 비교합니다.
2. **내 게시물만 수정·삭제:** 같은 페이지의 작성 권한이 있어도 다른 사용자의 게시물을 바꿀 수 없으므로, 페이지 인가와 리소스 인가의 차이를 보여줍니다.
3. **인증과 인가 실패 구분:** 미로그인 상태의 로그인 유도와 로그인 후 권한 부족(`403`)을 비교합니다. 로그아웃 후 보호 페이지 재접근도 시연합니다.
4. **그룹 클레임 예외:** 그룹 목록이 클레임에 담기지 않는 그룹 초과 사례에서 멤버십을 확인할 수 없으면 접근을 거부합니다. Microsoft Graph 조회는 별도 확장으로 검토합니다.

## 디렉터리

| 경로 | 용도 |
| --- | --- |
| `docs/adr/`, `docs/plans/`, `docs/specs/` | 아키텍처 결정 기록(ADR), 구현 계획, 기능 명세 |
| `manual/developer/`, `manual/operator/`, `manual/user/` | 개발, 운영, 사용 안내 |
| `src/app/`, `src/tests/` | 앱 코드 및 테스트 |
| `infra/` | Bicep 및 배포 템플릿 |
| `.github/workflows/`, `.github/skills/` | GitHub Actions 및 저장소용 커스텀 스킬 |

Azure 배포 시 루트 [`.env.example`](.env.example)을 `.env`로 복사해 필요한 값을 채웁니다. 로컬 실행에는 `.env`가 필요하지 않습니다. `.env`는 Git과 컨테이너 빌드에서 제외하며, 비밀 값은 Key Vault에만 저장합니다. 인프라 테스트는 Azure CLI와 Bicep이 있을 때 함께 실행하며 Azure CLI가 없으면 건너뜁니다. 자세한 절차는 [운영 매뉴얼](manual/operator/azure-deployment.md)을 참고하세요.

참고: [Container Apps 인증 및 인가](https://learn.microsoft.com/azure/container-apps/authentication), [Entra 그룹 클레임 및 앱 역할](https://learn.microsoft.com/security/zero-trust/develop/configure-tokens-group-claims-app-roles).
