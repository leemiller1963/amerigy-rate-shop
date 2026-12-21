#!/usr/bin/env python3
"""
Amerigy Energy Rate Scraper
Pulls live rates from the Power to Choose API (api.powertochoose.org).
This is the PUCT's official public rate database — no auth required,
no bot detection, works reliably from GitHub Actions.

Falls back to manual rates if the API is unreachable.
Outputs rates.json for the shop.amerigyenergy.com page.
"""

import json
import re
import requests
import time
from datetime import datetime, timezone

# ── POWER TO CHOOSE CSV EXPORT ────────────────────────────────────────────────
# Full statewide plan database as CSV — updated daily by PUCT.
# No auth, no bot detection, works from GitHub Actions.
PTC_CSV_URL = "https://www.powertochoose.org/en-us/Plan/ExportToCsv"

# ── BKV BROKER API ────────────────────────────────────────────────────────────
BKV_API_URL  = "https://brokerapi.bkvenergy.com/v3/broker/GetPlans"
BKV_API_KEY  = "lLMq-ADt0BHRP-yUgF"
BKV_PROMO    = "AFFAME0001"

BKV_UTIL_TO_AREA = {
    1: "aep",        # AEP Texas Central
    2: "aep",        # AEP Texas North
    3: "centerpoint",
    5: "oncor",
    7: "tnmp",
    8: "lubbock",
}
BKV_ZIPS = {
    "oncor": "75901", "centerpoint": "77002",
    "aep": "79601", "tnmp": "76528", "lubbock": "79401",
}

# ── CHARIOT ENERGY BROKER API ─────────────────────────────────────────────────
CHARIOT_API_URL  = "http://35.174.234.23:8084/v3/broker/GetPlans"
CHARIOT_API_KEY  = "IKt1-VJEZ05li-UU5M"
CHARIOT_PROMO    = "AMERIGY050"

CHARIOT_UTIL_TO_AREA = {
    1: "aep",
    2: "aep",
    3: "centerpoint",
    5: "oncor",
    7: "tnmp",
    8: "lubbock",
}
CHARIOT_ZIPS = {
    "oncor": "75901", "centerpoint": "77002",
    "aep": "79601", "tnmp": "76528", "lubbock": "79401",
}

# ── ATLANTIC ENERGY (ATLANTEX POWER) API ─────────────────────────────────────
# Docs: Atlantic Energy Enrollment API v2.2
# Auth: HTTP Basic (username + password)
# Rate endpoint: POST /GetRates with postal_code + promo_code + tdsp_duns_number
# Rate field: rate_average_2000 (already in cents, e.g. 17.15)
ATLANTIC_API_BASE = "https://api.atl.energy/prod/sales/api/atlantexpower"
ATLANTIC_USER     = "amerigy"
ATLANTIC_PASS     = "XwMyYhkOq3aHoZKP"
ATLANTIC_PROMO    = "AMERIGY"

# TDSP DUNS numbers → area keys (from Atlantic Energy API docs + ERCOT registry)
ATLANTIC_DUNS_TO_AREA = {
    "007922436": "oncor",        # Oncor Electric Delivery
    "957877905": "centerpoint",  # CenterPoint Energy Houston Electric
    "007924772": "aep",          # AEP Texas Central
    "007923311": "aep",          # AEP Texas North
    "007926928": "tnmp",         # Texas-New Mexico Power
    "084722056": "lubbock",      # Lubbock Power & Light
}

# ── APG&E BROKER API ──────────────────────────────────────────────────────────
APGE_API_URL      = "https://api.apge.com:9810/v1/OfferLookup"
APGE_API_KEY      = "6KUugqm0HGJJyliOk25Xutzwb4bNKUwKoTwiakA2XAG8p3VQScaeSvuqrk1ow2tM"
APGE_CAMPAIGN     = "Amerigy"
APGE_LDC_TO_AREA  = {
    "ONC": "oncor",
    "CTP": "centerpoint",
    "AEC": "aep",       # AEP Texas Central
    "AEN": "aep",       # AEP Texas North
    "TNP": "tnmp",
    "LPL": "lubbock",
}
APGE_LDCS = list(APGE_LDC_TO_AREA.keys())

# TDU name strings in the CSV tdu_company_name field → our area keys
TDU_TO_AREA = {
    "oncor electric delivery company":          "oncor",
    "centerpoint energy houston electric llc":  "centerpoint",
    "aep texas central":                        "aep",
    "aep texas north":                          "aep",
    "texas-new mexico power company":           "tnmp",
    "lubbock power & light system":             "lubbock",
}

SERVICE_AREA_LABELS = {
    "oncor":       "Oncor (DFW / East Texas)",
    "centerpoint": "CenterPoint (Houston)",
    "aep":         "AEP (West / South Texas)",
    "tnmp":        "TNMP (Bryan / New Braunfels)",
    "lubbock":     "Lubbock Power & Light",
}

