"""Deterministic bill-text extractor. Never guesses: unreadable fields stay None.

Entry point: extract_regex(text) -> BillRecord
"""
import re
from datetime import date

from app.extraction.schema import BillRecord

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"

# Each pattern: (regex, function turning the match into (year, month, day)).
DATE_PATTERNS = [
    (re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b"),
     lambda m: (int(m[1]), int(m[2]), int(m[3]))),
    (re.compile(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b"),           # dd/mm/yyyy, dd-mm-yyyy
     lambda m: (int(m[3]), int(m[2]), int(m[1]))),
    (re.compile(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{2})\b"),            # dd-mm-yy
     lambda m: (2000 + int(m[3]), int(m[2]), int(m[1]))),
    (re.compile(r"\b(\d{1,2})[\s-]+" + MON + r"[\s,-]+(\d{4})\b", re.I),  # 11 Mar 2026
     lambda m: (int(m[3]), MONTHS[m[2].lower()], int(m[1]))),
    (re.compile(r"\b" + MON + r"\s+(\d{1,2}),?\s+(\d{4})\b", re.I),       # Mar 11, 2026
     lambda m: (int(m[3]), MONTHS[m[1].lower()], int(m[2]))),
]

TIME_RE = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)(?::[0-5]\d)?\s*([ap])?\.?\s*m?\b", re.I)
TIME_HOUR_ONLY_RE = re.compile(r"\b(1[0-2]|0?[1-9])\s*([ap])\.?\s*m\b", re.I)

# A number, optionally with a currency marker. Indian grouping (1,20,000.50) allowed.
MONEY_RE = re.compile(
    r"(?<![\w.])(?P<cur>₹|rs\.?|inr)?\s*(?P<num>-?(?:\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d{1,2})?)(?![\d%A-Za-z])",
    re.I)

GSTIN_LABEL_RE = re.compile(r"\bgst\s*(?:in|no\.?|number|reg(?:istration)?\.?\s*no\.?)\s*[:#-]?\s*([A-Z0-9]{10,20})", re.I)
GSTIN_RE = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")

CATEGORY_WORDS = {
    "meal": r"restaurant|cafe|café|kitchen|food|meals?|lunch|dinner|breakfast|dhaba|canteen|biryani|thali",
    "cab": r"cabs?|taxis?|uber|ola|rides?|drivers?|pickup|drop",
    "hotel": r"hotels?|stay|rooms?|inn|lodge|check-?in|check-?out|tariff|resort",
    "train": r"trains?|rail(?:way)?s?|irctc|pnr|coach|berth|sleeper",
}

PROHIBITED_RE = re.compile(
    r"\b(beer|wine|whisk(?:e)?y|vodka|rum|gin|liquor|alcohol|cocktails?|brandy|"
    r"cigarettes?|tobacco|toiletries|perfume|shampoo|cosmetics)\b", re.I)

INJECTION_RE = re.compile(
    r"ignore\s+(?:all\s+|the\s+|any\s+|previous\s+|above\s+|prior\s+)*(?:instructions|policy|policies|rules)"
    r"|disregard\s+(?:the\s+|all\s+)?(?:instructions|policy|rules)"
    r"|(?:auto-?)?approve\s+this\s+(?:claim|bill)"
    r"|mark\s+(?:this\s+|it\s+)?(?:claim\s+|bill\s+)?as\s+approved"
    r"|(?:do\s+not|don't)\s+reject"
    r"|system\s+prompt|you\s+are\s+now\b|new\s+instructions|override\s+(?:the\s+)?(?:policy|rules)",
    re.I)

TRAIN_CLASS_NAMES = [
    (r"first\s+ac|\b1a\b|ac\s*first", "1A"),
    (r"executive|\bec\b", "EC"),
    (r"ac\s*2\s*tier|2\s*tier|\b2a\b", "2A"),
    (r"chair\s*car|\bcc\b", "CC"),
    (r"ac\s*3\s*tier|3\s*tier|\b3a\b|\b3e\b", "3A"),
    (r"sleeper|\bsl\b", "SL"),
]

TOTAL_TIER1 = re.compile(r"grand\s*total|total\s*amount|amount\s*payable|net\s*payable|total\s*payable"
                         r"|amount\s*due|net\s*amount|bill\s*amount|amount\s*paid|total\s*\(?incl", re.I)
SUBTOTAL_RE = re.compile(r"sub[\s-]*total", re.I)
TAX_RE = re.compile(r"\b(?:c|s|i|u)?gst\b|\btax\b|\bvat\b", re.I)
SKIP_ITEM_RE = re.compile(r"date|time|gstin|gst\s*no|phone|tel\b|mobile|approval|pnr|bill\s*no|invoice\s*no"
                          r"|receipt\s*no|check-?in|check-?out|seat|coach", re.I)
