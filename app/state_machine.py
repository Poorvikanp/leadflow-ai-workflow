"""Lead status flow. Enforced in code, never in the prompt."""
from .schemas import Status as S


class InvalidTransition(Exception):
    pass


TRANSITIONS: dict[S, set[S]] = {
    S.NEW:            {S.QUALIFYING, S.HANDED_OVER, S.OPTED_OUT},
    S.QUALIFYING:     {S.SCORED, S.HANDED_OVER, S.OPTED_OUT},
    S.SCORED:         {S.FOLLOW_UP_SENT, S.HANDED_OVER, S.CLOSED, S.OPTED_OUT, S.QUALIFYING},
    S.FOLLOW_UP_SENT: {S.QUALIFYING, S.HANDED_OVER, S.CLOSED, S.OPTED_OUT},
    S.HANDED_OVER:    {S.CLOSED, S.OPTED_OUT},
    S.CLOSED:         set(),
    S.OPTED_OUT:      set(),   # terminal: nothing may ever message this lead again
}

# Statuses where automation must not act (a human owns it, or it is finished).
AUTOMATION_LOCKED = {S.HANDED_OVER, S.CLOSED, S.OPTED_OUT}


def can_transition(cur: S, new: S) -> bool:
    return new in TRANSITIONS[cur]


def assert_transition(cur: S | str, new: S | str) -> S:
    cur, new = S(cur), S(new)
    if not can_transition(cur, new):
        raise InvalidTransition(f"{cur.value} -> {new.value} is not allowed")
    return new