# ── SUPPLIER CONFIGURATION ─────────────────────────────────────────────────────
# Keys are lowercase substrings matched against API company_name field.
SUPPLIER_CONFIG = {
    "bkv energy": {
        "display_name": "BKV Energy",
        "logo": "https://amerigyenergy.com/wp-content/uploads/2023/09/BKV_Logo_Vertical_RGB.png",
        "enroll_url": "https://enroll.bkvenergy.com/Home/Promo?Promocode=AFFAME0001",
    },
    "ap gas & electric": {
        "display_name": "APG&E",
        "logo": "https://amerigyenergy.com/wp-content/uploads/2021/01/APGE2_result-e1611274352488.jpg",
        "enroll_url": "https://www.apge.com/amerigy",
    },
    "apg&e": {
        "display_name": "APG&E",
        "logo": "https://amerigyenergy.com/wp-content/uploads/2021/01/APGE2_result-e1611274352488.jpg",
        "enroll_url": "https://www.apge.com/amerigy",
    },
    "chariot energy": {
        "display_name": "Chariot Energy",
        "logo": "https://amerigyenergy.com/wp-content/uploads/2020/03/chariot.png",
        "enroll_url": "https://signup.chariotenergy.com/Home/?Promocode=AMERIGY050",
        "renewable_pct_override": 100,
    },
    "payless power": {
        "display_name": "Payless Power",
        "logo": "https://amerigyenergy.com/wp-content/uploads/2021/11/payless-power-logo.png",
        "enroll_url": "https://account.paylesspower.com/enroll/318875",
    },
    "frontier utilities": {
        "display_name": "Frontier Utilities",
        "logo": "https://amerigyenergy.com/wp-content/uploads/2020/03/Frontier-Utilities.jpg",
        "enroll_url": "http://www.FrontierUtilities.com/Amerigy",
    },
    "atlantex power": {
        "display_name": "Atlantex Power",
        "logo": "https://amerigyenergy.com/wp-content/uploads/2024/10/ae-texas-temp-logo.png",
        "enroll_url": "https://enroll.atlantexpower.com/Enrollment/Default.aspx?promoCode=AMERIGY",
    },
    "ae texas": {  # exact PTC name is "AE TEXAS"

        "display_name": "Atlantex Power",
        "logo": "https://amerigyenergy.com/wp-content/uploads/2024/10/ae-texas-temp-logo.png",
        "enroll_url": "https://enroll.atlantexpower.com/Enrollment/Default.aspx?promoCode=AMERIGY",
    },
    "atlantex": {
        "display_name": "Atlantex Power",
        "logo": "https://amerigyenergy.com/wp-content/uploads/2024/10/ae-texas-temp-logo.png",
        "enroll_url": "https://enroll.atlantexpower.com/Enrollment/Default.aspx?promoCode=AMERIGY",
    },
    "clean sky energy": {
        "display_name": "Clean Sky Energy",
    },
    "cleansky energy": {
        "display_name": "Clean Sky Energy",
        "logo": "https://amerigyenergy.com/wp-content/uploads/2025/02/logo.svg",
        "enroll_url": "https://signup.cleanskyenergy.com/zipcode?promocode=AMER",
        "renewable_pct_override": 100,
    },
    "think energy": {
        "display_name": "Think Energy",
        "logo": "https://amerigyenergy.com/wp-content/uploads/2024/08/think-ntx.e2c6be7f.png",
        "enroll_url": "http://enroll.thinkenergy.com/?referralType=amerigy",
        "base_fee_note": "+$4.95/mo base fee",
    },
    "ironhorse power": {
        "display_name": "Ironhorse Power",
        "logo": "https://amerigyenergy.com/wp-content/uploads/2024/10/Ironhorse.svg",
        "enroll_url": "https://signup.ironhorsepowerservices.com/Amerigy",
    },
}


# ── PRICE-POINT HELPERS ───────────────────────────────────────────────────────
# Each plan carries the all-in price (¢/kWh, delivery included) at 500, 1000 and
# 2000 kWh. The shop page uses the three points to estimate a bill at any usage
# and to flag plans whose price swings with usage (bill credits, minimum-usage fees).

def cents(v, decimal_if_below=None):
    """Parse '14.5¢', '14.5', 0.145 etc. into cents per kWh (float) or None."""
    if v is None:
        return None
    try:
        x = float(str(v).replace("¢", "").replace("$", "").strip())
    except (ValueError, TypeError):
        return None
    if x <= 0:
        return None
    if decimal_if_below is not None and x < decimal_if_below:
        x *= 100
    return round(x, 2)


def usage_sensitive(p500, p1000, p2000):
    """True when the bill is not a straight line in usage (credits, tiers, minimum fees)."""
    if not (p500 and p1000 and p2000):
        return False
    b5, b10, b20 = p500 * 5, p1000 * 10, p2000 * 20       # dollars at each usage
    slope = (b20 - b10) / 1000.0
    fixed = b10 - 1000 * slope
    predicted_b5 = fixed + 500 * slope
    return fixed < -1 or abs(predicted_b5 - b5) > 3.0


def money(v):
    try:
        x = float(str(v).replace("$", "").replace(",", "").strip())
    except (ValueError, TypeError):
        return None
    return x


def clean_url(u):
    u = (u or "").strip()
    if not u.lower().startswith("http"):
        return ""
    # Chariot returns links on a private network address that customers can't open
    if re.match(r"https?://(10\.|172\.(1[6-9]|2\d|3[01])\.|192\.168\.)", u):
        return ""
    return u


def add_points(plan, p500, p1000, p2000, etf="", efl="", tos="", yrac=""):
    plan["p500"], plan["p1000"], plan["p2000"] = p500, p1000, p2000
    plan["usage_sensitive"] = usage_sensitive(p500, p1000, p2000)
    plan["etf"] = etf or ""
    plan["efl_url"] = clean_url(efl)
    plan["tos_url"] = clean_url(tos)
    plan["yrac_url"] = clean_url(yrac)
    return plan


def match_supplier(company_name):
    """Match a Power to Choose company_name to our supplier config."""
    cn = (company_name or "").lower().strip()
    for key, config in SUPPLIER_CONFIG.items():
        if key in cn:
            return config
    return None


