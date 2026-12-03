"""Criterion 29 (D-044): Archivo and DM Mono are served by the app from files in the repo, and
every font URL the pages' CSS references returns a real woff2 file. A wrong path fails here
instead of quietly falling back to a system font."""

# ruff: noqa: F811, F401
# (`web` is a fixture: imported to register it, then taken as an argument.)

import re
from urllib.parse import urljoin

from tests.web_support import WebHarness, missing_id, web  # noqa: F401


def _stylesheets(html: str) -> list[str]:
    return re.findall(r'<link[^>]+rel="stylesheet"[^>]+href="([^"]+)"', html)


def _urls(css: str) -> list[str]:
    return [u.strip("'\" ") for u in re.findall(r"url\(([^)]+)\)", css)]


def test_every_font_url_in_the_pages_css_returns_a_woff2_file(web: WebHarness) -> None:
    page = web.client.get(f"/p/{missing_id()}")
    sheets = _stylesheets(page.text)
    assert sheets, "the page links no stylesheet"
    font_urls: list[str] = []
    for sheet in sheets:
        assert sheet.startswith("/static/"), f"stylesheet from outside the app: {sheet}"
        css = web.client.get(sheet)
        assert css.status_code == 200
        font_urls += [urljoin(sheet, u) for u in _urls(css.text)]
    # Archivo (variable) plus DM Mono 400 and 500.
    assert len(font_urls) >= 3
    assert len(set(font_urls)) == len(font_urls)
    for url in font_urls:
        assert url.startswith("/static/fonts/"), f"font not served by the app: {url}"
        response = web.client.get(url)
        assert response.status_code == 200, url
        assert response.content[:4] == b"wOF2", f"{url} is not a woff2 file"
        assert len(response.content) > 5_000, url


def test_the_css_declares_the_three_faces_with_swap(web: WebHarness) -> None:
    css = web.client.get("/static/app.css").text
    faces = re.findall(r"@font-face\{[^}]*\}", css)
    assert len(faces) == 3
    assert all("font-display:swap" in face for face in faces)
    assert 'font-family:"Archivo"' in faces[0] and "font-stretch:62% 125%" in faces[0]
    assert sum('font-family:"DM Mono"' in face for face in faces) == 2


def test_nothing_is_loaded_from_an_outside_service(web: WebHarness) -> None:
    page = web.client.get(f"/p/{missing_id()}").text
    css = web.client.get("/static/app.css").text
    for text in (page, css):
        assert "googleapis" not in text and "gstatic" not in text
        assert not re.search(r"""(src|href)=["']https?://(?!github\.com/mohannad-salem)""", text)
        assert "@import" not in text
    assert web.client.get("/static/htmx.min.js").status_code == 200


def test_font_licences_sit_next_to_the_fonts(web: WebHarness) -> None:
    for name in ("OFL-Archivo.txt", "OFL-DM-Mono.txt"):
        response = web.client.get(f"/static/fonts/{name}")
        assert response.status_code == 200
        assert "SIL Open Font License" in response.text


def test_a_missing_static_file_is_404(web: WebHarness) -> None:
    assert web.client.get("/static/fonts/nope.woff2").status_code == 404
