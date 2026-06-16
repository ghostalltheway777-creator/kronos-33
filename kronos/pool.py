import os
from .agent import Agent, OllamaAgent
from .cli_agent import CLAUDE_CODE, CODEX
from .browser import PLAYWRIGHT

# ── Provider base URLs (alle OpenAI-kompatible) ─────────────────────────────
NVIDIA      = "https://integrate.api.nvidia.com/v1"
GOOGLE      = "https://generativelanguage.googleapis.com/v1beta/openai/"
GROQ        = "https://api.groq.com/openai/v1"
MISTRAL     = "https://api.mistral.ai/v1"
OPENROUTER  = "https://openrouter.ai/api/v1"
GITHUB      = "https://models.inference.ai.azure.com"
COHERE      = "https://api.cohere.ai/compatibility/v1"
SAMBANOVA   = "https://api.sambanova.ai/v1"
# Cloudflare Workers AI — gratis dagligt forbrug, kører i Cloudflares sky
CLOUDFLARE_AI = f"https://api.cloudflare.com/client/v4/accounts/{os.environ.get('CLOUDFLARE_ACCOUNT_ID', '')}/ai/v1"

# ── TIER 1 — Premium/Tunge (kompleks arkitektur, svær logik) ────────────────
TIER1: list[Agent] = [
    Agent("kimi",           "moonshotai/kimi-k2.6",                     "long_context",   NVIDIA,     "NVIDIA_API_KEY"),
    Agent("llama-nemotron", "nvidia/llama-3.3-nemotron-super-49b-v1.5", "reasoning",      NVIDIA,     "NVIDIA_API_KEY"),
    Agent("gemini-pro",     "gemini-2.5-pro",                           "planning",       GOOGLE,     "GOOGLE_API_KEY",     daily_limit=100),
    Agent("o3",             "o3",                                       "reasoning",      GITHUB,     "GITHUB_TOKEN"),
    Agent("gpt-oss-120b",   "@cf/openai/gpt-oss-120b",                 "complex",        CLOUDFLARE_AI, "CLOUDFLARE_API_TOKEN", daily_limit=100),
    Agent("gpt-oss-nvidia", "openai/gpt-oss-120b",                     "complex",        NVIDIA,     "NVIDIA_API_KEY"),
    Agent("glm5",           "z-ai/glm-5.1",                             "architecture",   NVIDIA,     "NVIDIA_API_KEY"),
    # Nemotron 3 Super — NVIDIAs vilde 120B MoE (12B aktive), stærk reasoning.
    # Langsom på gratis-tier (~20-30s), derfor høj timeout. (Den endnu større
    # 550B Ultra timeout'er helt på gratis-tier, så den er bevidst IKKE med.)
    Agent("nemotron-super", "nvidia/nemotron-3-super-120b-a12b",        "reasoning",      NVIDIA,     "NVIDIA_API_KEY", timeout=180, max_tokens=4096),
    # Stor model-jagt 2026-06-15 — live-verificerede tunge nye modeller:
    Agent("gh-gpt4o",       "gpt-4o",                                   "architecture",   GITHUB,     "GITHUB_TOKEN"),
    Agent("gh-deepseek-r1", "DeepSeek-R1",                              "reasoning",      GITHUB,     "GITHUB_TOKEN"),
    Agent("nv-llama4-mav",  "meta/llama-4-maverick-17b-128e-instruct",  "complex",        NVIDIA,     "NVIDIA_API_KEY"),
    Agent("g-gptoss120",    "openai/gpt-oss-120b",                      "complex",        GROQ,       "GROQ_API_KEY",       daily_limit=1000, max_tokens=2048),
    # Model-jagt 2026-06-16 — live-verificerede:
    # 550B hybrid Mamba-Transformer (~55B aktive = ~10%) — hurtigere end ren-transformer på lang kontekst
    Agent("nemotron-ultra", "nvidia/nemotron-3-ultra-550b-a55b",        "reasoning",      NVIDIA,     "NVIDIA_API_KEY",     timeout=240, max_tokens=4096),
    Agent("qwen35-397b",    "qwen/qwen3.5-397b-a17b",                   "complex",        NVIDIA,     "NVIDIA_API_KEY",     timeout=180, max_tokens=4096),
    Agent("mistral-l3",     "mistralai/mistral-large-3-675b-instruct-2512", "architecture", NVIDIA,   "NVIDIA_API_KEY",     timeout=180, max_tokens=4096),
    Agent("minimax-m3",     "minimaxai/minimax-m3",                     "long_context",   NVIDIA,     "NVIDIA_API_KEY"),
]

