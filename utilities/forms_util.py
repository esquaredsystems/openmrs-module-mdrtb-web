import logging

import utilities.metadata_util as mu
import utilities.restapi_utils as ru
from datetime import datetime, timezone
from resources.enums.mdrtbConcepts import Concepts
from resources.enums.encounterType import EncounterType
import utilities.common_utils as cu
import utilities.rest_admin as ra
from resources.enums.constants import Constants

logger = logging.getLogger("django")


def _utcnow():
    # OpenMRS expects encounter/obs datetimes in UTC. datetime.now() returns
    # local server time, which on any server ahead of UTC (e.g. Tajikistan/
    # Pakistan, UTC+5) produced a datetime OpenMRS saw as being in the future,
    # failing its "encounter datetime should be before the current date" check.
    return datetime.now(timezone.utc)


def get_form_concepts(concept_ids, req):
    """
    Retrieves concepts and their answers based on the provided concept IDs.
    Parameters:
        concept_ids (list): A list of concept IDs.
        req (object): The request object.
    Returns:
        dict: A dictionary mapping concepts to their answers.
    Raises:
        Exception: If an error occurs while retrieving the concepts.
    """
    concept_dict = {}
    for concept in concept_ids:
        try:
            response = mu.get_concept(req, concept)
            if response:
                # mu.get_concept already passes lang=<session locale> to OpenMRS,
                # which makes the server resolve `display` to the best-matching
                # name for that locale across the WHOLE response tree - including
                # each answer. Answers only come back at ref level (uuid, display,
                # links), with no per-name locale/conceptNameType to filter on, so
                # trying to hand-pick a FULLY_SPECIFIED name in the current locale
                # (the previous approach) hit a bare KeyError on every concept
                # whose answers include one, silently dropping it - e.g.
                # TUBERCULOSIS_PATIENT_CATEGORY, which never rendered any options.
                answers = sorted(
                    (
                        {"uuid": answer["uuid"], "name": answer["display"]}
                        for answer in response["answers"]
                    ),
                    key=lambda x: x["name"],
                )
                for name in response["names"]:
                    if name["locale"] == "en":
                        key = name["name"].lower().replace(" ", "").replace("-", "")
                        concept_dict[key] = answers
        except Exception as e:
            logger.warning(f"get_form_concepts: could not load concept {concept}: {e}")
            continue
    return concept_dict


def _post_items(data):
    """
    (key, [values]) for posted form data, keeping every value of a repeated key.

    A multi-select posts its name once per selected option. Django's QueryDict
    models that with getlist(), but .items() returns only the LAST value, which
    silently reduced a multi-select to a single obs. Plain dicts (used by tests
    and by callers that build data by hand) are accepted too.
    """
    if hasattr(data, "lists"):
        return list(data.lists())
    return [(k, v if isinstance(v, (list, tuple)) else [v]) for k, v in data.items()]


def get_obs_list_from_encounter(obs_set, concept_uuid):
    """
    Every obs in the encounter for a concept, for questions answered more than
    once. get_obs_from_encounter() returns only the first.
    """
    return [obs for obs in obs_set if concept_uuid == obs["concept"]["uuid"]]


def update_existing_form(req, data, form_uuid, patient_uuid):
    try:
        patient_program_uuid = req.session["current_patient_program_flow"]["current_program"]["uuid"]
        current_date_time_iso = _utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        response = mu.get_encounter_by_uuid(req, form_uuid)
        form = {
            "patientProgramUuid": patient_program_uuid,
            "encounter": {"uuid": response["uuid"], "obs": []},
        }
        program_obs = get_obs_from_encounter(response["obs"], Concepts.PATIENT_PROGRAM_ID.value)
        form["encounter"]["obs"].append(
            {
                "uuid": program_obs["uuid"],
                "person": program_obs["person"]["uuid"],
                "obsDatetime": program_obs["obsDatetime"],
                "concept": program_obs["concept"]["uuid"],
                "value": program_obs["value"],
            }
        )
        # _post_items(), not data.items(): a multi-select posts its key once per
        # selected option, and QueryDict.items() would keep only the last one.
        for key, values in _post_items(data):
            if not cu.is_uuid(key):
                continue
            # One obs per selected value, reusing the obs already holding each
            # answer so its history survives. Answers that are no longer selected
            # are simply left out, and the module voids their obs.
            existing_obs = get_obs_list_from_encounter(response["obs"], key)
            for index, value in enumerate([v for v in values if v]):
                existing = existing_obs[index] if index < len(existing_obs) else None
                if existing:
                    obs = {
                        "uuid": existing["uuid"],
                        "person": existing["person"]["uuid"],
                        "obsDatetime": existing["obsDatetime"],
                        "concept": existing["concept"]["uuid"],
                        "value": value if cu.is_uuid(value)
                        else (cu.date_to_sql_datetime(value) if cu.is_date(value) else value)
                    }
                else:
                    obs = {
                        "person": patient_uuid,
                        "obsDatetime": current_date_time_iso,
                        "concept": key,
                        "value": value if not cu.is_date(value)
                        else (cu.date_to_sql_datetime(value) if cu.is_date(value) else value)
                    }
                form["encounter"]["obs"].append(obs)
    except Exception as e:
        raise Exception(e)
    return form


