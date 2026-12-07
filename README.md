# 🚀 SMHI Local 1.6.0

> [!TIP]
> **1.6.0** fokuserar på kvalitet och intern struktur: `has_entity_name`-migrering, diagnostik, ikon-/exception-översättningar, reconfigure-flöde och säkrare uppdelning av coordinatorn.

**Släppdatum:** 7 december 2026  
**Minsta Home Assistant:** 2024.8.0  
**Kvalitetsnivå:** Arbete pågår mot Bronze (viktiga lokala kvalitetsregler på plats; officiell Home Assistant Brands-submission är extern)  
**Typ:** Kvalitets-/strukturrelease · inga avsiktliga API-brytningar

**English summary:** Quality/structure release. Adds `has_entity_name` migration, diagnostics, icon/exception translations, reconfigure flow, and a safer coordinator refactor. No intentional breaking API changes; entity unique IDs are unchanged.

---

## 🆕 Nytt i 1.6.0

- **`has_entity_name`-migrering:** sensorer använder nu Home Assistants entity-namnmodell med `translation_key` (unika ID:n oförändrade).
- **Entity-/ikon-översättningar:** namn och ikoner finns via `translations/` + `icons.json`.
- **Exception-översättningar:** setup-/uppdateringsfel använder översättningsbara HA-undantag.
- **Diagnostik:** ny config entry-diagnostik med redaktion av koordinater/stations-ID.
- **Reconfigure-flöde:** config entry kan konfigureras om via UI.
- **Intern refaktor:** `coordinator.py` är uppdelad i mindre moduler (`api.py`, `derived.py`, `formatting.py`) med kompatibla wrappers för test/monkeypatch.
- **Kvalitetsmetadata:** `quality_scale.yaml` uppdaterad till explicit/ärlig hassfest-stil.

> [!NOTE]
> Visningsnamn kan justeras av `has_entity_name`-migreringen, men entity-registrets unika ID:n är oförändrade.

---

## 🆕 New in 1.6.0 (English)

- **`has_entity_name` migration:** sensors now use Home Assistant's entity naming model with `translation_key` (unique IDs unchanged).
- **Entity/icon translations:** names and icons are provided via `translations/` + `icons.json`.
- **Exception translations:** setup/update errors use translatable Home Assistant exceptions.
- **Diagnostics:** new config-entry diagnostics with redaction of coordinates/station IDs.
- **Reconfigure flow:** config entry can be reconfigured from the UI.
- **Internal refactor:** `coordinator.py` was split into smaller modules (`api.py`, `derived.py`, `formatting.py`) with compatibility wrappers for tests/monkeypatching.
- **Quality metadata:** `quality_scale.yaml` updated to an explicit, honest hassfest-style status.

> [!NOTE]
> Display names may change due to the `has_entity_name` migration, but entity registry unique IDs are unchanged.

---

## 🛠️ Tidigare i 1.5.6 – intern städning

- **Koduppdelning:** formateringshjälpare flyttade till `formatting.py` (förberedelse för vidare uppdelning av `coordinator.py`).
- **Weather:** `PARALLEL_UPDATES = 0` satt även för weather-plattformen.
- **Dokumentation:** STRÅNG parameter 119 verifieringskommentar i koden.
- **Releasefix:** manifest/test/README synkade till samma version.

---

## ☀️ Från 1.5.5 – säkrare soltimmar

- **STRÅNG-lagg hanteras:** bara fullbordade STRÅNG-timmar räknas som observerade.
- **Ingen dubbelräkning:** pågående timme räknas inte både som STRÅNG och prognos.
- **Inget tids-glapp:** när STRÅNG ligger efter fylls gapet mellan sista STRÅNG-timme och nu med prognosuppskattning.
- **Ny diagnostik:** attributet `strang_last_hour` visar sista STRÅNG-timme som ingick.
- **Verifierad parameter:** STRÅNG parameter 119 (solskenstid, minuter/timme, 0–60) verifierad mot SMHI STRÅNG Open Data 2026-12-05.

---

## ☀️ Från 1.5.4 – Soltimmar idag

Ny härledd sensor: **`Soltimmar idag`** (`h`).

| Egenskap | Värde |
|---|---|
| Namn | Soltimmar idag |
| Enhet | `h` (timmar) |
| Källa | SMHI STRÅNG (analys) + SMHI snow1g (prognos) + HA:s solberäkning |
| Metod | Observerade STRÅNG-soltimmar för passerad del av dagen + molnuppskattning för återstående dagsljus |

### Hur det beräknas

Meteorologiskt är soltimmar den tid då solen står över horisonten **och** direkt solljus når marken utan att blockeras av tjocka moln.

Sensorn använder nu SMHI:s **STRÅNG**-modell (parameter 119, solskenstid minuter/timme) när data finns för dagens datum:

