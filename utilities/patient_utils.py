from utilities import common_utils as u
from utilities import restapi_utils as ru
from utilities import metadata_util as mu
from utilities import forms_util as fu
from utilities import commonlab_util as cu
from utilities import locations_util as lu
from utilities.rest_admin import get_all_pages, SessionExpired
from resources.enums.constants import Constants
from resources.enums.mdrtbConcepts import Concepts
from resources.enums.encounterType import EncounterType
from datetime import datetime
import logging

logger = logging.getLogger("django")

def _localized_program_name(req, program):
    """
    Program.name is a plain string column with no locale variants — the `lang`
    REST param never translates it. Program.concept DOES have per-locale rows
    in concept_name, reachable via concept:(names:(name, locale)) in the REST
    representation. Resolve through that instead.

    Order: exact locale match -> base-language match (e.g. "ru_RU" -> "ru")
    -> raw program.name as last resort (covers a concept with no name yet
    entered for this locale in Manage Concepts).
    """
    locale = req.session.get("locale", "en")
    names = ((program.get("concept") or {}).get("names")) or []

    for n in names:
        if n.get("locale") == locale:
            return n["name"]

    base = locale.split("_")[0]
    for n in names:
        if (n.get("locale") or "").split("_")[0] == base:
            return n["name"]

    return program.get("name")


def get_patient(req, uuid):
    """
    Retrieves patient information by UUID.

    Parameters:
        req (Request): The request object.
        uuid (str): The UUID of the patient.

    Returns:
        dict or None: A dictionary containing patient information if the patient is found, None otherwise.

    Note:
        The function makes a request to retrieve the patient data and extracts relevant information such as UUID, name,
        age, date of birth, gender, address, identifiers, and audit information.
    """
    patient = {}
    status, patient_data = ru.get(req, f"patient/{uuid}", {"v": "full"})
    if status:
        patient["uuid"] = uuid
        patient["name"] = patient_data["person"]["display"]
        # fullName (patient banner): first name, last name, patronymic. OpenMRS "display" leaves the patronymic out.
        # Enrollment here saves the patronymic as familyName2; patients migrated from the old system have it as
        # middleName. Both are shown when both are filled and differ, so no patient loses it.
        patient["fullName"] = patient["name"]
        if patient_data["person"]["preferredName"]:
            patient["givenName"] = patient_data["person"]["preferredName"]["givenName"]
            patient["familyName"] = patient_data["person"]["preferredName"]["familyName"]
            patient["middleName"] = patient_data["person"]["preferredName"]["middleName"]
            middle = (patient["middleName"] or "").strip()
            family2 = (patient_data["person"]["preferredName"].get("familyName2") or "").strip()
            parts = [
                (patient["givenName"] or "").strip(),
                (patient["familyName"] or "").strip(),
                middle,
                family2 if family2 != middle else "",
            ]
            parts = [part for part in parts if part]
            if parts:
                patient["fullName"] = " ".join(parts)
        patient["age"] = patient_data["person"]["age"]
        patient["dob"] = patient_data["person"]["birthdate"]
        dob_datetime = datetime.strptime(patient["dob"], '%Y-%m-%dT%H:%M:%S.%f%z')
        patient["dob"] = dob_datetime.strftime('%Y-%m-%d')
        patient["gender"] = patient_data["person"]["gender"]
        if patient_data["person"]["preferredAddress"]:
            patient["address1"] = patient_data["person"]["preferredAddress"]["address1"]
            patient["address2"] = patient_data["person"]["preferredAddress"]["address2"]
            patient["cityVillage"] = patient_data["person"]["preferredAddress"]["cityVillage"]
            patient["stateProvince"] = patient_data["person"]["preferredAddress"]["stateProvince"]
            patient["countyDistrict"] = patient_data["person"]["preferredAddress"]["countyDistrict"]
            patient["country"] = patient_data["person"]["preferredAddress"]["country"]
        patient["address"] = patient_data["person"]["preferredAddress"]["display"]
        # The banner and the edit form use the first identifier as "the preferred one",
        # but the server returns them in no particular order. sorted() is stable.
        patient["identifiers"] = sorted(
            patient_data["identifiers"], key=lambda i: not i.get("preferred")
        )
        patient["auditInfo"] = patient_data["auditInfo"]
        return patient
    else:
        return None


def get_patient_encounters(req, uuid):
    """
    Retrieves the encounters for a specific patient.

    Parameters:
        req (object): The request object for making API calls.
        uuid (str): The UUID of the patient.

    Returns:
        dict or None: The response containing the encounters if successful, or None if unsuccessful.

    """
    status, response = ru.get(req, "encounter", {"patient": uuid})
    if status:
        return response
    else:
        return None


