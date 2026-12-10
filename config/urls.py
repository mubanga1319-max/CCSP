from django.contrib import admin
from django.urls import path
from django.views.generic import RedirectView

from cases import views

admin.site.site_header = "Community Cyber Safety Platform"
admin.site.site_title = "CCSP triage console"
admin.site.index_title = "Triage console"

urlpatterns = [
    path("", RedirectView.as_view(url="/console/", permanent=False)),
    path("admin/", admin.site.urls),
    # Gateway callbacks (point your USSD/SMS provider here)
    path("gateway/ussd/", views.ussd_callback, name="ussd_callback"),
    path("gateway/sms/", views.sms_callback, name="sms_callback"),
    # Console
    path("console/", views.dashboard, name="dashboard"),
    path("console/cases/<int:pk>/evidence/", views.evidence_summary, name="evidence_summary"),
    # Simulator
    path("simulator/", views.simulator, name="simulator"),
    path("simulator/ussd/", views.simulator_ussd, name="simulator_ussd"),
    path("simulator/sms/", views.simulator_sms, name="simulator_sms"),
    path("simulator/inbox/", views.simulator_inbox, name="simulator_inbox"),
]
