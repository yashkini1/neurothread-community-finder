
from __future__ import annotations

import asyncio
import csv
import io
import math
import os
import re
import time
from collections import defaultdict
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

load_dotenv()

app = FastAPI(title="NeuroThread Community Finder", version="1.0.0")

GOOGLE_KEY = os.getenv("GOOGLE_MAPS_API_KEY", "").strip()
ALLOW_EMAIL_LOOKUP = os.getenv("ALLOW_EMAIL_LOOKUP", "true").lower() in {"1", "true", "yes", "on"}
USER_AGENT = os.getenv(
    "USER_AGENT",
    "NeuroThreadCommunityFinder/1.0 (+https://www.braininspiredlearning.com/)"
)

GOOGLE_TEXT_SEARCH = "https://places.googleapis.com/v1/places:searchText"
NOMINATIM_SEARCH = "https://nominatim.openstreetmap.org/search"

SEARCH_TERMS = {
    "senior_center": "senior center",
    "retirement": "retirement community",
    "assisted_living": "assisted living",
    "memory_care": "memory care",
    "nursing_home": "nursing home",
}

_cache: dict[str, tuple[float, object]] = {}
CACHE_TTL = 60 * 60 * 12

EMAIL_RE = re.compile(r'(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b')

BAD_EMAIL_PARTS = {
    "example.com", "sentry.io", "wixpress.com", "cloudflare.com", "wordpress.com",
    "godaddy.com", "domain.com", "privacy", "noreply", "no-reply", "donotreply",
    "do-not-reply", "webmaster@", "abuse@", "legal@", "privacy@"
}

CONTACT_KEYWORDS = [
    "activities", "activity", "life enrichment", "lifestyle", "volunteer", "volunteering",
    "community relations", "community", "outreach", "programming", "programs",
    "resident engagement", "engagement", "events", "recreation", "recreational",
    "executive director", "director", "marketing", "contact", "staff", "team", "about"
]

EMAIL_PRIORITY = [
    ("activities", 100), ("activity", 95), ("lifeenrichment", 95), ("life.enrichment", 95),
    ("lifestyle", 90), ("volunteer", 90), ("communityrelations", 85),
    ("community.relations", 85), ("outreach", 80), ("program", 75), ("events", 70),
    ("recreation", 70), ("engagement", 70), ("director", 60), ("marketing", 55),
    ("info", 35), ("hello", 30), ("contact", 30)
]


def cache_get(key: str):
    hit = _cache.get(key)
    if not hit:
        return None
    ts, value = hit
    if time.time() - ts > CACHE_TTL:
        _cache.pop(key, None)
        return None
    return value


def cache_set(key: str, value):
    _cache[key] = (time.time(), value)


def haversine_miles(lat1, lon1, lat2, lon2):
    r = 3958.7613
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


async def geocode(place: str) -> dict:
    key = f"geo:{place.strip().lower()}"
    cached = cache_get(key)
    if cached:
        return cached

    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    params = {
        "q": place,
        "format": "jsonv2",
        "limit": 1,
        "countrycodes": "us",
        "addressdetails": 1,
    }
    try:
        async with httpx.AsyncClient(timeout=15, headers=headers, follow_redirects=True) as client:
            r = await client.get(NOMINATIM_SEARCH, params=params)
            r.raise_for_status()
            rows = r.json()
    except Exception as exc:
        raise HTTPException(502, "Could not locate that city or ZIP code right now.") from exc

    if not rows:
        raise HTTPException(404, "Location not found. Try a city + state or a 5-digit ZIP code.")

    row = rows[0]
    result = {
        "lat": float(row["lat"]),
        "lon": float(row["lon"]),
        "display_name": row.get("display_name", place),
    }
    cache_set(key, result)
    return result


def google_headers(field_mask: str):
    return {
        "Content-Type": "application/json",
        "X-Goog-Api-Key": GOOGLE_KEY,
        "X-Goog-FieldMask": field_mask,
    }


async def google_text_search(client, query: str, center: dict, radius_m: float):
    field_mask = ",".join([
        "places.id",
        "places.displayName",
        "places.formattedAddress",
        "places.location",
        "places.nationalPhoneNumber",
        "places.websiteUri",
        "places.googleMapsUri",
        "places.businessStatus",
        "places.primaryTypeDisplayName",
        "places.types",
    ])
    payload = {
        "textQuery": query,
        "pageSize": 20,
        "languageCode": "en",
        "regionCode": "US",
        "locationBias": {
            "circle": {
                "center": {
                    "latitude": center["lat"],
                    "longitude": center["lon"],
                },
                "radius": min(float(radius_m), 50000.0),
            }
        },
    }
    r = await client.post(
        GOOGLE_TEXT_SEARCH,
        headers=google_headers(field_mask),
        json=payload,
    )
    if r.status_code == 403:
        detail = ""
        try:
            detail = r.json().get("error", {}).get("message", "")
        except Exception:
            pass
        raise HTTPException(
            503,
            "Google Places rejected the API key. Make sure Places API (New) is enabled and billing is active."
            + (f" Google says: {detail}" if detail else "")
        )
    if r.status_code == 429:
        raise HTTPException(503, "Google Places rate limit reached. Please try again shortly.")
    if r.status_code >= 400:
        try:
            detail = r.json().get("error", {}).get("message", "")
        except Exception:
            detail = r.text[:300]
        raise HTTPException(502, f"Google Places search failed. {detail}".strip())
    return r.json().get("places", [])


