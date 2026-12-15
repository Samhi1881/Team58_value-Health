"""Preset claim scenarios for demonstrating policy outcomes in the Streamlit UI."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any


def get_preset_scenarios() -> dict[str, dict[str, Any]]:
    """Return ready-to-submit expense claim scenarios aligned with rules.yaml (R0-R12)."""
    today = date(2026, 12, 10)
    return {
        "Custom (Clean Blank Form)": {
            "employee_id": "EMP001",
            "grade": "G2",
            "trip_purpose": "client meeting",
            "travel_start": today - timedelta(days=3),
            "travel_end": today - timedelta(days=1),
            "submitted_at": today,
            "bills": [
                {
                    "vendor": "Olive Kitchen",
                    "bill_number": "DEMO-MEAL-101",
                    "bill_date": today - timedelta(days=2),
                    "amount": 550.0,
                    "category": "meal",
                    "gst_number": "29ABCDE1234F1Z5",
                    "trip_time": "",
                    "is_airport_trip": False,
                    "train_class": "",
                    "nights": 1,
                    "prior_approval": False,
                    "manager_approval": False,
                    "notes": "Client lunch",
                    "contains_alcohol_or_personal": False,
                    "subtotal": 500.0,
                    "tax": 50.0,
                }
            ],
        },
        "Compliant Multi-Bill Trip (Approve - R0)": {
            "employee_id": "EMP901",
            "grade": "G3",
            "trip_purpose": "airport client visit",
            "travel_start": today - timedelta(days=4),
            "travel_end": today - timedelta(days=2),
            "submitted_at": today,
            "bills": [
                {
                    "vendor": "Blue Mango Cafe",
                    "bill_number": "OK-MEAL-001",
                    "bill_date": today - timedelta(days=3),
                    "amount": 650.0,
                    "category": "meal",
                    "gst_number": "29ABCDE1234F1Z5",
                    "subtotal": 600.0,
                    "tax": 50.0,
                    "notes": "Dinner during client visit",
                },
                {
                    "vendor": "Metro Cabs",
                    "bill_number": "OK-CAB-002",
                    "bill_date": today - timedelta(days=2),
                    "amount": 950.0,
                    "category": "cab",
                    "trip_time": "21:45",
                    "is_airport_trip": True,
                    "notes": "Late-night airport drop",
                },
                {
                    "vendor": "Rapid Rail",
                    "bill_number": "OK-TRN-003",
                    "bill_date": today - timedelta(days=4),
                    "amount": 1800.0,
                    "category": "train",
                    "train_class": "2A",
                },
            ],
        },
        "Daily Meal Cap > INR 800 (Partial Approve - R3)": {
            "employee_id": "EMP902",
            "grade": "G2",
            "trip_purpose": "conference",
            "travel_start": today - timedelta(days=3),
            "travel_end": today - timedelta(days=2),
            "submitted_at": today,
            "bills": [
                {
                    "vendor": "Olive Kitchen",
                    "bill_number": "MEAL-CAP-1",
                    "bill_date": today - timedelta(days=3),
                    "amount": 500.0,
                    "category": "meal",
                },
                {
                    "vendor": "Blue Mango Cafe",
                    "bill_number": "MEAL-CAP-2",
                    "bill_date": today - timedelta(days=3),
                    "amount": 450.0,
                    "category": "meal",
                },
            ],
        },
        "Needs More Info: Hotel > INR 4000 & Missing Cab Time (R4/R5)": {
            "employee_id": "EMP903",
            "grade": "G1",
            "trip_purpose": "site visit",
            "travel_start": today - timedelta(days=3),
            "travel_end": today - timedelta(days=1),
            "submitted_at": today,
            "bills": [
                {
                    "vendor": "Cedar Stay",
                    "bill_number": "HTL-NMI-01",
                    "bill_date": today - timedelta(days=2),
                    "amount": 4800.0,
                    "category": "hotel",
                    "nights": 1,
                    "prior_approval": None,
                    "manager_approval": None,
                },
                {
                    "vendor": "Metro Cabs",
                    "bill_number": "CAB-NMI-02",
                    "bill_date": today - timedelta(days=1),
                    "amount": 420.0,
                    "category": "cab",
                    "trip_time": "",
                    "is_airport_trip": False,
                },
            ],
        },
        "Daytime Non-Airport Cab (Reject - R4)": {
            "employee_id": "EMP904",
            "grade": "G2",
            "trip_purpose": "client meeting",
            "travel_start": today - timedelta(days=2),
            "travel_end": today - timedelta(days=1),
            "submitted_at": today,
            "bills": [
                {
                    "vendor": "Metro Cabs",
                    "bill_number": "CAB-DAY-01",
                    "bill_date": today - timedelta(days=2),
                    "amount": 450.0,
                    "category": "cab",
                    "trip_time": "14:30",
                    "is_airport_trip": False,
                }
            ],
        },
        "Non-Itemised Alcohol Bill (Needs More Info - R11)": {
            "employee_id": "EMP906",
            "grade": "G3",
            "trip_purpose": "client meeting",
            "travel_start": today - timedelta(days=2),
            "travel_end": today - timedelta(days=1),
            "submitted_at": today,
            "bills": [
                {
                    "vendor": "Olive Kitchen",
                    "bill_number": "ALC-NMI-01",
                    "bill_date": today - timedelta(days=2),
                    "amount": 750.0,
                    "category": "meal",
                    "notes": "Food and craft beer",
                    "contains_alcohol_or_personal": True,
                }
            ],
        },
        "In-Claim Duplicate Bill (Reject - R8)": {
            "employee_id": "EMP905",
            "grade": "G2",
            "trip_purpose": "training",
            "travel_start": today - timedelta(days=2),
            "travel_end": today - timedelta(days=1),
            "submitted_at": today,
            "bills": [
                {
                    "vendor": "Blue Mango Cafe",
                    "bill_number": "DUP-TEST-01",
                    "bill_date": today - timedelta(days=2),
                    "amount": 350.0,
                    "category": "meal",
                },
                {
                    "vendor": "Blue Mango Cafe",
                    "bill_number": "DUP-TEST-01",
                    "bill_date": today - timedelta(days=2),
                    "amount": 350.0,
                    "category": "meal",
                },
            ],
        },
    }
