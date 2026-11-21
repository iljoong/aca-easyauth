import base64
import json
import unittest
from wsgiref.util import setup_testing_defaults

from src.app.main import create_app


def principal(*claims, provider="aad"):
    data = {
        "auth_typ": provider,
        "name_typ": "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/name",
        "role_typ": "http://schemas.microsoft.com/ws/2008/06/identity/claims/role",
        "claims": [{"typ": key, "val": value} for key, value in claims],
    }
    return base64.b64encode(json.dumps(data).encode()).decode()


class EasyAuthTests(unittest.TestCase):
    def request_bytes(self, path, *, trust=False, header=None, provider_header=None, method="GET"):
        environ = {}
        setup_testing_defaults(environ)
        environ["PATH_INFO"] = path
        environ["REQUEST_METHOD"] = method
        if header is not None:
            environ["HTTP_X_MS_CLIENT_PRINCIPAL"] = header
        if provider_header is not None:
            environ["HTTP_X_MS_CLIENT_PRINCIPAL_IDP"] = provider_header
        environ["HTTP_X_MS_TOKEN_AAD_ACCESS_TOKEN"] = "test-header-token"
        environ["HTTP_COOKIE"] = "AppServiceAuthSession=test-session-cookie"
        response = {}

        def start_response(status, headers):
            response.update(status=status, headers=dict(headers))

        body = b"".join(create_app(trust_easy_auth=trust)(environ, start_response))
        return response["status"], response["headers"], body

    def request(self, *args, **kwargs):
        status, headers, body = self.request_bytes(*args, **kwargs)
        return status, headers, body.decode()

    def test_signed_out_home_links_to_platform_login(self):
        status, _, page = self.request("/")
        self.assertEqual(status, "200 OK")
        self.assertIn('href="/.auth/login/aad?post_login_redirect_uri=%2Fprofile"', page)

    def test_public_home_and_manual_require_no_login_or_prototype_controls(self):
        status, headers, home = self.request("/")
        self.assertEqual(status, "200 OK")
        for path in ("/", "/public"):
            status, _, page = self.request(path)
            self.assertEqual(status, "200 OK")
            for content in ("Easy Auth 탐색기", 'href="/manual"', 'id="theme-toggle"'):
                self.assertIn(content, page)
            self.assertNotIn("<textarea", page)
            self.assertNotIn("가상 계정", page)
        status, _, manual = self.request("/manual")
        self.assertEqual(status, "200 OK")
        self.assertEqual(manual.count("<details>"), 6)
        self.assertEqual(manual.count("Microsoft Learn 실제 화면 보기"), 6)
        self.assertEqual(manual.count('<img src="/assets/'), 6)
        self.assertIn('form-action \'self\'', headers["Content-Security-Policy"])
        self.assertNotIn("'unsafe-inline'", headers["Content-Security-Policy"])

    def test_static_assets_have_exact_routes_and_support_head(self):
        path = "/assets/05-web-callback.png"
        status, headers, data = self.request_bytes(path)
        self.assertEqual((status, headers["Content-Type"]), ("200 OK", "image/png"))
        self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))
        head, head_headers, body = self.request_bytes(path, method="HEAD")
        self.assertEqual((head, head_headers["Content-Length"], body), (status, str(len(data)), b""))
        for path, content_type in (
            ("/assets/easyauth.css", "text/css; charset=utf-8"),
            ("/assets/theme.js", "text/javascript; charset=utf-8"),
        ):
            status, headers, _ = self.request(path)
            self.assertEqual((status, headers["Content-Type"]), ("200 OK", content_type))
        for path in ("/assets/.env", "/assets/../main.py", "/assets/easyauth-ui-prototype.html"):
            self.assertEqual(self.request(path)[0], "404 Not Found")

    def test_profile_requires_platform_authentication(self):
        valid = principal(("name", "Demo User"))
        with self.subTest("disabled"):
            status, _, _ = self.request("/profile", header=valid)
            self.assertEqual(status, "401 Unauthorized")
        for header in (None, "invalid!", "e30=", principal(("name", "Other"), provider="google")):
            with self.subTest(header=header):
                status, _, _ = self.request("/profile", trust=True, header=header)
                self.assertEqual(status, "401 Unauthorized")

    def test_profile_normalizes_allowed_claims_and_omits_sensitive_data(self):
        header = principal(
            ("name", "Demo User"),
            ("http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress", "demo@example.invalid"),
            ("http://schemas.microsoft.com/ws/2008/06/identity/claims/role", "Admin"),
            ("groups", "synthetic-group-a"),
            ("groups", "synthetic-group-b"),
            ("access_token", "test-claim-token"),
            ("_claim_sources", "test-group-source"),
        )
        status, headers, page = self.request("/profile", trust=True, header=header)
        self.assertEqual(status, "200 OK")
        self.assertEqual(headers["Cache-Control"], "no-store")
        for content in ("Full name", "Demo User", "Email", "demo@example.invalid", "<dt>roles</dt>",
                        "Admin", "synthetic-group-a", "synthetic-group-b", "<details", ".auth/me"):
            self.assertIn(content, page)
        for sensitive in ("test-claim-token", "test-group-source", "test-header-token", "test-session-cookie", header):
            self.assertNotIn(sensitive, page)
        self.assertIn('href="/.auth/logout?post_logout_redirect_uri=%2F"', page)
        self.assertNotIn("<details open", page)

    def test_email_is_only_displayed_if_an_allowed_claim_is_present(self):
        header = principal(("preferred_username", "not-an-email-claim@example.invalid"))
        _, _, page = self.request("/profile", trust=True, header=header)
        self.assertIn("제공되지 않음", page)
        self.assertNotIn("not-an-email-claim@example.invalid", page)

    def test_profile_displays_claims_as_text_not_markup(self):
        header = principal(("name", "<b>Demo User</b>"))
        _, _, page = self.request("/profile", trust=True, header=header)
        self.assertIn("&lt;b&gt;Demo User&lt;/b&gt;", page)
        self.assertNotIn("<b>Demo User</b>", page)

    def test_platform_provider_header_takes_precedence_over_principal_auth_type(self):
        header = principal(("name", "Demo User"), provider="other-auth-type")
        status, _, page = self.request("/profile", trust=True, header=header, provider_header="aad")
        self.assertEqual(status, "200 OK")
        self.assertIn("Demo User", page)

        aad = principal(("name", "Demo User"))
        for trust, envelope, provider in (
            (True, aad, "google"),
            (True, None, "aad"),
            (False, header, "aad"),
        ):
            status, _, _ = self.request("/profile", trust=trust, header=envelope, provider_header=provider)
            self.assertEqual(status, "401 Unauthorized")
