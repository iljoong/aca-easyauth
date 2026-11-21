import json
import unittest
from io import BytesIO
from urllib.parse import urlencode
from wsgiref.util import setup_testing_defaults

from src.app.main import create_app
from test_easy_auth import principal


ORIGIN = "https://demo.example.test"
TENANT = "d0000000-0000-4000-8000-000000000001"
ALICE = "a0000000-0000-4000-8000-000000000001"
BOB = "b0000000-0000-4000-8000-000000000001"
GROUP = "c0000000-0000-4000-8000-000000000001"


def user(*claims, oid=ALICE, tenant=TENANT):
    return principal(("oid", oid), ("tid", tenant), *claims)


class BoardTests(unittest.TestCase):
    def setUp(self):
        self.configure()

    def request(self, method, path, *, who=None, data=None, origin=ORIGIN, form=False):
        environ = {}
        setup_testing_defaults(environ)
        environ.update(REQUEST_METHOD=method, PATH_INFO=path)
        if who is not None:
            environ["HTTP_X_MS_CLIENT_PRINCIPAL"] = who
        if origin is not None:
            environ["HTTP_ORIGIN"] = origin
        if data is not None:
            raw = (urlencode(data) if form else json.dumps(data)).encode()
            environ.update(
                CONTENT_TYPE="application/x-www-form-urlencoded" if form else "application/json",
                CONTENT_LENGTH=str(len(raw)),
                **{"wsgi.input": BytesIO(raw)},
            )
        response = {}

        def start_response(status, headers):
            response.update(status=int(status.split()[0]), headers=dict(headers))

        raw = b"".join(self.app(environ, start_response))
        content = raw.decode()
        if raw and response["headers"]["Content-Type"].startswith("application/json"):
            content = json.loads(raw)
        return response["status"], response["headers"], content

    def configure(self, *, group_id=GROUP, public_origin=ORIGIN):
        self.app = create_app(
            trust_easy_auth=True, group_id=group_id, public_origin=public_origin,
        )

    def test_matrix_controls_both_pages_and_api(self):
        cases = (
            (None, (False, False, False)),
            (user(), (True, False, False)),
            (user(("roles", "Admin")), (True, True, False)),
            (user(("groups", GROUP.upper())), (True, False, True)),
            (user(("roles", "Admin"), ("groups", GROUP)), (True, True, True)),
        )
        for who, permissions in cases:
            for section, allowed in zip(("public", "admin", "group"), permissions):
                with self.subTest(section=section, allowed=allowed, anonymous=who is None):
                    page = self.request("GET", f"/{section}", who=who)
                    if section == "public":
                        self.assertEqual(page[0], 200)
                    elif who is None:
                        self.assertEqual(page[:1], (302,))
                        self.assertEqual(
                            page[1]["Location"], f"/.auth/login/aad?post_login_redirect_uri=%2F{section}",
                        )
                    else:
                        self.assertEqual(page[0], 200 if allowed else 403)
                    if section in ("admin", "group"):
                        marker = "서비스 설정" if section == "admin" else "그룹 전용 공지"
                        if allowed:
                            self.assertIn(marker, page[2])
                        else:
                            self.assertNotIn(marker, page[2])
                    read = self.request("GET", f"/api/{section}", who=who)
                    write = self.request("POST", f"/api/{section}", who=who, data={"body": "Hello"})
                    form = self.request("POST", f"/{section}", who=who, data={"body": "Hello"}, form=True)
                    denied = 401 if who is None else 403
                    self.assertEqual((read[0], write[0], form[0]), (200, 201, 303) if allowed else (denied,) * 3)

    def test_owner_can_edit_and_delete_but_other_admin_or_tenant_cannot(self):
        owner = user(("roles", "Admin"))
        status, _, created = self.request("POST", "/api/admin", who=owner, data={"body": "Original"})
        self.assertEqual(status, 201)
        path = f"/api/admin/{created['id']}"
        for outsider in (
            user(("roles", "Admin"), oid=BOB),
            user(("roles", "Admin"), tenant=BOB),
            user(),
        ):
            self.assertEqual(self.request("PUT", path, who=outsider, data={"body": "Changed"})[0], 403)
            self.assertEqual(self.request("DELETE", path, who=outsider)[0], 403)
        wrong_section = path.replace("/admin/", "/public/")
        self.assertEqual(self.request("GET", wrong_section, who=owner)[0], 404)
        self.assertEqual(self.request("PUT", wrong_section, who=owner, data={"body": "Changed"})[0], 404)
        for field in ("section", "owner"):
            self.assertEqual(self.request("PUT", path, who=owner, data={"body": "Changed", field: "other"})[0], 400)
        self.assertEqual(self.request("GET", path, who=owner)[2], {"id": created["id"], "body": "Original"})
        self.assertEqual(self.request("PUT", path, who=owner, data={"body": "Updated"})[0], 200)
        self.assertEqual(self.request("GET", path, who=owner)[2]["body"], "Updated")
        self.assertEqual(self.request("DELETE", path, who=owner)[0], 204)
        self.assertEqual(self.request("GET", path, who=owner)[0], 404)

    def test_group_requires_configured_membership_without_overage(self):
        for who in (
            user(),
            user(("groups", BOB)),
            user(("groups", GROUP), ("_claim_names", '{"groups":"src1"}')),
            user(("groups", GROUP), ("hasgroups", "true")),
        ):
            self.assertEqual(self.request("GET", "/group", who=who)[0], 403)
            self.assertEqual(self.request("POST", "/api/group", who=who, data={"body": "Hello"})[0], 403)
            self.assertEqual(self.request("GET", "/public", who=who)[0], 200)
        self.configure(group_id=None)
        self.assertEqual(self.request("GET", "/group", who=user(("groups", GROUP)))[0], 403)

    def test_writes_require_exact_origin_and_stable_owner_identity(self):
        for origin in (None, "null", "https://other.example.test", "http://demo.example.test"):
            self.assertEqual(self.request("POST", "/api/public", who=user(), data={"body": "No"}, origin=origin)[0], 403)
        for header in (principal(("name", "Demo")), user(("oid", BOB)), user(oid="invalid")):
            self.assertEqual(self.request("POST", "/api/public", who=header, data={"body": "No"})[0], 403)
        self.assertEqual(self.request("GET", "/api/public", who=user())[2], [])
        self.configure(public_origin=None)
        self.assertEqual(self.request("POST", "/api/public", who=user(), data={"body": "No"})[0], 403)

    def test_browser_can_manage_own_post_and_displays_body_as_text(self):
        status, headers, _ = self.request("POST", "/public", who=user(), data={"body": "<b>Post</b>"}, form=True)
        self.assertEqual(status, 303)
        path = headers["Location"]
        _, _, page = self.request("GET", path, who=user())
        self.assertIn('<a href="/public">홈</a>', page)
        self.assertNotIn('<a href="/public">목록</a>', page)
        self.assertIn("&lt;b&gt;Post&lt;/b&gt;", page)
        self.assertNotIn("<b>Post</b>", page)
        self.assertIn('name="action" value="delete"', page)
        _, _, other_page = self.request("GET", path, who=user(oid=BOB))
        self.assertNotIn('name="action" value="delete"', other_page)
        self.assertEqual(self.request("POST", path, who=user(), data={"action": "update", "body": "New"}, form=True)[0], 303)
        self.assertIn("New", self.request("GET", path, who=user())[2])
        self.assertEqual(self.request("POST", path, who=user(), data={"action": "delete"}, form=True)[0], 303)
        self.assertEqual(self.request("GET", path, who=user())[0], 404)
