# SMHI Local

**SMHI Local** är en anpassad Home Assistant-integration som hämtar punktprognos och lokala observations-/riskdata från SMHI:s öppna data och gör dem användbara i vardagen: som sensorer, som väderentitet och som underlag för automationer, dashboards och beslutsstöd.

Den här integrationen är byggd för dig som vill ha mer än en enkel väderikon. Den försöker svara på praktiska frågor som: *Blir det regn snart? Hur mycket kommer nästa 12 timmar? Är det risk för åska, dålig sikt eller gräsbrand? Hur ligger vattennivån eller isen vid närmaste station?* Samtidigt är den ärlig med att en del värden är modellberäkningar och uppskattningar, inte exakta mätningar på din tomt.

> **Status:** 1.6.9 (release, lokalt förberedd, ej pushad) · Minsta Home Assistant: **2024.11.0**.

---

## Vad integrationen ger

- **Punktprognos från SMHI** för valfri latitud/longitud (standard: din Home Assistant-plats).
- **Weather-entitet** med aktuell status samt timvis och daglig prognos.
- **Många sensorer** för temperatur, vind, moln, nederbörd, sikt, känns-som, risker och härledda lägen.
- **Härledda ”nästa”-sensorer**: nästa nederbörd, mängd/tid, nederbörd kommande 12 h, åskrisk, dålig sikt, snöandel.
- **Soltimmar idag** baserat på SMHI STRÅNG (observerat) + moln/prognos (återstående dagsljus).
- **Brandrisk (FWI/GRASS)** från SMHI:s brandriskprognos.
- **SMHI-varningar** filtrerade till din plats (point-in-polygon) eller valt område.
- **Valfria vattenobservationer** (hydro/ocean) och **isobservationer** från SMHI:s observations-API:er.
- **Diagnostik och datastatus** så du ser om data är aktuell, gammal eller saknas.
- **Reconfigure + options** i UI för att ändra plats/namn och justera intervall/filter/funktioner.

---

## Datakällor och hur det fungerar

| Källa | Användning |
|---|---|
| SMHI **snow1g** (punktprognos) | Temperatur, nederbörd, vind, moln, sikt, symbol m.m. |
| SMHI **STRÅNG** (solanalys) | Observerade soltimmar idag (när data finns) |
| SMHI **FWI/brandrisk** | Brandriskindex/grassbrandrisk |
| SMHI **IBWW warnings** | Vädervarningar |
| SMHI **Hydro/Ocean observations** | Vattennivå/temperatur/våg och istjocklek (valfritt) |

Integrationens coordinator hämtar data med jämna mellanrum (standard 300 s), normaliserar svaren och räknar fram härledda värden. Lager hämtas parallellt och hanteras separat: om ett valfritt lager (t.ex. vatten/is/STRÅNG/varningar) misslyckas försöker integrationen behålla senast fungerande prognosdata där det är rimligt.

### Färskhet och cache

- Varje lyckad uppdatering sparas lokalt.
- Vid omstart kan senast giltiga prognosdata återställas.
- Om data blir för gammal markeras sensorer som otillgängliga (förutom datastatus-sensorn), så gamla värden inte ser aktuella ut.
- Cache återanvänds inte om den tillhör en annan plats/koordinat.

---

## Installation

### HACS (anpassat repo)
1. Lägg till repot som **Custom repository** i HACS.
2. Installera **SMHI Local**.
3. Starta om Home Assistant.

### Manuell
1. Kopiera `custom_components/smhi_local` till din `config/custom_components/`.
2. Starta om Home Assistant.

---

## Konfiguration

### Lägg till integrationen
1. Gå till **Inställningar → Enheter & tjänster → Lägg till integration**.
2. Sök efter **SMHI Local**.
3. Ange namn och koordinater (standard är din HA-plats).

### Reconfigure
Du kan ändra **namn/koordinater** via integrationens **Configure/Reconfigure**-flöde. Koordinatbyte uppdaterar integrationens unika ID och laddar om posten; duplicerade koordinater blockeras.

### Options
I alternativ kan du styra:
- **Uppdateringsintervall** (sekunder)
- **Varningsområde** (tomt = point-in-polygon för din plats, eller t.ex. `all`)
- **Vattenobservationer** på/av, källa (`auto`/hydro/ocean) och valfritt stations-ID
- **Isobservationer** på/av och valfritt stations-ID