def save_patient(req, data, uuid=None):
    """
    Creates or updates a new patient with the provided data.
    Parameters:
        req (Request): The request object.
        data (dict): The data for creating or updating the patient:
            - patientidentifier (str): The patient's identifier. Falls back to a
              generated timestamp if blank.
            - patientidentifieruuid (str, update only): The identifier being edited.
            - originalpatientidentifier (str, update only): Its value when the form opened.
            - suspect (str): "on" if the patient is a suspect; controls the identifier type.
            - district (str): The location of the patient (district or facility).
            - givenname (str): The patient's given name.
            - patronymicname (str, optional): The patient's patronymic name.
            - familyname (str): The patient's family name.
            - gender (str): The patient's gender.
            - address (str): The patient's address.
            - region (str): The patient's region/state/province.
            - country (str): The patient's country.
            - dob (str, optional): The patient's date of birth (YYYY-MM-DD).
            - age (int, optional): The patient's age.
            - deceased (bool, optional): Indicates if the patient is deceased.
            - deathdate (str, optional): The patient's date of death (YYYY-MM-DD).
            - causeofdeath (str, optional): The cause of the patient's death.
            - voided (bool, optional): Indicates if the patient is voided.
            - reasontovoid (str, optional): The reason for voiding the patient.
        uuid (str, optional): The UUID of the patient to update (if provided).

    Returns:
        tuple: A tuple containing the status (bool) indicating if the patient was successfully saved and the response (dict)
        containing the created or updated patient information if successful, or an exception if an error occurred during the process.
    """
    patient_info = {
        "person": {
            "names": [
                {
                    "givenName": data["givenname"],
                    "familyName2": data.get("patronymicname") or None,
                    "familyName": data["familyname"],
                }
            ],
            "gender": data["gender"],
            "addresses": [
                {
                    "address1": data["address"],
                    "address2": data["address2"],
                    "stateProvince": data["region"],
                    "countyDistrict": data["district"],
                    "country": data["country"],
                }
            ],
        },
    }
    # Sanitize address
    address = patient_info["person"]["addresses"][0]
    for field in ["stateProvince", "countyDistrict", "cityVillage"]:
        if field in address and u.is_uuid(address[field]):
            address[field] = lu.get_location(req, address[field])["name"]
    # Add subregion if applicable
    if "subregion" in data:
        address["cityVillage"] = lu.get_location(req, data["subregion"])["name"]
    patient_info["person"]["addresses"][0] = address
    if "dob" in data:
        patient_info["person"]["birthdate"] = data["dob"]
        patient_info["person"]["birthdateEstimated"] = False
    else:
        patient_info["person"]["age"] = data["age"]

    if "deceased" in data:
        patient_info["person"]["deathDate"] = data["deathdate"]
        patient_info["person"]["causeOfDeath"] = data["causeofdeath"]
    else:
        patient_info["person"]["deathDate"] = None
        patient_info["person"]["dead"] = False
        patient_info["person"]["causeOfDeath"] = None

    if "voided" in data:
        patient_info["person"]["reasonToVoid"] = data["reasontovoid"]

    try:
        if uuid:  # If UUID provided, it's an update
            status, response = ru.post(req, f"patient/{uuid}", patient_info)
            # Identifiers are a sub-resource. Only send one the user changed: re-posting
            # an untouched migrated value could fail format validation and block the save.
            identifier = (data.get("patientidentifier") or "").strip()
            if (
                status
                and data.get("patientidentifieruuid")
                and identifier
                and identifier != data.get("originalpatientidentifier")
            ):
                ru.post(
                    req,
                    f"patient/{uuid}/identifier/{data['patientidentifieruuid']}",
                    {"identifier": identifier},
                )
        else:  # Otherwise, create a new record
            identifier_type = Constants.DOTS_IDENTIFIER.value
            # See if the patient is a Suspect or not; this only controls the
            # identifier's type, not whether an identifier is collected.
            if data.get("suspect") == 'on':
                identifier_type = Constants.SUSPECT_IDENTIFIER.value
            # OpenMRS requires a non-blank identifier. The enroll form collects
            # one, defaulting to a yyMMddHHmmss timestamp if left blank.
            patient_info["identifiers"] = [
                {
                    "identifier": data.get("patientidentifier") or datetime.now().strftime("%y%m%d%H%M%S"),
                    "identifierType": identifier_type,
                    "location": data.get("facility") or data["district"],
                }
            ]
            status, response = ru.post(req, "patient", patient_info)
        if status:
            location_enrolled_in = data.get(
                "facility", data.get("district", data.get("region", None))
            )
            if location_enrolled_in:
                req.session["location_enrolled_in"] = mu.get_location(
                    req, location_enrolled_in, "FULL"
                )
            return status, response
    except Exception as e:
        raise Exception(str(e))


def get_patient_identifiers(req, patient_uuid):
    """
    Retrieves the identifiers associated with a patient.

    Parameters:
        req (Request): The request object.
        patient_uuid (str): The UUID of the patient.

    Returns:
        dict: A dictionary containing the patient identifiers. The keys represent the identifier types:
            - "dots" (dict): The DOTS identifier information, if available. It contains the following fields:
                - "type" (str): The UUID of the identifier type.
                - "identifier" (str): The DOTS identifier value.
                - "created_at" (str): The creation date of the identifier.
                - "location" (str): The UUID of the location associated with the identifier.
            - "mdr" (dict): The MDR identifier information, if available. It contains the following fields:
                - "type" (str): The UUID of the identifier type.
                - "identifier" (str): The MDR identifier value.
                - "created_at" (str): The creation date of the identifier.

    Raises:
        Exception: If an error occurs while retrieving the patient identifiers.
    """
    identifiers = {}
    try:
        status, response = ru.get(
            req, f"patient/{patient_uuid}/identifier", {"v": "full"}
        )
        if status:
            for identifier in response["results"]:
                if (
                    identifier["identifierType"]["uuid"]
                    == Constants.DOTS_IDENTIFIER.value
                ):
                    identifiers["dots"] = {
                        "type": identifier["identifierType"]["uuid"],
                        "identifier": identifier["identifier"],
                        "created_at": identifier["auditInfo"]["dateCreated"],
                        "location": identifier["location"]["uuid"],
                    }
                else:
                    identifiers["mdr"] = {
                        "type": identifier["identifierType"]["uuid"],
                        "identifier": identifier["identifier"],
                        "created_at": identifier["auditInfo"]["dateCreated"],
                    }

        return identifiers
    except Exception as e:
        raise Exception(str(e))


