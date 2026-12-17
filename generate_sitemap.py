import sys
from datetime import date
from pathlib import Path
from urllib.error import URLError
from urllib.parse import quote, urldefrag, urljoin, urlparse
from urllib.request import urlopen
from xml.sax.saxutils import escape

from bs4 import BeautifulSoup

from db_config.settings import settings

OUTPUT = Path(__file__).resolve().parent / "static" / "sitemap.xml"
MAX_PAGES = 2000


def generate_sitemap(start: str) -> None:
    domain = urlparse(start).netloc
    stack, visited, pages = [start], set(), []
    while stack and len(visited) < MAX_PAGES:
        url = stack.pop()
        if url in visited:
            continue
        visited.add(url)
        try:
            with urlopen(quote(url, safe=":/?&=%[]',"), timeout=10) as response:
                if "text/html" not in response.headers.get("content-type", ""):
                    continue
                soup = BeautifulSoup(response.read(), "html.parser")
        except (URLError, TimeoutError, ValueError) as exc:
            print(f"err sitemap {url}: {exc}", file=sys.stderr)
            continue
        pages.append(url)
        for link in soup.find_all("a", href=True):
            next_url = urldefrag(urljoin(url, link["href"]))[0]
            parsed = urlparse(next_url)
            if parsed.scheme in ("http", "https") and parsed.netloc == domain:
                stack.append(next_url)

    body = "".join(
        f"  <url>\n    <loc>{escape(u)}</loc>\n    <lastmod>{date.today()}</lastmod>\n  </url>\n"
        for u in sorted(pages)
    )
    OUTPUT.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{body}</urlset>\n',
        encoding="utf-8",
    )


if __name__ == "__main__":
    generate_sitemap(settings.BASE_URL.rstrip("/") + "/")
