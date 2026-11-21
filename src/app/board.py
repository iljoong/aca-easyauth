import json
import re
from html import escape
from http import HTTPStatus as Status
from threading import Lock
from urllib.parse import parse_qs, quote, urlsplit
from uuid import UUID


BOARD_ROUTE = re.compile(r"/(?:(api)/)?(public|admin|group)(?:/([1-9][0-9]{0,17}))?")
LABELS = {"public": "Public", "admin": "Admin", "group": "Group"}
MAX_BODY_CHARS = 1000
MAX_REQUEST_BYTES = 16384


def object_id(value):
    try:
        return UUID(value) if value else None
    except ValueError:
        return None


def owner_id(claims):
    tenant, user = claims.get("tid", []), claims.get("oid", [])
    if len(tenant) != 1 or len(user) != 1:
        return None
    tid, oid = object_id(tenant[0]), object_id(user[0])
    return (tid, oid) if tid is not None and oid is not None else None


def configured_origin(value):
    if not value or any(char.isspace() for char in value):
        return None
    try:
        parts = urlsplit(value)
        if (
            parts.scheme == "https"
            and parts.hostname
            and "@" not in parts.netloc
            and value == f"https://{parts.netloc}"
        ):
            return value
    except ValueError:
        pass
    return None


def read_fields(environ, api):
    length = environ.get("CONTENT_LENGTH", "")
    if not re.fullmatch(r"[0-9]{1,5}", length) or not 0 < int(length) <= MAX_REQUEST_BYTES:
        return None
    content_type = environ.get("CONTENT_TYPE", "").split(";", 1)[0].strip().lower()
    try:
        raw = environ["wsgi.input"].read(int(length)).decode("utf-8")
        if api and content_type == "application/json":
            fields = json.loads(raw)
            return fields if isinstance(fields, dict) else None
        if not api and content_type == "application/x-www-form-urlencoded":
            fields = parse_qs(
                raw, keep_blank_values=True, strict_parsing=True, errors="strict", max_num_fields=2,
            )
            if all(len(values) == 1 for values in fields.values()):
                return {key: values[0] for key, values in fields.items()}
    except (ValueError, RecursionError):
        pass
    return None


def post_body(fields):
    if fields is None or fields.keys() != {"body"}:
        return None
    body = fields["body"]
    if not isinstance(body, str) or not 0 < len(body.strip()) <= MAX_BODY_CHARS:
        return None
    return body.strip()


def render_board(section, post_id, result, can_write):
    root = f"/{section}"
    content = f'<h1>{LABELS[section]}</h1><nav><a href="/">홈</a></nav>'
    submit = f'<textarea name="body" maxlength="{MAX_BODY_CHARS}" required>'
    if post_id is None:
        items = "".join(
            f'<li><a href="{root}/{post["id"]}">게시물 {post["id"]}</a> — {escape(post["body"])}</li>'
            for post in result
        )
        content += f"<ul>{items}</ul>" if items else "<p>게시물이 없습니다.</p>"
        if can_write:
            content += (
                f'<form method="post" action="{root}"><label>내용 {submit}</textarea></label>'
                '<button type="submit">작성</button></form>'
            )
    else:
        body = escape(result["body"])
        back = "홈" if section == "public" else "목록"
        content += f'<p><a href="{root}">{back}</a></p><article><pre>{body}</pre></article>'
        if can_write:
            action = f'{root}/{post_id}'
            content += (
                f'<form method="post" action="{action}"><label>내용 {submit}{body}</textarea></label>'
                '<button name="action" value="update">수정</button></form>'
                f'<form method="post" action="{action}">'
                '<button name="action" value="delete">삭제</button></form>'
            )
    return content


class Board:
    def __init__(self, group_id, public_origin):
        self.group_id = object_id(group_id)
        self.public_origin = configured_origin(public_origin)
        self.posts = {}
        self.next_id = 1
        self.lock = Lock()

    def allows(self, section, claims):
        if section == "public":
            return True
        if section == "admin":
            return "Admin" in claims.get("roles", ())
        return (
            self.group_id is not None
            and "group_overage" not in claims
            and any(object_id(group) == self.group_id for group in claims.get("groups", ()))
        )

    def request(self, environ, route, claims):
        api, section, post_id = route.groups()
        method = environ["REQUEST_METHOD"]
        reading = method in ("GET", "HEAD")

        def error(status, headers=()):
            if api:
                body = {"error": status.phrase}
            else:
                message = {
                    Status.UNAUTHORIZED: "로그인이 필요합니다.",
                    Status.FORBIDDEN: "이 작업을 수행할 권한이 없습니다.",
                    Status.NOT_FOUND: "게시물을 찾을 수 없습니다.",
                    Status.BAD_REQUEST: "게시물 요청의 내용이 올바르지 않습니다.",
                    Status.METHOD_NOT_ALLOWED: "허용되지 않은 요청입니다.",
                }[status]
                body = f'<h1>{message}</h1><p><a href="/">홈</a></p>'
            return status, body, headers

        if claims is None:
            if not api and reading:
                target = quote(route[0], safe="")
                return Status.FOUND, '<p>로그인으로 이동합니다.</p>', [
                    ("Location", f"/.auth/login/aad?post_login_redirect_uri={target}"),
                ]
            return error(Status.UNAUTHORIZED)
        if not self.allows(section, claims):
            return error(Status.FORBIDDEN)

        writes = ("PUT", "DELETE") if api and post_id else ("POST",)
        if not reading and method not in writes:
            return error(Status.METHOD_NOT_ALLOWED, [("Allow", ", ".join(("GET", "HEAD", *writes)))])
        owner = owner_id(claims)
        if not reading and (
            owner is None or self.public_origin is None or environ.get("HTTP_ORIGIN") != self.public_origin
        ):
            return error(Status.FORBIDDEN)
        fields = read_fields(environ, api) if not reading and method != "DELETE" else None
        with self.lock:
            post = self.posts.get(post_id)
            if post_id and (post is None or post["section"] != section):
                return error(Status.NOT_FOUND)
            if reading:
                can_write = owner is not None and self.public_origin is not None
                if post is None:
                    result = [self.present(p) for p in self.posts.values() if p["section"] == section]
                else:
                    result = self.present(post)
                    can_write = can_write and post["owner"] == owner
            elif post is not None and post["owner"] != owner:
                return error(Status.FORBIDDEN)
            else:
                action = None
                if not api and post is not None and fields is not None:
                    action = fields.pop("action", None)
                    if action not in ("update", "delete") or (action == "delete" and fields):
                        return error(Status.BAD_REQUEST)
                if method == "DELETE" or action == "delete":
                    del self.posts[post_id]
                    return (Status.NO_CONTENT, None, ()) if api else (
                        Status.SEE_OTHER, "", [("Location", f"/{section}")],
                    )
                body = post_body(fields)
                if body is None:
                    return error(Status.BAD_REQUEST)
                if post is None:
                    post_id = str(self.next_id)
                    self.next_id += 1
                    post = {"id": post_id, "section": section, "owner": owner, "body": body}
                    self.posts[post_id] = post
                    status = Status.CREATED
                else:
                    post["body"] = body
                    status = Status.OK
                location = f"/{section}/{post_id}"
                if api:
                    headers = [("Location", f"/api{location}")] if status == Status.CREATED else ()
                    return status, self.present(post), headers
                return Status.SEE_OTHER, "", [("Location", location)]

        return Status.OK, result if api else render_board(section, post_id, result, can_write), ()

    @staticmethod
    def present(post):
        return {"id": post["id"], "body": post["body"]}
