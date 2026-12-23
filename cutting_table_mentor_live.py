"""Vágóasztal mentor — élő MI-kapcsolat illesztője (M4).

A motor (``ask_mentor``) egy ``generate_fn``-t hív; élő módban ez az
illesztő az, amely az alkalmazás meglévő ``generate_text`` függvényét
csomagolja. A meglévő MI-funkciókat nem érinti: csak a ``generate_text``
új, alapértelmezésben hatástalan paramétereit használja.

Mit tesz hozzá az illesztő:

* modell (D8): az üzemeltető által beállított modell érvényes
  (``model_override``), nem a fül szerinti vagy a saját kulcsos választás;
* gondolkodási keret: a modul ``thinking_budget`` értékéből a modellnek
  megfelelő ``thinkingConfig`` (2.5: ``thinkingBudget``, 3: ``thinkingLevel``);
* automatikus újrapróbálás tiltása (``allow_retries=False``), gyorsítótár
  nélkül (``use_cache=False``), rövidebb időkorláttal;
* tokenmérés: a ``usageMetadata`` számai hívásonként ``MentorUsage``
  rekordba kerülnek. Szöveg (prompt, válasz) nem kerül bele.

A technikai kimenetelt a ``generate_text`` gépi kódjából (``usage_sink``
``status``) állapítja meg, nem a felhasználói hibaszövegből, és
``MentorCallError``-ral adja tovább a motornak.
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass
from typing import Any, Callable, Mapping, MutableMapping

from cutting_table_mentor_config import MentorConfig, describe_thinking, sends_temperature, thinking_config_for
from cutting_table_mentor_engine import (
    OUTCOME_BUSY,
    OUTCOME_NO_KEY,
    OUTCOME_PROVIDER,
    OUTCOME_TIMEOUT,
    OUTCOME_TRUNCATED,
    OUTCOME_WAIT,
    MentorCallError,
)

USAGE_LOG_KEY = "ct_mentor_usage"  # ct_ előtag: projektváltáskor törlődik
MAX_USAGE_RECORDS = 50

STATUS_OK = "ok"
# generate_text usage_sink státusz → motor-kimenetel
STATUS_TO_OUTCOME: dict[str, str] = {
    "incomplete": OUTCOME_TRUNCATED,
    "truncated": OUTCOME_TRUNCATED,
    "timeout": OUTCOME_TIMEOUT,
    "cooldown": OUTCOME_WAIT,
    "rate_limited": OUTCOME_BUSY,
    "server_error": OUTCOME_BUSY,
    "missing_key": OUTCOME_NO_KEY,
}

# Ezeket a paramétereket az illesztő maga állítja; a motor felől érkező
# értékük nem írhatja felül.
_FORCED_KEYS = (
    "model_override",
    "thinking_config",
    "allow_retries",
    "use_cache",
    "usage_sink",
    "timeout_s",
    "omit_temperature",
)


@dataclass(frozen=True)
class MentorUsage:
    """Egy mentorhívás mérése: csak számok és azonosítók, szöveg nélkül."""

    model: str
    status: str
    thinking: str
    attempts: int = 0
    latency_ms: int = 0
    http_status: int = 0
    finish_reason: str = ""
    prompt_tokens: int = 0
    output_tokens: int = 0
    thoughts_tokens: int = 0
    total_tokens: int = 0
    cached_tokens: int = 0
    model_version: str = ""
    at: float = 0.0

    @property
    def billed_output_tokens(self) -> int:
        """A kimenetként számlázott tokenek: válasz + gondolkodás."""
        return self.output_tokens + self.thoughts_tokens

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    def log_line(self) -> str:
        return (
            f"[MENTOR USAGE] model={self.model} status={self.status} thinking={self.thinking!r} "
            f"attempts={self.attempts} in={self.prompt_tokens} out={self.output_tokens} "
            f"thoughts={self.thoughts_tokens} total={self.total_tokens} cached={self.cached_tokens} "
            f"finish={self.finish_reason or '-'} ms={self.latency_ms}"
        )


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def usage_from_sink(sink: Mapping[str, Any], *, model: str, thinking: str) -> MentorUsage:
    usage = sink.get("usage") if isinstance(sink.get("usage"), Mapping) else {}
    return MentorUsage(
        model=str(sink.get("model") or model),
        status=str(sink.get("status") or "unknown"),
        thinking=thinking,
        attempts=_int(sink.get("attempts")),
        latency_ms=_int(sink.get("latency_ms")),
        http_status=_int(sink.get("http_status")),
        finish_reason=str(sink.get("finish_reason") or ""),
        prompt_tokens=_int(usage.get("promptTokenCount")),
        output_tokens=_int(usage.get("candidatesTokenCount")),
        thoughts_tokens=_int(usage.get("thoughtsTokenCount")),
        total_tokens=_int(usage.get("totalTokenCount")),
        cached_tokens=_int(usage.get("cachedContentTokenCount")),
        model_version=str(sink.get("model_version") or ""),
        at=time.time(),
    )


def record_usage(state: MutableMapping[str, Any], usage: MentorUsage) -> None:
    """A munkamenet mérési naplója (legfeljebb ``MAX_USAGE_RECORDS``)."""
    log = state.get(USAGE_LOG_KEY)
    log = list(log) if isinstance(log, list) else []
    log.append(usage.as_dict())
    state[USAGE_LOG_KEY] = log[-MAX_USAGE_RECORDS:]


class LiveMentorCaller:
    """``generate_fn`` a motornak, az alkalmazás ``generate_text``-je fölött.

    Egy példány egy „Kérdezem”-hez tartozik; a hívás után a ``last_usage``
    tartalmazza a mérést (akkor is, ha a hívás technikai hibával zárult).
    """

    def __init__(
        self,
        generate_text_fn: Callable[..., Any],
        config: MentorConfig,
        *,
        reserve: Callable[[], str | None] | None = None,
        log: Callable[[str], None] | None = print,
    ) -> None:
        """``reserve``: a napi keret foglalása közvetlenül a hívás előtt; kimenetel-kódot ad, ha nem indulhat."""
        self._generate = generate_text_fn
        self._config = config
        self._reserve = reserve
        self._log = log
        self.last_usage: MentorUsage | None = None
        self.calls = 0

    def thinking_config(self, budget: int) -> dict[str, Any] | None:
        return thinking_config_for(self._config.model, budget)

    def __call__(self, prompt: str, *, thinking_budget: int | None = None, **kwargs: Any) -> str:
        if not self._config.model_known:
            # Ismeretlen modellhez nincs megbízható gondolkodási profil: nem hívunk.
            raise MentorCallError(OUTCOME_PROVIDER)
        thinking = self.thinking_config(thinking_budget) if thinking_budget is not None else None
        sink: dict[str, Any] = {}
        call_kwargs = {k: v for k, v in kwargs.items() if k not in _FORCED_KEYS}
        if not sends_temperature(self._config.model):
            # A modell dokumentáltan figyelmen kívül hagyja: ki sem küldjük.
            call_kwargs.pop("temperature", None)
            call_kwargs["omit_temperature"] = True
        call_kwargs.update(
            model_override=self._config.model,
            thinking_config=thinking,
            allow_retries=False,
            use_cache=False,
            usage_sink=sink,
            timeout_s=self._config.timeout_s,
        )
        if self._reserve is not None:
            denied = self._reserve()
            if denied:
                raise MentorCallError(denied)
        self.calls += 1
        try:
            raw = self._generate(prompt, **call_kwargs)
        finally:
            self.last_usage = usage_from_sink(sink, model=self._config.model, thinking=describe_thinking(thinking))
            if self._log is not None:
                try:
                    self._log(self.last_usage.log_line())
                except Exception:  # noqa: BLE001 - a naplózás nem akaszthatja meg a választ
                    pass
        status = self.last_usage.status
        if status in (STATUS_OK, "cache_hit"):
            return raw
        raise MentorCallError(STATUS_TO_OUTCOME.get(status, OUTCOME_PROVIDER))


__all__ = [
    "LiveMentorCaller",
    "MAX_USAGE_RECORDS",
    "MentorUsage",
    "STATUS_TO_OUTCOME",
    "USAGE_LOG_KEY",
    "record_usage",
    "usage_from_sink",
]
