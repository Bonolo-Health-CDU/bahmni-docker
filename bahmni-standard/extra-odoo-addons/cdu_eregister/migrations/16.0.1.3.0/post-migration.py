"""Look up visit answers for eRegister prescriptions received before 16.0.1.3.0.

Only prescriptions still awaiting verification: the next pull reads their
MedicationRequest again, finds the visit, and fills in empty fields once. If
the answers aren't on the repository, they are marked "Not received".
"""


def migrate(cr, version):
    cr.execute(
        """
        UPDATE cdu_prescription
           SET eregister_visit_answers_state = 'pending'
         WHERE intake_source = 'eregister_fhir'
           AND state = 'awaiting_verification'
        """
    )