def fetch_bkv_plans():
    """Fetch BKV rates from their Broker API. Returns list of plan dicts."""
    logo = "https://amerigyenergy.com/wp-content/uploads/2023/09/BKV_Logo_Vertical_RGB.png"
    enroll = "https://enroll.bkvenergy.com/Home/Promo?Promocode=AFFAME0001"
    headers = {"User-Agent": "Mozilla/5.0"}
    plans = []

    for area_key, zip_code in BKV_ZIPS.items():
        params = {"Key": BKV_API_KEY, "Zip": zip_code,
                  "PromoCode": BKV_PROMO, "CustomerTypeID": "1"}
        try:
            r = requests.get(BKV_API_URL, params=params, headers=headers, timeout=15)
            print(f"  BKV {area_key}: HTTP {r.status_code}, {len(r.content)} bytes")
            if r.status_code != 200:
                print(f"    Response: {r.text[:200]}")
                continue
            data = r.json()
            if not data:
                print(f"    Empty response — promo code or key may be wrong")
                continue

        except Exception as e:
            print(f"  BKV API error ({area_key}): {e}")
            continue

        area_plans = 0
        for block in data:
            util_id = block.get("UtilityId")
            mapped = BKV_UTIL_TO_AREA.get(util_id, area_key)
            for p in (block.get("Plans") or []):
                try:
                    term = int(p.get("Terms", 0))
                    # BKV returns kWh2000 as "14.5¢" — strip non-numeric chars
                    raw_rate = str(p.get("kWh2000", "0")).replace("¢", "").replace("$", "").strip()
                    rate = round(float(raw_rate), 1)
                except (ValueError, TypeError):
                    continue
                if term < 12 or rate <= 0:
                    continue
                try:
                    renewable = int(float(p.get("Renewable", 0)))
                except (ValueError, TypeError):
                    renewable = 0
                etf = money(p.get("ETF"))
                plans.append(add_points({
                    "supplier": "BKV Energy", "term": term, "rate": rate,
                    "renewable_pct": renewable, "enroll_url": enroll, "logo": logo,
                    "service_area": mapped, "plan_name": p.get("Title", ""),
                    "source": "bkv_api",
                }, cents(p.get("kWh500")), cents(p.get("kWh1000")), cents(p.get("kWh2000")),
                   etf=(f"${etf:,.0f}" if etf else ""),
                   efl=p.get("EFL"), tos=p.get("TOS"), yrac=p.get("YRAC")))
                area_plans += 1
        print(f"  BKV {area_key}: {area_plans} plans")

    print(f"  BKV API total: {len(plans)} plans")
    return plans


def fetch_chariot_plans():
    """Fetch Chariot Energy rates from their Broker API."""
    logo   = "https://amerigyenergy.com/wp-content/uploads/2020/03/chariot.png"
    enroll = "https://signup.chariotenergy.com/Home/?Promocode=AMERIGY050"
    headers = {"User-Agent": "Mozilla/5.0"}
    plans = []

    # Correct endpoint confirmed by Chariot
    endpoints = [
        ("http://35.174.234.23:8084/api/broker/GetPlans", "Key"),
    ]

    for area_key, zip_code in CHARIOT_ZIPS.items():
        data = None
        for url, key_param in endpoints:
            params = {key_param: CHARIOT_API_KEY, "Zip": zip_code,
                      "PromoCode": CHARIOT_PROMO, "CustomerTypeID": "1"}
            try:
                r = requests.get(url, params=params, headers=headers, timeout=15)
                if r.status_code == 200:
                    data = r.json()
                    break
                elif r.status_code not in (404, 403):
                    print(f"  Chariot {area_key}: HTTP {r.status_code} — {r.text[:80]}")
            except Exception as e:
                print(f"  Chariot {area_key}: {e}")

        if not data:
            print(f"  Chariot {area_key}: all endpoints failed")
            continue

        area_count = 0
        for block in data:
            if not isinstance(block, dict):
                continue
            util_id = block.get("UtilityId")
            mapped = CHARIOT_UTIL_TO_AREA.get(util_id, area_key)
            for p in (block.get("Plans") or []):
                try:
                    term = int(p.get("Terms", 0))
                    raw_rate = str(p.get("kWh2000", "0")).replace("¢", "").replace("$", "").strip()
                    rate = round(float(raw_rate), 1)
                except (ValueError, TypeError):
                    continue
                if term < 12 or rate <= 0:
                    continue
                # Only show fixed rate plans
                if (p.get("CategoryName") or "").lower() != "fixed":
                    continue
                # Only standard contract lengths
                if term not in (12, 15, 18, 24, 36):
                    continue
                # Filter out rates below 12.5¢
                if rate < 12.5:
                    continue
                try:
                    renewable = int(float(p.get("Renewable", 0)))
                except (ValueError, TypeError):
                    renewable = 100
                etf = money(p.get("ETF"))
                plans.append(add_points({
                    "supplier": "Chariot Energy", "term": term, "rate": rate,
                    "renewable_pct": renewable, "enroll_url": enroll, "logo": logo,
                    "service_area": mapped, "plan_name": p.get("Title", ""),
                    "source": "chariot_api",
                }, cents(p.get("kWh500")), cents(p.get("kWh1000")), cents(p.get("kWh2000")),
                   etf=(f"${etf:,.0f}" if etf else ""),
                   efl=p.get("EFL"), tos=p.get("TOS"), yrac=p.get("YRAC")))
                area_count += 1
        print(f"  Chariot {area_key}: {area_count} plans")

    print(f"  Chariot API total: {len(plans)} plans")
    return plans

