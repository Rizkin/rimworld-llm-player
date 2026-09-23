from __future__ import annotations

from typing import Any

from rimplayer.intents import ActionIntent, intent
from rimplayer.map_analyst import MapAnalyst
from rimplayer.models import ActionClass, ActionResult, CombatPhase, Priority
from rimplayer.playbooks.crashlanded import nearest_weapon_id
from rimplayer.state import ColonyState, lethal_needs_ids, pawn_draft_flag

# Live-accepted draft results update the overlay. ALREADY_SATISFIED is arbiter short-circuit:
# the pawn may already have been undrafted by medical/reflexes, so it must not re-stick overlay.
_ACCEPTED_DRAFT = {
    ActionResult.SUCCESS,
    ActionResult.ACCEPTED_PENDING,
    ActionResult.PARTIAL_ACCEPTANCE,
}

_ACTIVE_PHASES = {CombatPhase.DRAFT, CombatPhase.RALLY, CombatPhase.ENGAGE}
_CALM_PHASES = {CombatPhase.THREAT_CLEAR, CombatPhase.RECOVERY, CombatPhase.NO_THREAT}

# One in-game hour drafted with nobody taking a hit: the threat is not engaging us. Stand down.
MAX_DRAFT_WITHOUT_CONTACT_TICKS = 2500
# After a forced stand-down, a count-only or alert-only signal may not re-draft for this long.
# Fresh wounds always override the cooldown.
STANDDOWN_COOLDOWN_TICKS = 5000


