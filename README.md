# Zonneplan dashboard

A self-hosted dashboard (in Dutch) for Zonneplan Energie customers with a P1 meter (Zonneplan Connect):

- electricity and gas usage, costs and average prices per month
- your advance payments ("voorschot") and an estimate of the next annual settlement, with a suggested monthly advance to break even
- light and dark mode

It uses the unofficial API of the Zonneplan app, following the approach of
[home-assistant-zonneplan-one](https://github.com/fsaris/home-assistant-zonneplan-one).
This project is not affiliated with Zonneplan. The API can change without notice.

![Screenshot of the dashboard with demo data](docs/screenshot.png)

*Screenshot with made-up demo data.*

## Run with Docker

```sh
docker compose up -d --build
```

Log in once with the email address of your Zonneplan account. Zonneplan emails you a code:

```sh
docker compose run --rm zonneplan login you@example.com
docker compose run --rm zonneplan otp 123456
```

Open <http://localhost:8080>. The dashboard appears within a minute after logging in and is refreshed every hour.

- Your login token and cached data are stored in the `zonneplan-data` Docker volume. The web server only serves the dashboard
  page, never these files.
- The port is bound to `127.0.0.1`, so only your own computer can open the dashboard. To open it to your home network,
  change the port to `"8080:8080"` in `compose.yaml`. The dashboard has no login of its own, so don't expose it to the internet.
- Settings (environment variables): `REFRESH_MINUTES` (default 60), `PORT` (default 8080), and `ZONNEPLAN_APP_VERSION` if the
  API ever requires a newer app version.

## Run without Docker

Requires Python 3.10+. To read fixed costs from your annual settlement it also needs `pdftotext` (poppler) or macOS.

```sh
python3 dashboard.py login you@example.com
python3 dashboard.py otp 123456
python3 dashboard.py            # fetch data, write dashboard.html and open it
python3 server.py               # or: serve it on http://localhost:8080 and refresh every hour
```

State is stored in `~/.config/zonneplan-dashboard/` (set `ZONNEPLAN_HOME` to change this).

## How the settlement estimate works

Electricity and gas are settled together once a year, from the start date of your first contract (for example 15 Aug – 15 Aug).
The dashboard reads your advance invoices from the API and estimates the costs of the current settlement year:

- **So far:** your actual usage costs plus fixed costs per day.
- **Remaining months:** your usage in the same month last year. Electricity uses last year's prices, scaled by how much prices
  changed over the last 3 months. Gas uses your average price over the last 3 months. From 2027 feed-in is valued at the
  market price only, because net metering ("salderen") ends.
- **Fixed costs:** delivery costs, grid operator costs and the energy tax reduction. These are read from the daily rates on
  your latest annual settlement ("jaarafrekening"). Without one, typical rates are used. Known tariff changes for
  later years are applied: the 2027 energy tax reduction, and the 2027 grid tariffs for Liander. You can edit all values on the page.

The suggested advance is the amount needed for the remaining months to end at about zero, rounded up to €5.
On one account the method came within 1% of the actual annual settlement.

Usage data needs a P1 meter connected through Zonneplan Connect. Accounts without gas get an electricity-only dashboard.
