"""
Kronos Browser Automation — Playwright-baseret webbrowser til agenter.

Giver KRONOS evnen til at:
- Navigere til URLs og udtrække indhold
- Søge på Google/DuckDuckGo
- Klikke, skrive og udfylde formularer
- Tage screenshots (til visuel inspektion)
- Scrape struktureret data

Bruges primært af researchers-teamet til web-research-opgaver der kræver
mere end API-kald — fx sider der kræver JavaScript, login-flows, eller
dynamisk indhold der ikke er tilgængeligt via direkte HTTP.
"""
from __future__ import annotations
import asyncio
import re
from pathlib import Path
from typing import Optional
from .agent import AgentResult

_HEADLESS = True
_TIMEOUT  = 15_000   # ms
_MAX_TEXT = 8_000    # tegn af side-tekst sendt til agenten


# ── Hjælpefunktioner ────────────────────────────────────────────────────────

def _clean(text: str) -> str:
    """Fjern whitespace-støj fra udtrukket side-tekst."""
    text = re.sub(r'\n{3,}', '\n\n', text)
    text = re.sub(r'[ \t]{2,}', ' ', text)
    return text.strip()


def _available() -> bool:
    try:
        import playwright  # noqa: F401
        return True
    except ImportError:
        return False


# ── Lav-niveau async session ─────────────────────────────────────────────────

async def _get_page_text(url: str, click_selector: Optional[str] = None,
                         screenshot_path: Optional[str] = None) -> str:
    """Åbn URL, hent synlig tekst, tag evt. screenshot, klik evt. selector."""
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        return "FEJL: playwright ikke installeret — kør: pip install playwright && playwright install chromium"

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=_HEADLESS)
        ctx = await browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
        )
        page = await ctx.new_page()
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=_TIMEOUT)
            await page.wait_for_timeout(1200)  # giv JS-renderet indhold tid

            if click_selector:
                try:
                    await page.click(click_selector, timeout=5000)
                    await page.wait_for_timeout(800)
                except Exception:
                    pass

            if screenshot_path:
                await page.screenshot(path=screenshot_path, full_page=False)

            text = await page.evaluate("""() => {
                const skip = ['script','style','nav','footer','header','aside',
                              'noscript','iframe','svg','button'];
                function walk(el) {
                    if (skip.includes(el.tagName?.toLowerCase())) return '';
                    if (el.nodeType === 3) return el.textContent;
                    return Array.from(el.childNodes).map(walk).join(' ');
                }
                return walk(document.body);
            }""")
            return _clean(text)[:_MAX_TEXT]
        finally:
            await browser.close()


async def _search(query: str, engine: str = "duckduckgo") -> str:
    """Søg på DuckDuckGo (default) eller Google, returnér topp-resultater."""
    if engine == "google":
        url = f"https://www.google.com/search?q={query.replace(' ', '+')}&num=8"
    else:
        url = f"https://duckduckgo.com/?q={query.replace(' ', '+')}&ia=web"

    try:
        from playwright.async_api import async_playwright
    except ImportError:
        return "FEJL: playwright ikke installeret"

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=_HEADLESS)
        ctx = await browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
        )
        page = await ctx.new_page()
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=_TIMEOUT)
            await page.wait_for_timeout(1500)

            if engine == "google":
                results = await page.evaluate("""() => {
                    return Array.from(document.querySelectorAll('h3')).slice(0,8).map(h => {
                        const a = h.closest('a');
                        return { title: h.innerText, url: a?.href || '' };
                    }).filter(r => r.title && r.url);
                }""")
            else:
                results = await page.evaluate("""() => {
                    return Array.from(document.querySelectorAll('[data-result-title],.result__title a,.results .result h2 a'))
                        .slice(0,8).map(el => ({
                            title: el.innerText?.trim(),
                            url: el.href || el.getAttribute('href') || ''
                        })).filter(r => r.title);
                }""")

            if not results:
                text = await page.evaluate("() => document.body.innerText")
                return _clean(text)[:3000]

            lines = [f"{i+1}. {r['title']}\n   {r['url']}" for i, r in enumerate(results)]
            return f"Søgeresultater for '{query}':\n\n" + "\n\n".join(lines)
        finally:
            await browser.close()