class CombatDirector:
    def __init__(self, analyst: MapAnalyst) -> None:
        self.analyst = analyst
        self.phase = CombatPhase.NO_THREAT
        self.wave = 0
        self.stand_downs = 0
        self._clear_observations = 0
        self._known_drafted: dict[int, bool] = {}
        self._engaged_since: int | None = None
        self._last_contact_tick: int | None = None
        self._prev_fresh_wounds = 0
        self._standdown_until = 0
        # After map cleanup, sticky letters / pre-clear wounds must not re-engage until
        # arm_next_wave() (wave-2 gate). Distinct from the short count/alert cooldown.
        self._suppress_sticky_threat = False
        self._wounds_at_clear = 0
        self._rally_cell: dict[str, int] | None = None
        self.last_threat_reason = ""

    def reset(self) -> None:
        self.phase = CombatPhase.NO_THREAT
        self.wave = 0
        self.stand_downs = 0
        self._clear_observations = 0
        self._known_drafted.clear()
        self._engaged_since = None
        self._last_contact_tick = None
        self._prev_fresh_wounds = 0
        self._standdown_until = 0
        self._suppress_sticky_threat = False
        self._wounds_at_clear = 0
        self._rally_cell = None
        self.last_threat_reason = ""

    def note_draft(self, pawn_id: int, drafted: bool) -> None:
        if pawn_id:
            self._known_drafted[pawn_id] = drafted

    def note_draft_result(self, item: ActionIntent, result: ActionResult) -> None:
        """Any source's accepted set_draft (combat, stand-down reflex, medical) updates the picture."""
        if item.kind != "set_draft" or result not in _ACCEPTED_DRAFT:
            return
        raw_body = item.args.get("body")
        body = raw_body if isinstance(raw_body, dict) else {}
        pawn_id = int(body.get("pawn_id") or 0)
        if pawn_id:
            self.note_draft(pawn_id, bool(body.get("is_drafted")))

    def note_hostiles_cleared(self, tick: int) -> None:
        """Map cleanup removed hostiles: stand down even if a threat letter still lingers."""
        self.stand_downs += 1
        self._standdown_until = max(self._standdown_until, int(tick) + STANDDOWN_COOLDOWN_TICKS)
        self._suppress_sticky_threat = True
        self._wounds_at_clear = self._prev_fresh_wounds
        self._last_contact_tick = None
        self._engaged_since = None
        self._clear_observations = 0
        self.last_threat_reason = "hostiles_cleared"
        if self.phase not in _CALM_PHASES:
            self.phase = CombatPhase.THREAT_CLEAR

    def arm_next_wave(self) -> None:
        """After a completed stand-down, allow alert-only detection of the next manhunter wave."""
        self._standdown_until = 0
        self._suppress_sticky_threat = False
        self._wounds_at_clear = 0
        self._last_contact_tick = None
        self._engaged_since = None
        self._clear_observations = 0
        self._rally_cell = None
        if self.phase not in _CALM_PHASES:
            self.phase = CombatPhase.NO_THREAT

    def sticky_threat_suppressed(self) -> bool:
        """True after note_hostiles_cleared until arm_next_wave (sticky letters/wounds ignored)."""
        return self._suppress_sticky_threat

    def drafted_flags(self) -> dict[int, bool]:
        return dict(self._known_drafted)

    def is_drafted(self, pawn: dict[str, Any]) -> bool:
        pawn_id = int(pawn.get("id") or pawn.get("pawn_id") or 0)
        if pawn_id and pawn_id in self._known_drafted:
            return self._known_drafted[pawn_id]
        flag = pawn_draft_flag(pawn)
        return bool(flag)

    def fighters(self, state: ColonyState) -> list[dict[str, Any]]:
        """Combat-capable pawns. Starving/exhausted/untreated pawns fight only while under attack."""
        excused = set() if state.derived.under_attack else lethal_needs_ids(state)
        return [
            pawn
            for pawn in state.living()
            if "Violence" not in set(pawn.get("incapabilities") or [])
            and pawn.get("downed") is not True
            and not (pawn.get("critically_ill") and state.derived.living_colonists > 1)
            and int(pawn.get("id") or pawn.get("pawn_id") or 0) not in excused
        ]

    def threat(self, state: ColonyState) -> tuple[bool, str]:
        """Sensor fusion: fresh wounds beat everything; counts/alerts respect the stand-down cooldown."""
        derived = state.derived
        if derived.under_attack:
            # After clear-manhunters: factionless manhunters often leave enemies_count=0.
            # Pre-clear bite rows and observer wound-count jitter must not re-open RALLY
            # (wave2 recovery_bound_hit: goto while animals are gone). A real new animal
            # contact shows hostile_count>0 (below) or arrives after arm_next_wave().
            if self._suppress_sticky_threat and derived.hostile_count <= 0:
                pass
            elif self._suppress_sticky_threat and derived.fresh_wounds <= self._wounds_at_clear:
                pass
            else:
                return True, "wounds"
        if derived.hostile_count > 0:
            if state.game_tick < self._standdown_until:
                return False, "cooldown"
            return True, "enemies"
        if derived.threat_alerts > 0:
            if state.game_tick < self._standdown_until:
                return False, "cooldown"
            # Lingering manhunter/raid letters after animals are gone must not re-engage.
            # Initial detect: standdown_until == 0 and latch clear. Post-clear: latch until
            # arm_next_wave() (SHORT cooldown alone is not enough — letters outlive it).
            if self._suppress_sticky_threat:
                return False, "cleared_alert"
            return True, "alert"
        return False, ""

    def plan(self, state: ColonyState) -> list[ActionIntent]:
        tick = state.game_tick
        for pawn in state.living():
            pawn_id = int(pawn.get("id") or pawn.get("pawn_id") or 0)
            if not pawn_id:
                continue
            if pawn.get("downed") is True:
                # The game undrafts downed pawns; posting an undraft for them only trips breakers.
                self._known_drafted[pawn_id] = False
                continue
            # Reconcile overlay with live draft flag so medical/reflex undrafts clear
            # known_drafted, and a live drafted pawn is not stuck as overlay=False
            # (which would keep emitting draft-on and skip stand-down).
            live = pawn_draft_flag(pawn)
            if live is False:
                self._known_drafted[pawn_id] = False
            elif live is True:
                self._known_drafted[pawn_id] = True
        if state.derived.fresh_wounds > self._prev_fresh_wounds or (
            state.derived.under_attack and self._last_contact_tick is None
        ):
            self._last_contact_tick = tick
        self._prev_fresh_wounds = state.derived.fresh_wounds
        hostiles, reason = self.threat(state)
        self.last_threat_reason = reason
        forced_stand_down = False
        if hostiles and self.phase in _ACTIVE_PHASES and not state.derived.under_attack:
            reference = max(self._engaged_since or tick, self._last_contact_tick or 0)
            if tick - reference >= MAX_DRAFT_WITHOUT_CONTACT_TICKS:
                hostiles = False
                forced_stand_down = True
                self.stand_downs += 1
                self._standdown_until = tick + STANDDOWN_COOLDOWN_TICKS
                self.last_threat_reason = "draft_cap"
                self.phase = CombatPhase.THREAT_CLEAR
                self._clear_observations = 0
        if forced_stand_down:
            pass
        elif hostiles:
            self._clear_observations = 0
            if self.phase in _CALM_PHASES:
                self.phase = CombatPhase.THREAT_DETECTED
                self.wave += 1
                self._rally_cell = None
                self._engaged_since = None
            elif self.phase == CombatPhase.THREAT_DETECTED:
                self.phase = CombatPhase.PREPARE
            elif self.phase == CombatPhase.PREPARE:
                self.phase = CombatPhase.DRAFT
                self._engaged_since = tick
            elif self.phase == CombatPhase.DRAFT:
                self.phase = CombatPhase.RALLY
            elif self.phase == CombatPhase.RALLY:
                self.phase = CombatPhase.ENGAGE
        else:
            self._clear_observations += 1
            if self._clear_observations >= 3:
                if self.phase == CombatPhase.THREAT_CLEAR:
                    self.phase = CombatPhase.RECOVERY
                elif self.phase == CombatPhase.RECOVERY:
                    self.phase = CombatPhase.NO_THREAT
                elif self.phase != CombatPhase.NO_THREAT:
                    self.phase = CombatPhase.THREAT_CLEAR
        state.combat_phase = self.phase
        return self._intents(state)

    def _intents(self, state: ColonyState) -> list[ActionIntent]:
        tick = state.game_tick
        intents: list[ActionIntent] = []
        fighters = self.fighters(state)
        if self.phase == CombatPhase.PREPARE:
            intents.extend(self.equip_intents(state, fighters, tick))
        if self.phase in _ACTIVE_PHASES:
            for pawn in fighters:
                pawn_id = int(pawn.get("id") or 0)
                if not pawn_id:
                    continue
                if not self.is_drafted(pawn):
                    intents.append(self._draft_intent(pawn_id, True, tick))
            if self.phase in {CombatPhase.RALLY, CombatPhase.ENGAGE}:
                cell = self._frozen_rally(state)
                if cell is not None:
                    for pawn in fighters:
                        pawn_id = int(pawn.get("id") or 0)
                        if not pawn_id:
                            continue
                        intents.append(
                            intent(
                                source="combat",
                                priority=Priority.P2_COMBAT,
                                kind="goto",
                                semantic="goto",
                                args={
                                    "body": {
                                        "pawn_id": pawn_id,
                                        "job_def": "Goto",
                                        "target_position": cell,
                                    }
                                },
                                created_game_tick=tick,
                                target_pawn_ids=[pawn_id],
                                action_class=ActionClass.JOB,
                                idempotency_key=f"rally:{pawn_id}:w{self.wave}",
                            )
                        )
        if self.phase in _CALM_PHASES:
            for pawn in state.living():
                pawn_id = int(pawn.get("id") or 0)
                if pawn_id and self.is_drafted(pawn):
                    intents.append(self._draft_intent(pawn_id, False, tick))
        return intents

    def _draft_intent(self, pawn_id: int, drafted: bool, tick: int) -> ActionIntent:
        return intent(
            source="combat",
            priority=Priority.P2_COMBAT,
            kind="set_draft",
            semantic="set_draft",
            args={"body": {"pawn_id": pawn_id, "is_drafted": drafted}},
            created_game_tick=tick,
            target_pawn_ids=[pawn_id],
            idempotency_key=f"draft:{pawn_id}:{'on' if drafted else 'off'}:w{self.wave}",
        )

    def _frozen_rally(self, state: ColonyState) -> dict[str, int] | None:
        """Pick the rally cell once per wave; a centroid that follows the pawns is a moving target."""
        if self._rally_cell is None:
            rally = self.analyst.candidate(state, "defense_rally_A")
            if rally and rally.cells:
                self._rally_cell = dict(rally.cells[0])
        return self._rally_cell

    def equip_intents(
        self,
        state: ColonyState,
        fighters: list[dict[str, Any]],
        tick: int,
    ) -> list[ActionIntent]:
        intents: list[ActionIntent] = []
        for pawn in fighters:
            if pawn.get("equipment"):
                continue
            weapon_id = nearest_weapon_id(state, pawn)
            if weapon_id is None:
                continue
            pawn_id = int(pawn.get("id") or 0)
            if not pawn_id:
                continue
            intents.append(
                intent(
                    source="combat",
                    priority=Priority.P2_COMBAT,
                    kind="equip",
                    semantic="equip_generic_job",
                    args={
                        "body": {
                            "pawn_id": pawn_id,
                            "job_def": "Equip",
                            "target_thing_id": weapon_id,
                        }
                    },
                    created_game_tick=tick,
                    target_pawn_ids=[pawn_id],
                    action_class=ActionClass.JOB,
                    idempotency_key=f"combat:equip:{pawn_id}:{weapon_id}",
                )
            )
        return intents