def create_new_form(req, data, encounter_type, patient_uuid, keys_to_ignore):
    patient_program_uuid = req.session["current_patient_program_flow"]["current_program"]["uuid"]
    form_date_time = _utcnow().strftime("%Y-%m-%d %H:%M:%S")
    form_date_time_iso = _utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
    current_location = req.session["current_patient_program_flow"]["current_program"]["location"]["uuid"]
    # Overwrite encounter datetime if it was already supplied in data
    try:
        if data.get("encounterDateTime"):
            form_date_time = cu.date_to_sql_datetime(data.get("encounterDateTime"))
            form_date_time_iso = form_date_time
    finally:
        pass
    form = {
        "patientProgramUuid": patient_program_uuid,
        "encounter": {
            "patient": patient_uuid,
            "encounterType": encounter_type,
            "encounterDatetime": form_date_time,
            "location": current_location,
            "obs": [
                # Patient Program Id
                {
                    "person": patient_uuid,
                    "obsDatetime": form_date_time_iso,
                    "concept": Concepts.PATIENT_PROGRAM_ID.value,
                }
            ],
        },
    }
    # _post_items(), not data.items(): a multi-select posts its key once per
    # selected option, and QueryDict.items() would keep only the last one.
    for key, values in _post_items(data):
        if key in keys_to_ignore:
            continue
        for value in values:
            if not value:
                continue
            form["encounter"]["obs"].append(
                {
                    "person": patient_uuid,
                    "obsDatetime": form_date_time_iso,
                    "concept": key,
                    "value": value
                    if not cu.is_date(value)
                    else cu.date_to_sql_datetime(value),
                }
            )
    return form


def get_encounters_by_patient_and_type(req, patientid, encounterType, params=None):
    """
    Retrieves encounters for a specific patient and encounter type.
    Parameters:
        req (object): The request object.
        patientid (str): The UUID of the patient.
        encounterType (str): The UUID of the encounter type.
    Returns:
        list: A list of encounters for the patient and encounter type, or None if an error occurs.
    """
    try:
        params = (
            "custom:(uuid,location,encounterDatetime)" if params is None else params
        )
        status, response = ru.get(
            req,
            "encounter",
            {
                "v": params,
                "encounterType": encounterType,
                "patient": patientid,
            },
        )
        if status:
            return response["results"]
    except Exception:
        return None


def remove_duplicate_concepts(concept_field, form_field):
    """
    Removes duplicate concepts from a concept field based on a form field.
    Parameters:
        concept_field (list): The list of concepts to remove duplicates from.
        form_field (dict): The form field containing the concept to compare against.
    Returns:
        None
    """
    if not form_field:
        return
    # form_field is one concept for a question answered once, or a list of them
    # for a multi-select such as method of detection.
    selected = form_field if isinstance(form_field, list) else [form_field]
    already_shown = {c["uuid"] for c in selected if c}
    # Rebuilt in place rather than removed while iterating, which skips entries.
    concept_field[:] = [c for c in concept_field if c["uuid"] not in already_shown]


def get_patient_tb03_forms(req, patient_uuid):
    """
    Retrieves the TB03 forms for a specific patient.
    Parameters:
        req (object): The request object.
        patient_uuid (str): The UUID of the patient.
    Returns:
        list or None: A list of TB03 forms if they exist for the patient, None otherwise.
    """
    status, response = ru.get(req, "mdrtb/tb03", {"v": "full", "q": patient_uuid})
    if status:
        return response["results"]
    else:
        return None


def get_tb03_by_uuid(req, patient_uuid):
    """
    Retrieves a specific TB03 form by patient uuid.
    Parameters:
        req (object): The request object.
        patient_uuid (str): The UUID of the Form.
    Returns:
        dict or None: A dict of TB03 form if exists , None otherwise.
    """
    status, response = ru.get(req, f"mdrtb/tb03/{patient_uuid}", {"v": "full"})
    if status:
        return response
    else:
        return None


def create_update_tb03(req, patientuuid, data, formid=None):
    """
    Creates or updates a TB03 form for a specific patient.
    Parameters:
        req (object): The request object.
        patientuuid (str): The UUID of the patient.
        data (dict): The data for the TB03 form.
        formid (str, optional): The UUID of the form to be updated. Defaults to None.
    Returns:
        bool: True if the TB03 form is successfully created or updated, False otherwise.
    Raises:
        Exception: If an error occurs while creating or updating the TB03 form.
    """
    try:
        if formid:
            tb03 = update_existing_form(req, data, formid, patientuuid)
            url = f"mdrtb/tb03/{formid}"
            status, _ = ru.post(req, url, tb03)
        else:
            keys_to_ignore = ['csrfmiddlewaretoken']
            tb03 = create_new_form(req, data, EncounterType.TB03.value, patientuuid, keys_to_ignore)
            url = "mdrtb/tb03"
            status, _ = ru.post(req, url, tb03)
        if status:
            return True
    except Exception as e:
        raise Exception(str(e))


