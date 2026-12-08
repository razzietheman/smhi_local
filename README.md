# SMHI Local

**SMHI Local** är en anpassad Home Assistant-integration som hämtar punktprognos och lokala observations-/riskdata från SMHI:s öppna data och gör dem användbara i vardagen: som sensorer, som väderentitet och som underlag för automationer, dashboards och beslutsstöd.

Den här integrationen är byggd för dig som vill ha mer än en enkel väderikon. Den försöker svara på praktiska frågor som: *Blir det regn snart? Hur mycket kommer nästa 12 timmar? Är det risk för åska, dålig sikt eller gräsbrand? Hur ligger vattennivån eller isen vid närmaste station?* Samtidigt är den ärlig med att en del värden är modellberäkningar och uppskattningar, inte exakta mätningar på din tomt.

> **Status:** 1.6.2 (lokal release, ej pushad) · Minsta Home Assistant: **2024.11.0**.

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

Vatten/is-sensorer skapas alltid. När funktionen är avstängd visar sensorerna `Ej aktiverad` (tillgängliga) i stället för att bli otillgängliga/orphaned.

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
- **Datastatus** (`Aktuell` / `Gammal data` / `Ingen data`) + tidsstämplar/ålder
- Prognosens skapad/referenstid/modellpunkt (diagnostik; vissa är avstängda som standard)

---

## Viktiga beteenden och begränsningar

- **Modellbaserat, inte en lokal mätstation:** värden kommer från SMHI:s modeller/observationer för närmaste punkt/station.
- **Nederbörd är tolkad försiktigt:** integrationen försöker skilja verklig nederbörd från låg-sannolikhetsdrizzle genom trösklar/sannolikhet.
- **Soltimmar är en uppskattning:** STRÅNG är modellanalys (kan ha fördröjning). När STRÅNG saknas används molnuppskattning.
- **Molntyp/molnhöjd är heuristiska:** användbara som vägledning, inte flyg-/meteorologicertifikat.
- **Vatten/is är stationsberoende:** närmaste station väljs automatiskt (eller manuellt ID). Säsongsdata kan saknas.
- **Varningar:** default är punkt-i-polygon (rekommenderas). `all` kan ge många varningar.
- **Vatten/is när avstängt:** entiteterna finns kvar men visar `Ej aktiverad` tills funktionen slås på.
- **Entity-ID/namn:** integrationen använder `has_entity_name`; unika ID:n är stabila, men visningsnamn kan skilja från äldre versioner.

---

## Nytt i 1.6.2

**Fokus:** stabilare soltidslogik, tydligare vatten/is-läge och mindre omstart/reload-överraskningar.

- **STRÅNG-soltimmar mer robusta:** soltimmar summeras timme-för-timme från lokal midnatt, endast avslutade timmar räknas och summeringen stoppas vid första saknad timme efter påbörjad data (gap fylls av prognosremainder i stället för att tyst tappas).
- **STRÅNG-tidsstämpel verifierad:** mot riktig SMHI STRÅNG-data är `date_time` timmens start; integrationens `hour_end = date_time + 1h`-tolkning är därför korrekt.
- **Vatten/is tydligare när avstängt:** vatten/is-sensorer skapas alltid och visar `Ej aktiverad` när funktionen är av (tillgängliga, inte orphaned/unavailable). Numeriska värden returneras bara när funktionen är aktiv.
- **Vatten/is-cache över omstart:** vald station (cache) sparas i persistent cache och återställs vid HA-omstart.
- **Mindre onödig polling:** vatten/is hämtas inte lika ofta när data redan finns (auto: var 6:e poll), medan manuellt valt stations-ID alltid hämtas.
- **Weather-lyssnarfix:** forecast-uppdateringar till väderentiteten schemaläggs korrekt när HA:s listener-API är async (åtgärdar “coroutine was never awaited”).
- **Reconfigure utan dubbel reload:** reconfigure uppdaterar posten och låter normal reload-hantering ta hand om omladdning.
- **Intern städning:** cachelogik bruten ut till `cache.py`, koordinatorn förenklad och tester utökade för STRÅNG-gap/leading-missing/ongoing, disabled-sensorläge och weather-listener.

