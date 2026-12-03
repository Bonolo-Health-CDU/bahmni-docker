from datetime import date, timedelta

from odoo import fields
from odoo.tests.common import tagged

from ..models import fhir_contract as fc
from .test_cdu_eregister import EregisterFixture


AUTHORED_ON = "2026-10-01T09:30:00+02:00"  # MedicationRequest/12 in the fixture
FOLLOW_UP = "2026-12-24"


def concept(code, display=None, system=fc.EREGISTER_CONCEPT_SYSTEM):
    coding = {"system": system, "code": code}
    if display:
        coding["display"] = display
    return {"coding": [coding], "text": display} if display else {"coding": [coding]}


@tagged("post_install", "-at_install", "cdu_eregister")
class TestVisitAnswers(EregisterFixture):
    """Visit form answers and the latest viral load (contract 0.4.0)."""

    def setUp(self):
        super().setUp()
        # As eRegister sends today: no next-visit extension and no allergy records.
        medication_request = self.server.get_resource("MedicationRequest/12")
        self.server.update(
            "MedicationRequest/12",
            extension=[
                extension
                for extension in medication_request["extension"]
                if extension["url"] != fc.EXT_NEXT_CLINICAL_VISIT_DATE
            ],
        )
        self.server.delete("AllergyIntolerance/11")

    # ------------------------------------------------------------------
    # What eRegister sends after the prescription bundle
    # ------------------------------------------------------------------
    def _add_visit(self, encounter_id="20", start=AUTHORED_ON, visit_type=("c20d29b8-10ae-4503-acc5-616f9360ddd0", "New"),
                   allergies=None, allergy_details=None, district="Pick-up District Maseru", follow_up=FOLLOW_UP):
        self.server.add(
            {
                "resourceType": "Encounter",
                "id": encounter_id,
                "status": "unknown",
                "subject": {"reference": "Patient/10"},
                "period": {"start": start},
            }
        )
        encounter = {"reference": "Encounter/%s" % encounter_id}
        answers = []
        if visit_type:
            answers.append((fc.CONCEPT_VISIT_TYPE, {"valueCodeableConcept": concept(*visit_type)}))
        if follow_up:
            answers.append((fc.CONCEPT_FOLLOW_UP_DATE, {"valueDateTime": follow_up + "T00:00:00+02:00"}))
        if allergies:
            code = fc.ANSWER_YES if allergies == "Yes" else fc.ANSWER_NO
            answers.append((fc.CONCEPT_ANY_ALLERGIES, {"valueCodeableConcept": concept(code, allergies)}))
        if allergy_details:
            answers.append((fc.CONCEPT_ALLERGY_DETAILS, {"valueString": allergy_details}))
        if district:
            answers.append((fc.CONCEPT_PICKUP_DISTRICT, {"valueCodeableConcept": concept("bd84b856", district)}))
        for index, (question, value) in enumerate(answers):
            self.server.add(
                dict(
                    {
                        "resourceType": "Observation",
                        "id": "%s-%d" % (encounter_id, index),
                        "status": "final",
                        "code": concept(question),
                        "subject": {"reference": "Patient/10"},
                        "encounter": encounter,
                        "effectiveDateTime": start,
                    },
                    **value
                )
            )

    def _add_viral_load(self, observation_id, collected, **value):
        self.server.add(
            dict(
                {
                    "resourceType": "Observation",
                    "id": observation_id,
                    "status": "final",
                    "code": {
                        "coding": [
                            {"system": fc.EREGISTER_CONCEPT_SYSTEM, "code": "01c3ce55-b7eb-45f5-93d5-bace353e3cfd"},
                            {"system": fc.LOINC_SYSTEM, "code": "25836-8"},
                        ],
                        "text": "HIVTC, Viral Load",
                    },
                    "subject": {"reference": "Patient/10"},
                    "effectiveDateTime": collected,
                },
                **value
            )
        )

    # ------------------------------------------------------------------
    # Arrival
    # ------------------------------------------------------------------
    def test_answers_already_on_the_repository_fill_the_prescription_at_pull(self):
        self._add_visit(allergies="Yes", allergy_details="Cotrimoxazole")
        prescription = self._pull()

        self.assertEqual(prescription.eregister_visit_answers_state, "received")
        self.assertEqual(prescription.fhir_encounter_id, "20")
        self.assertEqual(prescription.new_or_revisit, "new")
        self.assertEqual(prescription.next_clinical_visit_date, date(2026, 12, 24))
        self.assertEqual(prescription.has_allergies, "yes")
        self.assertEqual(prescription.allergies, "Cotrimoxazole")
        self.assertEqual(prescription.e_locker_district, "Maseru")
        self.assertTrue(any("Filled in from eRegister" in (m.body or "") for m in prescription.message_ids))

    def test_answers_arriving_after_the_prescription_fill_in_on_the_next_pull(self):
        prescription = self._pull()
        self.assertEqual(prescription.eregister_visit_answers_state, "pending")
        self.assertFalse(prescription.new_or_revisit)
        self.assertEqual(prescription.has_allergies, "unknown")

        self._add_visit(allergies="No")
        self._pull()

        self.assertEqual(prescription.eregister_visit_answers_state, "received")
        self.assertEqual(prescription.new_or_revisit, "new")
        self.assertEqual(prescription.has_allergies, "no")

    def test_answers_that_never_arrive_are_reported_after_24_hours(self):
        prescription = self._pull()
        self.env.cr.execute(
            "UPDATE cdu_prescription SET create_date = %s WHERE id = %s",
            (fields.Datetime.now() - timedelta(hours=25), prescription.id),
        )
        prescription.invalidate_recordset(["create_date"])
        self._pull()

        self.assertEqual(prescription.eregister_visit_answers_state, "not_received")
        self.assertTrue(any("were not received" in (m.body or "") for m in prescription.message_ids))

    def test_the_search_stops_once_verification_has_started(self):
        prescription = self._pull()
        prescription.write({"state": "awaiting_validation"})
        self._pull()
        self.assertEqual(prescription.eregister_visit_answers_state, "not_received")

    # ------------------------------------------------------------------
    # Matching the visit
    # ------------------------------------------------------------------
    def test_the_encounter_link_on_the_prescription_wins(self):
        self._add_visit(encounter_id="30", start="2026-10-01T08:00:00+02:00", visit_type=("x", "Revisit"))
        self.server.update("MedicationRequest/12", encounter={"reference": "Encounter/30"})
        prescription = self._pull()
        self.assertEqual(prescription.fhir_encounter_id, "30")
        self.assertEqual(prescription.new_or_revisit, "revisit")  # matched by label until codes are confirmed

    def test_without_a_link_the_visit_started_when_the_prescription_was_written(self):
        self._add_visit(encounter_id="40", start="2026-10-01T09:00:00+02:00", visit_type=("x", "Restarted"))
        self._add_visit(encounter_id="41", start="2026-10-01T07:30:00Z")  # 09:30 in Lesotho
        prescription = self._pull()
        self.assertEqual(prescription.fhir_encounter_id, "41")
        self.assertEqual(prescription.new_or_revisit, "new")

    # ------------------------------------------------------------------
    # Precedence
    # ------------------------------------------------------------------
    def test_a_clerk_edit_is_never_overwritten(self):
        prescription = self._pull()
        prescription.write({"new_or_revisit": "revisit", "e_locker_district": "Berea"})
        self._add_visit()
        self._pull()
        self.assertEqual(prescription.new_or_revisit, "revisit")
        self.assertEqual(prescription.e_locker_district, "Berea")
        self.assertEqual(prescription.next_clinical_visit_date, date(2026, 12, 24))

    def test_the_next_visit_extension_wins_over_the_follow_up_answer(self):
        medication_request = self.server.get_resource("MedicationRequest/12")
        self.server.update(
            "MedicationRequest/12",
            extension=medication_request["extension"]
            + [{"url": fc.EXT_NEXT_CLINICAL_VISIT_DATE, "valueDate": self.visit_date.isoformat()}],
        )
        self._add_visit()
        prescription = self._pull()
        self.assertEqual(prescription.next_clinical_visit_date, self.visit_date)

    def test_allergy_records_win_over_the_form_answer(self):
        self.server.add(
            {
                "resourceType": "AllergyIntolerance",
                "id": "11",
                "clinicalStatus": {"coding": [{"code": "active"}]},
                "code": {"coding": [{"system": "http://snomed.info/sct", "code": "716186003"}]},
                "patient": {"reference": "Patient/10"},
            }
        )
        self._add_visit(allergies="Yes", allergy_details="Penicillin")
        prescription = self._pull()
        self.assertEqual(prescription.has_allergies, "no")
        self.assertFalse(prescription.allergies)

    def test_a_resubmission_keeps_the_answers_already_received(self):
        self._add_visit(allergies="Yes", allergy_details="Cotrimoxazole")
        prescription = self._pull()
        prescription.with_user(self.data_clerk)._perform_rejection("facility", ["missing_patient_demographics"])
        self.sync.cron_push_pending_statuses()

        self.server.update("MedicationRequest/12", dosageInstruction=[{"patientInstruction": "Take one tablet at night"}])
        self.server.update("Task/13", status="requested")
        self._pull()

        self.assertEqual(prescription.state, "awaiting_verification")
        self.assertEqual(prescription.next_clinical_visit_date, date(2026, 12, 24))
        self.assertEqual(prescription.has_allergies, "yes")
        self.assertEqual(prescription.allergies, "Cotrimoxazole")
        self.assertEqual(prescription.eregister_visit_answers_state, "received")
        resubmission_note = prescription.message_ids.filtered(lambda message: "Resubmitted" in (message.body or ""))
        self.assertNotIn("Visit Answers", resubmission_note[0].body)

    # ------------------------------------------------------------------
    # District and viral load
    # ------------------------------------------------------------------
    def test_district_falls_back_to_the_pickup_points_town(self):
        self.collection_point.city = "Mohale`s Hoek"
        self._add_visit(district=None)
        prescription = self._pull()
        self.assertEqual(prescription.e_locker_district, "Mohale's Hoek")

    def test_the_latest_viral_load_is_shown_in_the_form_it_was_sent(self):
        self._add_viral_load("vl-1", "2026-03-01T09:00:00+02:00", valueQuantity={"value": 1200.0, "unit": "copies/ml"})
        self._add_viral_load(
            "vl-2", "2026-08-15T09:00:00+02:00", valueQuantity={"value": 50, "comparator": "<", "unit": "copies/ml"}
        )
        prescription = self._pull()
        self.assertEqual(prescription.latest_vl_result, "< 50 copies/ml")
        self.assertEqual(prescription.latest_vl_collection_date, date(2026, 8, 15))

        self._add_viral_load(
            "vl-3", "2026-09-20T09:00:00+02:00", valueCodeableConcept={"text": "Target not detected"}
        )
        prescription.with_user(self.data_clerk).action_refresh_eregister_visit()
        self.assertEqual(prescription.latest_vl_result, "Target not detected")
        self.assertEqual(prescription.latest_vl_collection_date, date(2026, 9, 20))

    def _add_eregister_viral_load(self, encounter_id, visit_start, answer, drawn=None):
        """As eRegister's form sends it: the result as an answer, the blood drawn date beside it."""
        encounter = {"reference": "Encounter/%s" % encounter_id}
        common = {
            "resourceType": "Observation",
            "status": "final",
            "subject": {"reference": "Patient/10"},
            "encounter": encounter,
            "effectiveDateTime": visit_start,
        }
        self.server.add(
            dict(common, id="%s-vl" % encounter_id, code=concept(fc.CONCEPT_VL_RESULT, "HIVTC, Viral Load Result"),
                 valueCodeableConcept=concept(*answer))
        )
        if drawn:
            self.server.add(
                dict(common, id="%s-drawn" % encounter_id,
                     code=concept(fc.CONCEPT_VL_BLOOD_DRAWN, "HIVTC, Viral Load Blood drawn date"),
                     valueDateTime=drawn)
            )

    def test_eregisters_viral_load_answer_and_blood_drawn_date(self):
        self._add_viral_load("vl-1", "2026-03-01T09:00:00+02:00", valueQuantity={"value": 1200.0, "unit": "copies/ml"})
        self._add_eregister_viral_load(
            "30", "2026-09-20T10:15:30+02:00", ("bfe3610a-82d2-4031-997e-82011f4d997c", "Less than 20"),
            drawn="2026-09-18T10:00:00+02:00",
        )
        prescription = self._pull()
        self.assertEqual(prescription.latest_vl_result, "< 20 copies/mL")
        self.assertEqual(prescription.latest_vl_collection_date, date(2026, 9, 18))

        # Without a blood drawn date, the visit's date is used.
        self._add_eregister_viral_load(
            "31", "2026-09-25T08:00:00+02:00", ("3e95557e-1110-4d33-b328-0e15a172e7b8", "Undetectable")
        )
        prescription.with_user(self.data_clerk).action_refresh_eregister_visit()
        self.assertEqual(prescription.latest_vl_result, "Undetectable")
        self.assertEqual(prescription.latest_vl_collection_date, date(2026, 9, 25))

        self._add_eregister_viral_load(
            "32", "2026-10-01T08:00:00+02:00", ("167589df-be32-47c5-a0b4-bf7990011a9d", "Greater or equals to 20"),
            drawn="2026-10-01T07:45:00+02:00",
        )
        prescription.with_user(self.data_clerk).action_refresh_eregister_visit()
        self.assertEqual(prescription.latest_vl_result, ">= 20 copies/mL")
        self.assertEqual(prescription.latest_vl_collection_date, date(2026, 10, 1))

    # ------------------------------------------------------------------
    # Warnings for the data clerk
    # ------------------------------------------------------------------
    def test_dates_out_of_order_are_flagged_but_verification_is_allowed(self):
        self._add_visit()
        prescription = self._pull()
        self.assertFalse(prescription.eregister_date_warning)

        prescription.next_drug_pickup_date = prescription.prescription_date
        self.assertIn("pickup date is not after the prescription date", prescription.eregister_date_warning)
        prescription.next_drug_pickup_date = date(2026, 12, 30)
        self.assertIn("next clinical appointment is not after the pickup date", prescription.eregister_date_warning)

    def test_an_e_locker_pickup_without_a_phone_is_flagged(self):
        self.collection_point.point_type = "e_locker"
        prescription = self._pull()
        self.assertFalse(prescription.eregister_phone_warning)
        prescription.write({"patient_phone": False, "secondary_contact": False})
        self.assertTrue(prescription.eregister_phone_warning)
