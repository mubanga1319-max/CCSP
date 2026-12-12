from django.conf import settings
from django.contrib import admin
from django.urls import path

from cases import views, web

admin.site.site_header = "Community Cyber Safety Platform"
admin.site.site_title = "CCSP triage console"
admin.site.index_title = "Triage console"

urlpatterns = [
    # Public website
    path("", web.home, name="public_home"),
    path("check/", web.check, name="public_check"),
    path("report/", web.report, name="public_report"),
    path("report/sent/", web.report_done, name="public_report_done"),
    path("message/", web.message, name="public_message"),
    path("case/", web.status, name="public_status"),
    path("stay-safe/", web.safety, name="public_safety"),
    path("privacy/", web.privacy, name="public_privacy"),
    # Gateway callbacks (point your USSD/SMS provider here)
    path("gateway/ussd/", views.ussd_callback, name="ussd_callback"),
    path("gateway/sms/", views.sms_callback, name="sms_callback"),
    # Staff console (restrict these paths to your LAN/VPN in Nginx)
    path(settings.CCSP["ADMIN_PATH"], admin.site.urls),
    path("console/", views.dashboard, name="dashboard"),
    path("console/cases/<int:pk>/evidence/", views.evidence_summary, name="evidence_summary"),
    # Simulator (staff only when DEBUG is off)
    path("simulator/", views.simulator, name="simulator"),
    path("simulator/ussd/", views.simulator_ussd, name="simulator_ussd"),
    path("simulator/sms/", views.simulator_sms, name="simulator_sms"),
    path("simulator/inbox/", views.simulator_inbox, name="simulator_inbox"),
]