def fetch_atlantic_plans():
    """Fetch Atlantex Power rates from Atlantic Energy Broker API.
    
    Uses POST /GetRates with Basic Auth.
    rate_average_2000 is the all-in rate at 2000 kWh in cents.
    """
    logo   = "https://amerigyenergy.com/wp-content/uploads/2024/10/ae-texas-temp-logo.png"
    enroll = "https://enroll.atlantexpower.com/Enrollment/Default.aspx?promoCode=AMERIGY"
    auth   = (ATLANTIC_USER, ATLANTIC_PASS)
    headers = {"Content-Type": "application/json"}
    plans  = []

    # Get rates per area using representative ZIP codes
    for area_key, zip_code in {
        "oncor": "75901", "centerpoint": "77002",
        "aep": "79601", "tnmp": "76528", "lubbock": "79401"
    }.items():
        payload = {
            "postal_code": zip_code,
            "promo_code": ATLANTIC_PROMO,
            "commodity": "Electric",
        }
        try:
            r = requests.post(f"{ATLANTIC_API_BASE}/GetRates",
                            json={"request": payload},
                            auth=auth, headers=headers, timeout=15)
            if r.status_code != 200:
                print(f"  Atlantic {area_key}: HTTP {r.status_code} — {r.text[:150]}")
                continue
            data = r.json()
            if data.get("status_code") != 200:
                print(f"  Atlantic {area_key}: API error — {data.get('message','')[:100]}")
                continue
        except Exception as e:
            print(f"  Atlantic API error ({area_key}): {e}")
            continue

        offers = data.get("response", [])
        # Debug first area to verify rate format
        if area_key == "oncor" and offers:
            o = offers[0]
            print(f"    Atlantic debug: term={o.get('term')} rate_average_2000={o.get('rate_average_2000')} plan={o.get('plan_display_name')}")
        area_count = 0
        for o in offers:
            try:
                term = int(o.get("term", 0))
                raw = float(o.get("rate_average_2000", 0))
                # If rate is < 5 it's a decimal (e.g. 0.158) needing *100, else already in cents
                rate = round(raw * 100 if raw < 5 else raw, 1)
            except (ValueError, TypeError):
                continue
            if term < 12 or rate <= 0:
                continue
            # Skip non-electric plans
            if "gas" in (o.get("plan_name") or "").lower():
                continue
            try:
                renewable = int(float(o.get("renewable_percent", 0)))
            except (ValueError, TypeError):
                renewable = 0
            fee = money(o.get("cancellation_fee_amount"))
            ftype = (o.get("cancellation_fee_type") or "").lower()
            etf = ""
            if fee:
                etf = f"${fee:,.0f} per month left" if "month" in ftype else f"${fee:,.0f}"
            plans.append(add_points({
                "supplier":      "Atlantex Power",
                "term":          term,
                "rate":          rate,
                "renewable_pct": renewable,
                "enroll_url":    enroll,
                "logo":          logo,
                "service_area":  area_key,
                "plan_name":     o.get("plan_display_name", ""),
                "source":        "atlantic_api",
            }, cents(o.get("rate_average_500"), 5), cents(o.get("rate_average_1000"), 5),
               cents(o.get("rate_average_2000"), 5), etf=etf,
               efl=o.get("efl_link"), tos=o.get("tos_link"), yrac=o.get("yrac_link")))
            area_count += 1
        if area_count > 0:
            print(f"  Atlantic {area_key}: {area_count} plans")

    print(f"  Atlantic API total: {len(plans)} plans")
    return plans


def fetch_apge_plans():
    """Fetch APG&E rates from their Mass Market API.
    
    Uses POST /v1/OfferLookup per LDC.
    pricePerKilowattHour field is already in cents (e.g. 13.2).
    DisplayPricePerKilowattHour2000 is the all-in rate at 2000 kWh.
    """
    logo    = "https://amerigyenergy.com/wp-content/uploads/2021/01/APGE2_result-e1611274352488.jpg"
    enroll  = "https://www.apge.com/amerigy"
    headers = {"ApiKey": APGE_API_KEY, "Content-Type": "application/json"}
    plans   = []

    for ldc, area_key in APGE_LDC_TO_AREA.items():
        payload = {
            "CampaignName": APGE_CAMPAIGN,
            "DeploymentEndpointName": "API",
            "Ldc": ldc,
            "IsRenewal": False,
        }
        try:
            r = requests.post(APGE_API_URL, json=payload, headers=headers, timeout=15)
            print(f"  APG&E {ldc}: HTTP {r.status_code}, {len(r.content)} bytes")
            if r.status_code != 200:
                print(f"    Response: {r.text[:300]}")
                continue
            data = r.json()
        except Exception as e:
            print(f"  APG&E API error ({ldc}): {e}")
            continue

        offers = (data.get("data") or {}).get("availableCampaignOffers", [])
        area_count = 0
        for o in offers:
            try:
                term = int(o.get("term", 0))
                # Use 2000 kWh display price if available, otherwise pricePerKilowattHour
                rate = float(o.get("displayPricePerKilowattHour2000") or o.get("pricePerKilowattHour") or 0)
                rate = round(rate, 1)
            except (ValueError, TypeError):
                continue
            if term < 12 or rate <= 0:
                continue
            try:
                renewable = int(float(o.get("greenPercentage", 0)))
            except (ValueError, TypeError):
                renewable = 0

            etfv = money(o.get("etfValue"))
            etft = (o.get("etfType") or "").lower()
            etf = ""
            if etfv:
                etf = f"${etfv:,.0f} per month left" if "month" in etft else f"${etfv:,.0f}"
            plans.append(add_points({
                "supplier":      "APG&E",
                "term":          term,
                "rate":          rate,
                "renewable_pct": renewable,
                "enroll_url":    enroll,
                "logo":          logo,
                "service_area":  area_key,
                "plan_name":     o.get("name", ""),
                "source":        "apge_api",
            }, cents(o.get("displayPricePerKilowattHour500")),
               cents(o.get("displayPricePerKilowattHour1000")),
               cents(o.get("displayPricePerKilowattHour2000")), etf=etf))
            if o.get("promotionName") or "credit" in (o.get("esgPricePlan") or "").lower():
                plans[-1]["usage_sensitive"] = True
            area_count += 1
        print(f"  APG&E {ldc}: {area_count} plans")

    print(f"  APG&E API total: {len(plans)} plans")
    return plans


