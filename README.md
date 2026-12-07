# SMHI Local

**SMHI Local** är en anpassad Home Assistant-integration som hämtar punktprognos och lokala observations-/riskdata från SMHI:s öppna data och gör dem användbara i vardagen: som sensorer, som väderentitet och som underlag för automationer, dashboards och beslutsstöd.

Den här integrationen är byggd för dig som vill ha mer än en enkel väderikon. Den försöker svara på praktiska frågor som: *Blir det regn snart? Hur mycket kommer nästa 12 timmar? Är det risk för åska, dålig sikt eller gräsbrand? Hur ligger vattennivån eller isen vid närmaste station?* Samtidigt är den ärlig med att en del värden är modellberäkningar och uppskattningar, inte exakta mätningar på din tomt.

> **Status:** 1.6.1 (lokal release) · Minsta Home Assistant: **2024.11.0** · Ingen push/publicering gjord.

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

Vatten/is-sensorer skapas bara när respektive funktion är aktiverad.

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
- **Entity-ID/namn:** integrationen använder `has_entity_name`; unika ID:n är stabila, men visningsnamn kan skilja från äldre versioner.

---

## Nytt i 1.6.1

**Fokus:** korrektare nederbörds-/åsklogik, robustare uppdateringar och bättre tidsfält.

- **Nederbörd nästa/12 h mer konsekvent:** `precip_next_12h` använder samma “riktig nederbörd”-bedömning som nästa-nederbörd och summerar intervallmedvetet över 12h-fönstret.
- **Pågående regn upptäcks bättre:** nästa nederbörd/period kan nu inkludera pågående nederbörd som startade före “nu”.
- **Daglig prognos förbättrad:** väljer representativ dagpunkt nära middag för symbol/vind och summerar nederbörd intervallmedvetet.
- **Åskrisk utan påhittad procent:** åsksymbol tvingar inte längre upp risken till 80%; modellens sannolikhet används.
- **Nya timestamp-sensorer:** `next_precip_time_iso` och `next_bad_visibility_time_iso`.
- **Snabbare/mindre skört hämtflöde:** forecast/fire/varningar/STRÅNG/vatten/is hämtas parallellt; stationsval för vatten/is cachas i minnet.
- **Varningsattribut begränsas:** `warnings_list` trunkeras (med total/trunkerad-indikator) för att minska recorder-belastning.
- **Reconfigure/cache/forecast-fixar från 1.6.1-arbetet:** koordinatbyte vid reconfigure, ingen cache-återanvändning över platsbyte, forecast-listeners uppdateras, dag/natt beräknas för postens koordinater, cache-sparning fördröjs (`delay_save`).
- **Vatten/is-entiteter:** skapas bara när funktionen är aktiverad; saknad data returnerar `None` i stället för textvärden som bryter numerisk metadata.

### Verifiering (1.6.1)

- `python3 -m pytest -q` → **53 passed, 1 warning** (`PytestConfigWarning: Unknown config option: asyncio_mode`)
- `ruff check .` → **All checks passed!**
- Manifest/test/README synkade till **1.6.1**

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

> **Status:** 1.6.1 (local release) · Minimum Home Assistant: **2024.11.0** · No push/publication performed.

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

Water/ice sensors are only created when the feature is enabled.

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
- **Entity IDs/names:** the integration uses `has_entity_name`; unique IDs are stable, but display names may differ from older versions.

---

## What’s new in 1.6.1

**Focus:** more accurate precipitation/thunder logic, more robust updates, and better time fields.

- **More consistent next/12h precipitation:** `precip_next_12h` uses the same “real precipitation” criteria as next-precipitation and sums interval-aware over the 12h window.
- **Ongoing rain detection improved:** next precipitation/period can now include ongoing precipitation that started before “now”.
- **Daily forecast improved:** picks a representative midday point for symbol/wind and sums precipitation interval-aware.
- **Thunder risk without invented percentage:** thunder symbols no longer force risk to 80%; the model probability is used.
- **New timestamp sensors:** `next_precip_time_iso` and `next_bad_visibility_time_iso`.
- **Faster/less fragile fetch flow:** forecast/fire/warnings/STRÅNG/water/ice are fetched in parallel; water/ice station selection is cached in memory.
- **Warning attributes capped:** `warnings_list` is trimmed (with total/truncated indicators) to reduce recorder load.
- **Reconfigure/cache/forecast fixes included in this 1.6.1 work:** coordinate changes in reconfigure, no cache reuse across location changes, forecast listeners are updated, day/night uses entry coordinates, cache writes are delayed (`delay_save`).
- **Water/ice entities:** created only when the feature is enabled; missing data returns `None` instead of text values that break numeric metadata.

### Verification (1.6.1)

- `python3 -m pytest -q` → **53 passed, 1 warning** (`PytestConfigWarning: Unknown config option: asyncio_mode`)
- `ruff check .` → **All checks passed!**
- Manifest/test/README synced to **1.6.1**

---

## Development and quality

The project includes unit tests for normalization, sun/day-night logic, precipitation logic, warnings, config flow/reconfigure, diagnostics, entities, and coordinator behavior. The quality approach is intentionally honest and practical: improve robustness, transparency, and Home Assistant fit without pretending model estimates are exact measurements.

---

## Attribution and license

Data from **SMHI Open Data**. This integration is an independent project and not an official SMHI product.

License: MIT (see [LICENSE](LICENSE)).
