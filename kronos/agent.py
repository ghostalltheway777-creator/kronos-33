import os
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Optional, Callable, Awaitable
from openai import AsyncOpenAI

# Async callback der modtager tekst-bidder efterhånden som agenten skriver
TokenCallback = Optional[Callable[[str], Awaitable[None]]]


@dataclass
class AgentResult:
    name: str
    role: str
    content: str
    success: bool
    error: Optional[str] = None


class Agent:
    def __init__(
        self,
        name: str,
        model: str,
        role: str,
        base_url: str,
        api_key_env: str,
        daily_limit: Optional[int] = None,
        max_tokens: int = 8192,
        timeout: int = 120,
    ):
        self.name = name
        self.model = model
        self.role = role
        self.daily_limit = daily_limit
        self.max_tokens = max_tokens
        self.timeout = timeout
        self._requests_today = 0
        self._count_date = time.strftime("%Y-%m-%d")
        # Pris-niveau til cost-aware routing:
        # 0 = lokal (helt gratis), 1 = rundhåndet gratis cloud, 2 = knap daglig kvote
        self.cost = 2 if daily_limit else 1
        # ── Sundhed / circuit-breaker ────────────────────────────────────────
        # _dead: permanent for sessionen (dødt model-ID, 404, ugyldig model) —
        #        prøves aldrig igen før KRONOS genstartes.
        # _disabled_until: midlertidig backoff ved transiente fejl (rate-limit,
        #        timeout, forbindelse). Agenten springes over indtil tidspunktet.
        # Disse holder planlæggeren og routeren fra at spilde tid på agenter der
        # alligevel fejler — den primære grund til at planlægning føltes som "en krig".
        self._dead = False
        self._dead_reason = ""
        self._disabled_until = 0.0
        self._consecutive_fails = 0
        self._latency_ema: float | None = None  # glidende gennemsnit (sek)
        self._total_calls = 0
        self._total_ok = 0
        self.api_key_env = api_key_env
        self._api_key = os.environ.get(api_key_env, "")
        self._base_url = base_url
        # LAZY klient: at oprette en AsyncOpenAI-klient tager ~0.85s (SSL-kontekst
        # m.m.); med 37 agenter er det 30+s ved import — det fik desktop.py's
        # server til at starte for sent og _wait til at time ud. Klienten oprettes
        # derfor først når agenten faktisk bruges, og caches.
        # max_retries=0: en fejlende agent returnerer MED DET SAMME, så routeren
        # falder videre og circuit-breakeren lukker den døde — ingen 29s backoff.
        self.__client = None

    @property
    def _client(self) -> AsyncOpenAI:
        if self.__client is None:
            self.__client = AsyncOpenAI(
                base_url=self._base_url,
                api_key=self._api_key or "missing",
                timeout=self.timeout,
                max_retries=0,
            )
        return self.__client

    @_client.setter
    def _client(self, value):
        self.__client = value

    @property
    def available(self) -> bool:
        if self._dead:
            return False
        if self._disabled_until and time.time() < self._disabled_until:
            return False
        return self.api_key_configured and not self.limit_reached

    # ── Circuit-breaker: klassificér fejl og luk agenten ved behov ───────────
    # Permanente fejl (dødt model-ID, opbrugt kvote/billing osv.) → død for
    # sessionen. Transiente fejl (rate-limit per minut, timeout) → eksponentiel
    # backoff så vi ikke hamrer en agent der bare er overbelastet lige nu.
    _PERMANENT_MARKERS = (
        "not found", "404", "does not exist", "invalid model", "model_not_found",
        "decommissioned", "no longer supported", "unknown model", "model not found",
        # Billing/kvote-udtømt: ingen retry hjælper — kræver ekstern handling
        # (genopfyld AI Studio, tilføj betalingskort osv.). Markér permanent
        # for sessionen så routeren straks falder over til næste agent.
        "resource_exhausted", "prepayment", "insufficient_quota",
        "exceeded your current quota", "billing",
    )

    def _record_success(self, latency: float):
        self._consecutive_fails = 0
        self._disabled_until = 0.0
        self._total_calls += 1
        self._total_ok += 1
        self._latency_ema = latency if self._latency_ema is None else (
            0.7 * self._latency_ema + 0.3 * latency
        )

    def _record_failure(self, error: str):
        self._total_calls += 1
        self._consecutive_fails += 1
        low = (error or "").lower()
        if any(m in low for m in self._PERMANENT_MARKERS):
            self._dead = True
            self._dead_reason = error[:200]
            return
        # Transient: backoff 30s, 60s, 120s, 240s … cap 300s
        backoff = min(30 * (2 ** (self._consecutive_fails - 1)), 300)
        self._disabled_until = time.time() + backoff

    @property
    def reliability(self) -> float:
        return self._total_ok / self._total_calls if self._total_calls else 1.0

    @property
    def api_key_configured(self) -> bool:
        return bool(self._api_key and self._api_key.strip() and self._api_key != "missing")

    def _reset_if_new_day(self):
        today = time.strftime("%Y-%m-%d")
        if today != self._count_date:
            self._count_date = today
            self._requests_today = 0

    @property
    def limit_reached(self) -> bool:
        self._reset_if_new_day()
        return self.daily_limit is not None and self._requests_today >= self.daily_limit

    @property
    def availability_reason(self) -> str:
        if not self.api_key_configured:
            return f"missing {self.api_key_env}"
        if self.limit_reached:
            return "daily limit reached"
        return "ready"

    async def run(self, task: str, system: str = "", on_token: TokenCallback = None) -> AgentResult:
        if not self.available:
            return AgentResult(self.name, self.role, "", False, self.availability_reason)
        return await self._chat(task, system, on_token)

    async def _create(self, params: dict):
        try:
            return await self._client.chat.completions.create(**params)
        except Exception as e:
            # Reasoning-modeller (o3 m.fl.) afviser temperature/max_tokens
            msg = str(e).lower()
            if "temperature" in msg or "max_tokens" in msg or "max_completion_tokens" in msg:
                params.pop("temperature", None)
                params.pop("max_tokens", None)
                params["max_completion_tokens"] = self.max_tokens
                return await self._client.chat.completions.create(**params)
            raise

    async def _chat(self, task: str, system: str = "", on_token: TokenCallback = None) -> AgentResult:

        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": task})

        params = {
            "model": self.model,
            "messages": messages,
            "max_tokens": self.max_tokens,
            "temperature": 0.1,
        }
        _t0 = time.time()
        try:
            content: str
            if on_token:
                # Streaming: send tekst til UI'et mens agenten skriver
                try:
                    stream = await self._create({**params, "stream": True})
                    parts: list[str] = []
                    async for chunk in stream:
                        delta = ""
                        try:
                            delta = chunk.choices[0].delta.content or ""
                        except (IndexError, AttributeError):
                            pass
                        if delta:
                            parts.append(delta)
                            await on_token(delta)
                    content = "".join(parts)
                except Exception as stream_err:
                    # Enkelte providers/modeller understøtter ikke streaming
                    if "stream" not in str(stream_err).lower():
                        raise
                    resp = await self._create(params)
                    # content kan være None fra nogle providers — normalisér til ""
                    # ved kilden, så .strip() aldrig crasher nedstrøms (router/consensus/debate)
                    content = resp.choices[0].message.content or ""
                    await on_token(content)
            else:
                resp = await self._create(params)
                content = resp.choices[0].message.content or ""
            self._requests_today += 1
            self._record_success(time.time() - _t0)
            return AgentResult(
                name=self.name,
                role=self.role,
                content=content,
                success=True,
            )
        except Exception as e:
            self._record_failure(str(e))
            return AgentResult(
                name=self.name, role=self.role, content="", success=False, error=str(e)
            )


    @asynccontextmanager
    async def in_flight(self):
        """Tæl samtidigt arbejde op/ned omkring et run-kald — bruges af BÅDE
        route() og heavy-mode-stierne (consensus/debate), så load-balancing
        (som sorterer på _in_flight) ser alt parallelt arbejde, ikke kun route()'s."""
        self._in_flight = getattr(self, "_in_flight", 0) + 1
        try:
            yield
        finally:
            self._in_flight -= 1


class OllamaAgent(Agent):
    """Lokal model via Ollama — gratis, privat, offline. Ingen API-nøgle.
    host kan pege på en anden maskine på netværket (f.eks. Jetson'en)."""

    def __init__(self, name: str, model: str, role: str,
                 host: str = "http://localhost:11434", **kwargs):
        super().__init__(name, model, role,
                         f"{host}/v1", "PATH", **kwargs)
        self._api_key = "ollama"
        self.cost = 0  # lokal — helt gratis, foretrækkes af cost-aware routing
        # Klienten oprettes lazy af base-klassens _client-property ud fra
        # _base_url (= host/v1) og _api_key (= "ollama").

    @property
    def api_key_configured(self) -> bool:
        return True  # lokal server — ingen nøgle nødvendig

    @property
    def availability_reason(self) -> str:
        return "ready (lokal)" if self.available else "Ollama kører ikke"

    async def run(self, task: str, system: str = "", on_token: TokenCallback = None) -> AgentResult:
        result = await self._chat(task, system, on_token)
        if not result.success and "Connection" in (result.error or ""):
            result.error = "Ollama-serveren kører ikke (start Ollama-appen)"
        return result