# ── TIER 2 — Workhorse (implementering, review, refactoring) ────────────────
TIER2: list[Agent] = [
    Agent("mistral-large",  "mistral-large-latest",                     "general",        MISTRAL,    "MISTRAL_API_KEY"),
    Agent("hermes",         "nousresearch/hermes-3-llama-3.1-405b:free","tool_calling",   OPENROUTER, "OPENROUTER_API_KEY"),
    Agent("cohere",         "command-a-03-2025",                        "rag",            COHERE,     "COHERE_API_KEY",     daily_limit=1000),
    Agent("cf-qwen-coder",  "@cf/qwen/qwen2.5-coder-32b-instruct",     "implementation", CLOUDFLARE_AI, "CLOUDFLARE_API_TOKEN", daily_limit=100),
    Agent("devstral",       "devstral-small-latest",                    "implementation", MISTRAL,    "MISTRAL_API_KEY",    daily_limit=2000),
    Agent("cf-qwq",         "@cf/qwen/qwq-32b",                         "reasoning",      CLOUDFLARE_AI, "CLOUDFLARE_API_TOKEN", daily_limit=100),
    Agent("magistral",      "magistral-small-latest",                   "reasoning",      MISTRAL,    "MISTRAL_API_KEY",    daily_limit=1000),
    Agent("groq-qwen3",     "qwen/qwen3-32b",                           "reasoning",      GROQ,       "GROQ_API_KEY",       daily_limit=1000, max_tokens=2048),
    # groq/compound — agentisk model med INDBYGGET web-søgning + kode-eksekvering.
    # Unik blandt poolens agenter: den kan selv slå ting op og køre kode for at
    # svare, ikke kun generere tekst. Oplagt til research-rollen.
    Agent("groq-compound",  "groq/compound",                            "research",       GROQ,       "GROQ_API_KEY",       daily_limit=50),
    # Verificeret via live-ping 2026-06-15 (svarede, tilføjet for mere kapacitet):
    Agent("nv-llama70",     "meta/llama-3.3-70b-instruct",              "general",        NVIDIA,     "NVIDIA_API_KEY"),
    Agent("cf-mistral-sm",  "@cf/mistralai/mistral-small-3.1-24b-instruct", "implementation", CLOUDFLARE_AI, "CLOUDFLARE_API_TOKEN", daily_limit=100),
    Agent("mistral-nemo",   "open-mistral-nemo",                        "general",        MISTRAL,    "MISTRAL_API_KEY",    daily_limit=2000),
    # Model-jagt 2026-06-15 — live-verificerede ægte nye modeller:
    Agent("gh-4o-mini",     "gpt-4o-mini",                              "tool_calling",   GITHUB,     "GITHUB_TOKEN"),
    Agent("gh-llama33",     "Llama-3.3-70B-Instruct",                   "general",        GITHUB,     "GITHUB_TOKEN"),
    Agent("sn-llama33",     "Meta-Llama-3.3-70B-Instruct",              "reasoning",      SAMBANOVA,  "SAMBANOVA_API_KEY"),
    Agent("nv-llama31-70b", "meta/llama-3.1-70b-instruct",              "general",        NVIDIA,     "NVIDIA_API_KEY"),
    Agent("cf-llama31-70b", "@cf/meta/llama-3.1-70b-instruct",          "general",        CLOUDFLARE_AI, "CLOUDFLARE_API_TOKEN", daily_limit=100),
    Agent("g-qwen3-32b",    "qwen/qwen3-32b",                           "reasoning",      GROQ,       "GROQ_API_KEY",       daily_limit=1000, max_tokens=2048),
    Agent("nv-mixtral8x7",  "mistralai/mixtral-8x7b-instruct-v0.1",     "complex",        NVIDIA,     "NVIDIA_API_KEY"),
    Agent("ms-small",       "mistral-small-latest",                     "implementation", MISTRAL,    "MISTRAL_API_KEY",    daily_limit=2000),
    # Stor model-jagt 2026-06-15:
    Agent("cf-ds-r1-qwen",  "@cf/deepseek-ai/deepseek-r1-distill-qwen-32b", "reasoning",   CLOUDFLARE_AI, "CLOUDFLARE_API_TOKEN", daily_limit=100, max_tokens=2048),
    Agent("g-llama4-scout", "meta-llama/llama-4-scout-17b-16e-instruct","general",        GROQ,       "GROQ_API_KEY",       daily_limit=1000, max_tokens=2048),
    Agent("cf-llama4-scout","@cf/meta/llama-4-scout-17b-16e-instruct",  "general",        CLOUDFLARE_AI, "CLOUDFLARE_API_TOKEN", daily_limit=100, max_tokens=2048),
    Agent("gh-codestral",   "Codestral-2501",                           "implementation", GITHUB,     "GITHUB_TOKEN"),
    Agent("ms-medium",      "mistral-medium-latest",                    "complex",        MISTRAL,    "MISTRAL_API_KEY",    daily_limit=2000),
    Agent("ms-mixtral8x22", "open-mixtral-8x22b",                       "complex",        MISTRAL,    "MISTRAL_API_KEY",    daily_limit=2000),
    Agent("g-gptoss20",     "openai/gpt-oss-20b",                       "general",        GROQ,       "GROQ_API_KEY",       daily_limit=1000, max_tokens=2048),
    Agent("co-aya",         "c4ai-aya-expanse-32b",                     "general",        COHERE,     "COHERE_API_KEY",     daily_limit=1000, max_tokens=2048),
    Agent("co-command-r7",  "command-r7b-12-2024",                      "rag",            COHERE,     "COHERE_API_KEY",     daily_limit=1000, max_tokens=2048),
    # Model-jagt 2026-06-16 — live-verificerede:
    Agent("ds-v4-flash",    "deepseek-ai/deepseek-v4-flash",            "implementation", NVIDIA,     "NVIDIA_API_KEY"),
    Agent("mistral-med35",  "mistralai/mistral-medium-3.5-128b",        "general",        NVIDIA,     "NVIDIA_API_KEY"),
    Agent("minimax-m2",     "minimaxai/minimax-m2.7",                   "general",        NVIDIA,     "NVIDIA_API_KEY"),
    Agent("qwen3-next",     "qwen/qwen3-next-80b-a3b-instruct",         "reasoning",      NVIDIA,     "NVIDIA_API_KEY"),
    Agent("seed-36b",       "bytedance/seed-oss-36b-instruct",          "implementation", NVIDIA,     "NVIDIA_API_KEY"),
    Agent("ms-small4",      "mistralai/mistral-small-4-119b-2603",      "implementation", NVIDIA,     "NVIDIA_API_KEY"),
    Agent("nemotron-nano-r","nvidia/nemotron-3-nano-omni-30b-a3b-reasoning", "reasoning", NVIDIA,     "NVIDIA_API_KEY"),
]