def enroll_patient_in_program(req, patientid, data):
    """
    Enrolls a patient in a program.

    Parameters:
        req (Request): The request object.
        patientid (str): The UUID of the patient.
        data (dict): The data for program enrollment, including the following fields:
            - "program" (str): The UUID of the program to enroll the patient in.
            - "enrollmentdate" (str): The date of enrollment.
            - "facility" (str, optional): The UUID of the facility where the enrollment takes place.
              Defaults to None.
            - "district" (str, optional): The UUID of the district where the enrollment takes place.
              Defaults to None.
            - "completiondate" (str, optional): The date of program completion. Defaults to None.
            - Additional fields representing the workflow UUIDs of the program's workflows,
              along with their corresponding start and end dates. The field names should match the
              workflow UUIDs.

    Returns:
        str: The UUID of the program enrollment.

    Raises:
        Exception: If an error occurs while enrolling the patient in the program.
    """
    try:
        location = data.get("facility")
        if not location:
            location = data.get("district")
        if not location and req.session.get("location_enrolled_in"):
            location = req.session.get("location_enrolled_in")["uuid"]
        program_body = {
            "patient": patientid,
            "program": data["program"],
            "dateEnrolled": data["enrollmentdate"],
            "location": location,
            "dateCompleted": data["completiondate"]
            if not data["completiondate"] == ""
            else None,
            "states": [
                {
                    "state": data.get(work_flow_uuid, None),
                    "startDate": data["enrollmentdate"],
                    "endDate": max(data["completiondate"], data["enrollmentdate"]) if not data["completiondate"] == "" else None,
                }
                for work_flow_uuid in get_programs(
                    req, uuid=data["program"], params={"v": "custom:(allWorkflows)"}
                )
                if data.get(work_flow_uuid)
            ],
        }
        if "identifier" in data:
            patient_identifier = {
                "identifier": data["identifier"],
                "identifierType": data["identifierType"],
                "location": data.get("facility", data.get("district", data.get("location"))),
            }

            _, new_identifier = ru.post(req, f"patient/{patientid}/identifier", patient_identifier)
            # The newest enrollment's identifier is the preferred one of its type
            # (reports read the preferred identifier). Done before the enrollment is
            # created, so a failure here stops the enrollment instead of leaving it half done.
            set_preferred_identifier(req, patientid, new_identifier["uuid"])
        status, response = ru.post(req, "programenrollment", program_body)
        if status:
            return response["uuid"]
    except Exception as e:
        logger.error(e, exc_info=True)
        raise Exception(str(e))


def set_preferred_identifier(req, patient_uuid, identifier_uuid):
    """
    Makes one identifier the preferred one of its identifier type.

    Every other active identifier of the same type is set to not preferred, so there is
    exactly one preferred identifier per type (the reports pick the preferred one).
    Identifiers of other types are not touched. Voided identifiers are ignored.

    The chosen identifier is saved first: if a later save fails, the patient is left with
    two preferred identifiers of that type rather than none, and the error is raised.

    Parameters:
        req (Request): The request object.
        patient_uuid (str): The UUID of the patient.
        identifier_uuid (str): The UUID of the identifier to make preferred.

    Raises:
        Exception: If the identifier is not an active identifier of this patient, or a save fails.
    """
    identifiers = get_all_pages(
        req,
        f"patient/{patient_uuid}/identifier",
        {"v": "custom:(uuid,preferred,identifierType:(uuid))"},
    )
    chosen = next((i for i in identifiers if i["uuid"] == identifier_uuid), None)
    if not chosen:
        raise Exception("This identifier does not belong to the patient, or it is deleted.")
    type_uuid = chosen["identifierType"]["uuid"]
    if not chosen.get("preferred"):
        ru.post(req, f"patient/{patient_uuid}/identifier/{identifier_uuid}", {"preferred": True})
    for other in identifiers:
        if (
            other["uuid"] != identifier_uuid
            and other["identifierType"]["uuid"] == type_uuid
            and other.get("preferred")
        ):
            ru.post(req, f"patient/{patient_uuid}/identifier/{other['uuid']}", {"preferred": False})


def get_program_by_uuid(req, uuid):
    """
    Retrieves a program by its UUID.

    Parameters:
        req (Request): The request object.
        uuid (str): The UUID of the program to retrieve.

    Returns:
        dict: The program information, including the following fields:
            - "uuid" (str): The UUID of the program.
            - "name" (str): The name of the program.
            - "retired" (bool): Indicates if the program is retired.
            - "allWorkflows" (list): A list of workflow UUIDs associated with the program.

    Raises:
        Exception: If an error occurs while retrieving the program.
    """
    try:
        status, response = ru.get(
            req,
            f"program/{uuid}",
            {
                "v": "custom:(uuid,name,retired,allWorkflows)",
                "lang": req.session["locale"],
            },
        )
        if status:
            return response
    except Exception as e:
        raise Exception(e)


