"""The structured record every extractor (regex or LLM) must produce for one bill."""
from datetime import date
from typing import Annotated, Literal, Optional

from pydantic import BaseModel, StringConstraints

Category = Literal["meal", "cab", "hotel", "train"]
TrainClass = Literal["SL", "3A", "CC", "2A", "EC", "1A"]
Time24 = Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]


class BillRecord(BaseModel):
    vendor: Optional[str] = None
    bill_number: Optional[str] = None
    bill_date: Optional[date] = None
    bill_time: Optional[Time24] = None       # "HH:MM", 24-hour
    amount: Optional[float] = None           # final total payable, INR
    category: Optional[Category] = None
    gst_number: Optional[str] = None
    gst_valid: Optional[bool] = None         # None = no GSTIN on the bill
    gst_amount: float = 0.0                  # sum of CGST/SGST/IGST lines
    airport_trip: bool = False
    itemised: bool = False                   # at least 2 item lines
    has_prohibited_item: bool = False        # alcohol / personal items (R11)
    prohibited_amount: float = 0.0           # sum of prohibited item lines (excluded from payment)
    approval_ref: Optional[str] = None
    manager_note: Optional[str] = None
    business_reason: Optional[str] = None  # reason for early-morning cab rides (R4)
    train_class: Optional[TrainClass] = None
    nights: Optional[int] = None             # hotel nights
    distance_km: Optional[int] = None        # train journey distance, if printed
    items_total: Optional[float] = None
    arithmetic_ok: Optional[bool] = None     # None = not checkable (no items)
    injection_flag: bool = False             # text tries to instruct the system
    missing: list[str] = []                  # R2 fields we could not read
    source: str = "regex"                    # regex | llm+regex
