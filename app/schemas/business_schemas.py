import re
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.services.business.gstin import is_valid_gstin, is_valid_pan


class _BusinessBase(BaseModel):
    legal_name: str | None = Field(default=None, min_length=2, max_length=200)
    trade_name: str | None = Field(default=None, max_length=200)
    gstin: str | None = None
    pan: str | None = None
    address_line: str | None = Field(default=None, max_length=300)
    city: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, max_length=100)
    pincode: str | None = None
    invoice_prefix: str | None = Field(default=None, pattern=r"^[A-Z0-9]{1,6}$")
    default_terms_days: int | None = Field(default=None, ge=0, le=365)

    @field_validator("gstin", "pan", mode="before")
    @classmethod
    def _normalise(cls, v):
        if v is None:
            return None
        v = str(v).strip().upper()
        return v or None

    @field_validator("gstin")
    @classmethod
    def _gstin_ok(cls, v):
        if v is not None and not is_valid_gstin(v):
            raise ValueError("Invalid GSTIN")
        return v

    @field_validator("pan")
    @classmethod
    def _pan_ok(cls, v):
        if v is not None and not is_valid_pan(v):
            raise ValueError("Invalid PAN")
        return v

    @field_validator("pincode")
    @classmethod
    def _pincode_ok(cls, v):
        if v is not None and not re.fullmatch(r"[1-9][0-9]{5}", v):
            raise ValueError("Pincode must be 6 digits")
        return v

    @model_validator(mode="after")
    def _pan_matches_gstin(self):
        if self.gstin and self.pan and self.pan != self.gstin[2:12]:
            raise ValueError("PAN does not match GSTIN")
        return self


class BusinessCreate(_BusinessBase):
    legal_name: str = Field(min_length=2, max_length=200)
    invoice_prefix: str = Field(default="INV", pattern=r"^[A-Z0-9]{1,6}$")
    default_terms_days: int = Field(default=30, ge=0, le=365)


class BusinessUpdate(_BusinessBase):
    pass


class BusinessOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    legal_name: str
    trade_name: str | None = None
    gstin: str | None = None
    pan: str | None = None
    address_line: str | None = None
    city: str | None = None
    state: str | None = None
    pincode: str | None = None
    invoice_prefix: str
    default_terms_days: int
    role: str | None = None