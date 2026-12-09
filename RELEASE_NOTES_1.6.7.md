# Release Notes 1.6.7 / Releasenoteringar 1.6.7

## Svenska

**Version:** 1.6.7 (lokalt förberedd, ej pushad)  
**Fokus:** säker intern kodstädning/refaktorering för tydligare domängränser och bättre underhållbarhet. Ingen avsiktlig ändring av prognoslogik eller användarsynligt beteende.

### Vad som ändrats

- **Cache-domän tydligare:** Logiken för att avgöra om återställd cache ska ignoreras vid annan plats (`guard_restored_cache_state`) flyttades till `cache.py`. `coordinator.py` använder nu den funktionen vid cache-återställning.
- **Station-cache för vatten/is flyttad till rätt domän:** Branch-logik för lookup/throttle/fetch-plan/cache-uppdatering (vatten/is) flyttades till `cache.py`.
- **`observation_helpers.py` är nu en kompatibilitets-wrapper:** Modulen finns kvar men re-exporterar funktionerna från `cache.py` för att behålla befintliga importvägar och test-/monkeypatch-kompatibilitet.
- **Konsekvensfix i statusberäkning:** `derived_status.py` använder nu det inskickade värdet `cache_max_age_minutes` även i bedömningen av om data är gammal (`_data_is_stale`). Ingen avsedd beteendeförändring med nuvarande standardvärden.
- **Säkrare API-hantering (små förbättringar):** Snävare felhantering och tydligare typ-/payload-kontroller i observations-/forecast-lagret, konsekvent archive-fallback för havsvåg där det är relevant, samt små läsbarhetsstädningar i API-orkestrering.
- **Tester utökade:** Fler tester för cache-guard/restore, station-cache-brancher, wrapper-kompatibilitet och API/observations-felvägar (utan Home Assistant-runtimeberoende där det är möjligt).

### Kompatibilitet

- Inga avsiktliga ändringar i entiteter, unika ID:n, configflöde eller prognosberäkningar.
- Bakåtkompatibla importvägar/facader behålls (t.ex. `compat.py`, `derived.py`, `observation_helpers.py`).
- Lokalt förberedd release; ingen commit/tagg/push gjord av assistenten.

### Verifiering (lokalt i denna miljö)

- `python3 -m ruff check .` → **All checks passed!**
- `TZ=UTC python3 -m pytest -q tests/test_cache_and_helpers.py tests/test_api.py` → **18 passed, 1 warning** (`PytestConfigWarning: Unknown config option: asyncio_mode`, plugin saknas i miljön)
- Full `pytest`-svit och `mypy` kunde inte köras lokalt eftersom `homeassistant`/`mypy` saknas i miljön. GitHub Actions-workflow är grön enligt användaren.

---

## English

**Version:** 1.6.7 (locally prepared, not pushed)  
**Focus:** safe internal cleanup/refactoring for clearer domain boundaries and better maintainability. No intended forecast-logic or user-visible behavior changes.

### What changed

- **Clearer cache domain ownership:** The logic that decides whether restored cache should be ignored for a different location (`guard_restored_cache_state`) was moved to `cache.py`. `coordinator.py` now uses that function during cache restore.
- **Water/ice station-cache branch logic moved to the right domain:** Lookup/throttle/fetch-plan/cache-update branch logic for water/ice observations was moved to `cache.py`.
- **`observation_helpers.py` is now a compatibility wrapper:** The module remains in place but re-exports functions from `cache.py` to preserve existing import paths and test/monkeypatch compatibility.
- **Status calculation consistency fix:** `derived_status.py` now uses the provided `cache_max_age_minutes` value when evaluating staleness (`_data_is_stale`) as well. No intended behavior change with current default values.
- **Safer API handling (small improvements):** Narrower error handling and clearer type/payload guards in observation/forecast layers, consistent archive fallback for ocean wave data where relevant, and small readability cleanups in API orchestration.
- **Tests expanded:** More tests for cache guard/restore, station-cache branches, wrapper compatibility, and API/observation error paths (without Home Assistant runtime dependencies where possible).

### Compatibility

- No intended changes to entities, unique IDs, config flow, or forecast calculations.
- Backward-compatible import paths/facades are preserved (e.g. `compat.py`, `derived.py`, `observation_helpers.py`).
- Locally prepared release; no commit/tag/push was made by the assistant.

### Verification (local in this environment)

- `python3 -m ruff check .` → **All checks passed!**
- `TZ=UTC python3 -m pytest -q tests/test_cache_and_helpers.py tests/test_api.py` → **18 passed, 1 warning** (`PytestConfigWarning: Unknown config option: asyncio_mode`, plugin missing in environment)
- The full `pytest` suite and `mypy` could not be run locally because `homeassistant`/`mypy` are not installed in this environment. GitHub Actions workflow is green according to the user.
