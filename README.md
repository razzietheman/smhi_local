<p align="center">
  <img src="docs/assets/hero.svg" alt="SMHI Local – local weather data for Home Assistant" width="100%">
</p>

<p align="center">
  <a href="RELEASE_NOTES_2.0.0.md"><img alt="Version 2.0.0" src="https://img.shields.io/badge/version-2.0.0-2f81f7?style=for-the-badge"></a>
  <a href="https://www.home-assistant.io/"><img alt="Home Assistant 2024.11+" src="https://img.shields.io/badge/Home%20Assistant-2024.11%2B-41BDF5?style=for-the-badge&logo=homeassistant&logoColor=white"></a>
  <a href="https://hacs.xyz/"><img alt="HACS Custom" src="https://img.shields.io/badge/HACS-Custom-41BDF5?style=for-the-badge&logo=homeassistantcommunitystore&logoColor=white"></a>
  <img alt="257 tests" src="https://img.shields.io/badge/tests-257%20passed-3fb950?style=for-the-badge&logo=pytest&logoColor=white">
  <img alt="100% line and branch coverage" src="https://img.shields.io/badge/coverage-100%25%20lines%20%26%20branches-3fb950?style=for-the-badge">
  <a href="LICENSE"><img alt="MIT" src="https://img.shields.io/badge/license-MIT-blue?style=for-the-badge"></a>
</p>

<p align="center">
  <strong>Svenska</strong> · <a href="#english">English</a>
</p>

<a id="svenska"></a>

# SMHI Local

**Lokal väderdata från SMHI – gjord för Home Assistant.**

SMHI Local hämtar punktprognoser, solanalys, brandrisk, vädervarningar och valfria vatten-/isobservationer från SMHI:s öppna data. Resultatet blir en väderentitet, ett rejält set sensorer och färdiga svar på praktiska frågor som *blir det regn snart?*, *hur mycket kommer kommande 12 timmar?* och *är det åska på väg?*.

Integrationen är byggd för att vara **lokal, transparent och ärlig**: den visar när data är färsk eller gammal, blandar inte ihop modellvärden med mätningar och kraschar inte om ett enskilt datalager tillfälligt är nere.

> **Status:** 2.0.0 · Minsta Home Assistant: **2024.11.0** · HACS custom repository · Data från **SMHI Open Data (CC BY 4.0)**.

---

## Innehåll