def get_programs(req, uuid=None, params=None):
    """
    Retrieves programs or a specific program by UUID.

    Parameters:
        req (Request): The request object.
        uuid (str, optional): The UUID of the specific program to retrieve. Defaults to None.
        params (dict, optional): Additional query parameters. Defaults to None.

    Returns:
        list or dict: If `uuid` is provided, returns a list of workflow UUIDs associated with the program.
                      If `uuid` is not provided, returns a list of programs, each represented as a dictionary
                      with the following fields:
                        - "uuid" (str): The UUID of the program.
                        - "name" (str): The name of the program.
                        - "retired" (bool): Indicates if the program is retired.
                        - "allWorkflows" (list): A list of workflow UUIDs associated with the program.
                      Returns None if no programs are found.

    Raises:
        Exception: If an error occurs while retrieving the program(s).
    """
    if uuid:
        status, response = ru.get(req, f"program/{uuid}", params)
        if status:
            return [workFlowUuid["uuid"] for workFlowUuid in response["allWorkflows"]]
    status, response = ru.get(
        req, "program", {"v": "custom:(uuid,name,retired,allWorkflows)"}
    )
    programs = []
    if status:
        for program in response["results"]:
            if not program["retired"]:
                programs.append(program)
        return programs
    else:
        return None


def sort_states(workflowstates, programstates):
    """
    Sorts and retrieves the relevant program state.

    Parameters:
        workflowstates (list): A list of workflow states.
        programstates (list): A list of program states.

    Returns:
        dict or None: The relevant program state represented as a dictionary with the following fields:
            - "concept" (dict): The concept information of the state, including "uuid" and "name".
            - "start_date" (str): The start date of the program state.
        If the relevant program state is not found, None is returned.

    """
    if len(workflowstates) > 0:
        for programstate in programstates:
            state = programstate.get("state")
            if state:
                uuid = state.get("uuid")
                if uuid:
                    concept = next(
                        (
                            {
                                "uuid": ws["concept"]["uuid"],
                                "name": ws["concept"]["display"].title(),
                            }
                            for ws in workflowstates
                            if ws["uuid"] == uuid
                        ),
                        None,
                    )
                    if concept:
                        return {
                            "concept": concept,
                            "start_date": programstate.get("startDate"),
                        }


def get_program_states(program=None):
    """
    Retrieves the states of a program.

    Parameters:
        program (dict, optional): The program object containing information about the program and its workflows.
                                  Defaults to None.

    Returns:
        list: A list of program states, where each state is represented as a dictionary with the following fields:
            - "uuid" (str): The UUID of the state.
            - "concept" (str): The display name of the state concept.
            - "answer" (list): A sorted list of states associated with the workflow, based on the program states.

    """
    states = [
        {
            "uuid": workflow["concept"]["uuid"],
            "concept": workflow["concept"]["display"].title(),
            "answer": sort_states(workflow["states"], program["states"]),
        }
        for workflow in program["program"]["allWorkflows"]
        if not workflow["retired"]
    ]
    return states


def get_enrolled_programs_by_patient(req, uuid, enrollment_id=None):
    """
    Retrieves the enrolled programs for a patient.

    Parameters:
        req (object): The request object.
        uuid (str): The UUID of the patient.
        enrollment_id (str, optional): The UUID of the specific program enrollment. Defaults to None.

    Returns:
        dict or list or None: If enrollment_id is provided, returns a dictionary containing the details of the specific program enrollment, including:
            - "uuid" (str): The UUID of the program enrollment.
            - "program" (dict): The program information, including "uuid" and "name".
            - "dateEnrolled" (str): The date of enrollment.
            - "dateCompleted" (str): The date of completion.
            - "location" (dict): The location information, including "uuid" and "name".
            - "outcome" (str): The outcome of the program enrollment.
            - "states" (list): A list of program states.

        If enrollment_id is not provided, returns a list of dictionaries containing the details of all enrolled programs, including the same fields as above.
        If no enrolled programs are found, returns None.

    Raises:
        Exception: If an error occurs while retrieving the enrolled programs.
    """
    representation = (
        "custom:(uuid,program:(uuid,name,"
        "allWorkflows:(uuid,retired,concept:(uuid,display),"
        "states:(uuid,concept:(uuid,display))),"
        "concept:(uuid,names:(name,locale))),"
        "states,dateEnrolled,dateCompleted,location,outcome)"
    )
    if enrollment_id:
        try:
            status, response = ru.get(
                req,
                f"programenrollment/{enrollment_id}",
                {
                    "v": representation,
                    "lang": req.session["locale"],
                },
            )
            if status:
                return {
                    "uuid": response["uuid"],
                    "program": {
                        "uuid": response["program"]["uuid"],
                        "name": _localized_program_name(req, response["program"]),
                    },
                    "dateEnrolled": response["dateEnrolled"],
                    "dateCompleted": response["dateCompleted"],
                    "location": {
                        "uuid": response["location"]["uuid"],
                        "name": response["location"]["name"],
                    },
                    "outcome": response["outcome"],
                    "states": get_program_states(program=response),
                }
        except Exception as e:
            logger.error(e, exc_info=True)
            raise Exception(str(e))

    try:
        status, response = ru.get(
            req,
            "programenrollment",
            {"patient": uuid, "v": representation, "lang": req.session["locale"]},
        )
        if status:
            if len(response["results"]) <= 0:
                return None
            programs_info = [
                {
                    "uuid": program["uuid"],
                    "program": {
                        "uuid": program["program"]["uuid"],
                        "name": _localized_program_name(req, program["program"]),
                    },
                    "dateEnrolled": program["dateEnrolled"],
                    "dateCompleted": program["dateCompleted"],
                    "location": {
                        "uuid": program["location"]["uuid"],
                        "name": program["location"]["name"],
                    },
                    "outcome": program["outcome"],
                    "states": get_program_states(program=program),
                }
                for program in response["results"]
            ]
            return programs_info
    except KeyError as ke:
        # OpenMRS silently drops any property the user lacks the privilege to
        # read, so the response comes back a field short instead of returning
        # 403. The bare "KeyError: 'program'" that used to surface here gave no
        # hint that this is a permissions problem on the OpenMRS side.
        #
        # Field -> privilege the REST layer requires to render it. Note these
        # are the REST-era "Get ..." names; a role holding only the legacy 1.x
        # "View ..." equivalent will still come back empty.
        needed = {
            "program": "Get Programs",
            "location": "Get Locations",
            "states": "Get Concepts",
            "patient": "Get Patients",
        }
        missing = str(ke).strip("'")
        privilege = needed.get(missing)
        logger.error(
            "programenrollment response has no '%s' field for patient %s. "
            "This usually means the logged-in user lacks the '%s' privilege in "
            "OpenMRS - the REST layer omits properties it may not render.",
            missing,
            uuid,
            privilege or "corresponding Get",
            exc_info=True,
        )
        if privilege:
            raise Exception(
                f"Cannot read the patient's programs: OpenMRS did not return "
                f"'{missing}'. The user's role is most likely missing the "
                f"'{privilege}' privilege."
            )
        raise Exception(f"Unexpected programenrollment response: missing '{missing}'")
    except Exception as e:
        logger.error(e, exc_info=True)
        raise Exception(e)


