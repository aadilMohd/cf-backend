from typing import Literal
from uuid import UUID

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.services.audit import audit
from app.services.crypto.crypto_utils import compute_cheque_hash
from app.models.models import Cheque, ChequeState, Signature, StateTransition, User
from app.schemas.schemas import ChequeCreate, ChequeDetail, ChequeListItem, ChequeOut
from app.core.security import get_db, require_recent_auth
from app.services.cheques.state_transition import InvalidTransition, apply_transition
from app.core.tenancy import ActiveBusiness, first_business_id, require_active_permission

router = APIRouter(prefix="/cheques", tags=["cheques"])


class SignRequest(BaseModel):
    signature_hex: str


class CancelRequest(BaseModel):
    reason: str | None = None


def _load_cheque(db: Session, cheque_id: UUID, business_id: UUID) -> Cheque:
    """A cheque exists only for its drawer and payee businesses."""
    cheque = db.get(Cheque, cheque_id)
    if not cheque or business_id not in (cheque.drawer_business_id, cheque.payee_business_id):
        raise HTTPException(404, "Cheque not found")
    return cheque


@router.post("", response_model=ChequeOut)
def create_cheque(
    payload: ChequeCreate,
    request: Request,
    db: Session = Depends(get_db),
    active: ActiveBusiness = Depends(require_active_permission("cheque.create")),
):
    payee = db.query(User).filter(User.phone_number == payload.payee_phone).first()

    cheque = Cheque(
        drawer_id=active.user.id,
        drawer_business_id=active.business_id,
        payee_id=payee.id if payee else None,
        payee_business_id=first_business_id(db, payee.id) if payee else None,
        payee_phone=payload.payee_phone,
        amount_paise=payload.amount_paise,
        memo=payload.memo,
        due_date=payload.due_date,
        current_state=ChequeState.draft if payee else ChequeState.pending_registration,
    )
    db.add(cheque)
    db.flush()  # gets cheque.id without committing yet

    db.add(StateTransition(
        cheque_id=cheque.id,
        from_state=None,
        to_state=cheque.current_state.value,
        actor_id=active.user.id,
        reason="Cheque created",
    ))
    audit.record(
        db, business_id=active.business_id, actor_id=active.user.id,
        action="cheque.create", entity_type="cheque", entity_id=cheque.id,
        after={
            "state": cheque.current_state.value,
            "amount_paise": cheque.amount_paise,
            "payee_business_id": cheque.payee_business_id,
        },
        request=request,
    )
    db.commit()
    db.refresh(cheque)
    return cheque


@router.post("/{cheque_id}/sign", response_model=ChequeOut, dependencies=[Depends(require_recent_auth)])
def sign_cheque(
    cheque_id: UUID,
    payload: SignRequest,
    request: Request,
    db: Session = Depends(get_db),
    active: ActiveBusiness = Depends(require_active_permission("cheque.sign")),
):
    user = active.user
    cheque = _load_cheque(db, cheque_id, active.business_id)
    if cheque.drawer_business_id != active.business_id:
        raise HTTPException(403, "Only the drawer can sign this cheque")
    if cheque.current_state != ChequeState.draft:
        raise HTTPException(400, f"Cannot sign a cheque in state {cheque.current_state.value}")
    if not user.public_key:
        raise HTTPException(400, "No public key on file for this user")

    expected_hash = compute_cheque_hash(cheque)
    public_key = serialization.load_pem_public_key(user.public_key.encode())
    try:
        signature_bytes = bytes.fromhex(payload.signature_hex)
    except ValueError:
        raise HTTPException(400, "signature_hex must be hexadecimal")

    try:
        public_key.verify(signature_bytes, expected_hash)
    except InvalidSignature:
        raise HTTPException(400, "Signature verification failed")

    db.add(Signature(
        cheque_id=cheque.id,
        signer_id=user.id,
        signed_hash=expected_hash.hex(),
        signature_value=payload.signature_hex,
        public_key_used=user.public_key,
    ))

    try:
        apply_transition(db, cheque, ChequeState.created, user.id, "Signed",
                         business_id=active.business_id, request=request)
    except InvalidTransition:
        raise HTTPException(400, f"Cannot sign a cheque in state {cheque.current_state.value}")

    db.commit()
    db.refresh(cheque)
    return cheque


