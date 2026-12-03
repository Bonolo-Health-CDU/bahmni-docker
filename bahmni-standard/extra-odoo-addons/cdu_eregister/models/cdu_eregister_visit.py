"""Visit form answers and the latest viral load from eRegister.

eRegister sends the prescription bundle first and the visit (an Encounter and
its form Observations) a few seconds later, so the CDU creates the
prescription straight away and fills these in afterwards: at the end of every
pull, until they arrive (contract 0.4.0, Exchange workflow page).

Answers only fill empty fields, so nothing a data clerk has entered is
overwritten. The latest viral load replaces an older one.
"""
import logging
import re
from datetime import datetime, timedelta

from odoo import _, fields, models

from odoo.addons.cdu_prescription.models.constants import (
    E_LOCKER_DISTRICT_SELECTION,
    normalize_e_locker_district,
)

from . import fhir_contract as fc

_logger = logging.getLogger(__name__)

VALID_DISTRICTS = {district for district, _label in E_LOCKER_DISTRICT_SELECTION}
_INSTANT = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.\d+)?(Z|[+-]\d{2}:\d{2})?$")
# Fields the visit answers may fill, in the order they are reported.
ANSWER_FIELDS = (
    "new_or_revisit",
    "next_clinical_visit_date",
    "has_allergies",
    "allergies",
    "e_locker_district",
    "eregister_pickup_type",
)


def parse_instant(value):
    """A FHIR dateTime as a datetime, or None if it has no time of day."""
    match = _INSTANT.match((value or "").strip())
    if not match:
        return None
    zone = match.group(2)
    return datetime.fromisoformat(match.group(1) + ("+00:00" if zone == "Z" else zone or ""))


def same_instant(first, second):
    """Equal moments; a value without a time zone is compared by its clock time."""
    if (first.tzinfo is None) != (second.tzinfo is None):
        return first.replace(tzinfo=None) == second.replace(tzinfo=None)
    return first == second


def fhir_date(value):
    """A FHIR date or dateTime as 'YYYY-MM-DD', or False."""
    if not value or len(value) < 10:
        return False
    try:
        return fields.Date.to_string(fields.Date.to_date(value[:10]))
    except ValueError:
        return False


def district_from_text(text):
    """'Pick-up District Maseru' or a town name -> a CDU e-locker district."""
    text = re.sub(r"(?i)^\s*pick-?\s*up\s+district\s*", "", text or "")
    district = normalize_e_locker_district(text)
    return district if district in VALID_DISTRICTS else False


def _codes(concept):
    return {(coding.get("system"), coding.get("code")) for coding in (concept or {}).get("coding") or []}


def _label(concept):
    concept = concept or {}
    return concept.get("text") or next(
        (coding.get("display") for coding in concept.get("coding") or [] if coding.get("display")), ""
    )


def _number(value):
    return ("%d" % value) if float(value).is_integer() else ("%s" % value)


def viral_load_text(observation):
    """The result as the CDU shows it: '40 copies/mL', '< 50 copies/mL', 'Target not detected'."""
    quantity = observation.get("valueQuantity")
    if quantity and quantity.get("value") is not None:
        unit = quantity.get("unit") or quantity.get("code") or "copies/mL"
        comparator = quantity.get("comparator")
        return " ".join(part for part in (comparator, _number(quantity["value"]), unit) if part)
    if observation.get("valueInteger") is not None:
        return "%s copies/mL" % observation["valueInteger"]
    if observation.get("valueString"):
        return observation["valueString"].strip()
    answer = observation.get("valueCodeableConcept")
    for system, code in _codes(answer):
        if system == fc.EREGISTER_CONCEPT_SYSTEM and code in fc.VL_RESULT_ANSWERS:
            return fc.VL_RESULT_ANSWERS[code]
    return _label(answer) or False