- [Varför SMHI Local?](#varför-smhi-local)
- [Funktioner](#funktioner)
- [Datakällor](#datakällor)
- [Hur det fungerar](#hur-det-fungerar)
- [Installation](#installation)
- [Konfiguration](#konfiguration)
- [Entiteter och sensorer](#entiteter-och-sensorer)
- [Exempel för dashboard och automationer](#exempel-för-dashboard-och-automationer)
- [Beteenden och begränsningar](#beteenden-och-begränsningar)
- [Felsökning](#felsökning)
- [Utveckling och kvalitet](#utveckling-och-kvalitet)
- [Releasehistorik](#releasehistorik)
- [Licens och attribution](#licens-och-attribution)

---

## Varför SMHI Local?

| | |
|:--:|---|
| 📍 **Din punkt, inte en storstad** | Prognosen hämtas för valfri latitud/longitud – som standard din Home Assistant-plats. |
| 🧠 **Färdiga svar, inte bara rådata** | Nästa nederbörd, mängd kommande 12 h, åskrisk, dålig sikt och snöandel räknas fram åt dig. |
| 🕒 **Ärlig färskhet** | Datastatus visar `Aktuell`, `Gammal data` eller `Ingen data`. För gammal data döljs i stället för att se aktuell ut. |
| 🧩 **Tålig arkitektur** | Varje datalager hämtas och felhanteras separat. Ett trasigt lager tar inte ner resten. |
| 🇸🇪 **Svenska förhållanden** | SMHI:s prognoser, STRÅNG-sol, brandrisk (FWI/GRASS), IBWW-varningar, hydro-/oceanobservationer och isdata. |
| ✅ **Ordentligt testad** | 257 tester, 100 % rad- och grentäckning, ruff, mypy och CI på Python 3.12 + 3.13. |

---

## Funktioner

| Funktion | Vad du får |
|---|---|
| 🌦️ **Punktprognos** | SMHI snow1g för vald koordinat, med timvis värden och daglig sammanställning. |
| 🌡️ **Väderentitet** | `weather.*` med aktuellt väder, timprognos och daglig prognos – fungerar i vanliga weather-kort. |
| 📊 **Rika sensorer** | Upp till 64 sensorer för temperatur, vind, moln, nederbörd, sikt, åska, brandrisk, varningar och status. |
| 🧠 **Härledda insikter** | Nästa nederbörd (typ, mängd, tid), nederbörd kommande 12 h, åskrisk, nästa dåliga sikt, snöandel. |
| ☀️ **Soltimmar idag** | Observerad sol från SMHI STRÅNG + uppskattning för återstående dagsljus. |
| 🔥 **Brandrisk** | FWI-index, GRASS, ISI, BUI, FFMC, DMC, DC och svensk risklegend. |
| ⚠️ **Vädervarningar** | IBWW-varningar filtrerade till din punkt (point-in-polygon), ditt område eller hela Sverige. |
| 🌊 **Vatten och is** | Valfri vattennivå, vattentemperatur, våghöjd, istjocklek och stationsinformation. |
| 🩺 **Datastatus och diagnostik** | Färskhet, senaste lyckade hämtning, ålder, TTL och nedladdningsbar diagnostik med redigerade koordinater. |
| ⚙️ **UI-konfiguration** | Config flow, reconfigure och options – ingen YAML krävs. |

---

## Datakällor

| Källa | Används till | Kommentar |
|---|---|---|
| **SMHI snow1g** | Punktprognos: temperatur, nederbörd, vind, moln, sikt, symbol m.m. | Ersätter den tidigare pmp3g-prognosen. |
| **SMHI STRÅNG** (`strang1g`) | Observerade soltimmar idag | Parameter 119 = solskenstid i minuter per timme. |
| **SMHI fwif1g** | Brandrisk och gräsbrandsrisk | Daglig brandriskprognos. |
| **SMHI IBWW** | Vädervarningar | Filtreras mot din plats eller ett valt område. |
| **SMHI hydroobs** | Vattenstånd, vattentemperatur, istjocklek | Sjöar och vattendrag. |
| **SMHI ocobs** | Havstemperatur, havsnivå, våghöjd | Kust och hav. |

All data kommer från **SMHI Open Data**. SMHI Local är ett fristående projekt och **inte** en officiell SMHI-produkt.

---

## Hur det fungerar

1. **Coordinatorn pollar** prognos, brandrisk och varningar – standard var 300:e sekund (60–3600 s).
2. **Lagren hämtas parallellt** och hanteras var för sig. Ett fel i t.ex. vatten eller STRÅNG påverkar inte prognosen.
3. **Data normaliseras** till ett gemensamt format och härledda värden räknas fram (nästa nederbörd, 12 h-mängd, åskrisk, soltimmar m.m.).
4. **Senast fungerande data cachas** och kan återställas efter omstart. Cache från en annan plats återanvänds inte.
5. **Entiteterna uppdateras.** När prognosen blir äldre än 6 timmar markeras den som gammal: vanliga entiteter blir otillgängliga medan `data_status` fortsätter visa läget.

Vatten- och isobservationer är dyrare anrop och uppdateras **var sjätte poll** (standard: var 30:e minut). Prognos, brandrisk, varningar och STRÅNG uppdateras varje poll.

---

## Installation

### HACS (rekommenderat)

1. Öppna **HACS / Marketplace → Integrationer**.
2. Klicka på **⋮ → Custom repositories**.
3. Lägg till `https://github.com/razzietheman/smhi_local` som **Integration**.
4. Sök efter **SMHI Local** och installera.
5. Starta om Home Assistant.
6. Gå till **Inställningar → Enheter & tjänster → Lägg till integration** och välj **SMHI Local**.

### Manuellt

1. Kopiera `custom_components/smhi_local` till din `config/custom_components/`.
2. Starta om Home Assistant.
3. Lägg till integrationen via **Inställningar → Enheter & tjänster**.

### Krav

- Home Assistant **2024.11.0** eller nyare.
- Utgående HTTPS mot SMHI:s öppna API:er.
- Ingen extra Python-dependency installeras.

---

## Konfiguration

### Lägg till integrationen

Ange ett namn och koordinater. Standardvärdet är din Home Assistant-plats (`zone.home`). Integrationen skapar ett enhetspaket med väderentitet, sensorer och diagnostik.

### Reconfigure

Via integrationens **Configure/Reconfigure** kan du ändra **namn och koordinater**. Koordinatbytet uppdaterar integrationens unika ID och laddar om posten. Två integrationer kan inte ha samma koordinater.

### Options

| Inställning | Standard | Värden | Beskrivning |
|---|---|---|---|
| **Uppdateringsintervall** | `300` | 60–3600 sekunder | Hur ofta prognos, brandrisk och varningar hämtas. |
| **Varningsområde** | tomt | tomt / `all` / områdesnamn | Tomt = point-in-polygon för din punkt. `all` = hela Sverige. Ett namn matchar område eller geometri. |
| **Aktivera vatten** | av | på/av | Hämtar närmaste hydro- eller oceanstation. |
| **Typ av vattenstation** | `auto` | `auto` / `hydro` / `ocean` / `off` | `auto` väljer närmaste av sjö/vattendrag och hav. |
| **Manuellt vattenstations-ID** | tomt | stations-ID | Tomt = välj närmaste station automatiskt. |
| **Aktivera is** | av | på/av | Hämtar istjocklek och isstatus från hydroobs. |
| **Manuellt isstations-ID** | tomt | stations-ID | Tomt = välj närmaste station med istjocklek. |

När vatten eller is stängs av behålls redan skapade entiteter och visar **Ej aktiverad** i stället för att bli orphaned eller `unavailable`. Vatten-/isdata är säsongsberoende och kan saknas.

---

## Entiteter och sensorer

Alla entiteter använder `has_entity_name`. Unika ID:n är stabila; visningsnamn följer språket i Home Assistant.

### Väder

| Entitet | Innehåll |
|---|---|
| `weather.<namn>` | Aktuell temperatur, lufttryck, luftfuktighet, vind, byvind, sikt, condition samt timvis och daglig prognos. Attribut visar även datastatus och cache-TTL. |

### Aktuella värden

<details>
<summary><strong>Visa alla 25 aktuella sensorer</strong></summary>

| Grupp | Sensorer |
|---|---|
| Temperatur & luft | Temperatur (°C), Känns som (°C), Luftfuktighet (%), Lufttryck (hPa), Sikt (km) |
| Vind | Vindhastighet (m/s), Vindby (m/s), Vindriktning (text), Vindriktning grader (°) |
| Nederbörd | Nederbörd (mm/h), Nederbördsrisk (%), Nederbörd min/max/median (mm/h), Risk för frusen nederbörd (%) |
| Moln & förhållande | Vädersymbol, Förhållande, Molntyp, Molnmängd (%), Lågt molntäcke (%), Medelhögt molntäcke (%), Högt molntäcke (%), Molnbas (m), Molntopp (m) |
| Åska | Åskrisk nu (%) |

</details>

Utöver de enskilda sensorerna finns sammanställningssensorn **Aktuellt**. Dess state är vädersymbolen och attributen innehåller temperatur, luftfuktighet, tryck, vind, sikt, nederbörd, känns-som och de viktigaste härledda värdena – praktiskt för en kompakt dashboard eller en enda template.

### Härledda sensorer

| Sensor | Enhet | Beskrivning |
|---|---|---|
| Soltimmar idag | h | STRÅNG-observation + prognos för resten av dagsljuset. Attribut visar källa och metod. |
| Nästa nederbördstyp | – | T.ex. Regn, Snö eller Snöblandat regn. |
| Nästa nederbördsmängd | mm/h | Intensiteten för nästa verkliga nederbördstillfälle. |
| Nästa nederbördstid | – | Läsbar lokal tid. |
| Nästa nederbörd tidpunkt | timestamp | Maskinläsbar tid för automationer. |
| Nederbörd kommande 12h | mm | Intervallmedveten summering av kommande 12 timmar. |
| Åskrisk | – | Textsammanfattning av högsta åskrisk. |
| Åskrisk max % | % | Högsta åskrisk kommande 12 timmar. |
| Nästa dåliga sikt | – | Textsammanfattning av nästa period med sikt under 10 km. |
| Nästa dåliga sikt tidpunkt | timestamp | Maskinläsbar tid. |
| Snöandel nästa nederbörd | – | Uppskattad snöandel, eller ”Ej tillämpligt” för ren regn/duggregn. |

### Brandrisk

<details>
<summary><strong>Visa brandrisksensorer</strong></summary>

FWI-index (svensk legend), FWI-värde, FWI-index, ISI, BUI, FFMC, DMC, DC, Gräsbrandsrisk, Potentiell spridningshastighet (m/min) och Skogstorkt index.

</details>

### Varningar

| Sensor | Beskrivning |
|---|---|
| Varningar | Sammanfattning av aktiva varningar för valt område. |
| Antal varningar | Antal aktiva varningar. |

Attributen innehåller en begränsad varningslista för att undvika alltför stora recorder-attribut.

### Vatten och is (valfritt)

| Grupp | Sensorer |
|---|---|
| Vatten | Vattenstånd (cm), Vattentemperatur (°C), Våghöjd (m), Vattenstation, Avstånd till vattenstation (km) |
| Is | Istjocklek (cm), Isstation, Avstånd till isstation (km), Is observationstid, Isstatus |

### Diagnostik och status

| Sensor | Beskrivning |
|---|---|
| Datastatus | `current` / `stale` / `no_data` – visas som **Aktuell**, **Gammal data** eller **Ingen data**. Attribut: senaste lyckade hämtning, hämtningstid, ålder och TTL. |
| Prognos skapad | Prognosens skapandetid. Diagnostik, avstängd som standard. |
| Prognos referenstid | Prognosens referenstid. Diagnostik, avstängd som standard. |
| Modellpunkt | Prognosens gridpunkt. Diagnostik, avstängd som standard. |

Integrationen har **inga egna tjänster/actions**; allt styrs via entiteter, options och vanliga Home Assistant-funktioner. Diagnostik hämtas via **Inställningar → Enheter & tjänster → SMHI Local → Ladda ner diagnostik** och redigerar koordinater samt stations-ID:n.

---

## Exempel för dashboard och automationer

Fler färdiga kort finns i [LOVELACE_EXAMPLES.md](LOVELACE_EXAMPLES.md). Entity-ID:n beror på namnet du valde i config flow – exemplen antar att enheten heter **SMHI**.

### Weather-kort

```yaml
type: weather-forecast
entity: weather.smhi
show_forecast: true
forecast_type: hourly
```

### Sensorkort

```yaml
type: entities
title: SMHI Local
entities:
  - entity: sensor.smhi_temperatur
  - entity: sensor.smhi_kanns_som
  - entity: sensor.smhi_nasta_nederbordstyp
  - entity: sensor.smhi_nederbord_kommande_12h
  - entity: sensor.smhi_askrisk
  - entity: sensor.smhi_soltimmar_idag
  - entity: sensor.smhi_brandrisk
  - entity: sensor.smhi_datastatus
```

### Markdown med nästa nederbörd

```yaml
type: markdown
content: >
  **Nästa nederbörd:** {{ states('sensor.smhi_nasta_nederbordstyp') }}

  **Tid:** {{ states('sensor.smhi_nasta_nederbordstid') }}

  **Kommande 12 h:** {{ states('sensor.smhi_nederbord_kommande_12h') }} mm

  **Åskrisk:** {{ states('sensor.smhi_askrisk') }}
```

### Automation: regn kommande 12 timmar

```yaml
alias: SMHI – regn kommande 12 h
triggers:
  - trigger: numeric_state
    entity_id: sensor.smhi_nederbord_kommande_12h
    above: 1
actions:
  - action: notify.mobile_app_min_telefon
    data:
      title: SMHI Local
      message: >-
        {{ states('sensor.smhi_nasta_nederbordstyp') }} –
        {{ states('sensor.smhi_nederbord_kommande_12h') }} mm kommande 12 h.
```

### Automation: hög åskrisk

```yaml
alias: SMHI – hög åskrisk
triggers:
  - trigger: numeric_state
    entity_id: sensor.smhi_askrisk_max
    above: 50
actions:
  - action: notify.mobile_app_min_telefon
    data:
      title: Åskrisk
      message: "{{ states('sensor.smhi_askrisk') }}"
```

---

## Beteenden och begränsningar

- **Modellbaserat, inte en lokal mätstation.** Värden kommer från SMHI:s prognosmodeller och närmaste observationsstation – inte från en sensor på din tomt.
- **Nederbörd tolkas försiktigt.** Ett medelvärde räknas som verklig nederbörd först vid minst 0,1 mm/h och minst 50 % sannolikhet. Det undviker att låg-sannolikhetsdrizzle blir ”regn hela veckan”.
- **Soltimmar är en uppskattning.** STRÅNG är en analysmodell och kan ha fördröjning. När STRÅNG saknas används molnuppskattning; attributen visar vilken källa som användes.
- **Molntyp och molnhöjd är heuristiska.** Användbara som vägledning, inte som certifierade meteorologiska mätningar.
- **Brandrisk är daglig och säsongsberoende.** Värden kan saknas utanför säsong eller när prognosen inte täcker punkten.
- **Vatten och is är stationsberoende.** Närmaste station väljs automatiskt eller via manuellt ID. Istjocklek finns främst vintertid.
- **Varningar:** tomt område = strikt point-in-polygon (rekommenderat). `all` kan ge många varningar. Ett områdesnamn matchar både geometri och namn.
- **Gammal data döljs.** Efter 6 timmar utan lyckad uppdatering blir vanliga entiteter otillgängliga. `data_status` finns kvar så du kan se varför.
- **Vatten/is när funktionen är av:** befintliga entiteter visas som **Ej aktiverad** i stället för att bli orphaned.
- **Entity-ID:n kan skilja mellan versioner.** Unika ID:n är stabila, men visningsnamn följer Home Assistants språk och kan ha ändrats sedan äldre versioner.

---

## Felsökning

### Datastatus visar ”Gammal data” eller ”Ingen data”

1. Kontrollera att Home Assistant kan nå `opendata-download-metfcst.smhi.se`.
2. Titta i loggen efter `custom_components.smhi_local`-fel.
3. Öka uppdateringsintervallet om SMHI tillfälligt svarar långsamt.
4. Starta om integrationen. Senast fungerande data kan återställas från cache.

### Inga vatten- eller isentiteter

- Aktivera funktionen under **Options**.
- Kontrollera att rätt stationstyp är vald (`auto`, `hydro` eller `ocean`).
- Prova ett manuellt stations-ID om närmaste station saknar önskad parameter.
- Isdata är säsongsberoende och kan saknas på sommaren.

### Inga varningar

- Tomt varningsområde kräver att din punkt ligger **inuti** en varningspolygon.
- Prova `all` eller ett områdesnamn för att verifiera att varningsflödet fungerar.
- Vissa varningar gäller bara delar av dygnet eller specifika områden.

### Slå på debug-loggning

```yaml
logger:
  default: warning
  logs:
    custom_components.smhi_local: debug
```

Starta om Home Assistant eller ladda om integrationen och reproducera problemet. Glöm inte att stänga av debug-loggen efteråt.

### Diagnostik

**Inställningar → Enheter & tjänster → SMHI Local → Ladda ner diagnostik** ger en JSON med status, cache och konfiguration. Koordinater och stations-ID:n redigeras automatiskt.

---

## Utveckling och kvalitet

```text
257 tester · 100 % radtäckning (2 479 rader) · 100 % grentäckning (862 grenar)
ruff check . → All checks passed
mypy → Success: no issues found
CI: Python 3.12 + 3.13, hassfest och HACS-validering
```

Testerna är byggda för att vara **snabba och tidszonsdeterministiska**:

- Home Assistants tidszon sätts till `Europe/Stockholm` i testsviten.
- Tidskänsliga tester fryser eller bygger tid från UTC, så de klarar midnatt, årsskifte och båda sommartidsbytena.
- API-retryernas backoff sätts till 0 i tester – antalet försök är oförändrat, men sviten sover inte i onödan.
- `branch = true` är påslaget i coverage-konfigurationen; både rader och grenar måste vara täckta.

### Köra lokalt

```bash
python -m pip install -r requirements_test.txt

python -m pytest -q --cov=custom_components/smhi_local --cov-report=term-missing
ruff check .
python -m mypy
```

### Modulöversikt

| Modul | Ansvar |
|---|---|
| `api_forecast.py` | SMHI snow1g, brandrisk, varningar och STRÅNG. |
| `api_observations.py` | Hydro-/oceanobservationer och isdata. |
| `coordinator.py` | Polling, lagerhantering, cache och entitetsbundles. |
| `derived_forecast.py` | Härledda prognosvärden (nederbörd, åska, sol, sikt). |
| `derived_warnings.py` | Point-in-polygon och varningsfiltrering. |
| `derived_status.py` | Datastatus, färskhet och TTL. |
| `sensor.py` / `weather.py` | Home Assistant-entiteter. |
| `config_flow.py` | Config, reconfigure och options. |
| `diagnostics.py` | Nedladdningsbar diagnostik med redigering. |

---

## Releasehistorik

| Version | Fokus |
|---|---|
| **2.0.0** | Kvalitetsrelease: 100 % rad- och grentäckning, 257 tester, snabb och tidszonsdeterministisk svit, tvåspråkig dokumentation. Se [release notes](RELEASE_NOTES_2.0.0.md). |
| 1.6.9 | Teststabilitet, tydligare dokumentation och stabilare vatten/is-entiteter vid avstängning. |
| 1.6.8 | Hotfix för nederbörd/snöandel, sluttid för nederbörd och robustare lagerhämtning. |
| 1.6.7 | Intern refaktorering med tydligare domängränser och utökad testning. |

---

## Licens och attribution

Data från **SMHI Open Data** (CC BY 4.0). SMHI Local är ett fristående projekt och är inte en officiell SMHI-produkt.

Licens: **MIT** – se [LICENSE](LICENSE).

<p align="center">
  <sub>Byggd för Home Assistant · <a href="https://github.com/razzietheman/smhi_local/issues">Rapportera ett problem</a> · <a href="#english">Read in English</a></sub>
</p>

---

<a id="english"></a>

# SMHI Local (English)

<p align="center">
  <a href="#svenska">Svenska</a> · <strong>English</strong>
</p>

**Local weather data from SMHI – made for Home Assistant.**

SMHI Local fetches point forecasts, solar analysis, fire risk, weather warnings and optional water/ice observations from SMHI Open Data. The result is a weather entity, a rich set of sensors, and ready-made answers to practical questions like *will it rain soon?*, *how much is coming in the next 12 hours?* and *is thunder on the way?*.

The integration is designed to be **local, transparent and honest**: it shows whether data is fresh or stale, never pretends model values are on-site measurements, and keeps working when a single optional data layer is temporarily unavailable.

> **Status:** 2.0.0 · Minimum Home Assistant: **2024.11.0** · HACS custom repository · Data from **SMHI Open Data (CC BY 4.0)**.

---

## Contents

- [Why SMHI Local?](#why-smhi-local)
- [Features](#features)
- [Data sources](#data-sources)
- [How it works](#how-it-works)
- [Installation](#en-installation)
- [Configuration](#configuration)
- [Entities and sensors](#entities-and-sensors)
- [Dashboard and automation examples](#dashboard-and-automation-examples)
- [Behavior and limitations](#behavior-and-limitations)
- [Troubleshooting](#troubleshooting)
- [Development and quality](#development-and-quality)
- [Release history](#release-history)
- [License and attribution](#license-and-attribution)

---

## Why SMHI Local?

| | |
|:--:|---|
| 📍 **Your point, not a city** | Forecasts are fetched for any latitude/longitude – by default your Home Assistant location. |
| 🧠 **Answers, not just raw data** | Next precipitation, 12-hour amount, thunder risk, poor visibility and snow share are derived for you. |
| 🕒 **Honest freshness** | Data status reports `Current`, `Stale data` or `No data`. Stale data is hidden instead of looking current. |
| 🧩 **Resilient design** | Every data layer is fetched and handled independently. One broken layer does not take down the rest. |
| 🇸🇪 **Swedish conditions** | SMHI forecasts, STRÅNG sunshine, fire risk (FWI/GRASS), IBWW warnings, hydro/ocean observations and ice data. |
| ✅ **Thoroughly tested** | 257 tests, 100% line and branch coverage, ruff, mypy and CI on Python 3.12 + 3.13. |

---

## Features

| Feature | What you get |
|---|---|
| 🌦️ **Point forecast** | SMHI snow1g for your coordinates, with hourly values and a daily summary. |
| 🌡️ **Weather entity** | `weather.*` with current conditions, hourly forecast and daily forecast – works with standard weather cards. |
| 📊 **Rich sensors** | Up to 64 sensors for temperature, wind, clouds, precipitation, visibility, thunder, fire risk, warnings and status. |
| 🧠 **Derived insights** | Next precipitation (type, amount, time), precipitation in the next 12 h, thunder risk, next poor visibility, snow share. |
| ☀️ **Sunshine hours today** | Observed sunshine from SMHI STRÅNG + an estimate for the remaining daylight. |
| 🔥 **Fire risk** | FWI index, GRASS, ISI, BUI, FFMC, DMC, DC and the Swedish risk legend. |
| ⚠️ **Weather warnings** | IBWW warnings filtered to your point (point-in-polygon), your area, or all of Sweden. |
| 🌊 **Water and ice** | Optional water level, water temperature, wave height, ice thickness and station information. |
| 🩺 **Data status and diagnostics** | Freshness, last successful fetch, age, TTL and downloadable diagnostics with redacted coordinates. |
| ⚙️ **UI configuration** | Config flow, reconfigure and options – no YAML required. |

---

## Data sources

| Source | Used for | Notes |
|---|---|---|
| **SMHI snow1g** | Point forecast: temperature, precipitation, wind, clouds, visibility, symbol, etc. | Replaces the retired pmp3g forecast. |
| **SMHI STRÅNG** (`strang1g`) | Observed sunshine hours today | Parameter 119 = sunshine duration in minutes per hour. |
| **SMHI fwif1g** | Fire risk and grass-fire risk | Daily fire-weather forecast. |
| **SMHI IBWW** | Weather warnings | Filtered to your location or a selected area. |
| **SMHI hydroobs** | Water level, water temperature, ice thickness | Lakes and watercourses. |
| **SMHI ocobs** | Sea temperature, sea level, wave height | Coast and sea. |

All data comes from **SMHI Open Data**. SMHI Local is an independent project and **not** an official SMHI product.

---

## How it works

1. **The coordinator polls** forecast, fire risk and warnings – every 300 seconds by default (60–3600 s).
2. **Layers are fetched in parallel** and handled independently. A failure in water or STRÅNG does not affect the forecast.
3. **Data is normalized** into a common shape and derived values are computed (next precipitation, 12 h amount, thunder risk, sunshine hours, etc.).
4. **The last good data is cached** and can be restored after a restart. Cache from a different location is never reused.
5. **Entities update.** When the forecast is older than 6 hours it is marked stale: regular entities become unavailable while `data_status` keeps reporting the state.

Water and ice observations are more expensive calls and refresh **every sixth poll** (every 30 minutes by default). Forecast, fire risk, warnings and STRÅNG refresh on every poll.

---

<a id="en-installation"></a>

## Installation

### HACS (recommended)

1. Open **HACS / Marketplace → Integrations**.
2. Click **⋮ → Custom repositories**.
3. Add `https://github.com/razzietheman/smhi_local` as an **Integration**.
4. Search for **SMHI Local** and install it.
5. Restart Home Assistant.
6. Go to **Settings → Devices & services → Add integration** and select **SMHI Local**.

### Manual

1. Copy `custom_components/smhi_local` into your `config/custom_components/`.
2. Restart Home Assistant.
3. Add the integration via **Settings → Devices & services**.

### Requirements

- Home Assistant **2024.11.0** or newer.
- Outbound HTTPS access to SMHI's open APIs.
- No extra Python dependency is installed.

---

## Configuration

### Add the integration

Enter a name and coordinates. The default is your Home Assistant location (`zone.home`). The integration creates one device with a weather entity, sensors and diagnostics.

### Reconfigure

Use the integration's **Configure/Reconfigure** flow to change **name and coordinates**. Changing coordinates updates the integration's unique ID and reloads the entry. Two integrations cannot share the same coordinates.

### Options

| Setting | Default | Values | Description |
|---|---|---|---|
| **Update interval** | `300` | 60–3600 seconds | How often forecast, fire risk and warnings are fetched. |
| **Warning area** | empty | empty / `all` / area name | Empty = point-in-polygon for your location. `all` = all of Sweden. A name matches area or geometry. |
| **Enable water** | off | on/off | Fetches the nearest hydro or ocean station. |
| **Water station type** | `auto` | `auto` / `hydro` / `ocean` / `off` | `auto` picks the nearest of lake/watercourse and sea. |
| **Manual water station ID** | empty | station ID | Empty = choose the nearest station automatically. |
| **Enable ice** | off | on/off | Fetches ice thickness and ice status from hydroobs. |
| **Manual ice station ID** | empty | station ID | Empty = choose the nearest station with ice thickness. |

When water or ice is disabled, previously created entities are kept and show **Not enabled** instead of becoming orphaned or `unavailable`. Water/ice data is seasonal and may be missing.

---

## Entities and sensors

All entities use `has_entity_name`. Unique IDs are stable; display names follow the Home Assistant language.

### Weather

| Entity | Content |
|---|---|
| `weather.<name>` | Current temperature, pressure, humidity, wind, gust, visibility, condition, plus hourly and daily forecasts. Attributes also show data status and cache TTL. |

### Current values

<details>
<summary><strong>Show all 25 current sensors</strong></summary>

| Group | Sensors |
|---|---|
| Temperature & air | Temperature (°C), Feels like (°C), Humidity (%), Air pressure (hPa), Visibility (km) |
| Wind | Wind speed (m/s), Wind gust (m/s), Wind direction (text), Wind direction degrees (°) |
| Precipitation | Precipitation (mm/h), Precipitation probability (%), Precipitation min/max/median (mm/h), Frozen precipitation risk (%) |
| Clouds & condition | Weather symbol, Condition, Cloud type, Cloud cover (%), Low cloud cover (%), Medium cloud cover (%), High cloud cover (%), Cloud base (m), Cloud top (m) |
| Thunder | Thunder risk now (%) |

</details>

In addition to the individual sensors there is a summary sensor called **Current**. Its state is the weather symbol, and its attributes contain temperature, humidity, pressure, wind, visibility, precipitation, feels-like and the most important derived values – handy for a compact dashboard or a single template.

### Derived sensors

| Sensor | Unit | Description |
|---|---|---|
| Sunshine hours today | h | STRÅNG observation + forecast for the remaining daylight. Attributes show source and method. |
| Next precipitation type | – | E.g. Rain, Snow or Mixed rain and snow. |
| Next precipitation amount | mm/h | Intensity of the next real precipitation event. |
| Next precipitation time | – | Human-readable local time. |
| Next precipitation time (timestamp) | timestamp | Machine-readable time for automations. |
| Precipitation next 12h | mm | Interval-aware sum for the next 12 hours. |
| Thunder risk | – | Text summary of the highest thunder risk. |
| Thunder risk max % | % | Highest thunder risk in the next 12 hours. |
| Next poor visibility | – | Text summary of the next period with visibility below 10 km. |
| Next poor visibility time | timestamp | Machine-readable time. |
| Next precipitation snow share | – | Estimated snow share, or "Not applicable" for pure rain/drizzle. |

### Fire risk

<details>
<summary><strong>Show fire-risk sensors</strong></summary>

FWI index (Swedish legend), FWI value, FWI index, ISI, BUI, FFMC, DMC, DC, Grass fire risk, Potential spread rate (m/min) and Forest dryness index.

</details>

### Warnings

| Sensor | Description |
|---|---|
| Warnings | Summary of active warnings for the selected area. |
| Warning count | Number of active warnings. |

Attributes contain a capped warning list to avoid oversized recorder attributes.

### Water and ice (optional)

| Group | Sensors |
|---|---|
| Water | Water level (cm), Water temperature (°C), Wave height (m), Water station, Water station distance (km) |
| Ice | Ice thickness (cm), Ice station, Ice station distance (km), Ice observed at, Ice status |

### Diagnostics and status

| Sensor | Description |
|---|---|
| Data status | `current` / `stale` / `no_data` – shown as **Current**, **Stale data** or **No data**. Attributes: last successful fetch, fetch time, age and TTL. |
| Forecast created | Forecast creation time. Diagnostic, disabled by default. |
| Forecast reference time | Forecast reference time. Diagnostic, disabled by default. |
| Grid point | Forecast grid point. Diagnostic, disabled by default. |

The integration has **no custom services/actions**; everything is controlled through entities, options and standard Home Assistant features. Diagnostics are available via **Settings → Devices & services → SMHI Local → Download diagnostics** and redact coordinates and station IDs.

---

## Dashboard and automation examples

More ready-made cards are available in [LOVELACE_EXAMPLES.md](LOVELACE_EXAMPLES.md). Entity IDs depend on the name you chose in the config flow – the examples assume the device is named **SMHI**.

### Weather card

```yaml
type: weather-forecast
entity: weather.smhi
show_forecast: true
forecast_type: hourly
```

### Sensor card

```yaml
type: entities
title: SMHI Local
entities:
  - entity: sensor.smhi_temperature
  - entity: sensor.smhi_feels_like
  - entity: sensor.smhi_next_precipitation_type
  - entity: sensor.smhi_precipitation_next_12h
  - entity: sensor.smhi_thunder_risk
  - entity: sensor.smhi_sunshine_hours_today
  - entity: sensor.smhi_fire_risk
  - entity: sensor.smhi_data_status
```

### Markdown with the next precipitation

```yaml
type: markdown
content: >
  **Next precipitation:** {{ states('sensor.smhi_next_precipitation_type') }}

  **Time:** {{ states('sensor.smhi_next_precipitation_time') }}

  **Next 12 h:** {{ states('sensor.smhi_precipitation_next_12h') }} mm

  **Thunder risk:** {{ states('sensor.smhi_thunder_risk') }}
```

### Automation: rain in the next 12 hours

```yaml
alias: SMHI – rain in the next 12 h
triggers:
  - trigger: numeric_state
    entity_id: sensor.smhi_precipitation_next_12h
    above: 1
actions:
  - action: notify.mobile_app_my_phone
    data:
      title: SMHI Local
      message: >-
        {{ states('sensor.smhi_next_precipitation_type') }} –
        {{ states('sensor.smhi_precipitation_next_12h') }} mm in the next 12 h.
```

### Automation: high thunder risk

```yaml
alias: SMHI – high thunder risk
triggers:
  - trigger: numeric_state
    entity_id: sensor.smhi_thunder_risk_max
    above: 50
actions:
  - action: notify.mobile_app_my_phone
    data:
      title: Thunder risk
      message: "{{ states('sensor.smhi_thunder_risk') }}"
```

---

## Behavior and limitations

- **Model-based, not a local weather station.** Values come from SMHI forecast models and the nearest observation station – not from a sensor in your garden.
- **Precipitation is interpreted conservatively.** An ensemble mean counts as real precipitation only at 0.1 mm/h or more and at least 50% probability. This avoids low-probability drizzle turning into "rain all week".
- **Sunshine hours are an estimate.** STRÅNG is an analysis model and may be delayed. When STRÅNG is unavailable, a cloud-based estimate is used; attributes show which source was used.
- **Cloud type and height are heuristics.** Useful guidance, not certified meteorological measurements.
- **Fire risk is daily and seasonal.** Values may be missing outside the season or when the forecast does not cover the point.
- **Water and ice are station-dependent.** The nearest station is selected automatically or by manual ID. Ice thickness is mainly available in winter.
- **Warnings:** an empty area means strict point-in-polygon (recommended). `all` can produce many warnings. An area name matches both geometry and name.
- **Stale data is hidden.** After 6 hours without a successful update, regular entities become unavailable. `data_status` remains available so you can see why.
- **Water/ice when disabled:** existing entities show **Not enabled** instead of becoming orphaned.
- **Entity IDs may differ between versions.** Unique IDs are stable, but display names follow the Home Assistant language and may have changed since older versions.

---

## Troubleshooting

### Data status shows "Stale data" or "No data"

1. Make sure Home Assistant can reach `opendata-download-metfcst.smhi.se`.
2. Look for `custom_components.smhi_local` errors in the log.
3. Increase the update interval if SMHI is temporarily slow to respond.
4. Restart the integration. The last good data can be restored from cache.

### No water or ice entities

- Enable the feature under **Options**.
- Check that the right station type is selected (`auto`, `hydro` or `ocean`).
- Try a manual station ID if the nearest station lacks the requested parameter.
- Ice data is seasonal and may be missing in summer.

### No warnings

- An empty warning area requires your point to be **inside** a warning polygon.
- Try `all` or an area name to verify that the warning feed works.
- Some warnings only apply during parts of the day or to specific areas.

### Enable debug logging

```yaml
logger:
  default: warning
  logs:
    custom_components.smhi_local: debug
```

Restart Home Assistant or reload the integration and reproduce the issue. Remember to turn off debug logging afterwards.

### Diagnostics

**Settings → Devices & services → SMHI Local → Download diagnostics** returns JSON with status, cache and configuration. Coordinates and station IDs are redacted automatically.

---

## Development and quality

```text
257 tests · 100% line coverage (2,479 statements) · 100% branch coverage (862 branches)
ruff check . → All checks passed
mypy → Success: no issues found
CI: Python 3.12 + 3.13, hassfest and HACS validation
```

The test suite is designed to be **fast and timezone-deterministic**:

- Home Assistant's timezone is set to `Europe/Stockholm` in the test suite.
- Time-sensitive tests freeze or build time from UTC, so they pass at midnight, across New Year and across both DST transitions.
- API retry backoff is set to 0 in tests – the number of attempts is unchanged, but the suite does not sleep unnecessarily.
- `branch = true` is enabled in the coverage config; both lines and branches must be covered.

### Run locally

```bash
python -m pip install -r requirements_test.txt

python -m pytest -q --cov=custom_components/smhi_local --cov-report=term-missing
ruff check .
python -m mypy
```

### Module overview

| Module | Responsibility |
|---|---|
| `api_forecast.py` | SMHI snow1g, fire risk, warnings and STRÅNG. |
| `api_observations.py` | Hydro/ocean observations and ice data. |
| `coordinator.py` | Polling, layer handling, cache and entity bundles. |
| `derived_forecast.py` | Derived forecast values (precipitation, thunder, sun, visibility). |
| `derived_warnings.py` | Point-in-polygon and warning filtering. |
| `derived_status.py` | Data status, freshness and TTL. |
| `sensor.py` / `weather.py` | Home Assistant entities. |
| `config_flow.py` | Config, reconfigure and options. |
| `diagnostics.py` | Downloadable diagnostics with redaction. |

---

## Release history

| Version | Focus |
|---|---|
| **2.0.0** | Quality release: 100% line and branch coverage, 257 tests, a fast and timezone-deterministic suite, and bilingual documentation. See [release notes](RELEASE_NOTES_2.0.0.md). |
| 1.6.9 | Test stability, clearer documentation and more stable water/ice entities when disabled. |
| 1.6.8 | Hotfix for precipitation/snow share, precipitation end time and more robust layer fetching. |
| 1.6.7 | Internal refactoring with clearer domain boundaries and expanded testing. |

---

## License and attribution

Data from **SMHI Open Data** (CC BY 4.0). SMHI Local is an independent project and is not an official SMHI product.

License: **MIT** – see [LICENSE](LICENSE).

<p align="center">
  <sub>Built for Home Assistant · <a href="https://github.com/razzietheman/smhi_local/issues">Report an issue</a> · <a href="#svenska">Läs på svenska</a></sub>
</p>

