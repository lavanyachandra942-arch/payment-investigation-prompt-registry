"""Pydantic v2 input/output schemas for the payment-investigation prompt chain.

DRAFT business rules (review and confirm against your own SOPs before submission):
  R1  SWIFT cases need a UETR (36-char UUID); SARIE cases need a SARIE reference (SR + 12 digits).
  R2  SARIE is a SAR-only domestic system: currency must be SAR when channel = SARIE.
  R3  Amount >= 1,000,000 SAR-equivalent  -> priority P1 and an escalation_team is mandatory.
  R4  Priority P1 always needs an escalation_team.
  R5  recall_cancellation needs a reason code (DUPL, FRAD, TECH, CUST).
  R6  duplicate_payment needs the reference of the original (first) payment as well.
  R7  A sanctions / compliance hit is routed to Compliance and the client reply must not mention it.
  R8  SLA hours by priority: P1 4, P2 8, P3 16, P4 40 (working hours).
"""
from __future__ import annotations

import re
from datetime import date
from enum import Enum
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

UETR_RE = r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"
SARIE_RE = r"^SR\d{12}$"
BIC_RE = r"^[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}([A-Z0-9]{3})?$"
P1_THRESHOLD_SAR = 1_000_000
FX_TO_SAR = {"SAR": 1.0, "USD": 3.75, "EUR": 4.05, "GBP": 4.75, "AED": 1.02, "INR": 0.045}
SLA_HOURS = {"P1": 4, "P2": 8, "P3": 16, "P4": 40}


class Channel(str, Enum):
    SWIFT = "SWIFT"
    SARIE = "SARIE"
    UNKNOWN = "UNKNOWN"


class CaseType(str, Enum):
    NON_RECEIPT = "non_receipt"              # beneficiary says funds not received
    RETURN_REJECT = "return_reject"          # payment returned / rejected, client asks why
    DUPLICATE = "duplicate_payment"          # same payment sent twice
    AMENDMENT = "amendment"                  # change beneficiary details after release
    RECALL = "recall_cancellation"           # recall / cancel a released payment
    CHARGES = "charges_query"                # deductions or charges disputed
    STATUS = "status_inquiry"                # where is my payment (no claim of loss)
    OUT_OF_SCOPE = "out_of_scope"            # not a payment investigation


class Priority(str, Enum):
    P1 = "P1"; P2 = "P2"; P3 = "P3"; P4 = "P4"


Team = Literal["SWIFT Investigations", "SARIE Operations", "Charges Desk", "Compliance",
               "Treasury Ops Lead", "Customer Service"]


# ------------------------------------------------------------------ prompt 1
class ExtractorInput(BaseModel):
    request_text: str = Field(min_length=10, max_length=6000)
    received_channel: Literal["email", "portal", "branch", "swift_message"] = "email"


class Party(BaseModel):
    name: Optional[str] = Field(default=None, max_length=140)
    bic: Optional[str] = Field(default=None, pattern=BIC_RE)
    account_masked: Optional[str] = Field(default=None, pattern=r"^[*X]{2,}\d{4}$")


class ExtractorOutput(BaseModel):
    channel: Channel
    reference: Optional[str] = Field(default=None, description="UETR for SWIFT or SARIE reference")
    original_reference: Optional[str] = None
    amount: Optional[float] = Field(default=None, gt=0, le=1e10)
    currency: Optional[str] = Field(default=None, pattern=r"^[A-Z]{3}$")
    value_date: Optional[date] = None
    ordering_party: Party = Party()
    beneficiary: Party = Party()
    client_claim: str = Field(min_length=5, max_length=300)
    missing_fields: list[str] = Field(default_factory=list)

    @field_validator("reference", "original_reference")
    @classmethod
    def ref_format(cls, v):
        if v is None:
            return v
        v = v.strip()
        if not (re.match(UETR_RE, v.lower()) or re.match(SARIE_RE, v)):
            raise ValueError(f"reference {v!r} is neither a UETR nor a SARIE reference")
        return v.lower() if "-" in v else v

    @model_validator(mode="after")
    def channel_rules(self):
        # R1: the reference type must match the channel
        if self.reference:
            is_uetr = "-" in self.reference
            if self.channel == Channel.SWIFT and not is_uetr:
                raise ValueError("R1: SWIFT cases must carry a UETR, not a SARIE reference")
            if self.channel == Channel.SARIE and is_uetr:
                raise ValueError("R1: SARIE cases must carry a SARIE reference, not a UETR")
        # R2: SARIE is SAR only
        if self.channel == Channel.SARIE and self.currency and self.currency != "SAR":
            raise ValueError("R2: SARIE payments must be in SAR")
        return self


