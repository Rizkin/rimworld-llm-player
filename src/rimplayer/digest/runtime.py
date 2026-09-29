"""Loop-facing facade for the Phase 4 read-only context (StrategicDigest + SceneGraph).

Consumes cached ColonyState plus in-memory monitoring/commitment state and ledger action rows.
Never calls RIMAPI and never produces ActionIntents. Built only while a Phase 4 flag is ON.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from rimplayer.council.models import CouncilCommitmentContext
from rimplayer.digest.builder import build_strategic_digest
from rimplayer.digest.live import digest_inputs_from_state, metric_sample_from_state
from rimplayer.digest.models import (
    EXECUTION_WINDOW_TICKS,
    TREND_MIN_SPAN_TICKS,
    TREND_WINDOW_TICKS,
    ActionFact,
    MetricSample,
    StrategicDigest,
)
from rimplayer.logging import get_logger
from rimplayer.scene.graph import SceneGraph, build_scene_graph

if TYPE_CHECKING:
    from rimplayer.state import ColonyState

log = get_logger(__name__)

ContextFactory = Callable[[list[str]], CouncilCommitmentContext | None]
HISTORY_MAX = TREND_WINDOW_TICKS // TREND_MIN_SPAN_TICKS + 2
ACTION_ROWS = 200


class Phase4ContextRuntime:
    def __init__(
        self,
        *,
        digest_enabled: bool,
        scene_enabled: bool,
        ledger: Any | None = None,
        monitoring: Any | None = None,
        commitments: Any | None = None,
    ) -> None:
        self.digest_enabled = digest_enabled
        self.scene_enabled = scene_enabled
        self.ledger = ledger
        self.monitoring = monitoring
        self.commitments = commitments
        self.history: deque[MetricSample] = deque(maxlen=HISTORY_MAX)
        self.errors = 0
        self.last_digest: StrategicDigest | None = None
        self.last_scene: SceneGraph | None = None
        self._digest_key: tuple[int, str] | None = None
        self._scene_tick: int | None = None

    @property
    def enabled(self) -> bool:
        return self.digest_enabled or self.scene_enabled

    def on_tick(self, state: ColonyState) -> None:
        if not self.digest_enabled:
            return
        tick = int(state.game_tick)
        if tick <= 0:
            return
        if self.history and tick - self.history[-1].tick < TREND_MIN_SPAN_TICKS:
            return
        try:
            self.history.append(metric_sample_from_state(state))
        except Exception:
            self.errors += 1
            log.warning("digest history sample failed", exc_info=True)

    def _actions(self, timeline: str, tick: int) -> list[ActionFact]:
        if self.ledger is None or not timeline:
            return []
        rows = self.ledger.recent_actions(timeline, limit=ACTION_ROWS)
        facts: list[ActionFact] = []
        for row in rows:
            at = row.get("game_tick")
            if not isinstance(at, int) or at < tick - EXECUTION_WINDOW_TICKS or at > tick:
                continue
            facts.append(
                ActionFact(
                    tick=at,
                    source=str(row.get("source") or ""),
                    kind=str(row.get("kind") or ""),
                    result=str(row.get("result") or ""),
                    outcome_class=row.get("outcome_class"),
                )
            )
        return facts

    def digest(self, state: ColonyState, timeline: str) -> StrategicDigest | None:
        if not self.digest_enabled:
            return None
        key = (int(state.game_tick), timeline)
        if self._digest_key == key and self.last_digest is not None:
            return self.last_digest
        try:
            scheduler = getattr(self.monitoring, "scheduler", None)
            evaluations = list(getattr(scheduler, "latest", {}).values()) if scheduler is not None else []
            ledger = getattr(self.commitments, "ledger", None)
            commitments = list(ledger.all()) if ledger is not None else []
            inputs = digest_inputs_from_state(
                state,
                monitoring=evaluations,
                commitments=commitments,
                history=[s for s in self.history if s.tick <= key[0]],
                actions=self._actions(timeline, key[0]),
            )
            self.last_digest = build_strategic_digest(inputs)
            self._digest_key = key
            return self.last_digest
        except Exception:
            self.errors += 1
            log.warning("strategic digest build failed; context omitted", exc_info=True)
            return None

    def scene(self, state: ColonyState) -> SceneGraph | None:
        if not self.scene_enabled:
            return None
        tick = int(state.game_tick)
        if self._scene_tick == tick and self.last_scene is not None:
            return self.last_scene
        try:
            self.last_scene = build_scene_graph(state)
            self._scene_tick = tick
            return self.last_scene
        except Exception:
            self.errors += 1
            log.warning("scene graph build failed; context omitted", exc_info=True)
            return None

    def council_factory(self, inner: ContextFactory | None, state: ColonyState, timeline: str) -> ContextFactory:
        def build(guardians: list[str]) -> CouncilCommitmentContext | None:
            base = inner(guardians) if inner is not None else None
            update: dict[str, Any] = {}
            digest = self.digest(state, timeline)
            if digest is not None:
                update["strategic_digest"] = digest.packet_dict()
            scene = self.scene(state)
            if scene is not None:
                update["scene_relations"] = scene.relation_lines()
            if not update:
                return base
            log.info(
                "phase4 council context digest_bytes=%s scene_lines=%s",
                None if digest is None else digest.packet_bytes(),
                None if scene is None else len(update["scene_relations"]),
            )
            if base is None:
                return CouncilCommitmentContext(**update)
            return base.model_copy(update=update)

        return build

    def needle_lines(self, state: ColonyState, timeline: str) -> tuple[list[str], list[str]]:
        digest = self.digest(state, timeline)
        scene = self.scene(state)
        return (
            [] if digest is None else digest.needle_lines(),
            [] if scene is None else scene.relation_lines(),
        )
