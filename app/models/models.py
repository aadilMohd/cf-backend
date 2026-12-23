from sqlalchemy import Column, String, DateTime, Date, Integer, func, ForeignKey,UniqueConstraint, Enum as SQLEnum
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship
import uuid, enum
from datetime import datetime
from app.core.database import Base
from app.core.clock import utcnow

# class Party(Base):
#     __tablename__ = "parties"

#     id = Column(UUID(as_uuid=True), primary_key=True, default= uuid.uuid4)
#     name = Column(String, nullable=False)
#     type = Column(String, nullable=False)
#     contact_phone = Column(String, unique=True, nullable=False, index=True)
#     created_at = Column(DateTime(timezone=True), server_default=func.now())
class ChequeState(str, enum.Enum):
    pending_registration = "pending_registration"
    draft = "draft"
    created = "created"
    cancelled = "cancelled"
    encashed = "encashed"

class Cheque(Base):
    __tablename__ = "cheques"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    drawer_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    payee_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)  # null until resolved
    payee_phone = Column(String, nullable=False)  # always captured, even before payee_id resolves

    amount_paise = Column(Integer, nullable=False)  # integer paise, never float
    memo = Column(String, nullable=True)
    due_date = Column(Date, nullable=False)

    current_state = Column(SQLEnum(ChequeState), nullable=False, default=ChequeState.pending_registration)
    created_at = Column(DateTime(timezone=True), default=utcnow)

    drawer = relationship("User", foreign_keys=[drawer_id])
    payee = relationship("User", foreign_keys=[payee_id])

    drawer_business_id = Column(UUID(as_uuid=True), ForeignKey("businesses.id"), nullable=False, index=True)
    payee_business_id = Column(UUID(as_uuid=True), ForeignKey("businesses.id"), nullable=True, index=True)

class StateTransition(Base):
    __tablename__ = "state_transitions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    cheque_id = Column(UUID(as_uuid=True), ForeignKey("cheques.id"), nullable=False)
    from_state = Column(String, nullable=True)  # null for the very first transition
    to_state = Column(String, nullable=False)
    actor_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    reason = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow)

class User(Base):
    __tablename__ = "users"

    id = Column(UUID(as_uuid=True), primary_key=True, default= uuid.uuid4)
    name = Column(String, nullable=True)
    phone_number = Column(String,unique=True,nullable=False,index=True)
    # party_id = Column(UUID(as_uuid=True), ForeignKey("parties.id", ondelete="RESTRICT"))
    role = Column(String,nullable=False,default="owner")
    public_key = Column(String,nullable=True)
    created_at = Column(DateTime(timezone=True),server_default=func.now())
    fcm_token = Column(String, nullable=True)

class Signature(Base):
    __tablename__ = "signatures"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    cheque_id = Column(UUID(as_uuid=True), ForeignKey("cheques.id"), nullable=False, unique=True)
    signer_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)

    signed_hash = Column(String, nullable=False)       # hex-encoded hash of the cheque data at signing time
    signature_value = Column(String, nullable=False)   # hex-encoded signature bytes
    public_key_used = Column(String, nullable=False)   # snapshot of the key at signing time — see note below

    signed_at = Column(DateTime(timezone=True), default=utcnow)

    cheque = relationship("Cheque")
    signer = relationship("User")

class Invite(Base):
    __tablename__ = "invites"

    id = Column(UUID(as_uuid=True), primary_key = True, default = uuid.uuid4)
    cheque_id = Column(UUID(as_uuid=True), ForeignKey("cheques.id"), nullable=False)
    phone_number = Column(String, nullable=False, index=True)
    sent_at = Column(DateTime(timezone=True), default=utcnow)
    claimed_at = Column(DateTime(timezone=True), default=utcnow)
    cheque = relationship("Cheque")

class Reminder(Base):
    __tablename__ = "reminders"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    cheque_id = Column(UUID(as_uuid=True), ForeignKey("cheques.id"), nullable=False)
    recipient_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    threshold_days = Column(Integer, nullable=False)
    sent_at = Column(DateTime(timezone=True), default=utcnow)
class OtpCode(Base):
    __tablename__ = "otp_codes"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    session_token = Column(String, unique=True, nullable=False, index=True)
    phone_number = Column(String, nullable=False, index=True)
    code_hash = Column(String, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    attempts = Column(Integer, nullable=False, default=0)
    consumed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

class UserSession(Base):
    __tablename__ = "user_sessions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True)
    refresh_hash = Column(String, nullable=False, index=True)
    previous_refresh_hash = Column(String, nullable=True, index=True)
    device_name = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    last_seen_at = Column(DateTime(timezone=True), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    revoked_at = Column(DateTime(timezone=True), nullable=True)

class Business(Base):
    __tablename__ = "businesses"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    legal_name = Column(String, nullable=False)
    trade_name = Column(String, nullable=True)
    gstin = Column(String(15), unique=True, nullable=True)
    pan = Column(String(10), nullable=True)
    address_line = Column(String, nullable=True)
    city = Column(String, nullable=True)
    state = Column(String, nullable=True)
    pincode = Column(String(6), nullable=True)
    invoice_prefix = Column(String(6), nullable=False, default="INV")
    default_terms_days = Column(Integer, nullable=False, default=30)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class BusinessMember(Base):
    __tablename__ = "business_members"
    __table_args__ = (UniqueConstraint("business_id", "user_id", name="uq_business_member"),)

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id = Column(UUID(as_uuid=True), ForeignKey("businesses.id"), nullable=False, index=True)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True)
    role = Column(String, nullable=False, default="owner")      # owner, manager, accountant, staff
    status = Column(String, nullable=False, default="active")   # active, deactivated
    invited_by = Column(UUID(as_uuid=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

class BusinessInvite(Base):
    __tablename__ = "business_invites"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id = Column(UUID(as_uuid=True), ForeignKey("businesses.id"), nullable=False, index=True)
    phone_number = Column(String, nullable=False, index=True)
    role = Column(String, nullable=False)
    invited_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    status = Column(String, nullable=False, default="pending")  # pending, accepted, declined, cancelled
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    expires_at = Column(DateTime(timezone=True), nullable=False)
    responded_at = Column(DateTime(timezone=True), nullable=True)

class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (UniqueConstraint("business_id", "seq", name="uq_audit_business_seq"),)

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id = Column(UUID(as_uuid=True), ForeignKey("businesses.id"), nullable=False, index=True)
    seq = Column(Integer, nullable=False)
    actor_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    action = Column(String, nullable=False)          # e.g. "cheque.cancelled"
    entity_type = Column(String, nullable=False)     # e.g. "cheque"
    entity_id = Column(String, nullable=True)
    before_state = Column(JSONB, nullable=True)
    after_state = Column(JSONB, nullable=True)
    ip = Column(String, nullable=True)
    device = Column(String, nullable=True)
    prev_hash = Column(String(64), nullable=False)
    hash = Column(String(64), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False)

class AuditAnchor(Base):
    __tablename__ = "audit_anchors"
    __table_args__ = (UniqueConstraint("business_id", "head_seq", name="uq_audit_anchor"),)

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id = Column(UUID(as_uuid=True), ForeignKey("businesses.id"), nullable=False, index=True)
    head_seq = Column(Integer, nullable=False)
    head_hash = Column(String(64), nullable=False)
    anchored_at = Column(DateTime(timezone=True), nullable=False)