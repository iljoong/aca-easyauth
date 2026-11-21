import base64
import binascii
import json
import os
from http import HTTPStatus as Status
from wsgiref.simple_server import make_server

from .board import BOARD_ROUTE, Board
from .ui import ASSETS, LOGIN, load_asset, render_demo, render_home, render_layout, render_manual, render_profile


CLAIM_TYPES = {
    "name": "name",
    "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/name": "name",
    "email": "email",
    "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress": "email",
    "oid": "oid",
    "http://schemas.microsoft.com/identity/claims/objectidentifier": "oid",
    "tid": "tid",
    "http://schemas.microsoft.com/identity/claims/tenantid": "tid",
    "roles": "roles",
    "http://schemas.microsoft.com/ws/2008/06/identity/claims/role": "roles",
    "groups": "groups",
    "http://schemas.microsoft.com/ws/2008/06/identity/claims/groups": "groups",
    "_claim_names": "group_overage",
    "_claim_sources": "group_overage",
    "hasgroups": "group_overage",
    "http://schemas.microsoft.com/claims/groups.link": "group_overage",
}


def profile_claims(header, provider=None):
    if not header:
        return None
    try:
        principal = json.loads(base64.b64decode(header, validate=True).decode("utf-8"))
    except (ValueError, binascii.Error, RecursionError):
        return None
    if not isinstance(principal, dict):
        return None
    # Container Apps can use a session auth type that differs from its provider ID.
    if (provider if provider is not None else principal.get("auth_typ")) != "aad":
        return None
    entries = principal.get("claims")
    if not isinstance(entries, list) or not entries:
        return None

    claims = {}
    for entry in entries:
        if not isinstance(entry, dict):
            return None
        claim_type, value = entry.get("typ"), entry.get("val")
        if not isinstance(claim_type, str) or not isinstance(value, str):
            return None
        if name := CLAIM_TYPES.get(claim_type):
            claims.setdefault(name, []).append(value)
    return claims


def create_app(*, trust_easy_auth=False, group_id=None, public_origin=None):
    board = Board(group_id, public_origin)

    def app(environ, start_response):
        path = environ["PATH_INFO"]
        method = environ["REQUEST_METHOD"]
        route = BOARD_ROUTE.fullmatch(path)
        api = route is not None and route[1] == "api"
        reading = method in ("GET", "HEAD")
        landing = path in ("/", "/public") and reading
        claims = None
        admin = group = False
        status = Status.OK
        headers = [
            ("Cache-Control", "no-store"),
            (
                "Content-Security-Policy",
                "default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self'; "
                "frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
            ),
            ("Referrer-Policy", "same-origin" if route else "no-referrer"),
            ("X-Content-Type-Options", "nosniff"),
        ]
        if path in ASSETS and reading:
            page, content_type = load_asset(path)
            headers.extend([("Content-Type", content_type), ("Content-Length", str(len(page)))])
            start_response("200 OK", headers)
            return [page] if method == "GET" else []
        if route is None and path not in ("/", "/profile", "/manual") and path not in ASSETS:
            status, content = Status.NOT_FOUND, "<h1>페이지를 찾을 수 없습니다.</h1>"
        elif route is None and not reading:
            status, content = Status.METHOD_NOT_ALLOWED, "<h1>허용되지 않은 요청입니다.</h1>"
            headers.append(("Allow", "GET, HEAD"))
        else:
            claims = (
                profile_claims(
                    environ.get("HTTP_X_MS_CLIENT_PRINCIPAL"),
                    environ.get("HTTP_X_MS_CLIENT_PRINCIPAL_IDP"),
                )
                if trust_easy_auth
                else None
            )
            if claims is not None:
                admin = board.allows("admin", claims)
                group = board.allows("group", claims)
            if landing:
                content = render_home(claims is not None, admin, group)
            elif path == "/manual":
                content = render_manual()
            elif route:
                status, content, extra_headers = board.request(environ, route, claims)
                headers.extend(extra_headers)
                if reading and status == Status.OK and path in ("/admin", "/group"):
                    content = render_demo(route[2]) + (
                        f'<details class="panel board-demo"><summary>게시판 권한 예제</summary>{content}</details>'
                    )
            elif path == "/profile":
                if claims is None:
                    sign_in = f'<a href="{LOGIN}">Microsoft Entra ID로 로그인</a>'
                    status, content = Status.UNAUTHORIZED, f"<h1>로그인이 필요합니다.</h1>{sign_in}"
                else:
                    content = render_profile(claims)

        if status == Status.NO_CONTENT:
            page = b""
        elif api:
            page = json.dumps(content).encode("utf-8")
            headers.append(("Content-Type", "application/json; charset=utf-8"))
        else:
            page = render_layout(path, content, claims, admin, group).encode("utf-8", errors="replace")
            headers.append(("Content-Type", "text/html; charset=utf-8"))
        if status != Status.NO_CONTENT:
            headers.append(("Content-Length", str(len(page))))
        start_response(f"{status.value} {status.phrase}", headers)
        return [page] if method != "HEAD" else []

    return app


# Enable this only behind the Azure Container Apps Easy Auth ingress.
application = create_app(
    trust_easy_auth=os.getenv("EASY_AUTH_TRUST_HEADERS") == "1",
    group_id=os.getenv("ENTRA_GROUP_ID"),
    public_origin=os.getenv("APP_PUBLIC_ORIGIN"),
)


if __name__ == "__main__":
    with make_server("127.0.0.1", 8000, create_app()) as server:
        print("Easy Auth demo: http://127.0.0.1:8000", flush=True)
        server.serve_forever()