def remove_tb03_duplicates(concepts, form_data):
    """
    Removes duplicate concepts from a TB03 form data.
    Parameters:
        concepts (dict): The dictionary of concepts.
        form_data (dict): The form data containing the concepts.
    Returns:
        None
    """
    clone_concepts = concepts.copy()
    concept_form_mapping = {
        "treatmentcenterforip": "treatmentSiteIP",
        "treatmentcenterforcp": "treatmentSiteCP",
        "causeofdeath": "causeOfDeath",
        "resistancetype": "resistanceType",
        "resultofhivtest": "hivStatus",
        "siteoftbdisease": "anatomicalSite",
        "tuberculosispatientcategory": "patientCategory",
        "tuberculosistreatmentoutcome": "treatmentOutcome",
    }
    for concept_key, form_data_key in concept_form_mapping.items():
        remove_duplicate_concepts(clone_concepts.get(concept_key, []), form_data.get(form_data_key, None))
    return clone_concepts


# Maps each TB03 field's concept uuid (the POST key, since the template's
# inputs are named via the `get_concept` filter) to the form key the
# template's `state == 'edit'`/prefill branches read (matching the shape
# get_tb03_by_uuid returns), and - for select fields only - the
# get_form_concepts() key to resolve the submitted uuid's display text from.
# None means a plain text/date field with no display lookup needed.
TB03_PREFILL_FIELD_MAP = {
    Concepts.TREATMENT_CENTER_FOR_IP.value: ("treatmentSiteIP", "treatmentcenterforip"),
    Concepts.NAME_OF_IP_FACILITY.value: ("nameOfIPFacility", None),
    Concepts.TREATMENT_CENTER_FOR_CP.value: ("treatmentSiteCP", "treatmentcenterforcp"),
    Concepts.NAME_OF_CP_FACILITY.value: ("nameOfCPFacility", None),
    Concepts.TUBERCULOSIS_PATIENT_CATEGORY.value: ("patientCategory", "tuberculosispatientcategory"),
    Concepts.DOTS_TREATMENT_START_DATE.value: ("treatmentStartDate", None),
    Concepts.ANATOMICAL_SITE_OF_TB.value: ("anatomicalSite", "siteoftbdisease"),
    Concepts.DATE_OF_HIV_TEST.value: ("hivTestDate", None),
    Concepts.RESULT_OF_HIV_TEST.value: ("hivStatus", "resultofhivtest"),
    Concepts.XRAY_DATE.value: ("xrayDate", None),
    Concepts.RESISTANCE_TYPE.value: ("resistanceType", "resistancetype"),
    Concepts.TB_TREATMENT_OUTCOME.value: ("treatmentOutcome", "tuberculosistreatmentoutcome"),
    Concepts.TREATMENT_OUTCOME_DATE.value: ("treatmentOutcomeDate", None),
    Concepts.CAUSE_OF_DEATH.value: ("causeOfDeath", "causeofdeath"),
    Concepts.OTHER_CAUSE_OF_DEATH.value: ("otherCauseOfDeath", None),
    Concepts.DATE_OF_DEATH_AFTER_TREATMENT_OUTCOME.value: ("dateOfDeathAfterTreatmentOutcome", None),
    Concepts.CLINICIAN_NOTES.value: ("clinicalNotes", None),
}


def build_tb03_prefill(post_data, concepts):
    """
    Rebuilds a form-shaped dict (matching what get_tb03_by_uuid returns) from
    a failed TB03 POST submission, so tb03.html can re-render with the
    user's entered values pre-filled instead of resetting to blank - the
    same template branches that already prefill an existing encounter for
    editing.
    """
    prefill = {}
    for concept_uuid, (form_key, concepts_key) in TB03_PREFILL_FIELD_MAP.items():
        value = post_data.get(concept_uuid)
        if not value:
            continue
        if concepts_key:
            match = next(
                (c for c in concepts.get(concepts_key, []) if c["uuid"] == value),
                None,
            )
            if match:
                prefill[form_key] = {"uuid": match["uuid"], "display": match["name"]}
        else:
            prefill[form_key] = value
    return prefill


def get_tb03u_by_uuid(req, uuid):
    """
    Retrieves a specific TB03 form by uuid.
    Parameters:
        req (object): The request object.
        uuid (str): The UUID of the Form.
    Returns:
        dict or None: A dict of TB03 form if exists , None otherwise.
    """
    status, response = ru.get(req, f"mdrtb/tb03u/{uuid}", {"v": "full"})
    if status:
        return response
    else:
        return None


def create_update_tb03u(req, patientuuid, data, formid=None):
    """
    Creates or updates a TB03u form for a specific patient.
    Parameters:
        req (object): The request object.
        patientuuid (str): The UUID of the patient.
        data (dict): The data for the form.
        formid (str, optional): The UUID of the form to be updated. Defaults to None.
    Returns:
        bool: True if the TB03 form is successfully created or updated, False otherwise.
    Raises:
        Exception: If an error occurs while creating or updating the TB03 form.
    """
    try:
        if formid:
            tb03u = update_existing_form(req, data, formid, patientuuid)
            url = f"mdrtb/tb03u/{formid}"
            status, _ = ru.post(req, url, tb03u)
        else:
            keys_to_ignore = ["csrfmiddlewaretoken", "country", "region", "district", "facility"]
            tb03u = create_new_form(req, data, EncounterType.TB03u_MDR.value, patientuuid, keys_to_ignore)
            # Set the location to be the district
            current_location = tb03u["encounter"]["location"]
            tb03u["encounter"]["location"] = data.get("facility", data.get("district", current_location))
            url = "mdrtb/tb03u"
            status, _ = ru.post(req, url, tb03u)
        if status:
            return True
    except Exception as e:
        raise Exception(str(e))


