# CDU eRegister Integration Client

The Odoo side of the eRegister ↔ CDU exchange. It talks to the FHIR prescription repository only through OpenHIM, as the `cdu` client.

| Flow | What happens | Schedule |
|---|---|---|
| INT-02 pull | Searches `Task?owner=Organization/<CDU>&status=requested` with the MedicationRequest and Patient included. Creates a `cdu.prescription` (intake source *eRegister (FHIR)*), matching facility and collection point. | every 2 min* |
| INT-03 status | Every CDU state change is published on the Task (`status`, `businessStatus`, `statusReason`). Read first, then written back with `If-Match`, so an eRegister change made in between is never overwritten. | every 1 min* |
| Visit answers | After every pull: reads the visit form answers eRegister sends a few seconds after the prescription, and the latest viral load, for prescriptions still waiting for them. See below. | with each pull |
| Cancellations | Searches cancelled Tasks owned by the CDU. Before production (verification, validation, rejected) the CDU prescription is cancelled automatically. Later it is flagged with a banner and an activity for an admin. | every 5 min* |

\* Defaults. Change them in CDU › Configuration › eRegister Integration › Synchronisation (1 minute to 24 hours). They are stored on the scheduled jobs themselves, which module upgrades don't overwrite.

Claiming a Task is just the first status publication (`accepted` / `received`). The prescription is committed before the claim is sent, so a claimed Task is never lost.

## Status mapping

| CDU state | Task.status | businessStatus |
|---|---|---|
| awaiting verification / validation | accepted | received |
| rejected to call center | on-hold | query-raised (+ statusReason) |
| rejected to facility | rejected | returned-to-facility (+ statusReason) |
| awaiting batching … boxing | in-progress | in-preparation |
| awaiting dispatch | in-progress | ready-for-dispatch |
| dispatched | in-progress | dispatched |
| collected (Collect & Go code 12) | completed | collected (+ executionPeriod.end) |
| returned uncollected (Collect & Go code 11 or 16) | failed | uncollected-returned (+ executionPeriod.end) |
| cancelled by the CDU | cancelled | cancelled |

This follows the "Status Map" tab of the Bonolo_CDU_eRegister_Data_Mapping sheet. eRegister also cancels with `cancelled` / `cancelled`; the module tells its own cancellation apart by what it last published, so a CDU cancellation is never read back as an eRegister one.

Collected and returned uncollected come from **confirmed** Collect & Go parcel statuses (`cdu_elmis`): code 12 *Collected by Customer*, and code 11 *Returned to CDU (Confirmed)* or 16 *Returned to Vendor* (Collect & Go's "vendor" is the CDU). Unconfirmed statuses are recorded for information only. The collection or return time goes in `Task.executionPeriod.end`; the CDU does not publish MedicationDispense yet. R4 `Task.statusReason` holds one concept: it carries the first rejection reason as a code and all reasons in its text.

## Visit form answers and viral load

eRegister sends the prescription bundle first, then the visit: an Encounter with the form answers as Observations (contract 0.4.0, Exchange workflow page). The CDU creates the prescription straight away and fills these in afterwards (`models/cdu_eregister_visit.py`):

| eRegister answer | CDU field |
|---|---|
| Type of Visit | New or Revisit |
| ART, Follow-up date (CIEL 5096) | Next clinical appointment, when the prescription has no Next Clinical Visit Date extension |
| Any known drug allergies, and "If yes, please specify" | Has allergies, and Allergies. Allergy records (AllergyIntolerance) take precedence |
| Pick-up District | E-locker district. Fallback: the collection point's town |
| Pick-up Locker Type | Pick-up Locker Type (eRegister tab) |
| Latest viral load, from any visit: eRegister's "HIVTC, Viral Load Result" answer (or LOINC 25836-8) | Latest VL result: `>= 20 copies/mL`, `< 20 copies/mL` or `Undetectable`. Latest VL collection date: the "Blood drawn date" answered on the same visit, else the visit's date. A newer result replaces an older one |

- **Finding the visit:** `MedicationRequest.encounter` when eRegister sets it; otherwise the patient's Encounter whose start equals the prescription's `authoredOn`.
- **When:** at the end of every pull, while the prescription is *awaiting verification*, for up to 24 hours (`VISIT_ANSWERS_RETRY_HOURS`). Then it is marked *Not received* and the form shows a warning. **Check eRegister Again** on the prescription looks again at any time.
- **Answers fill only empty fields.** Nothing a data clerk has entered is overwritten. A resubmission keeps answers already received and looks the visit up again.
- **The codes** are in `models/fhir_contract.py`. eRegister confirmed they are the same on every facility. The codes for the Revisit and Restarted answers aren't confirmed yet; until then those answers are matched by their label.

**Warnings on the form** (they never block verification):
- visit answers not received;
- dates out of order (prescription date, then pickup date, then next clinical appointment);
- an e-locker pickup without a phone number.

## Resubmission

When the facility corrects a returned prescription, eRegister sets the Task back to `requested`. The next pull updates the CDU prescription from the amended MedicationRequest, reseeds regimen products if the regimen changed, and returns it to the stage it was rejected from.

## Matching reference data

- Facility: `Organization/<id>`, where the id is the facility code (NAMING.md §5). An unknown facility is created from the Organization record.
- Pickup point: `Location/pup-<ref>` → `cdu.collection.point.remote_location_id = <ref>`. If that ref is shared by several collection points, the Location name decides. If nothing matches, the name is kept in *Drug Pickup Point* for the clerk to resolve.

## EMR Sync button

CDU staff see an **EMR Sync** button in the top bar, next to their name. The coloured dot shows sync health:

| Dot | Meaning |
|---|---|
| Green | Up to date |
| Amber | Never synced, or no successful sync for two pull intervals (at least 10 minutes) while automatic sync is on |
| Red | The last attempt failed |
| Grey | Automatic sync off, or not configured |

Clicking it shows:
- the last successful sync, what it pulled (new, re-sent, failed) and whether it was automatic or started by someone
- the last new prescription received
- the error from a failed attempt
- status updates that could not be sent to eRegister
- **Pull prescriptions now**

Administrators also get links to the settings and the API log.

Every pull is recorded in `ir.config_parameter` (`cdu.eregister.last_pull`, `cdu.eregister.last_successful_pull`), whether it was scheduled, started from this button or started from Settings. A Postgres advisory lock lets only one pull run at a time, so a manual pull and the scheduled one never overlap.

## Configuration

CDU › Configuration › eRegister Integration. The OpenHIM password is not shipped with the module; synchronisation stays idle until it is set. Use **Test Connection** and **Pull Prescriptions Now** to check the setup. Every write, and every failed call, is in CDU › Configuration › eRegister API Logs.

## Tests

```sh
odoo -d <throwaway-db> -i cdu_eregister --without-demo=all --test-tags /cdu_eregister --stop-after-init --no-http
```

The tests run against an in-memory fake of the repository; they make no network calls. `test_visit_answers.py` covers the visit form answers and viral load.

`cdu_prescription` needs the Python library `openpyxl`, which the Bahmni Odoo image doesn't include. `bahmni-standard/docker/odoo/Dockerfile` adds it, and compose builds that image. The Bahmni image exists only for linux/amd64, so on Apple Silicon a plain `docker compose build odoo` fails with "no match for platform in manifest". Build it with `DOCKER_DEFAULT_PLATFORM=linux/amd64 docker compose build odoo`.