Vatten/is-sensorer skapas när funktionen är aktiverad, eller om sensorn redan finns sedan tidigare (funktionen har varit aktiverad tidigare). När funktionen är avstängd blir tidigare aktiverade sensorer `unavailable` (i stället för att blandas som textvärde i statistik), men de lämnas inte orphaned i UI.

---

## Entiteter och sensorer (översikt)

### Väder
- `weather.*` – aktuell status + timvis/daglig forecast.

### Prognos/kärnvärden
- Temperatur, känns som, luftfuktighet, lufttryck
- Vindhastighet/byvind/riktning
- Sikt
- Nederbörd (medel/min/max/median), nederbördsrisk, frusen nederbörd
- Moln (mängd, låg/medel/hög, bas/topp, molntyp)
- Symbol/förhållande

### Härledda sensorer
- **Nästa nederbördstyp/mängd/tid** (inkl. timestamp-sensor för nästa nederbörd)
- **Nederbörd kommande 12 h** (intervallmedveten summering)
- **Åskrisk** (text + max %)
- **Nästa dålig sikt** (inkl. timestamp-sensor)
- **Snöandel nästa nederbörd**
- **Soltimmar idag** (STRÅNG + prognosremainder, med attribut om källa/metod)

### Brandrisk och varningar
- FWI-index, GRASS-index och relaterade brandriskvärden
- Varningssammanfattning + antal + attribut (varningslista begränsas för att undvika stora recorder-attribut)

### Vatten/is (valfritt)
- Vattennivå, vattentemperatur, våghöjd, station m.m.
- Istjocklek, station, observationstid/status

### Diagnostik/status
- **Datastatus** (`current` / `stale` / `no_data`, visas som `Aktuell` / `Gammal data` / `Ingen data` i UI) + tidsstämplar/ålder
- Prognosens skapad/referenstid/modellpunkt (diagnostik; vissa är avstängda som standard)

---

## Viktiga beteenden och begränsningar

- **Modellbaserat, inte en lokal mätstation:** värden kommer från SMHI:s modeller/observationer för närmaste punkt/station.
- **Nederbörd är tolkad försiktigt:** integrationen försöker skilja verklig nederbörd från låg-sannolikhetsdrizzle genom trösklar/sannolikhet.
- **Soltimmar är en uppskattning:** STRÅNG är modellanalys (kan ha fördröjning). När STRÅNG saknas används molnuppskattning.
- **Molntyp/molnhöjd är heuristiska:** användbara som vägledning, inte flyg-/meteorologicertifikat.
- **Vatten/is är stationsberoende:** närmaste station väljs automatiskt (eller manuellt ID). Säsongsdata kan saknas.
- **Varningar:** default är punkt-i-polygon (rekommenderas). `all` kan ge många varningar.
- **Vatten/is när avstängt:** tidigare aktiverade entiteter finns kvar men blir `unavailable` när funktionen slås av (renare för statistik än textvärden).
- **Entity-ID/namn:** integrationen använder `has_entity_name`; unika ID:n är stabila, men visningsnamn kan skilja från äldre versioner.

---

## Nytt i 1.6.9

**Fokus:** finslipning efter 1.6.8 — teststabilitet, tydligare release-dokumentation och renare beteende när vatten/is stängs av.

- **Tester/tidszon:** testet för dagdelar i `test_core.py` använder nu HA-tidszon (`dt_util.now()`/`as_local`) i stället för datorns lokala systemtid, vilket gör testerna mindre känsliga för lokal `TZ`.
- **Water/ice när avstängt (renare för statistik):** tidigare aktiverade vatten/is-sensorer behålls (skapas om de finns i entitetsregistret) men blir `unavailable` när funktionen stängs av, i stället för att byta till textvärde i numeriska sensorer.
- **Config flow-kompatibilitet (nyare HA):** optionsflödet hanterar att `config_entry` kan vara otillgänglig/ValueError i nyare Home Assistant-versioner (läsning/sättning i init-läge) via fallback.
- **CI/testmiljö:** pytest/conftest och workflow-beroenden justerades för stabilare körning på Python 3.13/HA-testmiljö.
- **README/release notes:** korrigerade motsägelser om vatten/is och `data_status`, och dokumenterade breaking changes tydligt.