def fetch_all_ptc_plans():
    """Download full Texas plan database from Power to Choose CSV export.
    
    Returns list of dicts with keys matching CSV columns, or empty list on failure.
    CSV columns include: zip_code, company_name, plan_name, term_value,
    price_kwh, renewable_energy_credit, tdu_company_name, plan_type_name, etc.
    """
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept": "text/csv,text/plain,*/*",
        "Referer": "https://www.powertochoose.org/",
    }
    try:
        r = requests.get(PTC_CSV_URL, headers=headers, timeout=30)
        r.raise_for_status()
        print(f"  PTC CSV: HTTP {r.status_code}, {len(r.content):,} bytes")

        # Parse CSV
        import csv, io
        text = r.content.decode("utf-8-sig")  # strip BOM if present
        reader = csv.DictReader(io.StringIO(text))
        plans = list(reader)
        print(f"  PTC CSV: {len(plans):,} total plans in database")
        return plans
    except Exception as e:
        print(f"  PTC CSV fetch failed: {e}")
        return []


def process_ptc_plans(raw_plans, exclude=None):
    """Filter CSV plans for our suppliers across all service areas.
    
    CSV columns use bracketed names e.g. [RepCompany], [TduCompanyName], [kwh2000].
    """
    best = {}  # (display_name, term, area_key) -> plan dict (keep lowest rate)

    excl = [x.lower() for x in (exclude or [])]
    for p in raw_plans:
        company = (p.get("[RepCompany]") or "").strip()
        config = match_supplier(company)
        if not config:
            continue
        if any(x in config["display_name"].lower() for x in excl):
            continue

        # Map TDU to service area
        tdu = (p.get("[TduCompanyName]") or "").lower().strip()
        area_key = TDU_TO_AREA.get(tdu)
        if not area_key:
            continue

        term_raw = p.get("[TermValue]") or "0"
        try:
            term = int(float(str(term_raw).strip()))
        except (ValueError, TypeError):
            continue
        if term <= 0:
            continue

        # [kwh2000] = all-in rate at 2000 kWh as decimal (e.g. 0.1021 = 10.21¢/kWh)
        rate_raw = p.get("[kwh2000]") or "0"
        try:
            rate = round(float(str(rate_raw).strip()) * 100, 1)
        except (ValueError, TypeError):
            continue
        if rate <= 0:
            continue

        key = (config["display_name"], term, area_key)
        if key in best and rate >= best[key]["rate"]:
            continue

        renewable_raw = p.get("[Renewable]") or "0"
        try:
            renewable = int(float(str(renewable_raw).strip()))
        except (ValueError, TypeError):
            renewable = 0
        renewable = config.get("renewable_pct_override") or renewable

        plan = {
            "supplier":      config["display_name"],
            "term":          term,
            "rate":          rate,
            "renewable_pct": renewable,
            "enroll_url":    config["enroll_url"],
            "logo":          config["logo"],
            "service_area":  area_key,
            "plan_name":     (p.get("[Product]") or "").strip(),
            "source":        "powertochoose",
        }
        if "base_fee_note" in config:
            plan["base_fee_note"] = config["base_fee_note"]
        fee = money(p.get("[CancelFee]"))
        add_points(plan, cents(p.get("[kwh500]"), 5), cents(p.get("[kwh1000]"), 5),
                   cents(p.get("[kwh2000]"), 5), etf=(f"${fee:,.0f}" if fee else ""),
                   efl=p.get("[FactsURL]"), tos=p.get("[TermsURL]"), yrac=p.get("[YRACURL]"))
        if (p.get("[MinUsageFeesCredits]") or "").strip().lower() in ("true", "1", "yes"):
            plan["usage_sensitive"] = True

        best[key] = plan

    return list(best.values())


# ── MANUAL FALLBACK RATES ──────────────────────────────────────────────────────
# Used only if Power to Choose API is unreachable.
# Last verified: March 2026, Oncor service area at 2000 kWh/mo.
FALLBACK_PLANS = [
    # BKV Energy
    {"supplier": "BKV Energy", "term": 6,  "rate": 14.7, "renewable_pct": 0,
     "enroll_url": "https://enroll.bkvenergy.com/Home/Promo?Promocode=AFFAME0001",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2023/09/BKV_Logo_Vertical_RGB.png"},
    {"supplier": "BKV Energy", "term": 7,  "rate": 14.7, "renewable_pct": 0,
     "enroll_url": "https://enroll.bkvenergy.com/Home/Promo?Promocode=AFFAME0001",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2023/09/BKV_Logo_Vertical_RGB.png"},
    {"supplier": "BKV Energy", "term": 8,  "rate": 14.5, "renewable_pct": 0,
     "enroll_url": "https://enroll.bkvenergy.com/Home/Promo?Promocode=AFFAME0001",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2023/09/BKV_Logo_Vertical_RGB.png"},
    {"supplier": "BKV Energy", "term": 9,  "rate": 14.4, "renewable_pct": 0,
     "enroll_url": "https://enroll.bkvenergy.com/Home/Promo?Promocode=AFFAME0001",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2023/09/BKV_Logo_Vertical_RGB.png"},
    {"supplier": "BKV Energy", "term": 12, "rate": 14.7, "renewable_pct": 0,
     "enroll_url": "https://enroll.bkvenergy.com/Home/Promo?Promocode=AFFAME0001",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2023/09/BKV_Logo_Vertical_RGB.png"},
    {"supplier": "BKV Energy", "term": 15, "rate": 14.7, "renewable_pct": 0,
     "enroll_url": "https://enroll.bkvenergy.com/Home/Promo?Promocode=AFFAME0001",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2023/09/BKV_Logo_Vertical_RGB.png"},
    {"supplier": "BKV Energy", "term": 18, "rate": 15.7, "renewable_pct": 0,
     "enroll_url": "https://enroll.bkvenergy.com/Home/Promo?Promocode=AFFAME0001",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2023/09/BKV_Logo_Vertical_RGB.png"},
    {"supplier": "BKV Energy", "term": 24, "rate": 15.8, "renewable_pct": 0,
     "enroll_url": "https://enroll.bkvenergy.com/Home/Promo?Promocode=AFFAME0001",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2023/09/BKV_Logo_Vertical_RGB.png"},
    {"supplier": "BKV Energy", "term": 36, "rate": 15.7, "renewable_pct": 0,
     "enroll_url": "https://enroll.bkvenergy.com/Home/Promo?Promocode=AFFAME0001",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2023/09/BKV_Logo_Vertical_RGB.png"},
    # APG&E
    {"supplier": "APG&E", "term": 3,  "rate": 11.3, "renewable_pct": 6,
     "enroll_url": "https://www.apge.com/amerigy",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2021/01/APGE2_result-e1611274352488.jpg"},
    {"supplier": "APG&E", "term": 6,  "rate": 14.5, "renewable_pct": 6,
     "enroll_url": "https://www.apge.com/amerigy",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2021/01/APGE2_result-e1611274352488.jpg"},
    {"supplier": "APG&E", "term": 12, "rate": 14.0, "renewable_pct": 6,
     "enroll_url": "https://www.apge.com/amerigy",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2021/01/APGE2_result-e1611274352488.jpg"},
    {"supplier": "APG&E", "term": 15, "rate": 13.8, "renewable_pct": 6,
     "enroll_url": "https://www.apge.com/amerigy",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2021/01/APGE2_result-e1611274352488.jpg"},
    {"supplier": "APG&E", "term": 18, "rate": 14.4, "renewable_pct": 6,
     "enroll_url": "https://www.apge.com/amerigy",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2021/01/APGE2_result-e1611274352488.jpg"},
    {"supplier": "APG&E", "term": 24, "rate": 14.3, "renewable_pct": 6,
     "enroll_url": "https://www.apge.com/amerigy",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2021/01/APGE2_result-e1611274352488.jpg"},
    {"supplier": "APG&E", "term": 36, "rate": 14.5, "renewable_pct": 6,
     "enroll_url": "https://www.apge.com/amerigy",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2021/01/APGE2_result-e1611274352488.jpg"},
    # Chariot Energy
    {"supplier": "Chariot Energy", "term": 12, "rate": 13.8, "renewable_pct": 100,
     "enroll_url": "https://signup.chariotenergy.com/Home/?Promocode=AMERIGY050",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2020/03/chariot.png"},
    {"supplier": "Chariot Energy", "term": 15, "rate": 14.9, "renewable_pct": 100,
     "enroll_url": "https://signup.chariotenergy.com/Home/?Promocode=AMERIGY050",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2020/03/chariot.png"},
    {"supplier": "Chariot Energy", "term": 18, "rate": 14.8, "renewable_pct": 100,
     "enroll_url": "https://signup.chariotenergy.com/Home/?Promocode=AMERIGY050",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2020/03/chariot.png"},
    {"supplier": "Chariot Energy", "term": 24, "rate": 13.9, "renewable_pct": 100,
     "enroll_url": "https://signup.chariotenergy.com/Home/?Promocode=AMERIGY050",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2020/03/chariot.png"},
    {"supplier": "Chariot Energy", "term": 36, "rate": 14.2, "renewable_pct": 100,
     "enroll_url": "https://signup.chariotenergy.com/Home/?Promocode=AMERIGY050",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2020/03/chariot.png"},
    # Clean Sky Energy
    {"supplier": "Clean Sky Energy", "term": 6,  "rate": 14.0, "renewable_pct": 100,
     "enroll_url": "https://signup.cleanskyenergy.com/zipcode?promocode=AMER",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2025/02/logo.svg"},
    {"supplier": "Clean Sky Energy", "term": 12, "rate": 14.0, "renewable_pct": 100,
     "enroll_url": "https://signup.cleanskyenergy.com/zipcode?promocode=AMER",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2025/02/logo.svg"},
    {"supplier": "Clean Sky Energy", "term": 24, "rate": 14.0, "renewable_pct": 100,
     "enroll_url": "https://signup.cleanskyenergy.com/zipcode?promocode=AMER",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2025/02/logo.svg"},
    # Atlantex Power
    {"supplier": "Atlantex Power", "term": 12, "rate": 14.9, "renewable_pct": 0,
     "enroll_url": "https://enroll.atlantexpower.com/Enrollment/Default.aspx?promoCode=AMERIGY",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2024/10/ae-texas-temp-logo.png"},
    {"supplier": "Atlantex Power", "term": 15, "rate": 13.8, "renewable_pct": 0,
     "enroll_url": "https://enroll.atlantexpower.com/Enrollment/Default.aspx?promoCode=AMERIGY",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2024/10/ae-texas-temp-logo.png"},
    {"supplier": "Atlantex Power", "term": 24, "rate": 14.5, "renewable_pct": 0,
     "enroll_url": "https://enroll.atlantexpower.com/Enrollment/Default.aspx?promoCode=AMERIGY",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2024/10/ae-texas-temp-logo.png"},
    {"supplier": "Atlantex Power", "term": 36, "rate": 14.8, "renewable_pct": 0,
     "enroll_url": "https://enroll.atlantexpower.com/Enrollment/Default.aspx?promoCode=AMERIGY",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2024/10/ae-texas-temp-logo.png"},
    # Think Energy
    {"supplier": "Think Energy", "term": 12, "rate": 14.3, "renewable_pct": 0,
     "base_fee_note": "+$4.95/mo base fee",
     "enroll_url": "http://enroll.thinkenergy.com/?referralType=amerigy",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2024/08/think-ntx.e2c6be7f.png"},
    {"supplier": "Think Energy", "term": 36, "rate": 15.0, "renewable_pct": 0,
     "base_fee_note": "+$4.95/mo base fee",
     "enroll_url": "http://enroll.thinkenergy.com/?referralType=amerigy",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2024/08/think-ntx.e2c6be7f.png"},
    # Frontier Utilities
    {"supplier": "Frontier Utilities", "term": 12, "rate": 15.8, "renewable_pct": 0,
     "enroll_url": "http://www.FrontierUtilities.com/Amerigy",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2020/03/Frontier-Utilities.jpg"},
    {"supplier": "Frontier Utilities", "term": 24, "rate": 16.0, "renewable_pct": 0,
     "enroll_url": "http://www.FrontierUtilities.com/Amerigy",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2020/03/Frontier-Utilities.jpg"},
    # Payless Power
    {"supplier": "Payless Power", "term": 6,  "rate": 16.7, "renewable_pct": 0,
     "enroll_url": "https://account.paylesspower.com/enroll/318875",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2021/11/payless-power-logo.png"},
    {"supplier": "Payless Power", "term": 12, "rate": 16.7, "renewable_pct": 0,
     "enroll_url": "https://account.paylesspower.com/enroll/318875",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2021/11/payless-power-logo.png"},
    # Ironhorse Power
    {"supplier": "Ironhorse Power", "term": 3,  "rate": 13.0, "renewable_pct": 0,
     "enroll_url": "https://signup.ironhorsepowerservices.com/Amerigy",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2024/10/Ironhorse.svg"},
    {"supplier": "Ironhorse Power", "term": 6,  "rate": 15.7, "renewable_pct": 0,
     "enroll_url": "https://signup.ironhorsepowerservices.com/Amerigy",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2024/10/Ironhorse.svg"},
    {"supplier": "Ironhorse Power", "term": 9,  "rate": 15.1, "renewable_pct": 0,
     "enroll_url": "https://signup.ironhorsepowerservices.com/Amerigy",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2024/10/Ironhorse.svg"},
    {"supplier": "Ironhorse Power", "term": 12, "rate": 15.1, "renewable_pct": 0,
     "enroll_url": "https://signup.ironhorsepowerservices.com/Amerigy",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2024/10/Ironhorse.svg"},
    {"supplier": "Ironhorse Power", "term": 15, "rate": 14.8, "renewable_pct": 0,
     "enroll_url": "https://signup.ironhorsepowerservices.com/Amerigy",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2024/10/Ironhorse.svg"},
    {"supplier": "Ironhorse Power", "term": 24, "rate": 15.5, "renewable_pct": 0,
     "enroll_url": "https://signup.ironhorsepowerservices.com/Amerigy",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2024/10/Ironhorse.svg"},
    {"supplier": "Ironhorse Power", "term": 36, "rate": 15.7, "renewable_pct": 0,
     "enroll_url": "https://signup.ironhorsepowerservices.com/Amerigy",
     "logo": "https://amerigyenergy.com/wp-content/uploads/2024/10/Ironhorse.svg"},
]


# ── THINK ENERGY (Amerigy referral link: enroll.thinkenergy.com/?referralType=amerigy) ──
THINK_API_URL = "https://api.thinkenergy.onproton.io/enrollment/get_tdsps_and_offers"
THINK_CHANNEL = "amerigy"
THINK_TDSP_TO_AREA = {
    "oncor": "oncor", "centerpoint": "centerpoint", "aep": "aep",
    "tnmp": "tnmp", "texas-new mexico": "tnmp", "lubbock": "lubbock",
}
AREA_ZIPS = {
    "oncor": ["75901"], "centerpoint": ["77002"], "aep": ["79601", "78401"],
    "tnmp": ["76528"], "lubbock": ["79401"],
}


def _think_area(tdsp):
    t = ((tdsp.get("edi_name") or "") + " " + (tdsp.get("name") or "")).lower()
    for k, v in THINK_TDSP_TO_AREA.items():
        if k in t:
            return v
    return None


def fetch_think_plans():
    """Think Energy offers exactly as the Amerigy referral link shows them."""
    cfg = SUPPLIER_CONFIG["think energy"]
    plans, seen = [], set()
    for area_key, zips in AREA_ZIPS.items():
        for z in zips:
            try:
                r = requests.post(THINK_API_URL, timeout=20, json={
                    "postal_code": z, "promoCode": "default", "locale": "en",
                    "sales_channel": THINK_CHANNEL})
                if r.status_code != 200:
                    print(f"  Think {z}: HTTP {r.status_code}")
                    continue
                data = r.json()
            except Exception as e:
                print(f"  Think {z}: {e}")
                continue
            for t in data.get("tdsps") or []:
                area = _think_area(t) or area_key
                for o in t.get("offers") or []:
                    if (o.get("product_type") or "").lower() != "fixed":
                        continue
                    try:
                        term = int(o.get("term_months") or 0)
                    except ValueError:
                        continue
                    if term < 12:
                        continue
                    key = (area, o.get("rate_id"))
                    if key in seen:
                        continue
                    seen.add(key)
                    try:
                        disp = json.loads(o.get("display") or "{}")
                        bill = json.loads(o.get("billing") or "{}")
                        meta = json.loads(o.get("meta_data") or "{}")
                    except ValueError:
                        disp, bill, meta = {}, {}, {}
                    avg = disp.get("average_rate") or {}
                    p5, p10, p20 = cents(avg.get("500kWh")), cents(avg.get("1000kWh")), cents(avg.get("2000kWh"))
                    if not p20:
                        continue
                    etf_d = bill.get("early_termination_fee") or {}
                    etf = money(etf_d.get("amount"))
                    etf_txt = ""
                    if etf:
                        etf_txt = f"${etf:,.0f} per month left" if "month" in str(etf_d.get("type", "")).lower() else f"${etf:,.0f}"
                    docs = {}
                    try:
                        for d in json.loads(o.get("documents") or "[]"):
                            docs[(d.get("name") or "").upper()] = d.get("location")
                    except ValueError:
                        pass
                    plan = add_points({
                        "supplier": "Think Energy", "term": term, "rate": round(p20, 1),
                        "renewable_pct": int(meta.get("green_percentage") or 0),
                        "enroll_url": cfg["enroll_url"], "logo": cfg["logo"],
                        "service_area": area, "plan_name": o.get("name", ""),
                        "source": "think_api",
                    }, p5, p10, p20, etf=etf_txt,
                       efl=docs.get("EFL"), tos=docs.get("TOS"), yrac=docs.get("YRAC"))
                    # Thermostat plans carry a monthly bill credit and need a smart thermostat
                    if "thermostat" in (o.get("name") or "").lower():
                        plan["usage_sensitive"] = True
                    plans.append(plan)
    print(f"  Think API total: {len(plans)} plans")
    return plans


# ── PAYLESS POWER (Amerigy agent link: account.paylesspower.com/enroll/318875) ──
PAYLESS_BASE = "https://account.paylesspower.com/api/enrollment"
PAYLESS_AGENT = "318875"
PAYLESS_UTIL_TO_AREA = {"onc": "oncor", "ctp": "centerpoint", "aen": "aep", "aec": "aep",
                        "tnm": "tnmp", "lub": "lubbock"}


def fetch_payless_plans():
    """Payless Power products as the Amerigy agent link (318875) shows them."""
    cfg = SUPPLIER_CONFIG["payless power"]
    H = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
    plans, done = [], set()
    for area_key, zips in AREA_ZIPS.items():
        for z in zips:
            try:
                utils = requests.get(f"{PAYLESS_BASE}/utilities", params={"zipCode": z}, headers=H, timeout=20).json()
            except Exception as e:
                print(f"  Payless {z}: {e}")
                continue
            for u in (utils if isinstance(utils, list) else []):
                uid = u.get("id")
                if not uid or uid in done:
                    continue
                done.add(uid)
                area = PAYLESS_UTIL_TO_AREA.get(uid, area_key)
                try:
                    prods = requests.get(f"{PAYLESS_BASE}/products", headers=H, timeout=20, params={
                        "utilityId": uid, "agentId": PAYLESS_AGENT, "languageId": "en"}).json()
                except Exception as e:
                    print(f"  Payless {uid}: {e}")
                    continue
                if not isinstance(prods, list):
                    print(f"  Payless {uid}: no products ({str(prods)[:80]})")
                    continue
                for p in prods:
                    if not isinstance(p, dict):
                        continue
                    try:
                        term = int(p.get("term") or 0)
                    except ValueError:
                        continue
                    if term < 12:
                        continue
                    pr = p.get("price") or {}
                    p5, p10, p20 = (cents(pr.get("price500Kwh"), 5), cents(pr.get("price1000Kwh"), 5),
                                    cents(pr.get("price2000Kwh"), 5))
                    if not p20:
                        continue
                    etf = money(p.get("earlyTerminationFee"))
                    docs = {}
                    for d in p.get("documents") or []:
                        if (d.get("languageId") or "en") == "en":
                            docs.setdefault((d.get("documentTypeId") or "").upper(), d.get("documentURL"))
                    name = (p.get("name") or "").title().replace(" - ", " ")
                    plan = add_points({
                        "supplier": "Payless Power", "term": term, "rate": round(p20, 1),
                        "renewable_pct": 100 if p.get("green") else 0,
                        "enroll_url": cfg["enroll_url"], "logo": cfg["logo"],
                        "service_area": area, "plan_name": name,
                        "source": "payless_api",
                    }, p5, p10, p20, etf=(f"${etf:,.0f}" if etf else ""),
                       efl=docs.get("EFL"), tos=docs.get("TOS"), yrac=docs.get("YRAC"))
                    if money(pr.get("monthlyCreditAmount")):
                        plan["usage_sensitive"] = True
                    plans.append(plan)
    print(f"  Payless API total: {len(plans)} plans")
    return plans


# ── MAIN BUILD FUNCTION ────────────────────────────────────────────────────────

def build_rates_json():
    # Every price comes from the supplier's own Amerigy broker feed or Amerigy
    # referral link, so what a shopper sees is what that link offers.
    # Power to Choose is no longer used for prices.
    plans = []
    for label, fn in [("BKV", fetch_bkv_plans), ("Chariot", fetch_chariot_plans),
                      ("Atlantex", fetch_atlantic_plans), ("APG&E", fetch_apge_plans),
                      ("Think Energy", fetch_think_plans), ("Payless Power", fetch_payless_plans)]:
        print(f"Fetching {label} rates (Amerigy link)...")
        try:
            plans += fn()
        except Exception as e:
            print(f"  {label} failed: {e}")
    live_count = len(plans)
    if plans:
        areas_live = list(SERVICE_AREA_LABELS.values())
        areas_fallback = []
    else:
        print("  No live supplier data — using manual fallback")
        plans = [p for p in FALLBACK_PLANS if p.get("supplier") != "Frontier Utilities"]
        areas_live = []
        areas_fallback = list(SERVICE_AREA_LABELS.values())

    # Remove plans under 12 months — Amerigy focuses on longer-term contracts
    plans = [p for p in plans if p["term"] >= 12]

    # Drop exact repeats (same supplier, plan, term, area and prices)
    seen, unique = set(), []
    for p in plans:
        k = (p["supplier"], p.get("plan_name"), p["term"], p.get("service_area"),
             p.get("p500"), p.get("p1000"), p.get("p2000"), p["rate"])
        if k not in seen:
            seen.add(k)
            unique.append(p)
    plans = unique

    plans.sort(key=lambda x: (x["rate"], x["term"]))

    now = datetime.now(timezone.utc)
    output = {
        "updated_at":           now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "updated_display":      now.strftime("%I:%M %p UTC, %B %d, %Y").lstrip("0").replace(" 0", " "),
        "source":               "amerigy_links" if live_count else "fallback",
        "service_areas_live":   areas_live,
        "service_areas_fallback": areas_fallback,
        "usage_kwh":            2000,
        "live_plans":           live_count,
        "total_plans":          len(plans),
        "plans":                plans,
    }

    with open("rates.json", "w") as f:
        json.dump(output, f, indent=2)

    # Bake the rates into index.html so the page (and Google) gets real prices
    # without waiting on a second request.
    try:
        import prerender
        prerender.bake("index.html", output)
    except Exception as e:
        print(f"  Pre-render skipped: {e}")

    print(f"\n✓ rates.json written: {len(plans)} plans ({len(plans)} live, 0 fallback)")
    print(f"  Updated: {output['updated_display']}")


if __name__ == "__main__":
    build_rates_json()