def get_patient_dashboard_info(
    req, patientuuid, programuuid, is_mdrtb=None, get_lab_data=True
):
    """
    Retrieves the dashboard information for a patient.

    Parameters:
        req (object): The request object.
        patientuuid (str): The UUID of the patient.
        programuuid (str): The UUID of the program enrollment.
        isMdrtb (bool, optional): Specifies if the program is for MDR-TB. Defaults to None.

    Returns:
        tuple: A tuple containing the following elements:
            - patient (dict): The patient information.
            - program (dict or None): The program information or None if not found.
            - transfer_out (list): A list of transfer out encounters.
            - forms (dict): A dictionary of different forms based on the program type. The keys represent the form types, and the values are the corresponding encounters.
            - lab_results (list): A list of recent lab test results.

    Raises:
        Exception: If an error occurs while retrieving the dashboard information.
    """
    try:
        patient = get_patient(req, patientuuid)
        program = get_enrolled_programs_by_patient(
            req, patientuuid, enrollment_id=programuuid
        )
        treatment_outcome = get_patient_treatment_outcome(
            req, patientuuid, Concepts.TB_TREATMENT_OUTCOME.value
        )
        transfer_out = fu.get_encounters_by_patient_and_type(
            req, patientuuid, EncounterType.TRANSFER_OUT.value
        )
        lab_results = None
        if get_lab_data:
            lab_results = cu.get_lab_test_orders_for_dashboard(req, patientuuid)
        if is_mdrtb:
            treatment_outcome = get_patient_treatment_outcome(
                req, patientuuid, Concepts.MDR_TB_TREATMENT_OUTCOME.value
            )
            forms = {
                "tb03us": fu.get_encounters_by_patient_and_type(
                    req, patientuuid, EncounterType.TB03u_MDR.value
                ),
                "aes": fu.get_ae_form_with_symptoms(req, patientuuid),
                "regimens": fu.get_encounters_by_patient_and_type(
                    req, patientuuid, EncounterType.PV_REGIMEN.value
                ),
                "drug_resistance_forms": fu.get_encounters_by_patient_and_type(
                    req, patientuuid, EncounterType.RESISTANCE_DURING_TREATMENT.value
                ),
                "end_of_treatment": fu.get_end_of_treatment_for_program(req, patientuuid, programuuid),
            }
        else:
            forms = {
                "tb03s": add_enrollment_dates(
                    req,
                    patientuuid,
                    fu.get_encounters_by_patient_and_type(
                        req,
                        patientuuid,
                        EncounterType.TB03.value,
                        params="custom:(uuid,location,encounterDatetime,obs:(concept:(uuid),value))",
                    ),
                    program_uuid=programuuid,
                ),
                "form89s": fu.get_encounters_by_patient_and_type(
                    req, patientuuid, EncounterType.FROM_89.value
                ),
                "end_of_treatment": fu.get_end_of_treatment_for_program(req, patientuuid, programuuid),
            }
        return (patient, program, treatment_outcome, transfer_out, forms, lab_results)
    except Exception as e:
        raise Exception(str(e))