**Breaking (från 1.6.8):** `data_status` använder maskinvärden `current`/`stale`/`no_data` (tidigare svenska strängar som `"Aktuell"`/`"Gammal data"`/`"Ingen data"`). UI visar fortfarande översatta texter, men automationer/templates som jämför mot gamla svenska värden måste uppdateras.

### Verifiering (1.6.9)

- `/tmp/smhi_ruff_venv/bin/ruff check .` → **All checks passed!**
- `python3 -m py_compile` på ändrade moduler/tester → **OK**
- Full `pytest`/`mypy` mot Home Assistant-miljö körs i CI (miljön här saknar full HA-testmiljö lokalt).

## Nytt i 1.6.8 (hotfix)

**Fokus:** rätta felaktig nederbördsinfo och göra avstängda vatten/is-sensorer stabila och korrekt översatta.

- **Fix: underkylt regn/duggregn vs snöandel:** `Nästa nederbörd` och `Snöandel nästa nederbörd` kunde visa motsägelse (t.ex. `Underkylt regn` + `71% snö`). För rena regn/duggregn/underkylt regn/underkylt duggregn-kategorier visas nu snöandel som `Ej tillämpligt`. Snöblandat regn/snö fortsätter visa snöandel.
- **Fix: nästa nederbörd – sluttid:** perioden slutar nu vid starttiden för första torra punkt efter intervallet (eller förlängs med infererad steglängd om serien slutar mitt i en våt period), i stället för att sluta vid sista våta punktens start.
- **Fix: vatten/is-sensorer vid avstängning:** tidigare aktiverade vatten/is-sensorer behålls (skapas om de finns i entitetsregistret) och blir `unavailable` när funktionen är av, i stället för att bli orphaned eller blanda textvärden i numerisk statistik.
- **Fix: väder-`condition` utan data:** returnerar nu `None` i stället för felaktig fallback till `cloudy`.
- **Robustare lagerhämtning:** ett oväntat fel i ett datalager kraschar inte hela uppdateringen (per-lager felhantering).
- **Datastatus översättningsbar:** maskinella värden (`current`/`stale`/`no_data`) med översättningar i UI (`Aktuell`/`Gammal data`/`Ingen data`).

**Breaking (1.6.8):** `data_status` använder nu maskinvärden `current`/`stale`/`no_data` (tidigare svenska strängar som `"Aktuell"`/`"Gammal data"`/`"Ingen data"`). UI visar fortfarande översatta texter, men automationer/templates som jämför mot gamla svenska värden måste uppdateras.

### Verifiering (1.6.8)

- `/tmp/smhi_ruff_venv/bin/ruff check .` → **All checks passed!**
- `python3 -m py_compile` på ändrade moduler → **OK**
- Full `pytest`/`mypy` mot Home Assistant-miljö körs i CI (miljön här saknar `homeassistant`/`mypy` lokalt).

## Nytt i 1.6.7

**Fokus:** säker intern kodstädning/refaktorering för tydligare domängränser och underhållbarhet (ingen avsiktlig ändring av prognoslogik eller användarsynligt beteende).

- **Cache-domän tydligare:** logiken för att ignorera återställd cache vid annan plats flyttades till `cache.py` (`guard_restored_cache_state`), och coordinatorn använder den domänfunktionen.
- **Station-cache för vatten/is i rätt domän:** branch-logik för cache-lookup/throttle/fetch-plan/cache-uppdatering (vatten/is) flyttades till `cache.py`; `observation_helpers.py` finns kvar som kompatibilitets-wrapper.
- **Konsekvensfix i statuslogik:** `derived_status.py` använder nu inskickat `cache_max_age_minutes` även när “gammal data” bedöms (ingen avsedd beteendeförändring med standardvärden).
- **Säkrare API-hantering (små förbättringar):** snävare felhantering, tydligare payload-/typkontroller och konsekvent archive-fallback för havsvåg i relevanta fall.
- **Tester utökade:** fler tester för cache-guard/restore, station-cache-brancher, wrapper-kompatibilitet och API/observations-felvägar.
- **Kompatibilitet:** befintliga importvägar/facader och test-/monkeypatch-kompatibilitet behålls.

