from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.services.audit import audit
from app.models.models import Business, Cheque, ChequeState, Invite, StateTransition, User
from app.services.cheques.state_machine import InvalidTransition, StateMachine

CHEQUE_MACHINE = StateMachine("cheque", {
    ChequeState.pending_registration: {ChequeState.draft, ChequeState.cancelled},
    ChequeState.draft: {ChequeState.created, ChequeState.cancelled},
    ChequeState.created: {ChequeState.encashed, ChequeState.cancelled},
    ChequeState.encashed: set(),
    ChequeState.cancelled: set(),
})

__all__ = ["InvalidTransition", "apply_transition", "resolve_pending_cheques_for_user"]


def apply_transition(
    db: Session,
    cheque: Cheque,
    to_state: ChequeState,
    actor_id,
    reason: str | None = None,
    *,
    business_id,
    request=None,
) -> None:
    from_state = cheque.current_state
    CHEQUE_MACHINE.check(from_state, to_state)
    cheque.current_state = to_state
    db.add(StateTransition(
        cheque_id=cheque.id,
        from_state=from_state.value,
        to_state=to_state.value,
        actor_id=actor_id,
        reason=reason,
    ))
    audit.record(
        db, business_id=business_id, actor_id=actor_id,
        action=f"cheque.{to_state.value}", entity_type="cheque", entity_id=cheque.id,
        before={"state": from_state.value},
        after={"state": to_state.value, "reason": reason},
        request=request,
    )


def resolve_pending_cheques_for_user(db: Session, user: User, business: Business):
    """Called once, right after a new user and their personal business are created.
    Links any cheques waiting on this phone number to the new account and business."""
    pending = (
        db.query(Cheque)
        .filter(
            Cheque.payee_phone == user.phone_number,
            Cheque.payee_id.is_(None),
            Cheque.current_state == ChequeState.pending_registration,
        )
        .all()
    )

    for cheque in pending:
        cheque.payee_id = user.id
        cheque.payee_business_id = business.id
        apply_transition(
            db, cheque, ChequeState.draft, user.id, "Payee registered",
            business_id=business.id,
        )

        matching_invite = (
            db.query(Invite)
            .filter(Invite.cheque_id == cheque.id, Invite.claimed_at.is_(None))
            .order_by(Invite.sent_at.desc())
            .first()
        )
        if matching_invite:
            matching_invite.claimed_at = datetime.now(timezone.utc)

    return pending