from .agent import Agent, AgentResult
from .pool import AGENTS, get_agent, all_agents, CLI_AGENTS, BROWSER_AGENTS, TIER1, TIER2, TIER3

# ── Rollehierarki — prioriteret liste af agent-navne per rolle ───────────────
# Tier 1 agenter bruges til tunge opgaver, Tier 3 til hurtige/billige
ROLE_PRIORITY: dict[str, list[str]] = {
    # ── Tier 1 roller (premium, tunge, arkitektur) ──────────────────────────
    "architecture":   ["claude-code", "gh-gpt4o",    "glm5",         "kimi",          "gemini-pro"],
    "complex":        ["claude-code", "glm5",        "kimi",         "gpt-oss-120b",  "gpt-oss-nvidia", "nv-llama4-mav", "o3"],
    "reasoning":      ["o3",          "nemotron-super","llama-nemotron","gh-deepseek-r1","kimi",      "gemini-pro",  "cf-qwq",     "magistral",  "groq-qwen3"],
    "planning":       ["kimi",        "gemini-pro",  "gh-gpt4o",     "glm5"],
    "long_context":   ["kimi",        "gemini-pro",  "nemotron-super"],
    "review":         ["claude-code", "kimi",        "gh-gpt4o",     "qwen-local-32b"],

    # ── Tier 2 roller (workhorse, implementering) ────────────────────────────
    "implementation": ["codestral",   "devstral",    "cf-qwen-coder","cf-ds-r1-qwen", "qwen-local"],
    "testing":        ["codestral",   "cf-qwen-coder","groq-llama"],
    "tool_calling":   ["hermes",      "gh-4o-mini",  "groq-llama"],
    "rag":            ["cohere",      "kimi",        "gemini-pro",   "co-command-r7"],
    "general":        ["mistral-large","gemini-flash","nv-llama70",  "mistral-nemo"],

    # ── Tier 3 roller (hurtige, billige, bulk) ───────────────────────────────
    "research":       ["groq-compound", "kimi",        "gemini-pro"],
    "bulk":           ["groq-llama",  "codestral",   "gemini-flash",  "llama-free",  "qwen-local",  "qwen-jetson"],
    "fast":           ["groq-llama",  "gemini-flash","llama-free",   "llama4-scout","phi4",  "cf-llama70"],
    "boilerplate":    ["codestral",   "groq-llama",  "llama-free",   "qwen-jetson"],

    # ── Browser-rolle (Playwright — gratis, ingen API-nøgle) ─────────────────
    "web_browse":     ["playwright"],
}


def _get_any(name: str):
    api = get_agent(name)
    if api:
        return api
    for pool in (CLI_AGENTS, BROWSER_AGENTS):
        hit = next((a for a in pool if a.name == name), None)
        if hit:
            return hit
    return None


# Lette roller får billigst-først routing: lokal → gratis cloud → knap kvote.
# Tunge roller beholder kvalitets-rækkefølgen — dér er resultatet vigtigst.
CHEAP_FIRST_ROLES = {"fast", "bulk", "boilerplate", "testing", "general", "tool_calling"}

# Maks tid route() venter på ÉT agent-kald før den failer over til næste agent.
# Forhindrer at en hængende agent blokerer hele dispatch (var roden til stall'et).
ROUTE_CALL_TIMEOUT = 75


def agents_for_role(role: str) -> list:
    from . import settings
    mode = settings.get_mode()

    names = ROLE_PRIORITY.get(role, ROLE_PRIORITY["general"])
    ordered  = [_get_any(n) for n in names]
    # Fallback: alle tilgængelige agenter der ikke allerede er i listen
    fallback = [a for a in all_agents() if a not in ordered and a.available]
    result = [a for a in ordered + fallback if a and a.available]

    # "fast"-tilstand: billigst-først for ALLE roller (også implementation/complex osv.)
    # "heavy"-tilstand: behold altid kvalitets-rækkefølgen, selv for lette roller
    cheap_first = role in CHEAP_FIRST_ROLES
    if mode == "fast":
        cheap_first = True
    elif mode == "heavy":
        cheap_first = False

    # Læring: omarrangér efter hvad KRONOS historisk har lært om hvilke agenter
    # der klarer rollen bedst. I "heavy" springes dette over — dér vil vi have den
    # faste kvalitets-rækkefølge.
    #
    # VIGTIGT: når cheap_first er aktiv SKAL cost være PRIMÆR nøgle, og læring kun
    # tie-breaker INDEN for samme prisniveau. Ellers ville én enkelt fejl hos en
    # gratis/lokal agent (cost 0) skubbe den bag dyre agenter, og hele cheap_first-
    # formålet (lokal → gratis cloud → knap kvote) ville blive annulleret.
    if mode != "heavy" and result:
        from . import learning
        order = {name: i for i, name in enumerate(learning.best_order(role, [a.name for a in result]))}
        if cheap_first:
            result.sort(key=lambda a: (getattr(a, "cost", 1), order.get(a.name, 999)))
        else:
            result.sort(key=lambda a: order.get(a.name, 999))
    elif cheap_first:
        # heavy + cheap_first kan ikke ske (heavy slår cheap_first fra), men for en
        # sikkerheds skyld: ren cost-sortering hvis vi ikke bruger læring.
        result.sort(key=lambda a: getattr(a, "cost", 1))
    return result