def add_enrollment_dates(req, patient_uuid, encounters, program_uuid=None):
    """
    Sets "dateEnrolled" on each form encounter to the enrollment date of the
    program it was filled for. encounterDatetime is only when the form was
    entered into the system, not the patient's registration date.
    """
    if not encounters:
        return encounters
    try:
        _, response = ru.get(
            req,
            "programenrollment",
            {
                "patient": patient_uuid,
                "v": "custom:(uuid,patientProgramId,dateEnrolled)",
            },
        )
        dates = {p["patientProgramId"]: p["dateEnrolled"] for p in response["results"]}
        current_id = None
        if program_uuid:
            current_id = next(
                (p["patientProgramId"] for p in response["results"] if p.get("uuid") == program_uuid),
                None,
            )
            if current_id is None:
                logger.warning(
                    f"Enrollment {program_uuid} not found for patient {patient_uuid}; "
                    "showing forms from every enrollment"
                )
    except Exception as e:
        logger.warning(f"Could not look up enrollment dates for patient {patient_uuid}: {e}")
        return encounters
    kept = []
    for encounter in encounters:
        link = fu.get_obs_from_encounter(encounter.get("obs") or [], Concepts.PATIENT_PROGRAM_ID.value)
        if link and link.get("value") is not None:
            linked_id = int(link["value"])
            if current_id is not None and linked_id != current_id:
                continue
            encounter["dateEnrolled"] = dates.get(linked_id)
        kept.append(encounter)
    return kept


def get_patient_program_enrollments(req, patient_uuid):
    """
    Program enrollments for a patient - active and completed alike - newest
    enrolled first, with only the fields the lab-order program picker needs to
    let a user tell two enrolments of the same program apart.

    A lab order may legitimately be entered against an already-completed
    enrolment as a historical event, so completed enrolments are included
    here too.

    Kept separate from get_enrolled_programs_by_patient: that one pulls the full
    workflow/state tree and assumes every enrolment has a location (old records
    often don't).

    Returns:
        list[dict]: each with uuid (the patientProgram uuid), program_name,
        date_enrolled, date_completed, location, outcome. Empty on any error.
    """
    try:
        status, response = ru.get(
            req,
            "programenrollment",
            {
                "patient": patient_uuid,
                "v": (
                    "custom:(uuid,dateEnrolled,dateCompleted,"
                    "outcome:(display),location:(display),"
                    "program:(name,concept:(uuid,names:(name,locale))))"
                ),
                "lang": req.session.get("locale", "en"),
            },
        )
    except Exception as e:
        logger.error(e, exc_info=True)
        return []
    if not status or not response.get("results"):
        return []
    enrollments = [
        {
            "uuid": p["uuid"],
            "program_name": _localized_program_name(req, p.get("program") or {}) or "",
            "date_enrolled": p.get("dateEnrolled"),
            "date_completed": p.get("dateCompleted"),
            "location": (p.get("location") or {}).get("display"),
            "outcome": (p.get("outcome") or {}).get("display"),
        }
        for p in response["results"]
    ]
    enrollments.sort(key=lambda p: p.get("date_enrolled") or "", reverse=True)
    return enrollments


def get_enrolled_program_by_uuid(req, programid):
    """
    Retrieves the enrolled program by its UUID.

    Parameters:
        req (object): The request object.
        programid (str): The UUID of the enrolled program.

    Returns:
        dict: The enrolled program information.

    Raises:
        Exception: If an error occurs while retrieving the program.
    """
    try:
        status, response = ru.get(req, f"programenrollment/{programid}", {"v": "full"})
        if status:
            return response
    except Exception as e:
        raise Exception(str(e))


def check_if_patient_enrolled_in_mdrtb(req, patient_uuid):
    """
    Checks if a patient is enrolled in the MDR-TB program.

    Parameters:
        req (object): The request object.
        patient_uuid (str): The UUID of the patient.

    Returns:
        bool: True if the patient is enrolled in the MDR-TB program, False otherwise.

    Raises:
        Exception: If an error occurs while checking the enrollment status.
    """
    try:
        programs = get_enrolled_programs_by_patient(req, patient_uuid)
        for program in programs:
            if program["program"]["uuid"] == Constants.MDRTB_PROGRAM.value:
                return True
        return False
    except Exception as e:
        raise Exception(e)


def get_patient_treatment_outcome(req, patientuuid, concept):
    try:
        status, response = ru.get(
            req,
            "obs",
            {"patient": patientuuid, "concept": concept, "v": "custom:(value)"},
        )
        if status:
            return response["results"][0]["value"]["display"]
    except Exception:
        return None


