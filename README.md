# Weather-Aware Truck Routing

[![CI](https://github.com/Shahzaib-Iqbal-1057/weather-aware-truck-routing/actions/workflows/ci.yml/badge.svg)](https://github.com/Shahzaib-Iqbal-1057/weather-aware-truck-routing/actions/workflows/ci.yml)

A truck driver choosing between routes doesn't need today's weather. They need the weather **where
the truck will be, at the hour it gets there**, which can be a day later and after a mandatory
10-hour rest. This app plans up to three truck-legal routes between two US places, checks the
forecast every 10 miles for the hour the truck reaches each point, rates every stretch from Low to
No Travel (stricter for heavy loads in strong wind), and recommends the safest route with a
one-line reason. If the planned departure runs into bad weather, it suggests a safer time to leave.
A 0–48 hour weather map shows how storms move across the corridor while the truck drives through
it.

- **Live app:** https://weather-aware-truck-routing.fly.dev
- **Video walkthrough:** https://www.loom.com/share/13ae94171ddd4bf4863091338344cb14

![The app planning a trip from Columbus to Buffalo: three routes, a recommendation, the departure-time strip and the weather map](docs/screenshot.png)

*Columbus → Buffalo, leaving at 11 AM with 38,000 lb of cargo, on a real forecast. The fastest route
(A) runs into High-risk rain near Buffalo, so the app recommends Route B and says why in
plain words. The weather map shows the rain at 3 PM and where the truck would be on Route B at
that hour; "When to leave" confirms the planned departure is clear.*

## Highlights

- **Forecasts matched to each checkpoint's ETA**, including federal hours-of-service breaks and
  rests, shown on the departure city's clock.
- **Route alternatives chosen with research-backed limits** (at most 25% slower, at most 80%
  shared road; Abraham et al., 2010), so the routes compared actually see different weather.
- **A recommendation rule sized from data:** an 8-hour sweep of real departures cut the number of
  times the pick flip-flopped from 7 to 3.
- **"Best time to leave":** when the planned departure runs into High or worse weather, the app
  checks every hour up to a day either side and suggests the closest safer one, at no extra
  weather-API cost.
- **A smooth 0–48 h weather map:** every hour arrives in one small response, and moving the slider
  only repaints the map.
- **A free weather API used at scale without breaking its limits:** a sliding-window rate budget,
  caching and batching. Getting this right meant fixing a production bug that only appeared on
  coast-to-coast trips ([the story](#staying-inside-a-free-weather-api)).
- **Accessible and mobile-friendly:** colour never stands alone, everything works by keyboard,
  there's a table view of every checkpoint, and Lighthouse scores 100 for accessibility.
- **392 automated tests** (287 backend, 105 frontend) running in CI, and **deployed** on Fly.io as
  one Docker service.

## How it works

1. **Routes.** TomTom's truck routing, given the truck's weight and dimensions, returns candidate
   routes. I keep up to three that are genuinely different: at most 25% slower than the fastest,
   and sharing at most 80% of their road with each other.
2. **Checkpoints and ETAs.** Each route gets a checkpoint every 10 miles. ETAs come from the
   router's driving times plus the federal hours-of-service stops: a 30-minute break after 8 hours
   of driving and a 10-hour rest after 11.
3. **Weather at each ETA.** Open-Meteo's hourly forecast at each checkpoint, for the hour the
   truck reaches it.
4. **Risk.** Each checkpoint is rated Low, Moderate, High, Severe or No Travel from its wind, rain
   and snow, with stricter wind rules for heavier cargo.
5. **Recommendation.** Routes with any No Travel stretch are ruled out. Then: fewest Severe miles,
   fewest High miles, lowest average risk, and finally the fastest.
6. **When to leave.** The same routes are checked for departures up to 24 hours either side; if
   the planned one has High or worse weather and another is safer, the app suggests it.

```mermaid
flowchart LR
  UI["React + MapLibre<br/>trip form, map, route list"]
  subgraph Django["Django (one process)"]
    API["api/<br/>validate, serialize"]
    SVC["services/<br/>run the stages, caches,<br/>weather budget"]
    DOM["domain/<br/>routes, checkpoints, HOS,<br/>risk, recommendation<br/>(pure, no I/O)"]
    PRV["providers/<br/>adapters"]
  end
  TT[("TomTom<br/>search + truck routing")]
  OM[("Open-Meteo<br/>hourly forecast")]
  UI -- "/api/geocode, /api/trips/plan,<br/>/api/trips/heatmap" --> API
  API --> SVC
  SVC --> DOM
  SVC --> PRV
  PRV --> TT
  PRV --> OM
```

The backend is layered so every decision can be tested without the network: `domain/` holds each
rule as plain functions, `providers/` wrap the external APIs, `services/` run the stages in order
(with caching), and `api/` only validates and serializes. The weather map is a separate request,
so the routes never wait for it.

**Stack:** React 19, TypeScript, Vite, TanStack Query, MapLibre GL · Django 5, Django REST
Framework · TomTom Search and Routing APIs, Open-Meteo · Docker, gunicorn, WhiteNoise, Fly.io,
GitHub Actions.

## Design decisions

- **Weather for the hour the truck gets there, not "now".** A storm 200 miles out matters only if
  it's still there when the truck arrives, so every checkpoint uses its own ETA, rest stops
  included. ([Checkpoints and ETAs](#checkpoints-and-etas))
- **What you see is what was judged.** Forecast values are rounded once and then classified, so a
  popup can never show "25.0 mph" next to "Low". Missing forecasts are shown as Unknown, never
  counted as calm. ([Risk model](#risk-model))
- **A recommendation that doesn't flicker.** Average risk counts as tied within one checkpoint's
  worth; I sized that margin from an 8-hour sweep rather than picking a number.
  ([Recommending a route](#recommending-a-route))
- **Load weight means cargo weight.** An empty semi already weighs about 35,000 lb, so wind rules
  for loads over 30,000 or 40,000 lb only separate light from heavy loads if they apply to the
  cargo. ([Assumptions](#assumptions))
- **One process, on purpose.** The weather budget and caches live in memory, which keeps the app
  simple and free to run; the deployment is set up around that. ([Deployment](#deployment))

## The details

### Choosing candidate routes

Routes come from the TomTom Routing API in truck mode (the "TomTom Maps" API family; the newer
Orbis family has no truck mode). I don't build a routing engine; I choose which routes are worth
comparing.

To decide what makes an alternative worth showing, I looked for research rather than inventing
thresholds, and used the definition from Abraham, Delling, Goldberg & Werneck,
[*Alternative Routes in Road Networks*](https://www.microsoft.com/en-us/research/wp-content/uploads/2010/01/alternativeSea2010.pdf)
(SEA 2010). They call an alternative useful when it is not much longer than the best route
(*bounded stretch*) and differs from it substantially (*limited sharing*), and they use 25% and
80% for those two limits. I use the same values:

1. **Request.** Ask TomTom for the best truck route plus 3 alternatives, with the truck's weight,
   standard semi dimensions and departure time (so typical traffic for that hour is used).
2. **Filter and pick.**
   - Always keep the fastest route.
   - Drop any route more than **25% slower** than the fastest (*bounded stretch*).
   - Then repeatedly add the route that **shares the least road** with those already chosen,
     skipping any that share **more than 80%** (*limited sharing*). Different roads mean different
     weather, which is what makes the comparison useful.
3. **Fill the gap.** If fewer than 3 routes survive, ask TomTom again while avoiding a ~140 km box
   on the middle of each chosen route (then on their first and second thirds), and repeat step 2
   on the combined set.
4. **Report honestly.** If 3 distinct routes don't exist (short trips, or one sensible road), show
   the ones that do and say why.

Shared road is measured by sampling each route every 500 m and checking whether the sample lies on
the other route (~1 km grid). The study applies the 25% limit to every part of a detour; a routing
API only returns whole routes, so I apply it to the whole trip. Requesting 3 alternatives rather
than TomTom's maximum of 5 halves the response time and gave the same choices in testing.

### Checkpoints and ETAs

Weather is checked at **checkpoints every 10 miles** along each route, plus the start and the
destination (a regular checkpoint within 2 miles of the destination is skipped).

- **Why 10 miles:** forecast models resolve weather at roughly 3–13 km, so 10 miles (16 km) is
  close to the finest detail available, while 25 or 50 miles can step over a single thunderstorm
  cell. Weather for all checkpoints is fetched in batches, so the finer spacing costs little. (The
  API also accepts 25 or 50-mile spacing.)
- **Each checkpoint stands for the road halfway to its neighbours** (mile 20 covers miles 15–25;
  the start and destination cover the half-gaps next to them). The covered miles add up exactly to
  the route length, which is what "Severe miles" and "High miles" are counted from.
- **ETA = departure + driving time to the point + required driver stops before it.** Driving time
  comes from TomTom (truck speeds, typical traffic for the departure hour).

**Driver stops** follow the US hours-of-service rules for property-carrying drivers:

- a **30-minute break after 8 hours of driving**;
- a **10-hour rest after 11 hours of driving**, after which a new shift starts and the pattern
  repeats.

The 30-minute break is not driving time, so a shift is 11 h of driving within 11.5 h, inside the
14-hour on-duty window. Stops are placed where the driving clock reaches those limits, and a
route's **door-to-door time and arrival include them**; route cards show driving and rest time
separately.

The 11-hour limit has no grace period, so a trip slightly over it is a cliff: 11 h 14 min of
driving means a 10-hour rest a mile or two before the destination. The app shows this as the law
requires and says so on the route card, rather than quietly ignoring a few minutes over the limit.

**Times are shown on the departure city's clock** (e.g. "6:50 AM CDT"), so a trip that crosses
time zones reads on one consistent clock.

### Weather at each checkpoint

Forecasts come from [Open-Meteo](https://open-meteo.com), which picks the best model for each
place: in the US, NOAA's ~3 km HRRR for the near term and coarser global models further out.

- **Matched to the hour the truck is there.** Each hourly record holds the hour before it, so a
  truck at a checkpoint at 9:40 uses the 10:00 record (rain and snow for 9:00–10:00, wind at
  10:00). Values aren't interpolated between hours: hourly totals can't be split meaningfully, and
  it would suggest more precision than the forecast has.
- **Units match the risk table:** wind in mph, rain and snow in inches per hour, checked on every
  response.
- **Rain = rain + showers.** Open-Meteo reports steady rain and convective showers separately; both
  fall on the road, and thunderstorm showers are where the dangerous rates come from, so they are
  added.
- **Missing data is unknown, never calm.** An hour with any missing value is treated as "no
  forecast" for that checkpoint.
- **Fewer requests:** checkpoints are snapped to a 0.05° (~5 km) grid, so checkpoints of different
  routes on the same road share one lookup. Requests are batched, cover only the hours the trip
  needs, and each grid point's forecast is cached for 30 minutes.
- **If the weather service fails,** the routes and ETAs are still shown with a clear note that the
  weather risk can't be assessed: never a silent "all clear".

### Risk model

Each checkpoint is rated with this table, using sustained wind:

| Condition | Low | Moderate | High | Severe | No Travel |
|---|---|---|---|---|---|
| Wind (sustained) | < 25 mph | 25 – < 35 | 35 – < 45 | 45 – < 55 | **≥ 55** |
| Rain (incl. showers) | < 0.10 in/hr | 0.10 – < 0.25 | 0.25 – < 0.50 | 0.50 – **1.00** | **> 1.00** |
| Snow | < 0.5 in/hr | 0.5 – < 1.0 | 1.0 – < 2.0 | 2.0 – **3.0** | **> 3.0** |

- **Load rules for heavy cargo in strong wind:** 45–54 mph with cargo over 30,000 lb is No Travel,
  and 35–44 mph with cargo over 40,000 lb is Severe. "Over" is strict: exactly 30,000 lb doesn't
  trigger the first rule.
- **Gust safeguard:** gusts of 55 mph or more raise the wind level to at least High. Sustained wind
  drives the table, but it's gusts that push high-sided trucks over, so a dangerous gust is never
  reported as Low or Moderate. It raises to High rather than No Travel because a gust is a burst,
  not a constant force.
- **Edges are exact.** A value exactly on a boundary takes the higher level (rain 0.25 in/hr is
  High, wind 35.0 mph is High). No Travel follows the table: wind 55.0 is No Travel, while rain
  1.00 and snow 3.0 stay Severe.
- **A checkpoint's level is the worst of wind, rain and snow**, and its popup says what set it,
  e.g. "Severe risk: Wind 47.2 mph with cargo over 30,000 lb".
- **What you see is what was judged.** Values are rounded once (half up) to the precision shown
  (wind 0.1 mph, rain and snow 0.01 in/hr), and that rounded value is what gets classified.
- **No forecast means "Unknown", never "Low".**
- **Plain words in the app.** The legend says what each level means for driving (Low: normal
  driving, Moderate: drive with care, High: hazardous, slow down, Severe: dangerous for trucks,
  No Travel: don't drive). Route cards say "Severe weather on 40 mi" or "No serious weather"
  rather than counts and averages, where "serious" means High or worse.

### Recommending a route

**Totals per route.** A route's Severe miles are the miles covered by its Severe checkpoints
(likewise High and No Travel). Average risk is the mile-weighted mean level (Low 0 … No Travel 4)
over the miles that have a forecast. Miles without a forecast are left out of every total and shown
separately: counting them as Low would hide risk, counting them as Severe would invent it. Travel
time is door to door, including the required driver stops.

**The rule.**

1. A route with any No Travel checkpoint is never recommended. It's still shown, with where and
   why. If every route has one, nothing is recommended and the app suggests a later departure.
   Without any weather data, nothing is recommended either.
2. Fewest **Severe miles**, then fewest **High miles**, compared exactly.
3. Lowest **average risk**, where a route counts as tied with the best if it is within **one
   checkpoint's worth**: 10 miles at one level higher, i.e. 10 ÷ the route's length in miles
   (0.036 on a 277-mile trip, 0.0125 on an 800-mile one). On trips under 40 miles one checkpoint
   is a large share of the route, so the margin is capped at a quarter of a level: a route that is
   Moderate end to end is never "practically the same" as one that is Low.
4. The **fastest** of the routes still tied.

The app shows the result as a "Recommended" badge, selects that route on the map, and gives a
one-line reason in plain words, e.g. "Route B: avoids the 40 miles of Severe weather on A, and takes
1 h longer."

**How I arrived at it.** My first idea was a "practically equal" margin of 10 miles on every step.
Testing on real trips showed two things. Most routes have no High or Severe miles at all, so those
steps are decided by genuine ties (0 vs 0) far more often than by small differences. And a margin
on Severe miles would treat a whole Severe checkpoint as noise, which a safety tool should never
do. So Severe and High miles, which already move in whole-checkpoint steps, are compared exactly.

Average risk is different: it's a continuous number and two routes almost never tie, so without a
margin a meaningless difference would always beat travel time. To size the margin from evidence, I
ran an 8-hour sweep on a real trip through an active weather system (Las Vegas → Flagstaff, two
routes, 42,000 lb cargo, departures every 15 minutes) and measured how much a route's average moves
when nothing real changes:

- The typical non-zero change between departures 15 minutes apart was 0.036: exactly one
  checkpoint changing one level on that trip, because its ETA crossed into the next forecast hour.
- With no margin, the recommendation switched between the two routes 7 times in those 8 hours.
  With a one-checkpoint margin it switched 3 times, each at a real change in the weather. Larger
  margins gave the same result on that trip but would hide real differences on long trips.

So the margin is the smallest one that removes the flicker, and it follows from the 10-mile
checkpoint spacing rather than being tuned by hand. Travel time stays balanced against risk in two
ways: routes more than 25% slower than the fastest are never candidates, and when the weather is
practically the same, the fastest route wins.

### Best time to leave

A route's checkpoints and driver stops are all timed from the departure, so leaving Δ hours later
moves every ETA, and every forecast hour, by exactly Δ. Each departure option is therefore the same
routes judged against different forecast hours, with the usual risk and recommendation rules.

- **Which departures:** every hour up to 24 hours either side of the planned departure, never
  before now (a "leave now" trip only looks later).
- **No extra weather cost:** Open-Meteo counts locations, not hours, so the plan's one forecast
  lookup simply covers a wider time window at the same locations. Judging 49 departures for a
  coast-to-coast trip adds well under a second.
- **When it suggests:** only when the route the plan would take has High, Severe or No Travel
  miles, and some departure is safer (No Travel miles first, then Severe, then High).
- **Which one:** among the departures that reach the best result, the one closest to the planned
  time. Travel time can't break this tie: with the same routes, the same driving and rest stops
  that depend only on hours driven, every option takes exactly as long. At equal distance the
  earlier departure wins, because it arrives sooner.
- **The strip:** one block per departure hour, coloured by the worst weather on the route that
  departure would take, with the planned hour marked in the middle (▲) and the suggestion in blue
  (◆). Each block names its time and level for screen readers and on hover.
- **"Use this departure"** re-plans the trip for real at the suggested time. That matters: the
  suggestion is estimated on the routes planned for the original time, and a different departure
  can get slightly different routes from the router (different traffic), so the re-plan confirms
  it. The form is updated too, so "Change trip" shows the time actually planned.

Example from the live forecast: Seattle → Spokane leaving at 6 PM had 10 High miles of snow on
Snoqualmie Pass; the app suggested leaving at 5 PM, and the re-plan confirmed 0 High miles.

### The map

- **Routes:** the selected route is blue and the alternatives gray, each labelled with its
  door-to-door time. Click a line, its label or its card to select it. Lines and the weather map
  are drawn under the base map's place names, so a route never hides a town's name.
- **Risk on every route, not just the selected one.** Road at Moderate or worse is drawn in the
  risk colours *inside* the route's own line, so a stormy stretch on an alternative is visible
  without selecting it, and the blue or gray edge still says which route it belongs to. On road two
  routes share, only the selected route's risk is drawn. Low road stays a plain line, so the map
  isn't washed in green.
- **Checkpoint dots** on the selected route show the level at each 10-mile mark; hover or tap one
  for its ETA, weather and the rule that set the level. Zoomed out, only every fifth Low dot is
  drawn so they don't overlap (anything above Low always is).
- **Checkpoint details:** the same information as a table under the route list, with the driver's
  required stops in between, filterable to Moderate or worse. It works without a mouse, with a
  screen reader, and is quicker to scan than hovering dots.
- **Layout:** after planning, the form folds into a one-line trip summary ("Change trip" opens it
  again), so the recommendation and routes come first. On phones the map sits on top and the
  planner scrolls below it.
- **Accessibility:** every colour is named in the legend, the popups and the table; controls work
  by keyboard; focus moves to the results after planning; the slider's live status is quiet while
  it plays; camera moves respect reduced-motion settings. Lighthouse (production build) scores 100
  for accessibility and best practices. Performance is 70 desktop / 83 mobile: almost all of the
  blocking time is MapLibre starting WebGL, which Lighthouse's headless Chrome renders in
  software. The planner loads first because the map is a separate, lazily loaded chunk.

### The 0–48 h weather map

A coloured layer shows weather risk across the trip corridor for every hour from departure to 48
hours later. Drag the slider, or press ▶ to play it like a radar loop. A 🚚 marker shows where the
truck would be at that hour on the selected route, so when the marker sits in a coloured area,
that's when the truck drives through it. The map also shows weather *between* checkpoints, such as
a small storm cell that no checkpoint happens to land on.

- **Same risk rules as the checkpoints**, including the cargo weight, so one legend explains both.
  Low is transparent: only weather that matters is coloured.
- **Starts at the departure hour**, not at "now", so it covers the whole trip even for departures
  days ahead.
- **Corridor:** grid cells whose centre is within 50 km of a route, on a fixed global grid, so
  trips through the same area share cached forecasts. Cells are 0.25° (~25 km) on shorter trips
  and coarsen to 0.5° or 1° to stay under 250 cells on long ones; storm systems that matter to
  trucks are tens to hundreds of km across.
- **Soft cells:** each cell is drawn as a blurred disc about one cell wide, so neighbouring cells
  blend into a radar-like field instead of a grid of squares.
- **Smooth by construction:** the browser gets every hour's level for every cell in one response.
  Moving the slider sets each cell's level for that hour as MapLibre *feature state*, which only
  repaints the map: no request, no data re-sent, no re-tiling. The sidebar doesn't re-render on
  slider steps, and the truck marker is moved rather than rebuilt.
- **Loaded on demand** ("Show weather map", "Hide" to turn it off): it costs one weather location
  per cell, so trips where nobody opens it cost half as much. Planning a new trip turns it off.
- **Still works later:** the map can be opened well after planning, even once a "leave now"
  departure has passed. It reuses the plan's cached routes for up to an hour; more than 24 hours
  after departure, the trip has to be planned again.

### Staying inside a free weather API

Open-Meteo's free tier allows 600 locations per minute, 5,000 per hour and 10,000 per day, and
every location in a batched request counts. A coast-to-coast trip with three routes has about 800
checkpoints, more than one minute's allowance.

All weather requests go through one budget on the server. A request that would exceed the minute
waits until enough of it frees up, without holding up other requests; one that would exceed the
hour or day is refused, and the app shows "weather unavailable" rather than failing. When less than
four maps' worth of the day's allowance is left, the weather map switches to a coarser grid.

**The bug that shaped it.** The first version counted calendar minutes. On a Jacksonville → Los
Angeles trip, the app sent its first 550 locations partway through one minute and the rest right at
the start of the next: two different calendar minutes, but the same 60 seconds to Open-Meteo, which
refused the second batch, so the trip showed no weather. Short trips never needed a second batch, which is why it only appeared on
cross-country routes. The fix:

- The budget now counts **sliding windows** (the last 60 seconds, hour and day), exactly as the
  service does.
- If Open-Meteo still reports the minute as full, the app counts the minute as used, waits and
  retries once. An hourly or daily refusal is reported as the allowance being used up and isn't
  retried.
- A coast-to-coast trip now takes about 80 seconds (two batches, a minute apart), and after a few
  seconds the app explains the wait.

The counter lives in the server process's memory, which is why the app is deployed as a single
process. An optional `OPEN_METEO_API_KEY` switches to Open-Meteo's paid endpoint (no limits)
without code changes. Weather data by [Open-Meteo.com](https://open-meteo.com/) (CC BY 4.0).

## Running it locally

Requirements: Python 3.13+, Node 24+, and a free [TomTom developer](https://developer.tomtom.com)
key (Open-Meteo needs no key).

**Backend**

```bash
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
cp ../.env.example .env   # then add your TOMTOM_API_KEY
.venv/bin/python manage.py runserver
```

The API runs at http://127.0.0.1:8000/api/ (health check: `/api/health/`).

**Frontend**

```bash
cd frontend
npm install
npm run dev
```

The app runs at http://localhost:5173. In development, Vite forwards `/api` to Django, so no CORS
setup is needed.

**Project structure**

```
backend/                Django + Django REST Framework
  config/               settings (from env vars), root urls, wsgi
  trips/
    domain/             pure pipeline logic: no Django, no network
    providers/          adapters for routing, geocoding and weather APIs
    services/           runs the pipeline stages in order
    api/                thin HTTP layer: validate, call a service, serialize
  tests/                mirrors trips/

frontend/               Vite + React + TypeScript
  src/
    api/                fetch client, response types, query hooks
    features/           trip-form, map, route-summary, heatmap
    components/         shared UI
    lib/                shared helpers (time zones, formatting, risk colours)

Dockerfile              one image: builds the React app, runs Django under gunicorn
.github/workflows/      CI: lint, formatting, types, tests and build on every push
fly.toml                Fly.io deployment
```

## Tests and CI

| | Backend (`backend/`) | Frontend (`frontend/`) |
|---|---|---|
| Lint | `.venv/bin/ruff check .` | `npm run lint` |
| Format | `.venv/bin/ruff format .` | `npm run format` |
| Types | — | `npm run typecheck` |
| Tests | `.venv/bin/pytest` | `npm test` |

GitHub Actions runs all of these (formatting in check mode) plus the production build on every push
and pull request ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)). The tests use fake routing
and weather providers, so they need no API keys and never touch the network.

## Deployment

The app runs on [Fly.io](https://fly.io) as **one service**: a single Docker image builds the React
app and runs Django under gunicorn, and Django serves the built app as well as the API (via
WhiteNoise: `index.html` at `/`, the hashed bundles under `/assets/` cached for a year). One origin
means no CORS and one URL to share.

Why it's set up this way:

- **Exactly one process, always running.** The weather budget and the caches live in that
  process's memory, so gunicorn runs one worker with 8 threads, and Fly keeps one machine up with
  no autoscaling and no sleeping (`fly.toml`). A sleeping or second instance would reset or split
  the counts.
- **Its own outbound IP.** Open-Meteo's free tier limits by IP address. On hosts where many apps
  share outbound IPs, other people's weather requests would use up this app's allowance, so it has
  a static egress IP of its own.
- **Long requests are fine.** A long trip can take ~20 s of routing plus a minute waiting for
  weather allowance, so the gunicorn timeout is 120 s.
- **Secrets stay out of the repo.** `DJANGO_SECRET_KEY` and `TOMTOM_API_KEY` are Fly secrets. In
  production (`DJANGO_PRODUCTION=true`, set by the image) the app refuses to start without a real
  secret key. `DJANGO_NUM_PROXIES=1` makes rate limits use the client address Fly's proxy saw.

To deploy your own copy (after `fly auth login`; change the app name in `fly.toml` first):

```bash
fly apps create <app-name>
```

```bash
fly secrets set DJANGO_SECRET_KEY=<long random value> TOMTOM_API_KEY=<your key> --stage
```

```bash
fly ips allocate-egress --region ord
```

```bash
fly deploy --ha=false
```

`--ha=false` keeps it to one machine (Fly otherwise starts two). Fly skips giving the app a public
address when it already has an egress IP, so if the site doesn't answer after the first deploy, add
the free ones with `fly ips allocate-v4 --shared` and `fly ips allocate-v6`. To try the production
image locally, run `docker build -t truck-routing .` and start it with `DJANGO_SECRET_KEY`,
`TOMTOM_API_KEY` and `DJANGO_ALLOWED_HOSTS=localhost` set, publishing port 8000.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health/` | Liveness check |
| GET | `/api/geocode/?q=` | US place autocomplete (cities, addresses, businesses) via TomTom Search. Cached for 24 h and rate limited. |
| POST | `/api/trips/plan/` | Validates the trip and returns up to 3 truck routes, each with checkpoints, ETAs, required driver stops, the forecast and risk level at every checkpoint, risk totals, the Moderate-or-worse stretches for the map, and the recommended route with its reason; plus the departure options around the planned time and a safer departure when there is one. Routes cached 1 h, weather 30 min, rate limited. |
| POST | `/api/trips/heatmap/` | The weather map for a planned trip (same body as the plan): the risk level in every corridor cell for every hour from departure to 48 hours later. Requested separately, so the routes never wait for it. |

Rate limits identify a client by the address its connection comes from, not by a header it can set
itself. Behind a host's load balancer, `DJANGO_NUM_PROXIES` says how many proxies to trust (see
`.env.example`).

## Assumptions

- **United States only** (lower 48, Alaska and Hawaii). Autocomplete only offers US places, and
  the API checks coordinates against rough boxes around those areas.
- **"Load weight" is the cargo (freight) weight**, 0–45,000 lb. An empty tractor with a 53 ft
  trailer already weighs about 35,000 lb, so if the weight meant the whole truck, every semi would
  be over the 30,000 lb load threshold and the load rules would no longer separate light loads from
  heavy ones. For road and bridge limits the router is sent the gross weight: 35,000 lb + cargo, at
  most the 80,000 lb federal limit (hence the 45,000 lb cargo maximum). Permit (overweight) loads
  are out of scope.
- **Exact places.** Origin and destination are picked from autocomplete suggestions, so the app
  always knows which of the many US "Springfield"s is meant. For businesses, the location is the
  property's road entrance when TomTom provides one.
- **Departure is local time at the origin** (a truck leaving Denver at 8:00 means 8:00 Denver
  time, wherever the dispatcher is), up to 7 days ahead; beyond 48 hours the app warns that the
  forecast is less reliable. A time skipped when clocks spring forward is rejected; in the repeated
  hour when clocks fall back, the first occurrence is used.
- **A standard US tractor-trailer** with a 53 ft trailer (13 ft 6 in tall, 8 ft 6 in wide, ~72 ft
  long, 5 axles), so routes respect low bridges and length limits. Dimensions are converted to
  metres rounded *up* to the next centimetre, so a clearance is never overstated.
- **Governed at 65 mph** (sent to the router as 104 km/h, rounded down so it never exceeds
  65 mph). There's no federal truck speed cap, but most large fleets use speed limiters and 65 mph
  is a common setting. Without it, routed truck speeds follow posted limits of up to 75–80 mph; the
  cap keeps ETAs conservative.
- **A solo driver starting fresh**, with no hours already used that day or week; the weekly
  60/70-hour limits aren't modelled.

## Known limitations and next steps

- Driver stops are placed exactly where the driving clock requires them; a real driver would stop
  at the nearest truck stop or rest area, a few miles earlier or later.
- TomTom's typical-traffic times assume the truck keeps driving, so after a 10-hour rest the truck
  meets a different hour's traffic than the router assumed. The effect is small next to the rest
  itself.
- ETAs don't slow down for bad weather yet.
- The "best time to leave" suggestion reuses the routes planned for the original departure and
  ignores how traffic differs at other hours; "Use this departure" re-plans to confirm it.
- Next on my list: slowing ETAs in heavy rain, snow and wind.