def normalize_google_place(p: dict, center: dict, category_hint: str):
    loc = p.get("location") or {}
    lat = loc.get("latitude")
    lon = loc.get("longitude")
    name = (p.get("displayName") or {}).get("text")
    if lat is None or lon is None or not name:
        return None

    primary = (p.get("primaryTypeDisplayName") or {}).get("text")
    return {
        "id": p.get("id"),
        "name": name,
        "address": p.get("formattedAddress") or "",
        "lat": float(lat),
        "lon": float(lon),
        "distance_miles": round(
            haversine_miles(center["lat"], center["lon"], float(lat), float(lon)), 1
        ),
        "phone": p.get("nationalPhoneNumber"),
        "website": p.get("websiteUri"),
        "google_maps_url": p.get("googleMapsUri"),
        "business_status": p.get("businessStatus"),
        "category": category_hint,
        "category_label": SEARCH_TERMS.get(category_hint, category_hint).title(),
        "primary_type": primary,
        "source": "Google Places",
        "email": None,
        "email_source_url": None,
        "email_confidence": None,
    }


async def search_google(place: str, center: dict, radius_miles: float, categories: list[str]):
    if not GOOGLE_KEY or GOOGLE_KEY == "PASTE_YOUR_KEY_HERE":
        raise HTTPException(
            503,
            "Google Places is not configured yet. Add your GOOGLE_MAPS_API_KEY to the .env file, then restart the app."
        )

    radius_m = radius_miles * 1609.344
    async with httpx.AsyncClient(timeout=25, follow_redirects=True) as client:
        tasks = []
        task_categories = []
        for cat in categories:
            term = SEARCH_TERMS.get(cat)
            if not term:
                continue
            tasks.append(google_text_search(client, f"{term} near {place}", center, radius_m))
            task_categories.append(cat)

        batches = await asyncio.gather(*tasks)

    by_id = {}
    category_sets = defaultdict(set)

    for cat, batch in zip(task_categories, batches):
        for raw in batch:
            item = normalize_google_place(raw, center, cat)
            if not item:
                continue
            if item["business_status"] == "CLOSED_PERMANENTLY":
                continue
            # Text Search uses location bias rather than a hard radius. Apply our own hard filter.
            if item["distance_miles"] > radius_miles + 0.2:
                continue
            pid = item["id"] or f'{item["name"]}|{item["address"]}'
            category_sets[pid].add(cat)
            if pid not in by_id:
                by_id[pid] = item

    results = list(by_id.values())
    for item in results:
        pid = item["id"] or f'{item["name"]}|{item["address"]}'
        cats = sorted(category_sets[pid])
        item["categories"] = cats
        item["category_labels"] = [SEARCH_TERMS[c].title() for c in cats]

    results.sort(key=lambda x: (x["distance_miles"], x["name"].lower()))
    return results


def normalized_domain(url: str):
    try:
        host = urlparse(url).hostname or ""
        return host.lower().removeprefix("www.")
    except Exception:
        return ""


def same_site(base: str, candidate: str):
    a, b = normalized_domain(base), normalized_domain(candidate)
    return bool(a and b and (a == b or a.endswith("." + b) or b.endswith("." + a)))


def clean_email(raw: str):
    if not raw:
        return None
    e = raw.strip().strip(".,;:()[]<>").lower()
    if len(e) > 254 or "@" not in e:
        return None
    if any(bad in e for bad in BAD_EMAIL_PARTS):
        return None
    return e


def email_score(email: str, context: str = ""):
    score = 10
    local = email.split("@", 1)[0].replace("-", "").replace("_", "").lower()
    combined = (local + " " + context.lower()).replace("-", "").replace("_", "")
    for needle, points in EMAIL_PRIORITY:
        if needle.replace(" ", "") in combined.replace(" ", ""):
            score = max(score, points)
    if local in {"info", "hello", "contact"}:
        score = max(score, 35)
    return score


async def fetch_html(client: httpx.AsyncClient, url: str):
    try:
        r = await client.get(url)
    except Exception:
        return None, None
    if r.status_code >= 400:
        return None, str(r.url)
    ctype = r.headers.get("content-type", "").lower()
    if "text/html" not in ctype and "application/xhtml+xml" not in ctype and "text/plain" not in ctype:
        return None, str(r.url)
    return r.text[:1_500_000], str(r.url)