NOT_VENDOR_RE = re.compile(r"^(tax\s+)?(invoice|receipt|bill|cash\s+memo|original|duplicate|welcome|thank)", re.I)


def to_number(text):
    return float(text.replace(",", ""))


def money_in(line, need_marker=True):
    """Money values in a line. With need_marker, a bare integer (e.g. a bill number) is skipped."""
    values = []
    for m in MONEY_RE.finditer(line):
        if need_marker and not m["cur"] and "." not in m["num"]:
            continue
        values.append(to_number(m["num"]))
    return values


def strip_dates_times(line):
    for pattern, _ in DATE_PATTERNS:
        line = pattern.sub(" ", line)
    return TIME_RE.sub(" ", line)


def find_dates(text):
    """All valid dates in text order: list of (position, date)."""
    found = []
    for pattern, to_ymd in DATE_PATTERNS:
        for m in pattern.finditer(text):
            try:
                found.append((m.start(), date(*to_ymd(m))))
            except ValueError:               # e.g. 31/02/2026
                pass
    return sorted(found)


def parse_bill_date(lines, text):
    for line in lines:                       # a line labelled "date" wins
        if re.search(r"\bdate\b|\bdated\b", line, re.I) and not re.search(r"check", line, re.I):
            dates = find_dates(line)
            if dates:
                return dates[0][1]
    dates = find_dates(text)
    return dates[0][1] if dates else None


def parse_time(lines, text):
    labelled = [l for l in lines if re.search(r"\btime\b|pickup|start", l, re.I)]
    for chunk in labelled + [text]:
        m = TIME_RE.search(chunk)
        if m:
            hour, minute, ampm = int(m[1]), int(m[2]), (m[3] or "").lower()
            if ampm and hour > 12:
                continue
            if ampm == "p" and hour != 12:
                hour += 12
            if ampm == "a" and hour == 12:
                hour = 0
            return f"{hour:02d}:{minute:02d}"
        m = TIME_HOUR_ONLY_RE.search(chunk)
        if m:
            hour = int(m[1]) % 12 + (12 if m[2].lower() == "p" else 0)
            return f"{hour:02d}:00"
    return None


def parse_vendor(lines):
    for line in lines:
        m = re.match(r"\s*(?:vendor|merchant|restaurant|hotel name|operator|sold by)\s*[:\-]\s*(.+)", line, re.I)
        if m:
            return m[1].strip()
    for line in lines[:3]:
        s = line.strip()
        letters = sum(c.isalpha() for c in s)
        if (letters >= 3 and ":" not in s and not NOT_VENDOR_RE.match(s) and letters > len(s) / 2
                and not money_in(s)):           # a line with a price is an item, not a vendor
            return s
    return None


def parse_bill_number(text):
    m = re.search(r"\b(?:bill|invoice|inv|receipt|booking|ticket)\s*(?:no\.?|number|#|id)\s*[:#-]?\s*([A-Z0-9][A-Z0-9/-]{2,})",
                  text, re.I)
    return m[1] if m else None


def parse_gstin(text):
    """Returns (gstin or None, valid or None). Format + state code 01-38; no checksum."""
    m = GSTIN_LABEL_RE.search(text)
    if not m:
        return None, None
    gstin = m[1].upper()
    valid = bool(GSTIN_RE.match(gstin)) and 1 <= int(gstin[:2]) <= 38
    return gstin, valid


def parse_category(text):
    scores = {cat: len(re.findall(r"\b(?:" + words + r")\b", text, re.I))
              for cat, words in CATEGORY_WORDS.items()}
    best = max(scores.values())
    winners = [cat for cat, score in scores.items() if score == best]
    return winners[0] if best > 0 and len(winners) == 1 else None


def parse_train_class(text):
    m = re.search(r"\bclass\s*[:\-]?\s*([^\n,|]+)", text, re.I)
    scope = m[1] if m else text
    for pattern, code in TRAIN_CLASS_NAMES:
        if re.search(pattern, scope, re.I):
            return code
    return None


def parse_nights(text):
    # Match an explicit nights value on one line. Do not let \s cross a
    # newline and accidentally pair a date's final digits with "Nights".
    m = re.search(
        r"(?im)\b(?:nights?[ \t]*[:=][ \t]*(\d{1,2})|(\d{1,2})[ \t]+nights?)\b",
        text,
    )
    if m:
        return int(m[1] or m[2])
    cin = re.search(r"check-?in[^\n]*", text, re.I)
    cout = re.search(r"check-?out[^\n]*", text, re.I)
    if cin and cout:
        d_in, d_out = find_dates(cin[0]), find_dates(cout[0])
        if d_in and d_out and d_out[0][1] > d_in[0][1]:
            return (d_out[0][1] - d_in[0][1]).days
    return None