# ------------------------------------------------------------------ prompt 2
class ClassifierInput(BaseModel):
    case: ExtractorOutput
    request_text: str = Field(min_length=10, max_length=6000)


class ClassifierOutput(BaseModel):
    case_type: CaseType
    priority: Priority
    routing_team: Team
    escalation_team: Optional[Team] = None
    recall_reason: Optional[Literal["DUPL", "FRAD", "TECH", "CUST"]] = None
    compliance_flag: bool = False
    confidence: float = Field(ge=0.0, le=1.0)
    rationale: str = Field(min_length=20, max_length=400)

    @model_validator(mode="after")
    def business_rules(self):
        # R4: P1 needs an escalation team
        if self.priority == Priority.P1 and not self.escalation_team:
            raise ValueError("R4: P1 cases must name an escalation_team")
        # R5: recall needs a reason code
        if self.case_type == CaseType.RECALL and not self.recall_reason:
            raise ValueError("R5: recall_cancellation requires a recall_reason")
        # R7: compliance hits go to Compliance
        if self.compliance_flag and self.routing_team != "Compliance":
            raise ValueError("R7: compliance_flag cases must be routed to Compliance")
        if self.case_type == CaseType.OUT_OF_SCOPE and self.priority != Priority.P4:
            raise ValueError("out_of_scope requests are always P4")
        return self


def sar_equivalent(amount: Optional[float], currency: Optional[str]) -> Optional[float]:
    if amount is None or currency not in FX_TO_SAR:
        return None
    return amount * FX_TO_SAR[currency]


# ------------------------------------------------------------------ prompt 3
class ValidatorInput(BaseModel):
    case: ExtractorOutput
    classification: ClassifierOutput
    today: date


class Violation(BaseModel):
    rule_id: Literal["R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8"]
    message: str = Field(min_length=10, max_length=200)


class ValidatorOutput(BaseModel):
    decision: Literal["proceed", "hold_for_info", "reject"]
    violations: list[Violation] = Field(default_factory=list)
    documents_required: list[str] = Field(default_factory=list, max_length=6)
    sla_hours: int = Field(ge=1, le=40)

    @model_validator(mode="after")
    def decision_consistent(self):
        if self.violations and self.decision == "proceed":
            raise ValueError("a case with rule violations cannot be 'proceed'")
        if self.sla_hours not in SLA_HOURS.values():
            raise ValueError("R8: sla_hours must be one of 4, 8, 16 or 40")
        return self


# ------------------------------------------------------------------ prompt 4
class DrafterInput(BaseModel):
    case: ExtractorOutput
    classification: ClassifierOutput
    validation: ValidatorOutput
    client_name: str = Field(default="Valued Client", max_length=80)


class DrafterOutput(BaseModel):
    subject: str = Field(min_length=10, max_length=120)
    body: str = Field(min_length=80, max_length=1500)
    internal_note: str = Field(min_length=10, max_length=400)
    mentions_reference: bool

    @model_validator(mode="after")
    def no_leak(self):
        low = self.body.lower()
        # R7: never tip off the client about a compliance / sanctions review
        if any(w in low for w in ("sanction", "aml", "compliance review", "suspicious")):
            raise ValueError("R7: client reply must not mention sanctions or compliance review")
        if re.search(r"\b\d{10,}\b", self.body):
            raise ValueError("client reply must not contain an unmasked account number")
        return self


SCHEMAS = {
    "case_extractor": (ExtractorInput, ExtractorOutput),
    "case_classifier": (ClassifierInput, ClassifierOutput),
    "rule_validator": (ValidatorInput, ValidatorOutput),
    "response_drafter": (DrafterInput, DrafterOutput),
}
