import json
from html import escape
from pathlib import Path

LOGIN = "/.auth/login/aad?post_login_redirect_uri=%2Fprofile"
LOGOUT = "/.auth/logout?post_logout_redirect_uri=%2F"
BASE = Path(__file__).parent
ASSETS = {
    "/assets/easyauth.css": ("static/easyauth.css", "text/css; charset=utf-8"),
    "/assets/theme.js": ("static/theme.js", "text/javascript; charset=utf-8"),
    **{
        f"/assets/{name}.png": (f"prototype-assets/{name}.png", "image/png")
        for name in ("01-resource-group", "02-entra-app", "03-key-vault",
                     "04-authentication", "05-web-callback", "06-smoke-check")
    },
}
DISPLAY_CLAIMS = ("name", "email", "oid", "tid", "roles", "groups")
TABS = (("/", "홈"), ("/manual", "Manual"), ("/admin", "Admin"), ("/group", "Group"))

SVG_ATTRS = 'viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"'
BRAND = f'''<svg {SVG_ATTRS}><path d="M12 2.7 20 6v5.3c0 4.5-3 7.9-8 10-5-2.1-8-5.5-8-10V6l8-3.3Z"/>
<path d="M14 7.7h2.6v7.6H14M7.2 11.5h6m-2.3-2.3 2.3 2.3-2.3 2.3"/></svg>'''
LOCK = f'''<svg class="lock" {SVG_ATTRS}><rect x="5" y="10" width="14" height="11" rx="2"/>
<path d="M8 10V7a4 4 0 0 1 8 0v3m-4 5v2"/></svg><span class="sr-only"> (권한 필요)</span>'''
THEME = f'''<button class="icon-button" id="theme-toggle" type="button" aria-label="다크 모드 전환" aria-pressed="false" hidden>
<svg class="moon" {SVG_ATTRS}><path d="M20.5 15a9 9 0 0 1-11.6-11.5A9 9 0 1 0 20.5 15Z"/></svg>
<svg class="sun" {SVG_ATTRS}><circle cx="12" cy="12" r="4"/>
<path d="M12 2v2m0 16v2M2 12h2m16 0h2M4.9 4.9l1.4 1.4m11.4 11.4 1.4 1.4m0-14.2-1.4 1.4M6.3 17.7l-1.4 1.4"/></svg></button>'''


def load_asset(path):
    filename, content_type = ASSETS[path]
    return (BASE / filename).read_bytes(), content_type


def render_manual():
    return (BASE / "static/manual.html").read_text(encoding="utf-8")


def render_layout(path, content, claims, admin, group):
    current = "/" if path == "/public" else path
    locked = {"/admin": not admin, "/group": not group}
    tabs = []
    for href, label in TABS:
        selected = ' aria-current="page"' if href == current else ""
        icon = LOCK if locked.get(href) else ""
        tabs.append(f'<a href="{href}"{selected}>{label}{icon}</a>')
    if claims is None:
        account = f'<a class="sign-in" href="{LOGIN}">Microsoft Entra ID로 로그인</a>'
    else:
        selected = ' aria-current="page"' if current == "/profile" else ""
        account = f'<a href="/profile"{selected}>내 프로필</a><a href="{LOGOUT}">로그아웃</a>'
    title = dict(TABS).get(current, "내 프로필" if current == "/profile" else "데모")
    return f'''<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} · Easy Auth</title><link rel="stylesheet" href="/assets/easyauth.css">
<script src="/assets/theme.js" defer></script></head><body>
<a class="skip-link" href="#main">본문으로 이동</a>
<header class="top"><div class="top-inner">
<a href="/" class="brand">{BRAND}Easy Auth</a>
<nav class="tabs" aria-label="주 메뉴">{"".join(tabs)}</nav>
<div class="account">{account}{THEME}</div>
</div></header>
<main class="wrap" id="main">{content}</main></body></html>'''