def remove_tb03u_duplicates(concepts, form_data):
    """
    Removes duplicate concepts from a TB03u form data.
    """
    clone_concepts = concepts.copy()
    concept_form_mapping = {
        "anatomicalsite": "anatomicalSite",
        "mdrtbstatus": "mdrStatus",
        "prescribedtreatment": "patientCategory",
        "treatmentlocation": "treatmentLocation",
        "resistancetype": "resistanceType",
        "methodofdetection": "basisForDiagnosis",
        "resultofhivtest": "hivStatus",
        "multidrugresistanttuberculosistreatmentoutcome": "treatmentOutcome",
        "causeofdeath": "causeOfDeath",
    }
    for concept_key, form_data_key in concept_form_mapping.items():
        remove_duplicate_concepts(clone_concepts.get(concept_key, []), form_data.get(form_data_key, None))
    return clone_concepts


def get_ae_by_uuid(req, uuid):
    """
    Retrieves a specific AE form by uuid.
    Parameters:
        req (object): The request object.
        patientuuid (str): The UUID of the Form.
    Returns:
        dict or None: A dict of TB03 form if exists , None otherwise.
    """
    status, response = ru.get(req, f"mdrtb/adverseevents/{uuid}", {"v": "full"})
    if status:
        return response
    else:
        return None


def create_update_adverse_event(req, patientuuid, data, formid=None):
    """
    Creates or updates a Adverse Events form for a specific patient.
    Parameters:
        req (object): The request object.
        patientuuid (str): The UUID of the patient.
        data (dict): The data for the form.
        formid (str, optional): The UUID of the form to be updated. Defaults to None.
    Returns:
        bool: True if the TB03 form is successfully created or updated, False otherwise.
    Raises:
        Exception: If an error occurs while creating or updating the form.
    """
    try:
        if formid:
            ae = update_existing_form(req, data, formid, patientuuid)
            url = f"mdrtb/adverseevents/{formid}"
            status, _ = ru.post(req, url, ae)
        else:
            keys_to_ignore = ['csrfmiddlewaretoken']
            ae = create_new_form(req, data, EncounterType.ADVERSE_EVENT.value, patientuuid, keys_to_ignore)
            url = "mdrtb/adverseevents"
            status, _ = ru.post(req, url, ae)
        if status:
            return True
    except Exception as e:
        raise Exception(str(e))


def remove_ae_duplicates(concepts, form_data):
    """
    Removes duplicate concepts from a TB03u form data.
    """
    clone_concepts = concepts.copy()
    concept_form_mapping = {
        "adverseevent": "advereEvent",
        "adverseeventaction": "actionTaken",
        "adverseeventaction2": "actionTaken2",
        "adverseeventaction3": "actionTaken3",
        "actiontakeninresponsetotheevent": "actionTaken4",
        "adverseeventaction5": "actionTaken5",
        "adverseeventoutcome": "actionOutcome",
        "adverseeventtype": "typeOfEvent",
        "causalityassessmentresult1": "casualityAssessmentResult",
        "causalityassessmentresult2": "casualityAssessmentResult2",
        "causalityassessmentresult3": "casualityAssessmentResult3",
        "causalitydrug1": "casualityDrug",
        "causalitydrug2": "casualityDrug2",
        "causalitydrug3": "casualityDrug3",
        "drugrechallenge": "drugRechallenge",
        "saetype": "typeOfSAE",
        "specialinteresteventtype": "typeOfSpecialEvent",
    }
    for concept_key, form_data_key in concept_form_mapping.items():
        remove_duplicate_concepts(clone_concepts.get(concept_key, []), form_data.get(form_data_key, None))
    return clone_concepts


def get_form89_by_uuid(req, uuid):
    """
    Retrieves a specific Form89 by uuid.
    Parameters:
        req (object): The request object.
        uuid (str): The UUID of the Form.
    Returns:
        dict or None: A dict of TB03 form if exists , None otherwise.
    """
    try:
        status, response = ru.get(req, f"mdrtb/form89/{uuid}", {})
        if status:
            return response
        else:
            return None
    except Exception as e:
        raise Exception(str(e))


def create_update_form89(req, patientuuid, data, formid=None):
    """
    Creates or updates a Form89 for a specific patient.
    Parameters:
        req (object): The request object.
        patientuuid (str): The UUID of the patient.
        data (dict): The data for the form.
        formid (str, optional): The UUID of the form to be updated. Defaults to None.
    Returns:
        bool: True if the TB03 form is successfully created or updated, False otherwise.
    Raises:
        Exception: If an error occurs while creating or updating the TB03 form.
    """
    try:
        if formid:
            form89 = update_existing_form(req, data, formid, patientuuid)
            url = f"mdrtb/form89/{formid}"
            status, _ = ru.post(req, url, form89)
        else:
            keys_to_ignore = ["csrfmiddlewaretoken"]
            form89 = create_new_form(req, data, EncounterType.FROM_89.value, patientuuid, keys_to_ignore)
            url = "mdrtb/form89"
            status, _ = ru.post(req, url, form89)
        if status:
            return True
    except Exception as e:
        raise Exception(str(e))


