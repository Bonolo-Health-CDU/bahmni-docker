"""Strings from the Bonolo CDU FHIR contract (bonolo-cdu-fhir-ig, NAMING.md).

FHIR compares these character for character: copy changes from NAMING.md,
never retype them.
"""

BASE = "http://fhir.health.gov.ls/bonolo-cdu"
SID = "http://fhir.health.gov.ls/sid"

# Identifier systems (NAMING.md section 3)
EREGISTER_ID_SYSTEM = SID + "/eregister-id"
NATIONAL_ID_SYSTEM = SID + "/national-id"
HIV_PROGRAM_ID_SYSTEM = SID + "/hiv-program-id"
FACILITY_CODE_SYSTEM = SID + "/dhis2-org-unit"
ORDER_UUID_SYSTEM = SID + "/eregister-order-uuid"
TASK_ID_SYSTEM = SID + "/cdu-fulfilment-task"
PICKUP_POINT_SYSTEM = SID + "/pickup-point-code"

# Record-ID rule for pickup points (NAMING.md section 5): "pup-" + code
PICKUP_POINT_ID_PREFIX = "pup-"

# Extensions on MedicationRequest
EXT_PICKUP_POINT = BASE + "/StructureDefinition/pickup-point"
EXT_REQUESTED_PICKUP_DATE = BASE + "/StructureDefinition/requested-pickup-date"
EXT_ORIGINATING_FACILITY = BASE + "/StructureDefinition/originating-facility"
EXT_NEXT_CLINICAL_VISIT_DATE = BASE + "/StructureDefinition/next-clinical-visit-date"

TASK_PROFILE = BASE + "/StructureDefinition/cdu-fulfilment-task"

FULFILMENT_STATUS_SYSTEM = BASE + "/CodeSystem/cdu-fulfilment-status"
REJECTION_REASON_SYSTEM = BASE + "/CodeSystem/cdu-rejection-reason"

NO_KNOWN_ALLERGY_CODES = {
    "716186003",  # SNOMED CT: No known allergy
    "409137002",  # SNOMED CT: No known drug allergy
}

FULFILMENT_STATUS_DISPLAY = {
    "received": "Received",
    "returned-to-facility": "Returned to facility",
    "query-raised": "Query raised",
    "in-preparation": "In preparation",
    "ready-for-dispatch": "Ready for dispatch",
    "dispatched": "Dispatched",
    "collected": "Collected",
    "uncollected-returned": "Returned uncollected",
    "cancelled": "Cancelled",
}

# CDU workflow state -> (Task.status, Task.businessStatus code).
# Source of truth: "Status Map" tab of Bonolo_CDU_eRegister_Data_Mapping.
STATE_TO_TASK_STATUS = {
    "awaiting_verification": ("accepted", "received"),
    "awaiting_validation": ("accepted", "received"),
    "rejected_to_call_center": ("on-hold", "query-raised"),
    "rejected_to_facility": ("rejected", "returned-to-facility"),
    "awaiting_batching": ("in-progress", "in-preparation"),
    "awaiting_picking": ("in-progress", "in-preparation"),
    "awaiting_dispensing": ("in-progress", "in-preparation"),
    "awaiting_bagging_qa": ("in-progress", "in-preparation"),
    "awaiting_boxing": ("in-progress", "in-preparation"),
    "awaiting_dispatch": ("in-progress", "ready-for-dispatch"),
    "dispatched": ("in-progress", "dispatched"),
    # Final outcomes from Collect & Go (confirmed statuses only).
    "collected": ("completed", "collected"),
    "returned_uncollected": ("failed", "uncollected-returned"),
    "cancelled": ("cancelled", "cancelled"),
}

# States the CDU has not started producing yet. An eRegister cancellation in
# one of these cancels the CDU prescription automatically; later states are
# flagged for an admin to decide.
PRE_PRODUCTION_STATES = (
    "awaiting_verification",
    "awaiting_validation",
    "rejected_to_call_center",
    "rejected_to_facility",
)