def get_patient_raw_view(req, patient_uuid, include_lab_tests=True):
    """
    Everything stored for one patient, close to how OpenMRS holds it, for
    General -> Patient View. Read-only; used to find discrepancies and to
    troubleshoot a record.

    Voided (deleted) records are included wherever the REST API can return
    them, with "voided": True so the page strikes them through:
        identifiers   patient/{uuid}/identifier?includeAll=true
        names         person/{uuid}/name (returns voided names as well)
        program states  the states of each enrollment
        observations  obs?encounter={uuid}&includeAll=true, one call per encounter
    The API never returns voided encounters, enrollments, addresses, person
    attributes, lab tests or samples (it filters them out on the server, whatever
    is asked), so those lists are live records only. The page says so.

    Each section is fetched on its own: if one fails, the others are still shown
    and the failure is reported in that section ("errors"). Only the patient
    record itself is required.

    Returns a dict: patient, names, identifiers, addresses, attributes, programs,
    encounters, lab_tests, errors {section: message}.
    """
    errors = {}
    view = {"errors": errors}

    # The patient record. Without it there is nothing to show, so this one raises.
    _, patient = ru.get(req, f"patient/{patient_uuid}", {"v": "full"})
    person = patient.get("person") or {}
    view["patient"] = {
        "uuid": patient.get("uuid"),
        "voided": patient.get("voided"),
        "display": person.get("display"),
        "gender": person.get("gender"),
        "age": person.get("age"),
        "birthdate": person.get("birthdate"),
        "birthdateEstimated": person.get("birthdateEstimated"),
        "dead": person.get("dead"),
        "deathDate": person.get("deathDate"),
        "causeOfDeath": (person.get("causeOfDeath") or {}).get("display"),
        "auditInfo": patient.get("auditInfo") or {},
    }
    view["addresses"] = sorted(
        person.get("addresses") or [], key=lambda a: not a.get("preferred")
    )
    view["attributes"] = [
        {
            "type": (a.get("attributeType") or {}).get("display"),
            # Concept and location attributes come back as an object, the rest as text.
            "value": a["value"].get("display") if isinstance(a.get("value"), dict) else a.get("value"),
            "auditInfo": a.get("auditInfo") or {},
        }
        for a in person.get("attributes") or []
    ]

    try:
        names = get_all_pages(req, f"person/{patient_uuid}/name", {"v": "full"})
        # Preferred first, voided last.
        view["names"] = sorted(names, key=lambda n: (bool(n.get("voided")), not n.get("preferred")))
    except SessionExpired:
        raise
    except Exception as e:
        logger.error(e, exc_info=True)
        view["names"] = []
        errors["names"] = str(e)

    try:
        identifiers = get_all_pages(
            req, f"patient/{patient_uuid}/identifier", {"v": "full", "includeAll": "true"}
        )
        view["identifiers"] = sorted(
            identifiers, key=lambda i: (bool(i.get("voided")), not i.get("preferred"))
        )
        # "Set as preferred" is offered only when the patient has more than one active
        # identifier of that type, and only on the ones that are not preferred yet.
        active_per_type = {}
        for i in view["identifiers"]:
            if not i.get("voided"):
                type_uuid = (i.get("identifierType") or {}).get("uuid")
                active_per_type[type_uuid] = active_per_type.get(type_uuid, 0) + 1
        for i in view["identifiers"]:
            type_uuid = (i.get("identifierType") or {}).get("uuid")
            i["canSetPreferred"] = (
                not i.get("voided") and not i.get("preferred") and active_per_type.get(type_uuid, 0) > 1
            )
    except SessionExpired:
        raise
    except Exception as e:
        logger.error(e, exc_info=True)
        view["identifiers"] = []
        errors["identifiers"] = str(e)

    # Enrollments. patientProgramId is the number the forms store in their
    # PATIENT PROGRAM ID observation, so it is shown next to each enrollment and
    # each encounter: a form linked to the wrong enrollment is visible at a glance.
    program_ids = {}
    try:
        programs = get_all_pages(
            req,
            "programenrollment",
            {
                "patient": patient_uuid,
                "v": (
                    "custom:(uuid,patientProgramId,voided,dateEnrolled,dateCompleted,"
                    "location:(display),outcome:(display),"
                    "program:(name,concept:(uuid,names:(name,locale)),"
                    "allWorkflows:(concept:(display),states:(uuid))),"
                    "states:(uuid,startDate,endDate,voided,state:(uuid,concept:(display)),auditInfo),"
                    "auditInfo)"
                ),
            },
        )
        for program in programs:
            program_ids[program.get("uuid")] = program.get("patientProgramId")
            program["name"] = _localized_program_name(req, program.get("program") or {})
            # A state only names its own concept; its workflow comes from the program.
            # A retired state is not listed under its workflow, so its workflow stays blank.
            workflow_of_state = {
                state["uuid"]: (workflow.get("concept") or {}).get("display")
                for workflow in (program.get("program") or {}).get("allWorkflows") or []
                for state in workflow.get("states") or []
            }
            states = program.get("states") or []
            for state in states:
                state_uuid = (state.get("state") or {}).get("uuid")
                state["workflow"] = workflow_of_state.get(state_uuid)
                state["name"] = ((state.get("state") or {}).get("concept") or {}).get("display")
            program["states"] = sorted(
                states, key=lambda s: (s.get("workflow") or "", s.get("startDate") or "")
            )
        view["programs"] = sorted(programs, key=lambda p: p.get("dateEnrolled") or "", reverse=True)
    except SessionExpired:
        raise
    except Exception as e:
        logger.error(e, exc_info=True)
        view["programs"] = []
        errors["programs"] = str(e)

    # Encounters, newest first, each with all of its observations (voided included).
    # Group members are listed under their group with depth > 0.
    encounters_by_uuid = {}
    try:
        encounters = get_all_pages(
            req,
            "encounter",
            {
                "patient": patient_uuid,
                "v": (
                    "custom:(uuid,encounterDatetime,voided,encounterType:(display),"
                    "location:(display),form:(display),auditInfo)"
                ),
            },
        )
        for encounter in encounters:
            encounters_by_uuid[encounter["uuid"]] = encounter
            all_obs = get_all_pages(
                req,
                "obs",
                {
                    "encounter": encounter["uuid"],
                    "includeAll": "true",
                    "v": (
                        "custom:(uuid,obsDatetime,voided,value,comment,"
                        "concept:(uuid,display,datatype:(display)),obsGroup:(uuid),auditInfo)"
                    ),
                },
            )
            members = {}
            for obs in all_obs:
                concept = obs.get("concept") or {}
                obs["datatype"] = (concept.get("datatype") or {}).get("display")
                value = obs.get("value")
                if isinstance(value, dict):
                    obs["value_text"] = value.get("display")
                elif obs["datatype"] == "Date":
                    obs["value_text"] = u.format_iso_date(value)
                elif obs["datatype"] == "Datetime":
                    obs["value_text"] = u.format_iso_date(value, with_time=True)
                else:
                    obs["value_text"] = "" if value is None else str(value)
                parent = (obs.get("obsGroup") or {}).get("uuid")
                members.setdefault(parent, []).append(obs)
                if (
                    concept.get("uuid") == Concepts.PATIENT_PROGRAM_ID.value
                    and not obs.get("voided")
                    and value is not None
                ):
                    try:
                        encounter["patientProgramId"] = int(float(value))
                    except (TypeError, ValueError):
                        encounter["patientProgramId"] = value
            # Alphabetical by question, voided after the live one, members right under their group.
            rows = []
            stack = [(obs, 0) for obs in reversed(
                sorted(members.get(None, []), key=lambda o: ((o["concept"].get("display") or ""), bool(o.get("voided"))))
            )]
            while stack:
                obs, depth = stack.pop()
                obs["depth"] = depth
                rows.append(obs)
                children = sorted(
                    members.get(obs["uuid"], []),
                    key=lambda o: ((o["concept"].get("display") or ""), bool(o.get("voided"))),
                )
                stack.extend((child, depth + 1) for child in reversed(children))
            # An obs whose group is not in this encounter would otherwise be lost: list it at the end.
            listed = {obs["uuid"] for obs in rows}
            rows.extend(
                dict(obs, depth=0) for obs in all_obs if obs["uuid"] not in listed
            )
            encounter["observations"] = rows
            encounter["obs_count"] = len(rows)
            encounter["voided_obs_count"] = sum(1 for obs in rows if obs.get("voided"))
        view["encounters"] = sorted(
            encounters, key=lambda e: e.get("encounterDatetime") or "", reverse=True
        )
    except SessionExpired:
        raise
    except Exception as e:
        logger.error(e, exc_info=True)
        view["encounters"] = []
        errors["encounters"] = str(e)

    # Lab tests. Samples and result attributes are only filled in when a lab
    # test is fetched on its own (LabTestOrderResourceController.getByUniqueId),
    # so the search gives the uuids and each test is fetched separately.
    view["lab_tests"] = []
    if include_lab_tests:
        try:
            found = get_all_pages(
                req, "commonlab/labtestorder", {"patient": patient_uuid, "v": "custom:(uuid)"}
            )
            for item in found:
                _, lab_test = ru.get(
                    req,
                    f"commonlab/labtestorder/{item['uuid']}",
                    {
                        "v": (
                            "custom:(uuid,labReferenceNumber,labTestType,patientProgram,"
                            "order,labTestSamples,attributes,auditInfo)"
                        )
                    },
                )
                order = lab_test.get("order") or {}
                lab_test["orderDate"] = order.get("dateActivated")
                lab_test["orderNumber"] = order.get("orderNumber")
                lab_test["encounter"] = encounters_by_uuid.get((order.get("encounter") or {}).get("uuid"))
                program_uuid = (lab_test.get("patientProgram") or {}).get("uuid")
                lab_test["patientProgramId"] = program_ids.get(program_uuid, program_uuid)
                lab_test["samples"] = sorted(
                    lab_test.get("labTestSamples") or [],
                    key=lambda s: s.get("collectionDate") or "",
                )
                attributes = []
                for attribute in lab_test.get("attributes") or []:
                    attribute_type = attribute.get("attributeType") or {}
                    datatype = attribute_type.get("datatypeClassname") or ""
                    value = attribute.get("valueReference")
                    if value in (None, ""):
                        text = ""
                    elif datatype.endswith("ConceptDatatype"):
                        # Stored as the answer concept's uuid. If the concept cannot be
                        # named, the uuid itself is shown: in this view a value is never hidden.
                        try:
                            text = cu._concept_name(req, value) or value
                        except Exception as e:
                            logger.warning(f"Could not name lab result concept {value}: {e}")
                            text = value
                    elif datatype.endswith("DateDatatype"):
                        text = u.format_iso_date(value)
                    else:
                        text = value
                    attributes.append(
                        {
                            "group": attribute_type.get("groupName") or "",
                            "sortWeight": attribute_type.get("sortWeight") or 0,
                            "name": attribute_type.get("name") or attribute_type.get("display"),
                            "value": text,
                            "raw": value,
                        }
                    )
                lab_test["result_attributes"] = sorted(
                    attributes, key=lambda a: (a["group"], a["sortWeight"], a["name"] or "")
                )
                view["lab_tests"].append(lab_test)
            view["lab_tests"].sort(key=lambda t: t.get("orderDate") or "", reverse=True)
        except SessionExpired:
            raise
        except Exception as e:
            logger.error(e, exc_info=True)
            errors["lab_tests"] = str(e)
    return view