def remove_form89_duplicates(concepts, form_data):
    """
    Removes duplicate concepts from a Form89 form data.
    """
    clone_concepts = concepts.copy()
    concept_form_mapping = {
        "circumstancesofdetection": "circumstancesOfDetection",
        "cmacplace": "placeOfCommission",
        "locationtype": "locationType",
        "methodofdetection": "methodOfDetection",
        "placeofdetection": "placeOfDetection",
        "populationcategory": "populationCategory",
        "tuberculosispatientcategory": "prescribedTreatment",
        "profession": "profession",
        "anatomicalsite": "anatomicalSite",
        "contactwithatbpatient": "contactWithTbPatient",
        "labormigration": "laborMigration",
        "afterreleasefromprison": "afterReleaseFromPrison",
        "riskybehaviorfactors": "riskyBehaviorFactors",
    }
    for concept_key, form_data_key in concept_form_mapping.items():
        remove_duplicate_concepts(clone_concepts.get(concept_key, []), form_data.get(form_data_key, None))
    return clone_concepts


def get_regimen_by_uuid(req, uuid):
    """
    Retrieves a specific Regimen form by uuid.
    Parameters:
        req (object): The request object.
        uuid (str): The UUID of the Form.
    Returns:
        dict or None: A dict of TB03 form if exists , None otherwise.
    """
    try:
        status, response = ru.get(req, f"mdrtb/regimen/{uuid}", {"v": "full"})
        if status:
            return response
        else:
            return None
    except Exception as e:
        raise Exception(str(e))


def create_update_regimen_form(req, patientuuid, data, formid=None):
    """
    Creates or updates a Regimen Form for a specific patient.
    Parameters:
        req (object): The request object.
        patientuuid (str): The UUID of the patient.
        data (dict): The data for the TB03 form.
        formid (str, optional): The UUID of the form to be updated. Defaults to None.
    Returns:
        bool: True if the TB03 form is successfully created or updated, False otherwise.
    Raises:
        Exception: If an error occurs while creating or updating the TB03 form.
    """
    try:
        if formid:
            regimen = update_existing_form(req, data, formid, patientuuid)
            url = f"mdrtb/regimen/{formid}"
            status, _ = ru.post(req, url, regimen)
        else:
            keys_to_ignore = ["csrfmiddlewaretoken", "encounterDatetime"]
            # Remove keys with empty values
            data = {key: value for key, value in data.items() if value != ''}
            regimen = create_new_form(req, data, EncounterType.PV_REGIMEN.value, patientuuid, keys_to_ignore)
            url = "mdrtb/regimen"
            status, _ = ru.post(req, url, regimen)
        if status:
            return True
    except Exception as e:
        raise Exception(str(e))


def remove_regimen_duplicates(concepts, form_data):
    """
    Removes duplicate concepts from a Regimen form data.
    """
    clone_concepts = concepts.copy()
    concept_form_mapping = {
        "fundingsource": "fundingSource",
        "resistancetype": "resistanceType",
        "sldregimentype": "sldRegimen",
        "cmacplace": "placeOfCommission",
    }
    for concept_key, form_data_key in concept_form_mapping.items():
        remove_duplicate_concepts(clone_concepts.get(concept_key, []), form_data.get(form_data_key, None))
    return clone_concepts


def get_drug_resistance_form_by_uuid(req, uuid):
    """
    Retrieves a specific Drug Resistance form by uuid.
    Parameters:
        req (object): The request object.
        patientuuid (str): The UUID of the Form.
    Returns:
        dict or None: A dict of TB03 form if exists , None otherwise.
    """
    try:
        status, response = ru.get(req, f"mdrtb/drugresistance/{uuid}", {"v": "full"})
        if status:
            return response
        else:
            return None
    except Exception as e:
        raise Exception(str(e))


def create_update_drug_resistence_form(req, patientuuid, data, formid=None):
    """
    Creates or updates a Drug resistance Form for a specific patient.
    Parameters:
        req (object): The request object.
        patientuuid (str): The UUID of the patient.
        data (dict): The data for the TB03 form.
        formid (str, optional): The UUID of the form to be updated. Defaults to None.
    Returns:
        bool: True if the TB03 form is successfully created or updated, False otherwise.
    Raises:
        Exception: If an error occurs while creating or updating the TB03 form.
    """
    try:
        if formid:
            drugresistance = update_existing_form(req, data, formid, patientuuid)
            url = f"mdrtb/drugresistance/{formid}"
            status, _ = ru.post(req, url, drugresistance)
        else:
            keys_to_ignore = ["csrfmiddlewaretoken", "encounterDatetime"]
            drugresistance = create_new_form(req, data, EncounterType.RESISTANCE_DURING_TREATMENT.value, patientuuid, keys_to_ignore)
            url = "mdrtb/drugresistance"
            status, _ = ru.post(req, url, drugresistance)
        if status:
            return True
    except Exception as e:
        raise Exception(str(e))