class CduEregisterVisit(models.AbstractModel):
    _name = "cdu.eregister.visit"
    _description = "CDU eRegister Visit Answers"

    def _client(self):
        return self.env["cdu.eregister.client"]

    # ------------------------------------------------------------------
    # Reading the repository
    # ------------------------------------------------------------------
    def _ensure_prescription_details(self, prescription):
        """Prescriptions received before visit answers existed: read authoredOn and encounter."""
        if prescription.fhir_authored_on or not prescription.fhir_medication_request_id:
            return
        medication_request = self._client().read_reference(
            "MedicationRequest/%s" % prescription.fhir_medication_request_id, prescription=prescription
        )
        prescription.write(self.prescription_link_values(medication_request))

    def prescription_link_values(self, medication_request):
        """What the CDU keeps from a MedicationRequest to find its visit later."""
        encounter = ((medication_request.get("encounter") or {}).get("reference") or "")
        return {
            "fhir_authored_on": medication_request.get("authoredOn") or False,
            "fhir_encounter_id": encounter.split("/", 1)[1] if encounter.startswith("Encounter/") else False,
        }

    def find_encounter_id(self, prescription):
        """The visit: MedicationRequest.encounter, else the patient's Encounter
        that started when the prescription was written."""
        if prescription.fhir_encounter_id:
            return prescription.fhir_encounter_id
        authored = parse_instant(prescription.fhir_authored_on)
        if authored is None or not prescription.fhir_patient_id:
            return False
        bundle = self._client().get(
            "Encounter",
            params={
                "subject": "Patient/%s" % prescription.fhir_patient_id,
                "date": "ge%s" % prescription.fhir_authored_on[:10],
                "_count": 50,
            },
            call_type="READ_VISIT",
            prescription=prescription,
        )
        for entry in bundle.get("entry") or []:
            encounter = entry.get("resource") or {}
            if encounter.get("resourceType") != "Encounter":
                continue
            start = parse_instant((encounter.get("period") or {}).get("start"))
            if start is not None and same_instant(start, authored):
                return encounter.get("id")
        return False

    def _observations(self, prescription, params):
        bundle = self._client().get("Observation", params=params, call_type="READ_VISIT", prescription=prescription)
        return [
            entry["resource"]
            for entry in bundle.get("entry") or []
            if (entry.get("resource") or {}).get("resourceType") == "Observation"
            and entry["resource"].get("status") not in ("entered-in-error", "cancelled")
        ]

    def latest_viral_load(self, prescription):
        if not prescription.fhir_patient_id:
            return {}
        observations = self._observations(
            prescription,
            {
                "subject": "Patient/%s" % prescription.fhir_patient_id,
                "code": ",".join("%s|%s" % code for code in fc.VIRAL_LOAD_CODES),
                "_sort": "-date",
                "_count": 1,
            },
        )
        if not observations:
            return {}
        observation = observations[0]
        collected = self._blood_drawn_date(prescription, observation) or (
            observation.get("effectiveDateTime")
            or (observation.get("effectivePeriod") or {}).get("start")
            or observation.get("issued")
        )
        return {
            "latest_vl_result": viral_load_text(observation),
            "latest_vl_collection_date": fhir_date(collected),
        }

    def _blood_drawn_date(self, prescription, result):
        """eRegister's form: the blood drawn date answered on the result's visit."""
        encounter = (result.get("encounter") or {}).get("reference")
        if not encounter or (fc.EREGISTER_CONCEPT_SYSTEM, fc.CONCEPT_VL_RESULT) not in _codes(result.get("code")):
            return False
        drawn = self._observations(
            prescription,
            {
                "encounter": encounter,
                "code": "%s|%s" % (fc.EREGISTER_CONCEPT_SYSTEM, fc.CONCEPT_VL_BLOOD_DRAWN),
                "_count": 1,
            },
        )
        return drawn and (drawn[0].get("valueDateTime") or drawn[0].get("valueDate")) or False

    # ------------------------------------------------------------------
    # Interpreting the answers
    # ------------------------------------------------------------------
    def answers_from(self, observations):
        """CDU field values from a visit's form Observations."""
        def asks(observation, concept, ciel=None):
            codes = _codes(observation.get("code"))
            return (fc.EREGISTER_CONCEPT_SYSTEM, concept) in codes or bool(ciel and (fc.CIEL_SYSTEM, ciel) in codes)

        values = {}
        has_allergies = details = None
        for observation in observations:
            answer = observation.get("valueCodeableConcept")
            if asks(observation, fc.CONCEPT_VISIT_TYPE):
                visit_type = self._visit_type(answer)
                if visit_type:
                    values["new_or_revisit"] = visit_type
            elif asks(observation, fc.CONCEPT_FOLLOW_UP_DATE, fc.CIEL_FOLLOW_UP_DATE):
                follow_up = fhir_date(observation.get("valueDateTime") or observation.get("valueDate"))
                if follow_up:
                    values["next_clinical_visit_date"] = follow_up
            elif asks(observation, fc.CONCEPT_ANY_ALLERGIES):
                has_allergies = self._yes_no(answer)
            elif asks(observation, fc.CONCEPT_ALLERGY_DETAILS):
                details = (observation.get("valueString") or _label(answer) or "").strip() or None
            elif asks(observation, fc.CONCEPT_PICKUP_DISTRICT):
                district = district_from_text(_label(answer))
                if district:
                    values["e_locker_district"] = district
            elif asks(observation, fc.CONCEPT_LOCKER_TYPE):
                if (fc.EREGISTER_CONCEPT_SYSTEM, fc.ANSWER_E_LOCKER) in _codes(answer):
                    values["eregister_pickup_type"] = "E-locker"
                elif _label(answer):
                    values["eregister_pickup_type"] = _label(answer)
        if has_allergies == "yes" or (has_allergies is None and details):
            values["has_allergies"] = "yes"
            if details:
                values["allergies"] = details
        elif has_allergies == "no":
            values["has_allergies"] = "no"
        return values

    def _visit_type(self, answer):
        for system, code in _codes(answer):
            if system == fc.EREGISTER_CONCEPT_SYSTEM and code in fc.VISIT_TYPE_ANSWERS:
                return fc.VISIT_TYPE_ANSWERS[code]
        return fc.VISIT_TYPE_LABELS.get(_label(answer).strip().lower(), False)

    def _yes_no(self, answer):
        codes = _codes(answer)
        if (fc.EREGISTER_CONCEPT_SYSTEM, fc.ANSWER_YES) in codes:
            return "yes"
        if (fc.EREGISTER_CONCEPT_SYSTEM, fc.ANSWER_NO) in codes:
            return "no"
        label = _label(answer).strip().lower()
        return label if label in ("yes", "no") else None

    # ------------------------------------------------------------------
    # Updating the prescription
    # ------------------------------------------------------------------
    def _empty_field_values(self, prescription, values):
        """Only the values for fields that are still empty ('unknown' allergies count as empty)."""
        updates = {}
        for name, value in values.items():
            if value in (None, False, ""):
                continue
            current = prescription[name]
            if name == "has_allergies":
                if current in (False, "unknown"):
                    updates[name] = value
            elif not current:
                updates[name] = value
        # The allergy answer and its details go together: when the yes/no
        # answer isn't applied (allergy records or a clerk decided), neither
        # are the details.
        if "has_allergies" in values and "has_allergies" not in updates:
            updates.pop("allergies", None)
        return updates

    def _newer_viral_load(self, prescription, viral_load):
        if not viral_load.get("latest_vl_result"):
            return {}
        new_date = viral_load.get("latest_vl_collection_date")
        old_date = prescription.latest_vl_collection_date
        if (
            not prescription.latest_vl_result
            or (new_date and not old_date)
            or (new_date and old_date and fields.Date.to_date(new_date) > old_date)
        ):
            return viral_load
        return {}

    def refresh(self, prescription, final=False):
        """Fill in the visit answers and the latest viral load.

        Returns True when the visit answers were found. final: this is the
        last attempt, so fall back to the pickup point's town for the district.
        """
        self._ensure_prescription_details(prescription)
        updates = {"eregister_visit_checked_at": fields.Datetime.now()}
        encounter_id = self.find_encounter_id(prescription)
        answers = {}
        if encounter_id:
            if not prescription.fhir_encounter_id:
                updates["fhir_encounter_id"] = encounter_id
            answers = self.answers_from(
                self._observations(prescription, {"encounter": "Encounter/%s" % encounter_id, "_count": 200})
            )
        found = bool(answers)
        if (found or final) and "e_locker_district" not in answers and prescription.collection_point_id:
            district = district_from_text(prescription.collection_point_id.city)
            if district:
                answers["e_locker_district"] = district
        filled = self._empty_field_values(prescription, answers)
        viral_load = self._newer_viral_load(prescription, self.latest_viral_load(prescription))
        if found:
            updates["eregister_visit_answers_state"] = "received"
        prescription.write(dict(updates, **filled, **viral_load))

        reported = [prescription._fields[name].string for name in ANSWER_FIELDS if name in filled]
        if viral_load:
            reported.append(_("Latest viral load"))
        if reported:
            prescription.message_post(
                body=_("Filled in from eRegister: %s.") % ", ".join(reported)
            )
        return found

    def fill_pending(self, commit=False):
        """Look again for visit answers that hadn't arrived. Runs after every pull."""
        sync = self.env["cdu.eregister.sync"]
        cutoff = fields.Datetime.now() - timedelta(hours=fc.VISIT_ANSWERS_RETRY_HOURS)
        pending = self.env["cdu.prescription"].sudo().search(
            [("intake_source", "=", "eregister_fhir"), ("eregister_visit_answers_state", "=", "pending")],
            order="id",
        )
        for prescription in pending:
            final = prescription.state != "awaiting_verification" or prescription.create_date < cutoff
            try:
                with self.env.cr.savepoint():
                    found = self.refresh(prescription, final=final)
            except Exception as exc:  # one prescription must not block the others
                _logger.warning("Visit answers for %s: %s", prescription.display_name, exc)
                sync._commit(commit)
                continue
            if not found and final:
                prescription.write({"eregister_visit_answers_state": "not_received"})
                prescription.message_post(
                    body=_(
                        "eRegister's visit answers (visit type, follow-up date, allergies) were not received. "
                        "Check them with the facility."
                    )
                )
            sync._commit(commit)