# cdu.rejection.reason code -> IG cdu-rejection-reason code
REJECTION_REASON_CODES = {
    "missing_patient_demographics": "missing-demographics",
    "missing_medicine_information": "missing-medicine",
    "missing_patient_clinical": "missing-clinical",
    "missing_collection_information": "missing-collection",
    "duplicate_prescription": "duplicate",
    "out_of_stock": "out-of-stock",
}

# ----------------------------------------------------------------------
# Visit form answers and the latest viral load (contract 0.4.0, Exchange
# workflow page, "Visit form answers" and "Latest viral load"). eRegister
# sends these as Observations on the visit's Encounter, not in the
# prescription bundle. eRegister confirmed its concept codes are the same
# on every facility.
# ----------------------------------------------------------------------
EREGISTER_CONCEPT_SYSTEM = "http://health.gov.ls/fhir/CodeSystem/eregister-concept"
CIEL_SYSTEM = "https://openconceptlab.org/orgs/CIEL/sources/CIEL"
LOINC_SYSTEM = "http://loinc.org"

# Questions on the "Bonolo Health" form (eRegister concept UUIDs)
CONCEPT_VISIT_TYPE = "b852cc59-30d0-4ac4-b793-778cb36f2922"          # Type of Visit
CONCEPT_FOLLOW_UP_DATE = "88489023-783b-4021-b7a9-05ca9877bf67"      # ART, Follow-up date
CIEL_FOLLOW_UP_DATE = "5096"                                         # the same question in CIEL
CONCEPT_ANY_ALLERGIES = "0ddc8607-586a-4beb-bd78-c22f45a08054"       # Any known drug allergies
CONCEPT_ALLERGY_DETAILS = "9e29ee3b-c125-457e-b333-0461db54079a"     # If yes, please specify
CONCEPT_PICKUP_DISTRICT = "79186178-1fed-4645-9d12-bfac0956ac56"     # Pick-up District
CONCEPT_LOCKER_TYPE = "c128a7a7-45e9-4313-a49a-75b67b060456"         # Pick-up Locker Type

# Answers
ANSWER_YES = "a2065636-5326-40f5-aed6-0cc2cca81ccc"
ANSWER_NO = "b497171e-0410-4d8d-bbd4-7e1a8f8b504e"
ANSWER_E_LOCKER = "59b6f57b-770c-4168-9a79-f910dd6cb19f"
# Type of Visit answer -> cdu.prescription.new_or_revisit. eRegister's codes
# for Revisit and Restarted are still to be confirmed (open decision 10);
# until then those answers are matched by their label.
VISIT_TYPE_ANSWERS = {
    "c20d29b8-10ae-4503-acc5-616f9360ddd0": "new",
}
VISIT_TYPE_LABELS = {
    "new": "new",
    "revisit": "revisit",
    "restarted": "restarted",
    "restart": "restarted",
}

# Viral load: the patient's latest result, whichever visit it came from.
# eRegister's form records the result as one of three answers, with the
# date the blood was drawn as a separate answer on the same visit.
CONCEPT_VL_RESULT = "31cad86d-33be-4595-bb44-32b5bb9b1849"           # HIVTC, Viral Load Result
CONCEPT_VL_BLOOD_DRAWN = "3954630b-6422-4558-a3ba-333111c4587a"      # HIVTC, Viral Load Blood drawn date
VL_RESULT_ANSWERS = {
    "167589df-be32-47c5-a0b4-bf7990011a9d": ">= 20 copies/mL",       # >=20
    "bfe3610a-82d2-4031-997e-82011f4d997c": "< 20 copies/mL",        # <20
    "3e95557e-1110-4d33-b328-0e15a172e7b8": "Undetectable",
}
VIRAL_LOAD_CODES = (
    (LOINC_SYSTEM, "25836-8"),
    (CIEL_SYSTEM, "856"),
    (EREGISTER_CONCEPT_SYSTEM, CONCEPT_VL_RESULT),
)

# How long the CDU keeps looking for visit answers that haven't arrived.
VISIT_ANSWERS_RETRY_HOURS = 24