def remove_drug_resistance_duplicates(concepts, form_data):
    """
    Removes duplicate concepts from a Drug Resistance form data.
    """
    clone_concepts = concepts.copy()
    concept_form_mapping = {
        "drugresistanceduringtreatment": "drugResistance",
    }
    for concept_key, form_data_key in concept_form_mapping.items():
        remove_duplicate_concepts(clone_concepts.get(concept_key, []), form_data.get(form_data_key, None))
    return clone_concepts


def get_transfer_out_by_uuid(req, uuid):
    """
    Retrieves a specific Transfer out form by uuid.
    Parameters:
        req (object): The request object.
        uuid (str): The UUID of the Form.
    Returns:
        dict or None: A dict of TB03 form if exists , None otherwise.
    """
    try:
        status, response = ru.get(req, f"mdrtb/transferout/{uuid}", {"v": "full"})
        if status:
            return response
        else:
            return None
    except Exception as e:
        raise Exception(str(e))


def create_update_tranfer_out_form(req, patientuuid, data, formid=None):
    """
    Creates or updates a Transfer out Form for a specific patient.
    Parameters:
        req (object): The request object.
        patientuuid (str): The UUID of the patient.
        data (dict): The data for the TB03 form.
        formid (str, optional): The UUID of the form to be updated. Defaults to None.
    Returns:
        bool: True if the TB03 form is successfully created or updated, False otherwise.
    Raises:
        Exception: If an error occurs while creating or updating the TB03 form.
    """
    patient_program_uuid = req.session["current_patient_program_flow"][
        "current_program"
    ]["uuid"]
    encounter_type = EncounterType.TRANSFER_OUT.value
    current_date_time = _utcnow().strftime("%Y-%m-%d %H:%M:%S")
    current_date_time_iso = _utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
    patient_location = req.session["current_patient_program_flow"]["current_program"][
        "location"
    ]["uuid"]
    if formid:
        try:
            response = mu.get_encounter_by_uuid(req, formid)
            if response:
                transfer_out = {
                    "patientProgramUuid": patient_program_uuid,
                    "encounter": {
                        "uuid": response["uuid"],
                        "encounterDatetime": data.get(
                            "encounterDatetime", response["encounterDatetime"]
                        ),
                        "location": data.get(
                            "facility",
                            data.get("district", response["location"]),
                        ),
                        "obs": [
                            {
                                "person": patientuuid,
                                "obsDatetime": current_date_time_iso,
                                "concept": Concepts.PATIENT_PROGRAM_ID.value,
                            }
                        ],
                    },
                }
        except Exception as e:
            raise Exception(e)
    else:
        transfer_out = {
            "patientProgramUuid": patient_program_uuid,
            "encounter": {
                "patient": patientuuid,
                "encounterType": encounter_type,
                "encounterDatetime": data.get("encounterDatetime", current_date_time),
                "location": data.get(
                    "facility",
                    data.get("district", patient_location),
                ),
                "obs": [
                    {
                        "person": patientuuid,
                        "obsDatetime": current_date_time_iso,
                        "concept": Concepts.PATIENT_PROGRAM_ID.value,
                    }
                ],
            },
        }
    try:
        url = f"mdrtb/transferout/{formid}" if formid else "mdrtb/transferout"
        status, _ = ru.post(req, url, transfer_out)
        if status:
            return True
    except Exception as e:
        raise Exception(str(e))


def get_ae_form_with_symptoms(req, patientuuid):
    try:
        ae_forms = get_encounters_by_patient_and_type(
            req,
            patientuuid,
            EncounterType.ADVERSE_EVENT.value,
            params="custom:(uuid,location,encounterDatetime,obs)",
        )
        if ae_forms:
            ae_forms_with_symptoms = []
            for ae_form in ae_forms:
                for ob in ae_form["obs"]:
                    if ob["concept"]["uuid"] == Concepts.ADVERSE_EVENT.value:
                        symptom = ob["value"]["display"]
                        ae_forms_with_symptoms.append(
                            {
                                "form": {
                                    "uuid": ae_form["uuid"],
                                    "encounterDatetime": ae_form["encounterDatetime"],
                                    "location": ae_form["location"]["name"],
                                },
                                "symptom": symptom,
                            }
                        )
            return ae_forms_with_symptoms
    except Exception as e:
        raise Exception(e)


def get_obs_from_encounter(obs_set, concept_uuid):
    for obs in obs_set:
        if concept_uuid == obs["concept"]["uuid"]:
            return obs
    return None


def create_specimen_encounter(req, data, patient_uuid):
    form_date_time = _utcnow().strftime("%Y-%m-%d %H:%M:%S")
    form_date_time_iso = _utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
    patient_location = req.session["current_patient_program_flow"]["current_program"]["location"]["uuid"]
    encounter = {
        "patient": patient_uuid,
        "encounterType": EncounterType.SPECIMEN_COLLECTION.value,
        "encounterDatetime": data.get("encounterDatetime", form_date_time),
        "location": data.get(
            "facility", data.get("district", patient_location)
        ),
        "obs": [
            {
                "person": patient_uuid,
                "obsDatetime": form_date_time_iso,
                "concept": Concepts.SPECIMEN_ID.value,
                "value": data.get("specimen_id")
            }
        ],
    }
    try:
        url = "mdrtb/encounter"
        # status, _ = ru.post(req, url, encounter)
        # if status:
        #     return True
    except Exception as e:
        raise Exception(str(e))