# ── TIER 3 — Hurtig/Bulk (tests, boilerplate, hurtige svar) ─────────────────
TIER3: list[Agent] = [
    Agent("gemini-flash",   "gemini-2.5-flash",                        "fast",           GOOGLE,     "GOOGLE_API_KEY",     daily_limit=1500),
    Agent("groq-llama",     "llama-3.3-70b-versatile",                 "fast",           GROQ,       "GROQ_API_KEY",       daily_limit=1000),
    Agent("codestral",      "codestral-latest",                        "implementation", MISTRAL,    "MISTRAL_API_KEY",    daily_limit=2000),
    Agent("llama-free",     "meta-llama/llama-3.3-70b-instruct:free",  "bulk",           OPENROUTER, "OPENROUTER_API_KEY"),
    Agent("llama4-scout",   "meta-llama/llama-4-scout-17b-16e-instruct","fast",          GROQ,       "GROQ_API_KEY",       daily_limit=1000),
    Agent("cf-llama70",     "@cf/meta/llama-3.3-70b-instruct-fp8-fast","fast",           CLOUDFLARE_AI, "CLOUDFLARE_API_TOKEN", daily_limit=100),
    Agent("phi4",           "Phi-4",                                    "fast",           GITHUB,     "GITHUB_TOKEN"),
    OllamaAgent("qwen-local", "qwen2.5-coder:7b",                      "implementation"),  # lokal, hurtig (passer i GPU)
    OllamaAgent("qwen-local-32b", "qwen3:32b",                         "review",
                timeout=600, max_tokens=2048),  # lokal kvalitet — langsom på 8GB GPU, kun tålmodige opgaver
    OllamaAgent("qwen-jetson", "qwen2.5-coder:3b",                     "bulk",
                host="http://192.168.55.2:11434",
                timeout=300, max_tokens=2048),  # Jetson Orin via LAN — gratis 24/7, aflaster PC'en
    # Verificeret via live-ping 2026-06-15:
    Agent("ministral8b",    "ministral-8b-latest",                     "fast",           MISTRAL,    "MISTRAL_API_KEY",    daily_limit=2000),
    # Model-jagt 2026-06-15 — flere hurtige verificerede:
    Agent("nv-llama31-8b",  "meta/llama-3.1-8b-instruct",              "fast",           NVIDIA,     "NVIDIA_API_KEY"),
    Agent("g-llama31-8b",   "llama-3.1-8b-instant",                    "fast",           GROQ,       "GROQ_API_KEY",       daily_limit=1000, max_tokens=2048),
    Agent("ms-pixtral",     "pixtral-12b-latest",                      "general",        MISTRAL,    "MISTRAL_API_KEY",    daily_limit=2000),
    Agent("ms-7b",          "open-mistral-7b",                         "fast",           MISTRAL,    "MISTRAL_API_KEY",    daily_limit=2000),
    # Model-jagt 2026-06-16 — hurtige nye:
    Agent("step-flash35",   "stepfun-ai/step-3.5-flash",               "fast",           NVIDIA,     "NVIDIA_API_KEY"),
    Agent("step-flash37",   "stepfun-ai/step-3.7-flash",               "fast",           NVIDIA,     "NVIDIA_API_KEY"),
    Agent("ministral14b",   "mistralai/ministral-14b-instruct-2512",   "fast",           NVIDIA,     "NVIDIA_API_KEY"),
    Agent("nemotron-nano",  "nvidia/nemotron-3-nano-30b-a3b",          "bulk",           NVIDIA,     "NVIDIA_API_KEY"),
]

# ── Alle API-agenter ─────────────────────────────────────────────────────────
AGENTS: list[Agent] = TIER1 + TIER2 + TIER3

# ── CLI-agenter (Claude Code + Codex kører lokalt) ──────────────────────────
# Begge har daily_limit + max_concurrent + enabled-toggle (kan slås til/fra i UI).
# CODEX startes slået FRA som standard — slå til i UI når du har tokens til overs.
CODEX.enabled = False
CLI_AGENTS = [CLAUDE_CODE, CODEX]

# ── Browser-agent (Playwright — gratis, ingen API-nøgle) ─────────────────────
BROWSER_AGENTS = [PLAYWRIGHT]


def get_agent(name: str) -> Agent | None:
    return next((a for a in AGENTS if a.name == name), None)

def available_agents() -> list[Agent]:
    return [a for a in AGENTS if a.available]

def all_agents() -> list:
    cli  = [a for a in CLI_AGENTS if a.available]
    web  = [a for a in BROWSER_AGENTS if a.available]
    return available_agents() + cli + web

def tier(n: int) -> list[Agent]:
    return [TIER1, TIER2, TIER3][n - 1]