### Verifiering (1.6.2)

- `TZ=UTC python3 -m pytest -q` → **67 passed, 1 warning** (`PytestConfigWarning: Unknown config option: asyncio_mode`)
- `/tmp/smhi_ruff_venv/bin/ruff check .` → **All checks passed!**
- Manifest/test/README synkade till **1.6.2**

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

> **Status:** 1.6.2 (local release, not pushed) · Minimum Home Assistant: **2024.11.0**.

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

Water/ice sensors are always created. When the feature is disabled, they show `Ej aktiverad` (available) instead of becoming unavailable/orphaned.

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
- **Data status** (`Current` / `Stale` / `No data` in Swedish values today) + timestamps/age
- Forecast created/reference/model point (diagnostic; some disabled by default)

---

## Important behavior and limitations

- **Model-based, not a local weather station:** values come from SMHI models/observations for the nearest point/station.
- **Precipitation is interpreted conservatively:** the integration tries to distinguish real precipitation from low-probability drizzle using thresholds/probability.
- **Sunshine hours are an estimate:** STRÅNG is a model analysis (can be delayed). When STRÅNG is unavailable, a cloud-based estimate is used.
- **Cloud type/height are heuristics:** useful guidance, not certified meteorological measurements.
- **Water/ice are station-dependent:** nearest station is selected automatically (or by manual ID). Seasonal data may be missing.
- **Warnings:** default is point-in-polygon (recommended). `all` can produce many warnings.
- **Water/ice when disabled:** entities remain but show `Ej aktiverad` until the feature is enabled.
- **Entity IDs/names:** the integration uses `has_entity_name`; unique IDs are stable, but display names may differ from older versions.

---

## What’s new in 1.6.2

**Focus:** more robust sunshine logic, clearer water/ice state, and fewer restart/reload surprises.

- **More robust STRÅNG sunshine hours:** sunshine is summed hour-by-hour from local midnight, only completed hours are counted, and summation stops at the first missing hour after data has started (gaps are left to the forecast remainder instead of being silently dropped).
- **STRÅNG timestamp semantics verified:** against real SMHI STRÅNG data, `date_time` is the hour start; the integration’s `hour_end = date_time + 1h` interpretation is therefore correct.
- **Clearer water/ice disabled state:** water/ice sensors are always created and show `Ej aktiverad` when the feature is disabled (available, not orphaned/unavailable). Numeric values are returned only when the feature is enabled.
- **Water/ice cache survives restarts:** selected station cache is persisted and restored on HA restart.
- **Less unnecessary polling:** water/ice are not fetched as often when data already exists (auto: every 6th poll), while manually selected station IDs are always fetched.
- **Weather listener fix:** forecast updates are scheduled correctly when HA’s listener API is async (fixes “coroutine was never awaited”).
- **Reconfigure without double reload:** reconfigure updates the entry and lets the normal reload handler perform the reload.
- **Internal cleanup:** cache logic moved to `cache.py`, coordinator simplified, and tests expanded for STRÅNG gap/leading-missing/ongoing, disabled-sensor state, and the weather listener.

### Verification (1.6.2)

- `TZ=UTC python3 -m pytest -q` → **67 passed, 1 warning** (`PytestConfigWarning: Unknown config option: asyncio_mode`)
- `/tmp/smhi_ruff_venv/bin/ruff check .` → **All checks passed!**
- Manifest/test/README synced to **1.6.2**
---

## Development and quality

The project includes unit tests for normalization, sun/day-night logic, precipitation logic, warnings, config flow/reconfigure, diagnostics, entities, and coordinator behavior. The quality approach is intentionally honest and practical: improve robustness, transparency, and Home Assistant fit without pretending model estimates are exact measurements.

---

## Attribution and license

Data from **SMHI Open Data**. This integration is an independent project and not an official SMHI product.

License: MIT (see [LICENSE](LICENSE)).