# The single-answer questions of the End of Treatment form. The follow-up X-rays are obs groups
# and the follow-up lab tests are read from the lab results, so neither is in this list.
END_OF_TREATMENT_FIELDS = [
    Concepts.DISPENSARY_REGISTRATION_GROUP.value,
    Concepts.DATE_OF_TRANSFER_TO_DISPENSARY_GROUP_2.value,
    Concepts.DATE_OF_TRANSFER_TO_DISPENSARY_GROUP_3.value,
    Concepts.REASON_FOR_TRANSFER_TO_DISPENSARY_GROUP_3.value,
    Concepts.DATE_OF_REMOVAL_FROM_DISPENSARY_OBSERVATION.value,
    Concepts.REASON_FOR_REMOVAL_FROM_DISPENSARY_OBSERVATION.value,
    Concepts.CLINICIAN_NOTES.value,
]


def get_end_of_treatment_by_uuid(req, uuid):
    """
    The End of Treatment form (mdrtb/endoftreatment, v=full) or None. Besides the fields it carries
    followupXrays [{monthOfTreatment, date, result}] and the read-only followupLabTests
    [{monthOfTreatment, date, result, testNumber, lab}] that the module takes from the lab results.
    """
    try:
        status, response = ru.get(req, f"mdrtb/endoftreatment/{uuid}", {"v": "full"})
        return response if status else None
    except Exception as e:
        raise Exception(str(e))


def get_end_of_treatment_for_program(req, patient_uuid, program_uuid):
    """
    The End of Treatment form of this program enrollment, or None. The module allows one per
    program, so the first match is the form. A failed lookup is logged and returns None, so the
    rest of the dashboard still shows.
    """
    try:
        status, response = ru.get(req, "mdrtb/endoftreatment", {"q": patient_uuid, "v": "full"})
        if status:
            for form in response.get("results", []):
                if form.get("patientProgramUuid") == program_uuid:
                    return form
    except Exception as e:
        logger.warning(f"Could not load the End of Treatment form of patient {patient_uuid}: {e}")
    return None


def build_end_of_treatment_prefill(data):
    """
    What the user posted, in the shape get_end_of_treatment_by_uuid() returns, so a rejected save
    shows the form again with everything that was entered instead of an empty form.
    """
    posted = dict(_post_items(data))

    def first(concept):
        values = [v for v in posted.get(concept.value, []) if v]
        return values[0] if values else None

    def coded(concept):
        value = first(concept)
        return {"uuid": value} if value else None

    months = posted.get(Constants.EOT_XRAY_MONTH_FIELD.value, [])
    dates = posted.get(Constants.EOT_XRAY_DATE_FIELD.value, [])
    results = posted.get(Constants.EOT_XRAY_RESULT_FIELD.value, [])
    xrays = []
    for index, month in enumerate(months):
        date = dates[index] if index < len(dates) else ""
        result = results[index] if index < len(results) else ""
        if month or date or result:
            xrays.append({"monthOfTreatment": month, "date": date, "result": {"uuid": result} if result else None})
    encounter_date = (posted.get("encounterDateTime") or [""])[0]
    return {
        "encounter": {"encounterDatetime": encounter_date},
        "dispensaryGroup": coded(Concepts.DISPENSARY_REGISTRATION_GROUP),
        "followupXrays": xrays,
        "transferToGroup2Date": first(Concepts.DATE_OF_TRANSFER_TO_DISPENSARY_GROUP_2),
        "transferToGroup3Date": first(Concepts.DATE_OF_TRANSFER_TO_DISPENSARY_GROUP_3),
        "transferToGroup3Reason": coded(Concepts.REASON_FOR_TRANSFER_TO_DISPENSARY_GROUP_3),
        "removalFromObservationDate": first(Concepts.DATE_OF_REMOVAL_FROM_DISPENSARY_OBSERVATION),
        "removalFromObservationReason": first(Concepts.REASON_FOR_REMOVAL_FROM_DISPENSARY_OBSERVATION),
        "notes": first(Concepts.CLINICIAN_NOTES),
    }