@router.get("", response_model=list[ChequeListItem])
def list_cheques(
    role: Literal["issued", "received"] = Query(...),
    status: str | None = Query(None),
    db: Session = Depends(get_db),
    active: ActiveBusiness = Depends(require_active_permission("cheque.view")),
):
    query = db.query(Cheque)
    if role == "issued":
        query = query.filter(Cheque.drawer_business_id == active.business_id)
    else:
        query = query.filter(Cheque.payee_business_id == active.business_id)

    if status:
        query = query.filter(Cheque.current_state == status)

    cheques = query.order_by(Cheque.due_date.asc()).all()
    return [
        ChequeListItem(
            id=c.id,
            payee_phone=c.payee_phone,
            payee_name=c.payee.name if c.payee else None,
            amount_paise=c.amount_paise,
            due_date=c.due_date,
            current_state=c.current_state.value,
            memo=c.memo,
        )
        for c in cheques
    ]


@router.post("/{cheque_id}/cancel", response_model=ChequeOut, dependencies=[Depends(require_recent_auth)])
def cancel_cheque(
    cheque_id: UUID,
    payload: CancelRequest,
    request: Request,
    db: Session = Depends(get_db),
    active: ActiveBusiness = Depends(require_active_permission("cheque.cancel")),
):
    cheque = _load_cheque(db, cheque_id, active.business_id)
    if cheque.drawer_business_id != active.business_id:
        raise HTTPException(403, "Only the drawer can cancel this cheque")

    try:
        apply_transition(db, cheque, ChequeState.cancelled, active.user.id, payload.reason,
                         business_id=active.business_id, request=request)
    except InvalidTransition:
        raise HTTPException(400, f"Cannot cancel a cheque in state {cheque.current_state.value}")

    db.commit()
    db.refresh(cheque)
    return cheque


@router.get("/{cheque_id}", response_model=ChequeDetail)
def get_cheque_detail(
    cheque_id: UUID,
    db: Session = Depends(get_db),
    active: ActiveBusiness = Depends(require_active_permission("cheque.view")),
):
    cheque = _load_cheque(db, cheque_id, active.business_id)

    transitions = (
        db.query(StateTransition)
        .filter(StateTransition.cheque_id == cheque.id)
        .order_by(StateTransition.created_at.asc())
        .all()
    )

    return ChequeDetail(
        id=cheque.id,
        drawer_id=cheque.drawer_id,
        drawer_business_id=cheque.drawer_business_id,
        drawer_name=cheque.drawer.name if cheque.drawer else None,
        payee_id=cheque.payee_id,
        payee_business_id=cheque.payee_business_id,
        payee_phone=cheque.payee_phone,
        payee_name=cheque.payee.name if cheque.payee else None,
        amount_paise=cheque.amount_paise,
        memo=cheque.memo,
        due_date=cheque.due_date,
        current_state=cheque.current_state.value,
        created_at=cheque.created_at,
        transitions=transitions,
    )


@router.post("/{cheque_id}/encash", response_model=ChequeOut)
def encash_cheque(
    cheque_id: UUID,
    request: Request,
    db: Session = Depends(get_db),
    active: ActiveBusiness = Depends(require_active_permission("cheque.encash")),
):
    cheque = _load_cheque(db, cheque_id, active.business_id)
    if cheque.payee_business_id != active.business_id:
        raise HTTPException(403, "Only the payee can mark this cheque as encashed")

    try:
        apply_transition(db, cheque, ChequeState.encashed, active.user.id,
                         "Marked as encashed by payee",
                         business_id=active.business_id, request=request)
    except InvalidTransition:
        raise HTTPException(400, f"Cannot encash a cheque in state {cheque.current_state.value}")

    db.commit()
    db.refresh(cheque)
    return cheque