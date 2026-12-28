"""Field normalizers for Naukri Resdex exports and Indian resume conventions."""

from __future__ import annotations

import re
from typing import Any, List, Optional

from app.skills_catalog import deduplicate_skills, extract_skills_from_text


def parse_experience_years(value: Any) -> Optional[float]:
    """Parse Naukri experience formats like '4 Years 6 Months', '3.5 yrs', 'Fresher'."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return round(float(value), 2)

    text = str(value).strip().lower()
    if not text or text in {"-", "na", "n/a", "none"}:
        return None
    if "fresher" in text:
        return 0.0

    years_match = re.search(r"(\d+(?:\.\d+)?)\s*(?:years?|yrs?|y)\b", text)
    months_match = re.search(r"(\d+(?:\.\d+)?)\s*(?:months?|mos?|m)\b", text)
    if years_match or months_match:
        yrs = float(years_match.group(1)) if years_match else 0.0
        mos = float(months_match.group(1)) if months_match else 0.0
        return round(yrs + mos / 12.0, 2)

    num_match = re.search(r"(\d+(?:\.\d+)?)", text)
    if num_match:
        return round(float(num_match.group(1)), 2)
    return None


def parse_ctc_lpa(value: Any) -> Optional[float]:
    """Parse Indian salary formats ('14.5 LPA', 'INR 12 Lakhs', '18,00,000') into LPA."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        num = float(value)
        return round(num / 100000.0, 2) if num > 500 else round(num, 2)

    text = str(value).strip().lower().replace(",", "")
    if not text or text in {"-", "na", "n/a", "none", "not disclosed", "confidential"}:
        return None

    # Handle Lakhs / LPA
    lpa_match = re.search(r"(\d+(?:\.\d+)?)\s*(?:lpa|lakhs?|lacs?|l\b)", text)
    if lpa_match:
        return round(float(lpa_match.group(1)), 2)

    # Handle Thousands per month or raw rupees
    num_match = re.search(r"(\d+(?:\.\d+)?)", text)
    if not num_match:
        return None
    num = float(num_match.group(1))
    if num > 10000:
        # Annual INR rupees -> LPA
        return round(num / 100000.0, 2)
    if 150 <= num <= 10000:
        # Likely thousands or ambiguous large number; treat > 500 as monthly k -> annual LPA
        return round((num * 12) / 100000.0, 2) if num > 500 else round(num, 2)
    return round(num, 2)


def parse_notice_days(value: Any) -> Optional[int]:
    """Parse Naukri notice period strings ('Immediate', '15 Days', '2 Months') to days."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return max(0, int(round(float(value))))

    text = str(value).strip().lower()
    if not text or text in {"-", "na", "n/a", "none"}:
        return None

    if "immediate" in text or "available now" in text or re.search(r"\b0\s*days?\b", text):
        return 0
    if "serving" in text and not re.search(r"\d", text):
        return 15
    if "15 days or less" in text or "< 15" in text:
        return 15

    months_match = re.search(r"(\d+(?:\.\d+)?)\s*(?:months?|mos?|m\b)", text)
    if months_match:
        return int(round(float(months_match.group(1)) * 30))

    weeks_match = re.search(r"(\d+(?:\.\d+)?)\s*(?:weeks?|wks?)", text)
    if weeks_match:
        return int(round(float(weeks_match.group(1)) * 7))

    days_match = re.search(r"(\d+)\s*(?:days?|d\b)", text)
    if days_match:
        return int(days_match.group(1))

    num_match = re.search(r"(\d+)", text)
    if num_match:
        num = int(num_match.group(1))
        # Small numbers like 1, 2, 3 usually mean months in Indian portals
        return num * 30 if num <= 3 else num
    return None


def parse_skills_field(value: Any, extra_text: str = "") -> List[str]:
    """Parse delimited skills and enrich with known skills found in extra text."""
    raw_items: List[str] = []
    if isinstance(value, list):
        raw_items = [str(item) for item in value]
    elif value is not None:
        raw_items = re.split(r"[,;|/\n•]+", str(value))

    parsed = deduplicate_skills([item for item in raw_items if item and item.strip()])
    if extra_text:
        inferred = extract_skills_from_text(extra_text)
        parsed = deduplicate_skills(parsed + inferred)
    return parsed


def parse_locations_field(value: Any) -> List[str]:
    """Parse delimited location strings into a clean list."""
    if not value:
        return []
    if isinstance(value, list):
        items = [str(x).strip() for x in value]
    else:
        items = [x.strip() for x in re.split(r"[,;|/]+", str(value))]
    return [item for item in items if item and item.lower() not in {"-", "na", "n/a", "none"}]
