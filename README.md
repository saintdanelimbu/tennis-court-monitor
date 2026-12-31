# LCSD SmartPLAY Tennis Court Discord Monitor

Monitors Hong Kong LCSD SmartPLAY tennis court availability using the official [DATA.GOV.HK Open Data API](https://data.gov.hk/en-data/dataset/hk-lcsd-facility-facility-tcvenue) (updated every 5 minutes) and sends Discord notifications when matching courts become available.

- **Zero dependencies**: Uses Python 3 standard library only.
- **No login / CAPTCHA / scraping**: Uses the official public Open Data feed, staying compliant with SmartPLAY's Conditions of Use.
- **Deduplicated alerts**: Tracks seen slots in `state.json` so you are only notified when a slot newly opens up.

## Quick Start

1. **Create a Discord Webhook**:
   - Open your Discord server -> **Channel Settings** (gear icon) -> **Integrations** -> **Webhooks** -> **New Webhook** -> **Copy Webhook URL**.

2. **List all LCSD tennis venues** (to find exact venue names):
   ```bash
   python3 monitor.py --list-venues
   ```

3. **Configure your filters**:
   ```bash
   cp config.example.json config.json
   ```
   Edit `config.json`:
   - `discord_webhook_url`: Your Discord webhook URL (or set `DISCORD_WEBHOOK_URL` environment variable).
   - `venues`: List of venue name substrings (English or Traditional Chinese, case-insensitive). Leave `[]` for all venues.
   - `districts`: Optional district filter (e.g., `["Wan Chai"]`). Leave `[]` for all districts.
   - `dates`: Specific dates in `YYYY-MM-DD` (e.g., `["2027-01-03"]`). Leave `[]` for any available date.
   - `days_of_week`: Days of the week (e.g., `["Saturday", "Sunday"]`). Leave `[]` for any day.
   - `start_time` / `end_time`: Time window in 24h `HH:MM` format (e.g., `"18:00"` to `"22:00"` matches sessions starting at `18:00`, `19:00`, `20:00`, `21:00`).
   - `exact_start_times`: Optional list of exact start times (e.g., `["19:00", "20:00"]`).
   - `min_courts`: Minimum available courts required (default `1`).
   - `poll_interval_seconds`: How often to check (default `300`, i.e., 5 minutes).

4. **Test with `--dry-run`**:
   ```bash
   python3 monitor.py --dry-run
   ```

5. **Run continuously**:
   ```bash
   python3 monitor.py
   ```
   Or run once via cron / GitHub Actions:
   ```bash
   python3 monitor.py --once
   ```
