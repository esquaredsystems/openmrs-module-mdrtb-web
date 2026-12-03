from django.urls import path
from django.templatetags.static import static
from django.views.generic.base import RedirectView
from . import views
from resources.enums.constants import Constants

urlpatterns = [
    path(
        "favicon.ico",
        RedirectView.as_view(url=static("app/imgs/cropped-logo.png"), permanent=True,), name="favicon",
    ),
    path("login", views.render_login, name="login"),
    path("", views.render_search_patients_view, name="searchPatientsView"),
    path("locations", views.get_locations, name="locations"),
    path("concepts", views.get_concepts, name="concepts"),
    path("concepts/<str:uuid>", views.get_concepts, name="conceptsbyuuid"),
    path("changelocale/<str:locale>", views.change_locale, name="changelocale"),
    path("search", views.search_patients_query, name="search"),
    path(
        "tbdashboard/patient/<str:uuid>",
        views.render_patient_dashboard,
        name="dashboard",
    ),
    path(
        "<str:mdrtb>/dashboard/patient/<str:uuid>",
        views.render_patient_dashboard,
        name="mdrdashboard",
    ),
    path("report", views.index, name="report"),
    path("enrollpatient", views.render_enroll_patient, name="enrollPatient"),
    path(
        "editpatient/<str:uuid>",
        views.render_edit_patient,
        name="editpatient",
    ),
    path(
        "patient/<str:uuid>/dotsprogramenroll",
        views.render_enroll_in_dots_program,
        name="dotsprogramenroll",
    ),
    path(
        "patient/<str:uuid>/mdrtbprogramenrollment",
        views.render_enroll_patient_in_mdrtb,
        name="mdrtbprogramenroll",
    ),
    path(
        "patient/<str:uuid>/editdotsprogram/<str:programid>",
        views.render_edit_dots_program,
        name="editdotsprogram",
    ),
    path(
        "patient/<str:uuid>/editmdrtbprogram/<str:programid>",
        views.render_edit_mdrtb_program,
        name="editmdrtbprogram",
    ),
    path(
        "patient/<str:uuid>/enrolledprograms",
        views.render_enrolled_programs,
        name="enrolledprograms",
    ),
    path(
        "patient/<str:patientuuid>/transferout",
        views.render_transferout_form,
        name="transferout",
    ),
    path(
        "patient/<str:patientuuid>/transferout/<str:formid>",
        views.render_edit_transferout_form,
        name="edittransferout",
    ),
    path(
        "transferout/<str:formid>",
        views.render_delete_transferout_form,
        name="deletetransferout",
    ),
    path(
        "patient/<str:patientid>/drugresistense",
        views.render_drug_resistence_form,
        name="drugresistanse",
    ),
    path(
        "patient/<str:patientid>/drugresistense/<str:formid>",
        views.render_edit_drug_resistence_form,
        name="editdrugresistanse",
    ),
    path(
        "drugresistense/<str:formid>",
        views.render_delete_drug_resistence_form,
        name="deletedrugresistanse",
    ),
    path(
        "patient/<str:uuid>/endoftreatment",
        views.render_end_of_treatment_form,
        name="endoftreatment",
    ),
    path(
        "patient/<str:uuid>/endoftreatment/<str:formid>",
        views.render_edit_end_of_treatment_form,
        name="editendoftreatment",
    ),
    path(
        "endoftreatment/<str:formid>",
        views.render_delete_end_of_treatment_form,
        name="deleteendoftreatment",
    ),
    path("profile", views.render_user_profile, name="profile"),
    path("patient/<str:uuid>/tb03", views.render_tb03_form, name="tb03"),
    path(
        "patient/<str:uuid>/tb03/<str:formid>",
        views.render_edit_tb03_form,
        name="edittb03",
    ),
    path("tb03/<str:formid>", views.render_delete_tb03_form, name="deletetb03"),
    path("patient/<str:uuid>/form89", views.render_form_89, name="form89"),
    path(
        "patient/<str:uuid>/form89/<str:formid>",
        views.render_edit_form_89,
        name="editform89",
    ),
    path("form89/<str:formid>", views.render_delete_form_89, name="deleteform89"),
    path("patient/<str:patientid>/regimen", views.render_regimen_form, name="regimen"),
    path(
        "patient/<str:patientid>/regimen/<str:formid>",
        views.render_edit_regimen_form,
        name="editregimen",
    ),
    path(
        "regimen/<str:formid>", views.render_delete_regimen_form, name="deleteregimen"
    ),
    path(
        "patient/<str:patientid>/adverseevents",
        views.render_adverse_events_form,
        name="adverseevents",
    ),
    path(
        "adverseevents/<str:formid>",
        views.render_delete_adverse_events_form,
        name="deleteadverseevents",
    ),
    path(
        "patient/<str:patientid>/adverseevents/<str:formid>",
        views.render_edit_adverse_events_form,
        name="editadverseevents",
    ),
    path("patient/<str:uuid>/tb03u", views.render_tb03u_form, name="tb03u"),
    path(
        "patient/<str:uuid>/tb03u/<str:formid>",
        views.render_edit_tb03u_form,
        name="edittb03u",
    ),
    path("tb03u/<str:formid>", views.render_delete_tb03u_form, name="deletetb03u"),
    # Reporting Urls
    path("reportform/<str:target>", views.render_report_form, name="reportform"),
    path("patientlist", views.render_patient_list, name="patientlist"),
    path("patientview", views.render_patient_view, name="patientView"),
    path(
        "patientview/preferredidentifier",
        views.render_set_preferred_identifier,
        name="setPreferredIdentifier",
    ),
    path(
        "tb03singleresults", views.render_tb03_single_report, name="tb03singleResults"
    ),
    path(
        "tb03usingleresults",
        views.render_tb03u_single_report,
        name="tb03usingleResults",
    ),
    path(
        "missingtb03results",
        views.render_missing_tb03_report,
        name="missingtb03results",
    ),
    path(
        "missingtb03uresults",
        views.render_missing_tb03u_report,
        name="missingtb03uresults",
    ),
    path("form8results", views.render_form8_report, name="form8Results"),
    path(
        "eotresults",
        views.render_end_of_treatment_report,
        {"report_type": Constants.EOT_REPORT_DOTS.value},
        name="eotresults",
    ),
    path(
        "eoturesults",
        views.render_end_of_treatment_report,
        {"report_type": Constants.EOT_REPORT_MDR.value},
        name="eoturesults",
    ),
    path("tb07results", views.render_tb07_report, name="tb07results"),
    path("form89results", views.render_form89_report, name="form89results"),
    path("tb08results", views.render_tb08_report, name="tb08results"),
    path("tb08uresults", views.render_tb08u_report, name="tb08uresults"),
    path("tb07uresults", views.render_tb07u_report, name="tb07uresults"),
    path("dotsdqresults", views.render_dotsdq_report, name="dotsdqresults"),
    path("mdrdqresults", views.render_mdrdq_report, name="mdrdqresults"),
    path(
        "adverseeventsregister",
        views.render_adverse_events_register_report,
        name="adverseeventsregister",
    ),
    path(
        "quarterlyae",
        views.render_quaterly_summary_ae_report,
        name="quarterlyae",
    ),
    path("<str:type>/closedreports", views.render_closed_reports, name="closedreports"),
    path(
        "viewclosedreport/<str:uuid>",
        views.render_single_closed_report,
        name="viewclosedreport",
    ),
    path("saveclosedreport", views.save_closed_report, name="saveclosedreport"),
    # CommonLab Urls
    path(
        "commonlab/managetesttypes",
        views.render_manage_test_types,
        name="managetesttypes",
    ),
    path(
        "commonlab/fetchattributes",
        views.fetch_attributes,
        name="fetchattributes",
    ),
    path("commonlab/addtesttypes", views.render_add_test_type, name="addtesttype"),
    path(
        "commonlab/edittesttype/<str:uuid>",
        views.render_edit_test_type,
        name="edittesttype",
    ),
    path(
        "commonlab/patient/<str:uuid>/addlabtest",
        views.render_add_lab_test,
        name="addlabtest",
    ),
    path(
        "commonlab/patient/<str:patientid>/laborder/<str:orderid>/editlabtest",
        views.render_edit_lab_test,
        name="editlabtest",
    ),
    path(
        "commonlab/patient/<str:patientid>/laborder/<str:orderid>/dellabtest",
        views.render_delete_lab_test,
        name="dellabtest",
    ),
    path(
        "commonlab/labtest/<str:uuid>/manageattributes",
        views.render_manage_attributes,
        name="manageattr",
    ),
    path(
        "commonlab/labtest/<str:uuid>/addattributes",
        views.render_addattributes,
        name="addattr",
    ),
    path(
        "commonlab/labtest/<str:testid>/editattributes/<str:attrid>",
        views.render_edit_attribute,
        name="editattr",
    ),
    path(
        "commonlab/labtest/<str:uuid>/reorderattributes",
        views.reorder_attributes,
        name="reorderattr",
    ),
    path(
        "commonlab/patient/<str:uuid>/managetestorders",
        views.render_managetestorders,
        name="managetestorders",
    ),
    path(
        "commonlab/order/<str:orderid>",
        views.render_lab_order,
        name="laborder",
    ),
    path(
        "commonlab/order/<str:orderid>/managesamples",
        views.render_managetestsamples,
        name="managetestsamples",
    ),
    path(
        "commonlab/order/<str:orderid>/addsample",
        views.render_add_test_sample,
        name="addtestsample",
    ),
    path(
        "commonlab/order/<str:orderid>/sample/<str:sampleid>/editsample",
        views.render_edit_test_sample,
        name="edittestsample",
    ),
    path(
        "commonlab/order/<str:orderid>/sample/<str:sampleid>/deletesample",
        views.render_delete_sample,
        name="deletesample",
    ),
    path(
        "commonlab/retiretesttype/<str:uuid>",
        views.render_retire_test_type,
        name="retiretesttype",
    ),
    path(
        "commonlab/order/<str:orderid>/sample/<str:sampleid>/changesamplestatus",
        views.render_change_sample_status,
        name="changesamplestatus",
    ),
    path(
        "commonlab/order/<str:orderid>/submittolab",
        views.submit_order_to_lab,
        name="submittolab",
    ),
    path(
        "commonlab/order/<str:orderid>/addtestresults",
        views.render_add_test_results,
        name="addtestresults",
    ),
    path(
        "commonlab/order/<str:orderid>/gettestsamples",
        views.check_if_sample_exists,
        name="gettestsamples",
    ),
    path("commonlab/order/<str:orderid>/gettestsamples", views.check_if_sample_exists, name="gettestsamples",),
    # Administration stub pages (menu items disabled in nav.html for now).
    # NOTE: do not use an "admin/" prefix — settings/urls.py routes it to Django admin.
    path("administration/locations", views.render_manage_locations, name="manageLocations"),
    path("administration/locations/new", views.render_create_location, name="createLocation"),
    path("administration/locations/<str:uuid>", views.render_edit_location, name="editLocation"),
    path("administration/locations/<str:uuid>/retire", views.render_retire_location, name="retireLocation"),
    path("administration/locations/<str:uuid>/unretire", views.render_unretire_location, name="unretireLocation"),
    # "new" must precede "<uuid>" so it is not swallowed as a uuid.
    path("administration/users", views.render_manage_users, name="manageUsers"),
    path("administration/users/new", views.render_create_user, name="createUser"),
    path("administration/users/<str:uuid>", views.render_edit_user, name="editUser"),
    path("administration/users/<str:uuid>/password", views.render_change_password, name="changeUserPassword"),
    path("administration/users/<str:uuid>/disable", views.render_disable_user, name="disableUser"),
    path("administration/users/<str:uuid>/enable", views.render_enable_user, name="enableUser"),
    path("administration/translations", views.render_manage_translations, name="manageTranslations"),
    path("administration/translations/save", views.save_translation, name="saveTranslation"),
    path("administration/translations/delete", views.delete_translation, name="deleteTranslation"),
    path("administration/concepts", views.render_manage_concepts, name="manageConcepts"),
    path("administration/concepts/search", views.search_concepts_json, name="searchConceptsJson"),
    path("administration/concepts/<str:uuid>", views.render_edit_concept, name="editConcept"),
    path("administration/defaults", views.render_set_defaults, name="setDefaults"),
    path("logout", views.render_logout, name="logout"),
]

from django.conf import settings
if settings.DEBUG:
    urlpatterns += [
        path("test/slow", views.slow_response, name="slowresponse"),
    ]
