# NeuroThread Community Finder

Production-style local MVP for NeuroThread's student musician outreach program.

## What changed from the first prototype

The first prototype used OpenStreetMap facility tags and the public Overpass service for facility discovery. That was intentionally a zero-key MVP, but it is not reliable enough for a national student-facing program.

This version uses **Google Places API (New)** for the facility directory and uses a facility's **official website** only to find public contact email addresses.

## Features

- Search by U.S. city, state, or ZIP code
- 5–30 mile radius
- Senior center, retirement community, assisted living, memory care, and nursing home searches
- Real facility name, address, coordinates, official website, phone number, and Google Maps listing
- Hard distance filtering after Google search
- Deduplication across multiple community categories
- Automatic public-email discovery from official facility websites
- Preference for activity / life-enrichment / volunteer / outreach contacts where publicly listed
- Email source URL and confidence label
- One-click NeuroThread outreach-email composer
- CSV export
- API key remains server-side
- Graceful error messages instead of raw JSON/server errors
- In-memory caching to reduce repeat API usage during a session

## IMPORTANT: Google API key

Google Places requires a Google Maps Platform project with billing enabled.

Enable **Places API (New)** for the project.

Do NOT put the key into `static/index.html`. The provided app stores it in `.env`, where the browser cannot see it.

### Windows setup

1. Double-click `setup_windows.bat`.
2. Wait for Python packages to install.
3. Notepad will open `.env`.
4. Replace:
   `PASTE_YOUR_KEY_HERE`
   with your Google Maps Platform API key.
5. Save and close Notepad.
6. Double-click `start_windows.bat`.
7. Open `http://127.0.0.1:8000`.

## Manual setup

```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS/Linux:
source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env
# edit .env
uvicorn app:app --reload
```

## Email policy

The app does **not** invent or infer private email addresses.

It searches only pages reachable from the facility's publicly accessible official website, including likely contact, activities, life-enrichment, volunteer, staff, outreach, and program pages. Students should verify the recipient before sending.

If a public email cannot be found, the interface keeps the official website, phone number, and Google Maps listing available instead.

## Deployment

For a public NeuroThread site, do not deploy this development server directly.

Good options include Render, Railway, Fly.io, Google Cloud Run, or another host that supports Python web services and environment variables.

For production:
- set `GOOGLE_MAPS_API_KEY` as a host secret/environment variable
- restrict the Google key to the required Maps Platform APIs
- add persistent caching/database storage
- add a NeuroThread partner-verification table
- add rate limiting
- add analytics only with appropriate privacy notice
- consider a reviewed directory of successful senior-center contacts

## Suggested future NeuroThread layer

Once students begin performing, store only organization-level program data:

- Google Place ID
- facility name
- public contact channel
- whether NeuroThread has successfully partnered there
- number of verified NeuroThread performances
- date of most recent verified performance

Then the map can show a **NeuroThread Community Partner** badge without collecting resident data.