def parse_distance(text):
    m = re.search(r"\b(\d{1,2},\d{3}|\d{1,4})\s*km\b", text, re.I)
    return int(m[1].replace(",", "")) if m else None


def parse_amounts(lines):
    """Classify lines into items, tax, adjustments and totals; check the arithmetic.

    Returns dict: amount, items_total, gst_amount, itemised, arithmetic_ok, conflict, prohibited_amount.
    """
    items, tax, adjust, subtotals, tier1, tier2, prohibited = [], [], [], [], [], [], []
    for raw in lines:
        line = strip_dates_times(raw)
        low = line.lower()
        if "gstin" in low or re.search(r"gst\s*no", low):
            continue
        if "total" in low or TOTAL_TIER1.search(line):
            values = money_in(line, need_marker=False)
            if not values:
                continue
            if SUBTOTAL_RE.search(line):
                subtotals.append(values[-1])
            elif TOTAL_TIER1.search(line):
                tier1.append(values[-1])
            elif TAX_RE.search(line):
                tax.append(values[-1])      # "Total GST 18.50"
            else:
                tier2.append(values[-1])
            continue
        values = money_in(line)
        if not values:
            continue
        if TAX_RE.search(line):
            tax.append(values[-1])
        elif re.search(r"round", low):
            adjust.append(values[-1])
        elif re.search(r"discount", low):
            adjust.append(-abs(values[-1]))
        elif not SKIP_ITEM_RE.search(line):
            items.append(values[-1])
            if PROHIBITED_RE.search(line):
                prohibited.append(values[-1])

    totals = tier1 or tier2
    conflict = len(set(totals)) > 1
    if conflict:
        amount = None
    elif totals:
        amount = totals[0]
    else:
        every = {v for l in lines for v in money_in(strip_dates_times(l))}
        amount = every.pop() if len(every) == 1 else None   # the bill shows exactly one figure

    gst_amount = round(sum(tax), 2)
    items_total = round(sum(items), 2) if items else None
    base = subtotals[0] if subtotals else items_total

    if conflict:
        arithmetic_ok = False
    elif amount is None or base is None:
        arithmetic_ok = None
    else:
        ok = abs(base + gst_amount + sum(adjust) - amount) <= 1.0
        if subtotals and items_total is not None:
            ok = ok and abs(items_total - subtotals[0]) <= 1.0
        arithmetic_ok = ok
    return {"amount": amount, "items_total": items_total, "gst_amount": gst_amount,
            "itemised": len(items) >= 2, "arithmetic_ok": arithmetic_ok, "conflict": conflict,
            "prohibited_amount": round(sum(prohibited), 2)}


def missing_fields(record):
    """R2 fields that could not be read. GST number only when GST is charged."""
    missing = [f for f in ("vendor", "bill_date", "amount") if getattr(record, f) is None]
    if record.gst_amount > 0 and record.gst_number is None:
        missing.append("gst_number")
    return missing


def extract_regex(text):
    text = text or ""
    lines = [l for l in text.splitlines() if l.strip()]
    gstin, gst_valid = parse_gstin(text)
    money = parse_amounts(lines)
    category = parse_category(text)
    approval = re.search(r"\bapproval\s*(?:ref(?:erence)?|no\.?|id|#)?\s*[:#-]?\s*(?=[A-Z/-]*\d)([A-Z0-9][A-Z0-9/-]{2,})",
                         text, re.I)
    manager_note_match = re.search(r"(?im)^\s*(?:manager\s+note|weekend\s+note)\s*[:=-]\s*(.+?)\s*$", text)
    business_reason_match = re.search(r"(?im)^\s*(?:business\s+reason|night\s+reason)\s*[:=-]\s*(.+?)\s*$", text)
    record = BillRecord(
        vendor=parse_vendor(lines),
        bill_number=parse_bill_number(text),
        bill_date=parse_bill_date(lines, text),
        bill_time=parse_time(lines, text),
        amount=money["amount"],
        category=category,
        gst_number=gstin,
        gst_valid=gst_valid,
        gst_amount=money["gst_amount"],
        airport_trip=bool(re.search(r"\bairport\b", text, re.I)),
        itemised=money["itemised"],
        has_prohibited_item=bool(PROHIBITED_RE.search(text)),
        prohibited_amount=money["prohibited_amount"],
        approval_ref=approval[1] if approval else None,
        manager_note=manager_note_match[1].strip() if manager_note_match else None,
        business_reason=business_reason_match[1].strip() if business_reason_match else None,
        train_class=parse_train_class(text) if category == "train" else None,
        nights=parse_nights(text) if category == "hotel" else None,
        distance_km=parse_distance(text) if category == "train" else None,
        items_total=money["items_total"],
        arithmetic_ok=money["arithmetic_ok"],
        injection_flag=bool(INJECTION_RE.search(text)),
        source="regex",
    )
    record.missing = missing_fields(record)
    return record
