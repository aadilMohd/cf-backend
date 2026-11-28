from sqlalchemy.orm import Session
from app.models.models import Cheque, ChequeState, Invite, User
from datetime import datetime
from app.models.models import Cheque, ChequeState, Invite, User, StateTransition

ALLOWED = {
    ChequeState.pending_registration: {ChequeState.draft, ChequeState.cancelled},
    ChequeState.draft: {ChequeState.created, ChequeState.cancelled},
    ChequeState.created: {ChequeState.encashed, ChequeState.cancelled},
    ChequeState.encashed: set(),
    ChequeState.cancelled: set(),
}



class InvalidTransition(Exception):
    pass



def apply_transition(db: Session, cheque: Cheque, to_state: ChequeState,
                     actor_id, reason: str | None = None) -> None:
    from_state = cheque.current_state
    if to_state not in ALLOWED[from_state]:
        raise InvalidTransition(f"{from_state.value} -> {to_state.value}")
    cheque.current_state = to_state
    db.add(StateTransition(
        cheque_id=cheque.id,
        from_state=from_state.value,
        to_state=to_state.value,
        actor_id=actor_id,
        reason=reason,
    ))



def resolve_pending_cheques_for_user(db: Session, user: User):
    """Called once, right after a new user is created. Finds any cheques
    waiting on this phone number and links them to the new account."""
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
        apply_transition(
            db, cheque, ChequeState.draft,
            actor_id=user.id,  # the resolving event is triggered by the payee joining
            reason="Payee registered",
        )

        matching_invite = (
            db.query(Invite)
            .filter(Invite.cheque_id == cheque.id, Invite.claimed_at.is_(None))
            .order_by(Invite.sent_at.desc())
            .first()
        )
        if matching_invite:
            matching_invite.claimed_at = datetime.utcnow()

    return pending  # useful for the caller to know how many resolved