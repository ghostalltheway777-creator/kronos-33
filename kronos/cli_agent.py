"""
CLI-baserede agenter — Claude Code og Codex kører som subprocesses.
De er de tungeste agenter og bruges til komplekse arkitektur/kode-opgaver.
"""
import asyncio
import os
from .agent import AgentResult

CLAUDE_BIN  = r"C:\Users\ghost\.local\bin\claude.exe"
CODEX_BIN   = r"C:\Users\ghost\AppData\Local\OpenAI\Codex\bin\f1c7ee7a13db5fed\codex.exe"


class CliAgent:
    def __init__(self, name: str, bin_path: str, role: str, flag: str = "-p",
                 model: str = "", fallback_model: str = "", use_stdin: bool = False,
                 daily_limit: int | None = None, max_concurrent: int = 2):
        self.name     = name
        self.role     = role
        self._bin     = bin_path
        self._flag    = flag   # -p = print/non-interactive
        self._model   = model
        self._fallback = fallback_model
        self._use_stdin = use_stdin  # undgår Windows' ~32K argv-grænse på lange prompts
        self._bin_exists = os.path.exists(bin_path)
        self.daily_limit = daily_limit
        self.max_concurrent = max_concurrent
        self._in_flight = 0        # aktive subprocesses lige nu
        self._requests_today = 0
        self._count_date = ""
        self.enabled = True        # kan slås fra i UI uden genstart
        self.cost = 2  # abonnements-kvote — gem til de tunge opgaver

    def _reset_if_new_day(self):
        today = __import__("time").strftime("%Y-%m-%d")
        if today != self._count_date:
            self._count_date = today
            self._requests_today = 0

    @property
    def available(self) -> bool:
        if not self._bin_exists or not self.enabled:
            return False
        if self._in_flight >= self.max_concurrent:
            return False  # optaget — giv opgaven til Kimi/DeepSeek i stedet
        if self.daily_limit is not None:
            self._reset_if_new_day()
            return self._requests_today < self.daily_limit
        return True

    def _pick_model(self, prompt: str) -> str:
        """3-tier model-valg — sparer kvote ved at matche model til opgavens vægt.

        Opus 4.8  → tunge/lange opgaver (arkitektur, refactor, security, >6000 tegn)
        Sonnet 4.6 → standard kode-opgaver
        Haiku 4.5  → korte/simple ting (review, forklaring, tjek, <1500 tegn)
        """
        p = prompt.lower()
        opus_kw = (
            "arkitektur", "architecture", "refactor", "redesign",
            "sikkerhed", "security", "algoritme", "algorithm",
            "debug", "kompleks", "complex", "multi-file", "multi-filer",
            "system design", "database schema",
        )
        haiku_kw = (
            "forklar", "explain", "hvad er", "what is",
            "review", "opsummer", "summarize",
            "liste", "list", "tjek", "check", "simple", "simpel",
        )
        if len(prompt) > 6000 or any(k in p for k in opus_kw):
            return "claude-opus-4-8"
        if len(prompt) < 1500 and any(k in p for k in haiku_kw):
            return "claude-haiku-4-5"
        return "claude-sonnet-4-6"

    async def run(self, task: str, system: str = "", on_token=None) -> AgentResult:
        # CLI-agenter leverer hele svaret på én gang — on_token kaldes til sidst
        if not self.available:
            return AgentResult(self.name, self.role, "", False, f"{self._bin} ikke fundet")
        prompt = f"{system}\n\n{task}" if system else task
        args = [self._flag]
        model = self._pick_model(prompt) if self._model == "auto" else self._model
        if model:
            args += ["--model", model]
        if self._fallback:
            args += ["--fallback-model", self._fallback]
        stdin_data = None
        if self._use_stdin:
            stdin_data = prompt.encode("utf-8")
        else:
            args.append(prompt)
        self._in_flight += 1
        try:
            proc = await asyncio.create_subprocess_exec(
                self._bin, *args,
                stdin=asyncio.subprocess.PIPE if stdin_data else None,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(input=stdin_data), timeout=300)
            output = stdout.decode("utf-8", errors="ignore").strip()
            if proc.returncode != 0 or not output:
                err = stderr.decode("utf-8", errors="ignore").strip()
                return AgentResult(self.name, self.role, "", False, err or "ingen output")
            if self.daily_limit is not None:
                self._requests_today += 1
            if on_token:
                await on_token(output)
            return AgentResult(self.name, self.role, output, True)
        except asyncio.TimeoutError:
            return AgentResult(self.name, self.role, "", False, "timeout efter 300s")
        except Exception as e:
            return AgentResult(self.name, self.role, "", False, str(e))
        finally:
            self._in_flight -= 1


CLAUDE_CODE = CliAgent("claude-code", CLAUDE_BIN,  "architecture",
                       model="auto", fallback_model="claude-sonnet-4-6",
                       use_stdin=True, daily_limit=15)
CODEX       = CliAgent("codex",       CODEX_BIN,   "implementation")
