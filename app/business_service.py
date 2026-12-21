from app.models.models import Business, BusinessMember, User


def create_personal_business(db, user: User) -> Business:
    business = Business(
        legal_name=(user.name or "").strip() or user.phone_number,
        invoice_prefix="INV",
        default_terms_days=30,
    )
    db.add(business)
    db.flush()
    db.add(BusinessMember(business_id=business.id, user_id=user.id, role="owner", status="active"))
    return business