1. Hämtar STRÅNG-solskenstid för lokal dag (UTC-intervall) och summerar observerade timmar.
2. Beräknar återstående dagsljus från nu till slutet av dagen med snow1g-prognosen.
3. Viktar återstående dagsljus med moln/nederbörd (låga/medelhöga moln blockerar mest, höga tunna mindre, dimma/nederbörd nära 0).
4. Returnerar `observerat + prognosremainder`.

Om STRÅNG-data inte finns tillgängligt än (analysprodukten kan ligga efter) faller sensorn tillbaka till ren molnuppskattning för hela dagen.

### Attribut

- `daylight_hours_today` – dagsljustimmar som ingick i beräkningen
- `source` – `smhi_strang_plus_forecast` eller `smhi_cloud_estimate`
- `observed_hours` – timmar från STRÅNG (när tillgängligt)
- `forecast_remaining_hours` – uppskattade återstående soltimmar (när STRÅNG används)
- `method` – beskriver blandningen

> [!NOTE]
> STRÅNG är en modellanalys (inte pyrheliometer på platsen) och kan ha fördröjning. Värdet är därför en praktisk uppskattning för automationer/dashboard, inte en officiell stationsmätning.

---

## 🪵 Från 1.5.3 (oförändrat)

| Scenario | Före | Efter |
|---|---|---|
| `TimeoutError` mot SMHI | Full stacktrace i loggen, en gång per poll och lager | Kort varning: `SMHI snow1g: TimeoutError: ...` |
| Upprepade misslyckanden | 4+ identiska varningar/tracebacks per lager | En varning per lager, sedan debug i 10 minuter |
| HTTP 503 | Hela HTML-sidan i loggen | `SMHI fire: HTTP 503 Service Unavailable` |

Timeout-/nätverksfel loggas kortfattat och throttlas per lager (`FETCH_ERROR_LOG_INTERVAL_MINUTES = 10`). Oväntade Python-fel loggas fortfarande med traceback.

---

## 🐛 Från 1.5.2 (oförändrat)

| Sensor | Före | Efter |
|---|---|---|
| `sensor.smhi_askrisk` | `Liten åskrisk 3% i morgon förmiddag klockan 06` | `Liten åskrisk 3% i morgon bitti klockan 06` |
| `sensor.smhi_nasta_nederbordstid` | `07:00 söndag 29 november - 01:00 fredag 4 december` | `13:00 måndag 30 november - 01:00 onsdag 2 december` |

---

## ✨ Stabilitetsgrund (1.5.1)

| | Nyhet | Varför det spelar roll |
|---|---|---|
| 🛡️ | **Datastatus** | Visar `Aktuell`, `Gammal data` eller `Ingen data`. |
| ⏳ | **6 timmars cache-TTL** | Gammal data visas aldrig som aktuell. |
| 🌙 | **Rätt natt/dag** | `clear-night` och `sunny` beräknas per prognostidpunkt. |
| 🧩 | **Per-lager last-good** | Brandrisk, varningar, vatten och is fallerar oberoende. |
| ☁️ | **Molnhöjd med källa** | Uppskattade värden markeras med `estimated` och `source`. |
| ⚡ | **Snabbare uppdateringar** | Alla bundlar beräknas en gång per coordinator-uppdatering. |

---

## 📦 Uppgradering

> [!NOTE]
> Inga breaking changes. Uppgradera via HACS eller ersätt `custom_components/smhi_local` och starta om Home Assistant.

Den nya sensorn skapas automatiskt efter omstart.

---

## ✅ Verifierat för 1.6.0

- `python3 -m pytest -q` → **49 passed, 1 warning** (`PytestConfigWarning: Unknown config option: asyncio_mode`)
- `/tmp/smhi_ruff_venv/bin/ruff check .` → **All checks passed!**
- Manifest/README/testversion synkade till **1.6.0**

Testerna täcker bland annat normalisering, symbol→condition, soltid/soltimmar, molnhöjd, nederbördslogik, varningsfilter, vatten/is-stationer, cache/TTL, timeout-loggning, config/options/reconfigure-flow, entitetstillgänglighet och diagnostik-redaktion.

---

## ✅ Verified for 1.6.0 (English)

- `python3 -m pytest -q` → **49 passed, 1 warning** (`PytestConfigWarning: Unknown config option: asyncio_mode`)
- `/tmp/smhi_ruff_venv/bin/ruff check .` → **All checks passed!**
- Manifest/README/test version synced to **1.6.0**

Tests cover normalization, symbol→condition, sun/time logic, sunshine/cloud handling, precipitation logic, warning filtering, water/ice station handling, cache/TTL, timeout logging, config/options/reconfigure flow, entity availability, and diagnostics redaction.

---

## 🙏 Attribution

Data från **SMHI Open Data**.  
Integrationen är märkt **SMHI Open Data Powered by Rasmus**.

MIT-licens – se [LICENSE](LICENSE).

## 🙏 Attribution (English)

Data from **SMHI Open Data**.  
This integration is labeled **SMHI Open Data Powered by Rasmus**.

MIT License – see [LICENSE](LICENSE).