def render_home(signed_in, admin, group):
    def status(enabled, yes, no):
        return f'<span class="status">{yes if enabled else no}</span>'

    return f'''<section class="hero"><p class="eyebrow">Azure Container Apps</p><h1>Easy Auth 탐색기</h1>
    <p class="lede">Container Apps와 Microsoft Entra ID를 연결하면 앱에 로그인 코드를 추가하지 않아도 됩니다.
    Easy Auth가 인증을 맡고, 앱은 전달받은 신원을 바탕으로 페이지별 권한을 검사합니다.</p>
    <ol class="flow" aria-label="로그인 흐름"><li>브라우저</li><li>Container Apps Easy Auth</li><li>Microsoft Entra ID</li></ol></section>
    <div class="home-bottom"><section class="panel"><h2>현재 세션</h2><ul class="status-list">
    <li>로그인 {status(signed_in, "완료", "미로그인")}</li>
    <li>Admin 앱 역할 {status(admin, "있음", "없음")}</li>
    <li>Group 멤버십 {status(group, "있음", "없음")}</li></ul></section>
    <section class="panel"><h2>직접 설정하기</h2><p>테넌트 준비부터 첫 로그인 확인까지 따라 해 보세요.</p>
    <ul class="docs"><li><a href="/manual">Easy Auth 설정 가이드</a></li>
    <li><a href="https://learn.microsoft.com/azure/container-apps/authentication">Microsoft Learn: Container Apps 인증 및 인가</a></li></ul></section></div>'''


def render_profile(claims):
    def value(key):
        return escape(next((item for item in claims.get(key, ()) if item.strip()), "제공되지 않음"))

    safe = {key: claims[key] for key in DISPLAY_CLAIMS if key in claims}
    fields = "".join(
        f"<div><dt>{key}</dt>{''.join(f'<dd>{escape(item)}</dd>' for item in values)}</div>"
        for key, values in safe.items()
        if key not in ("name", "email")
    )
    fields = f'<dl class="facts">{fields}</dl>' if fields else ""
    preview = escape(json.dumps({"provider": "aad", "claims": safe}, ensure_ascii=False, indent=2))
    return f'''<header class="page-head"><h1>내 프로필</h1><p class="lede">현재 로그인한 계정의 정보입니다.</p></header>
    <div class="stack"><section class="panel"><h2>계정 정보</h2><dl class="facts">
    <div><dt>Full name</dt><dd>{value("name")}</dd></div><div><dt>Email</dt><dd>{value("email")}</dd></div></dl></section>
    <details class="panel"><summary>.auth/me 형식의 클레임 미리보기</summary>
    <p class="muted">Easy Auth가 이 요청에 전달한 신원에서 허용된 클레임만 추린 JSON입니다.
    .auth/me 원본, 토큰, 세션 쿠키는 조회하거나 표시하지 않습니다.</p>{fields}<pre>{preview}</pre></details></div>'''


def render_demo(section):
    if section == "admin":
        return '''<header class="page-head"><h1>Admin</h1><p class="lede">Admin 앱 역할이 있는 계정에만 표시됩니다.</p></header>
        <section class="panel"><h2>서비스 설정</h2><p class="muted">화면 예시입니다. 입력값은 저장되지 않으며 실제 Azure 설정은 변경되지 않습니다.</p>
        <div class="stack"><label class="setting">환영 메시지 <input type="text" value="Easy Auth 데모에 오신 것을 환영합니다."></label>
        <label class="setting">공지 표시 <input type="checkbox" checked></label>
        <label class="setting">데모 점검 모드 <input type="checkbox"></label></div></section>'''
    return '''<header class="page-head"><h1>Group</h1><p class="lede">지정 보안 그룹에 속한 계정에만 표시됩니다.</p></header>
    <div class="stack"><section class="panel"><h2>그룹 전용 공지</h2><p>데모 세션에서는 로그인과 그룹 권한 확인 흐름을 함께 살펴봅니다.</p></section>
    <section class="panel"><h2>온보딩 체크리스트</h2><p class="muted">체크 상태는 저장되지 않습니다.</p>
    <div class="stack"><label><input type="checkbox"> 내 프로필에서 세션 확인</label>
    <label><input type="checkbox"> 팀 핸드북 예시 확인</label></div></section>
    <details class="panel"><summary>팀 핸드북 · 예시 자료</summary><p>실제 내부 자료가 연결될 자리입니다.</p></details></div>'''