### Verifiering (1.6.7)

- `python3 -m ruff check .` → **All checks passed!**
- `TZ=UTC python3 -m pytest -q tests/test_cache_and_helpers.py tests/test_api.py` → **18 passed, 1 warning** (`PytestConfigWarning: Unknown config option: asyncio_mode`, plugin saknas i miljön)
- Full `pytest`-svit och `mypy` körs i CI (miljön här saknar `homeassistant`/`mypy` installerat lokalt).
- Manifest/test/README synkade till **1.6.7**
---

## Utveckling och kvalitet

Projektet har enhetstester för normalisering, sol/dag-natt, nederbördslogik, varningar, config flow/reconfigure, diagnostik, entiteter och coordinatorbeteende. Kvalitetsarbetet följer en ärlig, praktisk linje: förbättra robusthet, transparens och HA-anpassning utan att låtsas att modelluppskattningar är exakta mätvärden.

---

## Attribution och licens

Data från **SMHI Open Data**. Denna integration är ett fristående projekt och är inte en officiell SMHI-produkt.

Licens: MIT (se [LICENSE](LICENSE)).

---
---

# SMHI Local (English)

**SMHI Local** is a custom Home Assistant integration that fetches point forecasts and local observation/risk data from SMHI Open Data and turns it into something practical: sensors, a weather entity, and inputs for automations, dashboards, and day-to-day decisions.

This integration is built for people who want more than a basic weather icon. It tries to answer practical questions like: *Will it rain soon? How much in the next 12 hours? Is there thunder, poor visibility, or grass-fire risk? What is the water level or ice thickness at the nearest station?* At the same time, it is honest about uncertainty: some values are model-derived estimates, not exact measurements at your exact location.

> **Status:** 1.6.9 (release, locally prepared, not pushed) · Minimum Home Assistant: **2024.11.0**.

---

## What the integration provides

- **SMHI point forecast** for any latitude/longitude (defaults to your Home Assistant location).
- **Weather entity** with current conditions plus hourly and daily forecasts.
- **Rich sensors** for temperature, wind, clouds, precipitation, visibility, feels-like, risk, and derived conditions.
- **Derived “next event” sensors**: next precipitation, amount/time, precipitation in the next 12 h, thunder risk, poor visibility, snow share.
- **Sunshine hours today** based on SMHI STRÅNG (observed) + cloud/forecast estimate (remaining daylight).
- **Fire risk (FWI/GRASS)** from SMHI fire-weather forecasts.
- **SMHI warnings** filtered to your location (point-in-polygon) or a selected area.
- **Optional water observations** (hydro/ocean) and **ice observations** from SMHI observation APIs.
- **Diagnostics and data status** so you can see whether data is current, stale, or missing.
- **Reconfigure + options** in the UI for changing location/name and tuning interval/filters/features.

---

## Data sources and how it works

| Source | Used for |
|---|---|
| SMHI **snow1g** (point forecast) | Temperature, precipitation, wind, clouds, visibility, symbol, etc. |
| SMHI **STRÅNG** (solar analysis) | Observed sunshine hours today (when available) |
| SMHI **FWI/fire weather** | Fire risk indices/grass-fire risk |
| SMHI **IBWW warnings** | Weather warnings |
| SMHI **Hydro/Ocean observations** | Water level/temperature/waves and ice thickness (optional) |

The coordinator polls on an interval (default 300 s), normalizes responses, and computes derived values. Layers are fetched in parallel and handled independently: if an optional layer (e.g. water/ice/STRÅNG/warnings) fails, the integration tries to preserve last known good forecast data where appropriate.

### Freshness and cache

- Successful updates are cached locally.
- After restart, the last valid forecast data can be restored.
- When data becomes too old, sensors become unavailable (except the data-status sensor) to avoid presenting stale data as current.
- Cached data is not reused if it belongs to a different location/coordinate.

---

## Installation

### HACS (custom repository)
1. Add this repository as a **Custom repository** in HACS.
2. Install **SMHI Local**.
3. Restart Home Assistant.

### Manual
1. Copy `custom_components/smhi_local` into your `config/custom_components/`.
2. Restart Home Assistant.

---

## Configuration