def create_update_end_of_treatment(req, patientuuid, data, formid=None):
    """
    Creates or updates the End of Treatment form of the current program (one per program).

    Single-answer fields are inputs named by concept uuid, like every TB form. Follow-up X-rays come
    as repeated inputs (Constants.EOT_XRAY_*_FIELD), one value per row; each row is saved as an obs
    group FOLLOWUP_XRAY_CONSTRUCT {MONTH_OF_TREATMENT, XRAY_DATE, FOLLOWUP_XRAY_RESULT}.

    EDIT: only new and changed X-rays are posted (an unchanged one is left alone). Saving an
    encounter keeps every obs that is not posted, so AFTER a successful save this voids
      - the old group of each X-ray that was changed or removed, and
      - the obs of each single-answer field that was emptied
    (otherwise the old value would stay live). If the save is refused, nothing is voided and nothing
    is lost. The module checks the form rules (dates, one X-ray per month, group III reason, ...).
    """
    posted = dict(_post_items(data))
    obs_datetime = _utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")

    # X-ray rows: {month: (date, result uuid)}. A row with nothing but a month records nothing.
    months = posted.get(Constants.EOT_XRAY_MONTH_FIELD.value, [])
    dates = posted.get(Constants.EOT_XRAY_DATE_FIELD.value, [])
    results = posted.get(Constants.EOT_XRAY_RESULT_FIELD.value, [])
    xrays = {}
    for index, month in enumerate(months):
        month = (month or "").strip()
        date = (dates[index] if index < len(dates) else "") or ""
        result = (results[index] if index < len(results) else "") or ""
        if not date and not result:
            continue
        if not month.isdigit():
            raise Exception(mu.get_global_msgs("mdrtb.error.missingTreatmentMonth", locale=req.session["locale"]))
        if int(month) in xrays:
            raise Exception(mu.get_global_msgs("mdrtb.eot.duplicateXrayMonth", locale=req.session["locale"]))
        xrays[int(month)] = (date, result)

    def xray_group(month, date, result):
        members = [{"person": patientuuid, "obsDatetime": obs_datetime,
                    "concept": Concepts.MONTH_OF_TREATMENT.value, "value": month}]
        if date:
            members.append({"person": patientuuid, "obsDatetime": obs_datetime,
                            "concept": Concepts.XRAY_DATE.value, "value": cu.date_to_sql_datetime(date)})
        if result:
            members.append({"person": patientuuid, "obsDatetime": obs_datetime,
                            "concept": Concepts.FOLLOWUP_XRAY_RESULT.value, "value": result})
        return {"person": patientuuid, "obsDatetime": obs_datetime,
                "concept": Concepts.FOLLOWUP_XRAY_CONSTRUCT.value, "groupMembers": members}

    try:
        if not formid:
            keys_to_ignore = ["csrfmiddlewaretoken", "encounterDateTime", Constants.EOT_XRAY_MONTH_FIELD.value,
                              Constants.EOT_XRAY_DATE_FIELD.value, Constants.EOT_XRAY_RESULT_FIELD.value]
            form = create_new_form(req, data, EncounterType.END_OF_TREATMENT.value, patientuuid, keys_to_ignore)
            form["encounter"]["obs"].extend(xray_group(m, d, r) for m, (d, r) in sorted(xrays.items()))
            status, _ = ru.post(req, "mdrtb/endoftreatment", form)
            return bool(status)

        form = update_existing_form(req, data, formid, patientuuid)
        if data.get("encounterDateTime"):
            form["encounter"]["encounterDatetime"] = cu.date_to_sql_datetime(data.get("encounterDateTime"))
        # Live obs of this form, flat (group members included), to compare with what was posted
        saved = ra.get_all_pages(
            req, "obs", {"encounter": formid, "v": "custom:(uuid,concept:(uuid),value,obsGroup:(uuid))"}
        )
        groups = {o["uuid"]: {"members": []} for o in saved
                  if o["concept"]["uuid"] == Concepts.FOLLOWUP_XRAY_CONSTRUCT.value}
        for o in saved:
            group_uuid = (o.get("obsGroup") or {}).get("uuid")
            if group_uuid not in groups:
                continue
            group = groups[group_uuid]
            group["members"].append(o["uuid"])
            concept = o["concept"]["uuid"]
            if concept == Concepts.MONTH_OF_TREATMENT.value and o.get("value") is not None:
                group["month"] = int(float(o["value"]))
            elif concept == Concepts.XRAY_DATE.value:
                group["date"] = str(o.get("value") or "")[:10]
            elif concept == Concepts.FOLLOWUP_XRAY_RESULT.value:
                group["result"] = (o.get("value") or {}).get("uuid", "")
        # Compare each saved X-ray with the posted row of the same month:
        #   same date and result -> unchanged, keep it and post nothing for that month
        #   different, or month no longer posted -> void the saved group (after the save)
        to_void = []
        kept_months = set()
        for group_uuid, group in groups.items():
            month = group.get("month")
            if month in xrays and month not in kept_months \
                    and xrays[month] == (group.get("date", ""), group.get("result", "")):
                kept_months.add(month)
            else:
                to_void.append((group_uuid, group["members"]))
        for month, (date, result) in sorted(xrays.items()):
            if month not in kept_months:
                form["encounter"]["obs"].append(xray_group(month, date, result))
        # Single-answer fields that were emptied
        emptied = [c for c in END_OF_TREATMENT_FIELDS if not any(v for v in posted.get(c, []))]
        for o in saved:
            if not o.get("obsGroup") and o["concept"]["uuid"] in emptied:
                to_void.append((o["uuid"], []))

        status, _ = ru.post(req, f"mdrtb/endoftreatment/{formid}", form)
        if not status:
            return False
        failed = []
        for obs_uuid, members in to_void:
            for member_uuid in members + [obs_uuid]:  # members first, then the group itself
                try:
                    ru.delete(req, f"obs/{member_uuid}")
                except Exception as e:
                    logger.error(f"End of Treatment {formid}: could not void obs {member_uuid}: {e}")
                    failed.append(member_uuid)
        if failed:
            raise Exception(f"The form was saved, but {len(failed)} old value(s) could not be removed: {', '.join(failed)}")
        return True
    except Exception as e:
        raise Exception(str(e))