def extract_emails_from_html(html: str, page_url: str):
    soup = BeautifulSoup(html, "html.parser")
    found = {}

    for a in soup.select('a[href^="mailto:"]'):
        raw = a.get("href", "")[7:].split("?")[0]
        e = clean_email(raw)
        if e:
            context = a.get_text(" ", strip=True)
            found[e] = max(found.get(e, 0), email_score(e, context))

    text = soup.get_text(" ", strip=True)
    for raw in EMAIL_RE.findall(text):
        e = clean_email(raw)
        if e:
            # Capture nearby page text only loosely; exact DOM context isn't always available.
            found[e] = max(found.get(e, 0), email_score(e, text[:4000]))

    return found, soup


async def discover_public_email(website: str):
    if not ALLOW_EMAIL_LOOKUP:
        return {
            "email": None,
            "source_url": None,
            "confidence": None,
            "alternatives": [],
            "reason": "Email lookup is disabled.",
        }

    if not website:
        return {
            "email": None,
            "source_url": None,
            "confidence": None,
            "alternatives": [],
            "reason": "No official website was provided by the place database.",
        }

    if not website.startswith(("http://", "https://")):
        website = "https://" + website

    cache_key = f"email:{website}"
    cached = cache_get(cache_key)
    if cached:
        return cached

    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml",
    }

    candidates = []
    seen_urls = set()
    emails = {}

    async with httpx.AsyncClient(
        timeout=12,
        headers=headers,
        follow_redirects=True,
        limits=httpx.Limits(max_connections=8),
    ) as client:
        home_html, final_home = await fetch_html(client, website)
        if home_html:
            home_emails, soup = extract_emails_from_html(home_html, final_home or website)
            for e, score in home_emails.items():
                emails[e] = {
                    "score": score,
                    "source_url": final_home or website,
                }

            for a in soup.find_all("a", href=True):
                href = a.get("href", "")
                label = (a.get_text(" ", strip=True) + " " + href).lower()
                if any(k in label for k in CONTACT_KEYWORDS):
                    u = urljoin(final_home or website, href)
                    if same_site(final_home or website, u) and u not in seen_urls:
                        seen_urls.add(u)
                        # Contact/activity pages get a slight preference.
                        page_score = 15 if any(k in label for k in ["activity", "volunteer", "life enrichment", "community"]) else 5
                        candidates.append((page_score, u))

            # Common paths are useful when contact links are hidden in JS navigation.
            base = f"{urlparse(final_home or website).scheme}://{urlparse(final_home or website).netloc}"
            for path in ["/contact", "/contact-us", "/volunteer", "/activities", "/life-enrichment"]:
                u = urljoin(base, path)
                if u not in seen_urls:
                    seen_urls.add(u)
                    candidates.append((5, u))

        candidates.sort(reverse=True)
        for _, u in candidates[:7]:
            html, final_url = await fetch_html(client, u)
            if not html:
                continue
            page_emails, _ = extract_emails_from_html(html, final_url or u)
            for e, score in page_emails.items():
                score += 10  # Emails on an intentional contact page are stronger.
                old = emails.get(e)
                if not old or score > old["score"]:
                    emails[e] = {"score": score, "source_url": final_url or u}

    ranked = sorted(
        [{"email": e, **meta} for e, meta in emails.items()],
        key=lambda x: (-x["score"], x["email"])
    )

    if not ranked:
        result = {
            "email": None,
            "source_url": None,
            "confidence": None,
            "alternatives": [],
            "reason": "No public email was found on the facility's official website.",
        }
    else:
        best = ranked[0]
        confidence = "High" if best["score"] >= 80 else "Medium" if best["score"] >= 45 else "General"
        result = {
            "email": best["email"],
            "source_url": best["source_url"],
            "confidence": confidence,
            "alternatives": ranked[1:4],
            "reason": None,
        }

    cache_set(cache_key, result)
    return result


class EmailLookupRequest(BaseModel):
    website: str


@app.get("/api/config")
async def config():
    return {
        "google_configured": bool(GOOGLE_KEY and GOOGLE_KEY != "PASTE_YOUR_KEY_HERE"),
        "email_lookup_enabled": ALLOW_EMAIL_LOOKUP,
        "version": "1.0.0",
    }


@app.get("/api/search")
async def api_search(
    place: str = Query(..., min_length=2, max_length=120),
    radius_miles: float = Query(15, ge=1, le=30),
    categories: str = Query("senior_center,retirement,assisted_living,memory_care,nursing_home"),
):
    selected = [c.strip() for c in categories.split(",") if c.strip() in SEARCH_TERMS]
    if not selected:
        selected = list(SEARCH_TERMS)

    center = await geocode(place)
    cache_key = f"search:{place.lower()}:{radius_miles}:{','.join(sorted(selected))}"
    cached = cache_get(cache_key)
    if cached:
        return cached

    results = await search_google(place, center, radius_miles, selected)
    payload = {
        "center": center,
        "results": results,
        "count": len(results),
        "source": "Google Places",
    }
    cache_set(cache_key, payload)
    return payload


@app.post("/api/email")
async def api_email(req: EmailLookupRequest):
    return await discover_public_email(req.website)


@app.get("/")
async def index():
    return FileResponse("static/index.html")


app.mount("/static", StaticFiles(directory="static"), name="static")