async def _fill_and_submit(url: str, fields: dict[str, str],
                           submit_selector: str = "[type=submit]") -> str:
    """Naviger til URL, udfyld form-felter og submit."""
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        return "FEJL: playwright ikke installeret"

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=_HEADLESS)
        ctx = await browser.new_context()
        page = await ctx.new_page()
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=_TIMEOUT)
            for selector, value in fields.items():
                await page.fill(selector, value, timeout=5000)
            await page.click(submit_selector, timeout=5000)
            await page.wait_for_timeout(2000)
            text = await page.evaluate("() => document.body.innerText")
            return _clean(text)[:_MAX_TEXT]
        finally:
            await browser.close()


# ── Høj-niveau: fortolk en agent-opgave ─────────────────────────────────────

async def run_browser_task(task: str) -> str:
    """
    Fortolk en fritekst-opgave og udfør den via browser.

    Understøttede mønstre (parser er simpel regex — agenten skal formulere klart):
      'søg efter X'                      → DuckDuckGo-søgning
      'google X'                         → Google-søgning
      'åbn https://...'                  → hent side-tekst
      'screenshot https://... → fil.png' → screenshot + tekst
      'browse https://...'               → hent side-tekst
    """
    task_l = task.lower().strip()

    # Screenshot
    m = re.search(r'screenshot\s+(https?://\S+)\s*(?:→|->|til|to)\s*(\S+\.png)', task_l)
    if m:
        url, path = m.group(1), m.group(2)
        text = await _get_page_text(url, screenshot_path=path)
        return f"[Screenshot gemt: {path}]\n\n{text}"

    # Google-søgning
    m = re.search(r'google\s+(.+)', task_l)
    if m:
        return await _search(m.group(1).strip(), engine="google")

    # DuckDuckGo-søgning
    m = re.search(r'søg\s+(?:efter\s+)?(.+)|search\s+(?:for\s+)?(.+)', task_l)
    if m:
        q = (m.group(1) or m.group(2) or "").strip()
        return await _search(q)

    # Åbn/browse URL
    m = re.search(r'(?:åbn|browse|hent|open|fetch|visit)\s+(https?://\S+)', task_l)
    if m:
        return await _get_page_text(m.group(1))

    # Rå URL som hele opgaven
    m = re.match(r'\s*(https?://\S+)\s*$', task)
    if m:
        return await _get_page_text(m.group(1))

    return (
        "Browser-agent forstod ikke opgaven. Formulér den som:\n"
        "  'søg efter <emne>'\n"
        "  'åbn https://...'\n"
        "  'google <emne>'\n"
        "  'screenshot https://... → fil.png'"
    )


# ── Agent-interface (kompatibel med router.py) ───────────────────────────────

class BrowserAgent:
    """
    Playwright-baseret browser-agent til KRONOS researchers-teamet.
    Router-kompatibel: har .available, .name, .role, .run(), .cost m.m.
    """
    name         = "playwright"
    role         = "web_browse"
    daily_limit  = None
    cost         = 0          # gratis — ingen API-nøgle nødvendig
    _dead        = False
    _dead_reason = ""

    @property
    def available(self) -> bool:
        return _available()

    @property
    def availability_reason(self) -> str:
        if not _available():
            return "playwright ikke installeret — kør: pip install playwright && playwright install chromium"
        return "ready"

    async def run(self, task: str, system: str = "",
                  on_token=None) -> AgentResult:
        if not self.available:
            return AgentResult(self.name, self.role, "", False,
                               self.availability_reason)
        try:
            result = await run_browser_task(task)
            if on_token:
                await on_token(result)
            return AgentResult(self.name, self.role, result, bool(result))
        except Exception as e:
            return AgentResult(self.name, self.role, "", False, str(e)[:300])


PLAYWRIGHT = BrowserAgent()
