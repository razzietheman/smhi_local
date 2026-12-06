# 🚀 SMHI Local 1.5.6

> [!TIP]
> **Soltimmar idag** är nu mer robust när SMHI STRÅNG ligger efter: sensorn tappar inte timmar i glappet och dubbelräknar inte pågående timme.

**Släppdatum:** 6 december 2026  
**Minsta Home Assistant:** 2024.8.0  
**Kvalitetsnivå:** Arbete pågår mot Bronze  
**Typ:** Underhåll/releasefix · inga icke-bakåtkompatibla ändringar

---

## 🛠️ Nytt i 1.5.6 – intern städning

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

## ✅ Verifierat för releasen

- `python3 -m py_compile custom_components/smhi_local/*.py` → OK
- `python3 -m pytest -q` → **39 tester passerar**
- Manifest, `strings.json`, translations och `hacs.json` → validerade

Testerna täcker normalisering, symbol→condition, soltid, dagsdelar, nederbördsfilter, soltimmar/molnfilter, molnhöjdsfönster, TTL, per-lager-cache, varningsfilter, stations-ID, prognosfönster, tillgänglighet, timeout-loggning och config/options-flow.

---

## 🙏 Attribution

Data från **SMHI Open Data**.  
Integrationen är märkt **SMHI Open Data Powered by Rasmus**.

MIT-licens – se [LICENSE](LICENSE).
