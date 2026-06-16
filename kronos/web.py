"""
Gratis web-adgang for agenter — DuckDuckGo-søgning + side-læsning.
Ingen API-nøgler, ingen omkostninger. Agenter kan researche dokumentation,
fejlløsninger og aktuel viden mens de arbejder.
"""
import re


def web_search(query: str, max_results: int = 8) -> str:
    try:
        try:
            from ddgs import DDGS
        except ImportError:
            from duckduckgo_search import DDGS
        with DDGS() as ddgs:
            results = list(ddgs.text(query, max_results=max_results))
    except Exception as e:
        return f"Søgefejl: {e}"
    if not results:
        return f"Ingen resultater for: {query}"
    lines = [
        f"- {r.get('title', '')}\n  {r.get('href', '')}\n  {r.get('body', '')[:200]}"
        for r in results
    ]
    return f"Søgeresultater for '{query}':\n\n" + "\n\n".join(lines)


def fetch_page(url: str, max_chars: int = 6000) -> str:
    try:
        import httpx
        from bs4 import BeautifulSoup
        r = httpx.get(url, timeout=20, follow_redirects=True,
                      headers={"User-Agent": "Mozilla/5.0"})
        soup = BeautifulSoup(r.text, "html.parser")
        for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
            tag.decompose()
        text = re.sub(r"\n{3,}", "\n\n", soup.get_text("\n", strip=True))
        return f"[{url}]\n{text[:max_chars]}"
    except Exception as e:
        return f"Kunne ikke hente {url}: {e}"