### Add the integration
1. Go to **Settings → Devices & Services → Add integration**.
2. Search for **SMHI Local**.
3. Enter a name and coordinates (defaults to your HA location).

### Reconfigure
You can change **name/coordinates** via the integration’s **Configure/Reconfigure** flow. Coordinate changes update the integration unique ID and reload the entry; duplicate coordinates are blocked.

### Options
In options you can control:
- **Update interval** (seconds)
- **Warning area** (empty = point-in-polygon for your location, or e.g. `all`)
- **Water observations** on/off, source (`auto`/hydro/ocean), and optional station ID
- **Ice observations** on/off and optional station ID

Water/ice sensors are created when the feature is enabled, or when the sensor already exists from before (the feature was enabled previously). When disabled, previously enabled sensors become `unavailable` (cleaner for statistics than mixing text values), but they are not left orphaned in the UI.

---

## Entities and sensors (overview)

### Weather
- `weather.*` – current conditions + hourly/daily forecasts.

### Forecast/core values
- Temperature, feels like, humidity, pressure
- Wind speed/gust/direction
- Visibility
- Precipitation (mean/min/max/median), precipitation probability, frozen precipitation risk
- Clouds (cover, low/medium/high, base/top, cloud type)
- Symbol/condition

### Derived sensors
- **Next precipitation type/amount/time** (including a timestamp sensor for next precipitation)
- **Precipitation next 12 h** (interval-aware sum)
- **Thunder risk** (text + max %)
- **Next poor visibility** (including a timestamp sensor)
- **Next precipitation snow share**
- **Sunshine hours today** (STRÅNG + forecast remainder, with source/method attributes)

### Fire risk and warnings
- FWI index, GRASS index, and related fire-risk values
- Warning summary + count + attributes (warning list is capped to reduce recorder bloat)

### Water/ice (optional)
- Water level, water temperature, wave height, station, etc.
- Ice thickness, station, observation time/status

### Diagnostics/status
- **Data status** (`current` / `stale` / `no_data`, shown as `Current` / `Stale data` / `No data` in UI) + timestamps/age
- Forecast created/reference/model point (diagnostic; some disabled by default)

---

## Important behavior and limitations

- **Model-based, not a local weather station:** values come from SMHI models/observations for the nearest point/station.
- **Precipitation is interpreted conservatively:** the integration tries to distinguish real precipitation from low-probability drizzle using thresholds/probability.
- **Sunshine hours are an estimate:** STRÅNG is a model analysis (can be delayed). When STRÅNG is unavailable, a cloud-based estimate is used.
- **Cloud type/height are heuristics:** useful guidance, not certified meteorological measurements.
- **Water/ice are station-dependent:** nearest station is selected automatically (or by manual ID). Seasonal data may be missing.
- **Warnings:** default is point-in-polygon (recommended). `all` can produce many warnings.
- **Water/ice when disabled:** previously enabled entities remain but become `unavailable` when the feature is turned off (cleaner for statistics than text values).
- **Entity IDs/names:** the integration uses `has_entity_name`; unique IDs are stable, but display names may differ from older versions.

---

## What’s new in 1.6.9

**Focus:** polish after 1.6.8 — test stability, clearer release documentation, and cleaner behavior when water/ice is disabled.

- **Tests/timezone:** the day-part test in `test_core.py` now uses HA timezone (`dt_util.now()`/`as_local`) instead of the machine's local system time, making tests less sensitive to local `TZ`.
- **Water/ice when disabled (cleaner for statistics):** previously enabled water/ice sensors are kept (created when present in the entity registry) but become `unavailable` when the feature is turned off, instead of switching to text values in numeric sensors.
- **Config flow compatibility (newer HA):** the options flow handles `config_entry` being unavailable/raising `ValueError` in newer Home Assistant versions (access during init) via fallback.
- **CI/test environment:** pytest/conftest and workflow dependencies were adjusted for more stable runs on Python 3.13/HA test environments.
- **README/release notes:** fixed contradictions around water/ice and `data_status`, and documented breaking changes clearly.

**Breaking (from 1.6.8):** `data_status` now uses machine values `current`/`stale`/`no_data` (previously Swedish strings like `"Aktuell"`/`"Gammal data"`/`"Ingen data"`). The UI still shows translated labels, but automations/templates comparing against the old Swedish values must be updated.

