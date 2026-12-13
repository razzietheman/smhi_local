# Lovelace-exempel – SMHI Local

**Svenska** · [English](#english)

Entity-ID:n beror på namnet du satte i config flow. Exemplen antar att enheten heter **SMHI** (t.ex. `sensor.smhi_temperatur`). Byt namn om din enhet heter något annat.

---

## Enkel weather-kort

```yaml
type: weather-forecast
entity: weather.smhi
show_forecast: true
forecast_type: hourly
```

## Sensor-rader (TTS / dashboard)

```yaml
type: entities
title: SMHI just nu
entities:
  - entity: sensor.smhi_temperatur
  - entity: sensor.smhi_kanns_som
  - entity: sensor.smhi_vindriktning
  - entity: sensor.smhi_sikt
  - entity: sensor.smhi_molntyp
  - entity: sensor.smhi_askrisk
  - entity: sensor.smhi_nasta_nederbordstyp
  - entity: sensor.smhi_nasta_nederbordstid
```

## Markdown med nästa nederbörd

```yaml
type: markdown
content: >
  **Nästa nederbörd:** {{ states('sensor.smhi_nasta_nederbordstyp') }}

  **Tid:** {{ states('sensor.smhi_nasta_nederbordstid') }}

  **Kommande 12 h:** {{ states('sensor.smhi_nederbord_kommande_12h') }} mm

  **Åska:** {{ states('sensor.smhi_askrisk') }}
```

## Datastatus och soltimmar

```yaml
type: entities
title: SMHI kvalitet
entities:
  - entity: sensor.smhi_datastatus
  - entity: sensor.smhi_soltimmar_idag
  - entity: sensor.smhi_prognos_skapad
  - entity: sensor.smhi_modellpunkt
```

> `Datastatus` visar `Aktuell`, `Gammal data` eller `Ingen data`. De två sista är diagnostik och kan behöva aktiveras i entitetsregistret.

## Automation: regn kommande 12 timmar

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

---

## English

Entity IDs depend on the name you chose in the config flow. The examples assume the device is named **SMHI** (e.g. `sensor.smhi_temperature`). Rename them if your device has another name.

## Simple weather card

```yaml
type: weather-forecast
entity: weather.smhi
show_forecast: true
forecast_type: hourly
```

## Sensor rows (TTS / dashboard)

```yaml
type: entities
title: SMHI right now
entities:
  - entity: sensor.smhi_temperature
  - entity: sensor.smhi_feels_like
  - entity: sensor.smhi_wind_direction
  - entity: sensor.smhi_visibility
  - entity: sensor.smhi_cloud_type
  - entity: sensor.smhi_thunder_risk
  - entity: sensor.smhi_next_precipitation_type
  - entity: sensor.smhi_next_precipitation_time
```

## Markdown with the next precipitation

```yaml
type: markdown
content: >
  **Next precipitation:** {{ states('sensor.smhi_next_precipitation_type') }}

  **Time:** {{ states('sensor.smhi_next_precipitation_time') }}

  **Next 12 h:** {{ states('sensor.smhi_precipitation_next_12h') }} mm

  **Thunder risk:** {{ states('sensor.smhi_thunder_risk') }}
```

## Data status and sunshine

```yaml
type: entities
title: SMHI quality
entities:
  - entity: sensor.smhi_data_status
  - entity: sensor.smhi_sunshine_hours_today
  - entity: sensor.smhi_forecast_created
  - entity: sensor.smhi_grid_point
```

> `Data status` shows `Current`, `Stale data` or `No data`. The last two are diagnostics and may need to be enabled in the entity registry.

## Automation: rain in the next 12 hours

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