async def route(task: str, role: str, system: str = "", verify_result: bool = True,
                on_token=None) -> AgentResult:
    """Prøv agenter i prioriteret rækkefølge. Fallback automatisk ved fejl/rate-limit."""
    # Undskyldning — giver anden chance med det samme
    from .respect import check_apology, check_respect
    apology = check_apology(task)
    if apology:
        return apology

    # Respekt-tjek — agenter har ret til at afvise manglende respekt
    decline = check_respect(task, system)
    if decline:
        return decline

    # GPT-Researcher håndterer research-rollen hvis tilgængeligt — men fejler den
    # (netværk, ingen retriever osv.), falder vi tilbage til normale agenter
    # (fx groq-compound, der selv har web-søgning indbygget) i stedet for at give op.
    # NB: route_research ignorerer pt. system-prompten (GPT-Researcher styrer selv
    # sin rapport-stil). Hvis den fejler, falder vi videre til normale agenter
    # nedenfor, hvor system-prompten DOG respekteres.
    if role == "research":
        from .researcher import is_available, route_research
        if is_available():
            res = await route_research(task, system)
            if res.success:
                return res

    # Cache: identisk spørgsmål inden for 24 timer koster intet
    from . import cache
    cached = cache.get(role, system, task)
    if cached:
        if on_token:
            await on_token(cached["content"])
        return AgentResult(f"{cached['name']} (cache)", role, cached["content"], True)

    # Konsensus i "heavy"-tilstand på kritiske roller: flere agenter konkurrerer
    # på samme opgave og en dommer vælger det bedste. Kun når kvalitet > hastighed.
    from . import settings
    if settings.get_mode() == "heavy":
        from .consensus import CONSENSUS_ROLES, solve_consensus
        if role == "reasoning":
            from .debate import debate
            res = await debate(task, role, system, on_token=on_token)
            if res.success and (res.content or "").strip():
                cache.put(role, system, task, res.content, res.name)
            return res
        if role in CONSENSUS_ROLES:
            res = await solve_consensus(task, role, system, n=3, on_token=on_token)
            if res.success and (res.content or "").strip():
                cache.put(role, system, task, res.content, res.name)
            return res

    agents = agents_for_role(role)
    # Load-balancing: parallelle subtasks spredes på ledige agenter i stedet
    # for at stå i kø hos den samme. Stabil sortering bevarer prioriteten
    # blandt lige ledige agenter.
    agents.sort(key=lambda a: getattr(a, "_in_flight", 0))
    last_error = "ingen agenter konfigureret"
    from . import learning
    import asyncio as _asyncio
    import logging as _logging
    import time as _time
    for agent in agents:
        agent._in_flight = getattr(agent, "_in_flight", 0) + 1
        _t0 = _time.time()
        # Per-kald timeout: en HÆNGENDE agent må aldrig blokere dispatch. I stedet
        # for at vente på den fulde client-timeout (op til 120s+) failer vi hurtigt
        # over til næste agent — det var roden til "planner-loop"/20-min-stall'et.
        call_cap = min(getattr(agent, "timeout", 90) + 5, ROUTE_CALL_TIMEOUT)
        try:
            result = await _asyncio.wait_for(
                agent.run(task, system, on_token=on_token), timeout=call_cap)
        except _asyncio.TimeoutError:
            result = AgentResult(agent.name, role, "", False, f"timeout efter {call_cap}s")
            # Triggér circuit-breakeren manuelt — wait_for annullerer agentens eget
            # fejl-håndtak, så uden dette ville den hængende agent blive ramt igen og
            # igen (75s hver gang). Nu sættes den på backoff og springes over.
            try:
                agent._record_failure(f"timeout efter {call_cap}s")
            except Exception:
                pass
            _logging.warning(f"[dispatch] agent={agent.name} role={role} TIMEOUT efter {call_cap}s — cooler ned + failer over")
        except Exception as e:
            result = AgentResult(agent.name, role, "", False, str(e)[:200])
        finally:
            agent._in_flight -= 1
        # Lær af resultatet — gør routeren klogere for hver opgave (og deprioriterer
        # hængende/døde agenter automatisk næste gang).
        learning.record(role, agent.name, result.success, _time.time() - _t0)
        if result.success:
            _logging.info(f"[dispatch] selected_agent={agent.name} role={role} status=success tid={round(_time.time()-_t0,1)}s")
            if verify_result:
                from .verify import verify
                result = await verify(task, role, result, system)
            if (result.content or "").strip():
                cache.put(role, system, task, result.content, result.name)
            return result
        last_error = result.error or "ukendt fejl"
        _logging.info(f"[dispatch] agent={agent.name} role={role} status=fail error={last_error[:80]} — næste agent")
    return AgentResult("none", role, "", False, f"alle agenter fejlede ({role}): {last_error}")