### Verification (1.6.9)

- `/tmp/smhi_ruff_venv/bin/ruff check .` → **All checks passed!**
- `python3 -m py_compile` on changed modules/tests → **OK**
- Full `pytest`/`mypy` against a Home Assistant environment runs in CI (this environment does not have a full HA test environment locally).

## What’s new in 1.6.8 (hotfix)

**Focus:** fix incorrect precipitation info and make disabled water/ice sensors stable and properly translated.

- **Fix: freezing rain/drizzle vs snow share:** `Next precipitation` and `Snow share next precipitation` could contradict each other (e.g. `Underkylt regn` + `71% snö`). For pure rain/drizzle/freezing rain/freezing drizzle categories, snow share now reports `Ej tillämpligt` (not applicable). Mixed snow/rain and snow still report snow share.
- **Fix: next precipitation end time:** the period now ends at the start time of the first dry point after the interval (or is extended by inferred step length if the series ends during a wet run), instead of ending at the last wet point's start.
- **Fix: water/ice sensors when disabled:** previously enabled water/ice sensors are kept (created when present in the entity registry) and become `unavailable` when the feature is off, instead of becoming orphaned or mixing text values into numeric statistics.
- **Fix: weather `condition` with missing data:** now returns `None` instead of incorrectly falling back to `cloudy`.
- **More robust layer fetching:** an unexpected failure in one data layer no longer crashes the whole update (per-layer error handling).
- **Data status translatable:** machine values (`current`/`stale`/`no_data`) with UI translations (`Current`/`Stale data`/`No data`).

**Breaking (1.6.8):** `data_status` now uses machine values `current`/`stale`/`no_data` (previously Swedish strings like `"Aktuell"`/`"Gammal data"`/`"Ingen data"`). The UI still shows translated labels, but automations/templates comparing against the old Swedish values must be updated.

### Verification (1.6.8)

- `/tmp/smhi_ruff_venv/bin/ruff check .` → **All checks passed!**
- `python3 -m py_compile` on changed modules → **OK**
- Full `pytest`/`mypy` against a Home Assistant environment runs in CI (this environment does not have `homeassistant`/`mypy` installed locally).

## What’s new in 1.6.7

**Focus:** safe internal cleanup/refactoring for clearer domain boundaries and maintainability (no intended forecast-logic or user-visible behavior change).

- **Clearer cache domain ownership:** the “ignore restored cache from a different location” logic was moved to `cache.py` (`guard_restored_cache_state`), and the coordinator now uses that domain function.
- **Water/ice station-cache logic moved to the right domain:** cache lookup/throttle/fetch-plan/cache-update branch logic for water/ice moved to `cache.py`; `observation_helpers.py` remains as a compatibility wrapper.
- **Status logic consistency fix:** `derived_status.py` now uses the provided `cache_max_age_minutes` value when evaluating staleness as well (no intended behavior change with default values).
- **Safer API handling (small improvements):** narrower error handling, clearer payload/type guards, and consistent archive fallback for ocean-wave data in relevant cases.
- **Tests expanded:** more tests for cache guard/restore, station-cache branches, wrapper compatibility, and API/observation error paths.
- **Compatibility:** existing import paths/facades and test/monkeypatch compatibility are preserved.

### Verification (1.6.7)

- `python3 -m ruff check .` → **All checks passed!**
- `TZ=UTC python3 -m pytest -q tests/test_cache_and_helpers.py tests/test_api.py` → **18 passed, 1 warning** (`PytestConfigWarning: Unknown config option: asyncio_mode`, plugin missing in environment)
- The full `pytest` suite and `mypy` run in CI (this environment does not have `homeassistant`/`mypy` installed locally).
- Manifest/test/README synced to **1.6.7**
---

## Development and quality

The project includes unit tests for normalization, sun/day-night logic, precipitation logic, warnings, config flow/reconfigure, diagnostics, entities, and coordinator behavior. The quality approach is intentionally honest and practical: improve robustness, transparency, and Home Assistant fit without pretending model estimates are exact measurements.

---

## Attribution and license

Data from **SMHI Open Data**. This integration is an independent project and not an official SMHI product.

License: MIT (see [LICENSE](LICENSE)).
