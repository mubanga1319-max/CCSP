"""
The triage console is the Django admin, set up for case work:
filters, quick actions, and a link to each case's evidence summary.
"""
from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html

from .campaigns import merge_campaigns
from .models import (
    Campaign, CampaignNumber, Case, CaseNote, CommunityAgent, ForwardedMessage, Message, Subscriber, SuspectNumber,
)
from .phone import display_phone
from .services import notify_status


class CaseNoteInline(admin.TabularInline):
    model = CaseNote
    extra = 1
    fields = ("text", "author", "created")
    readonly_fields = ("author", "created")


class MessageInline(admin.TabularInline):
    model = Message
    extra = 0
    fields = ("created", "direction", "body", "status")
    readonly_fields = fields
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


def _set_status(modeladmin, request, queryset, status, notify):
    count = 0
    for case in queryset:
        case.status = status
        if case.assigned_to_id is None:
            case.assigned_to = request.user
        case.save()
        if notify:
            notify_status(case)
        count += 1
    modeladmin.message_user(request, f"{count} case(s) updated" + (" and victims notified by SMS." if notify else "."))


@admin.register(Case)
class CaseAdmin(admin.ModelAdmin):
    list_display = (
        "reference", "created", "category", "status", "channel", "language",
        "reporter", "suspect_link", "amount_lost", "consent_to_share", "assigned_to",
    )
    list_filter = ("status", "category", "channel", "language", "consent_to_share", "district", "created")
    search_fields = ("reference", "reporter_phone", "suspect__identifier", "description", "transaction_ids")
    readonly_fields = ("reference", "created", "updated", "evidence_link")
    autocomplete_fields = ("suspect", "agent")
    list_select_related = ("suspect", "assigned_to")
    inlines = [CaseNoteInline, MessageInline]
    date_hierarchy = "created"
    fieldsets = (
        (None, {"fields": ("reference", "status", "assigned_to", "evidence_link")}),
        ("What happened", {"fields": ("category", "suspect", "amount_lost", "when", "description", "transaction_ids")}),
        ("Reporter", {"fields": ("reporter_phone", "language", "channel", "agent", "district", "consent_to_share")}),
        ("Record", {"fields": ("created", "updated")}),
    )
    actions = ["mark_in_triage", "mark_needs_callback", "mark_guided_notify", "mark_closed_notify", "mark_rejected", "send_status_sms"]

    @admin.display(description="Reporter")
    def reporter(self, obj):
        return display_phone(obj.reporter_phone)

    @admin.display(description="Suspect", ordering="suspect__identifier")
    def suspect_link(self, obj):
        if not obj.suspect:
            return "-"
        url = reverse("admin:cases_suspectnumber_change", args=[obj.suspect_id])
        return format_html('<a href="{}">{}</a> ({})', url, display_phone(obj.suspect.identifier), obj.suspect.get_status_display())

    @admin.display(description="Evidence summary")
    def evidence_link(self, obj):
        if not obj.pk:
            return "Save the case first."
        url = reverse("evidence_summary", args=[obj.pk])
        return format_html('<a href="{}" target="_blank">Open printable evidence summary</a>', url)

    def save_formset(self, request, form, formset, change):
        instances = formset.save(commit=False)
        for obj in instances:
            if isinstance(obj, CaseNote) and obj.author_id is None:
                obj.author = request.user
            obj.save()
        formset.save_m2m()
        for obj in formset.deleted_objects:
            obj.delete()

    @admin.action(description="Move to triage")
    def mark_in_triage(self, request, queryset):
        _set_status(self, request, queryset, Case.Status.IN_TRIAGE, notify=False)

    @admin.action(description="Needs call-back")
    def mark_needs_callback(self, request, queryset):
        _set_status(self, request, queryset, Case.Status.NEEDS_CALLBACK, notify=True)

    @admin.action(description="Victim guided / evidence sent (SMS victim)")
    def mark_guided_notify(self, request, queryset):
        _set_status(self, request, queryset, Case.Status.GUIDED, notify=True)

    @admin.action(description="Close case (SMS victim)")
    def mark_closed_notify(self, request, queryset):
        _set_status(self, request, queryset, Case.Status.CLOSED, notify=True)

    @admin.action(description="Reject as false or duplicate (no SMS)")
    def mark_rejected(self, request, queryset):
        _set_status(self, request, queryset, Case.Status.REJECTED, notify=False)

    @admin.action(description="Re-send status SMS")
    def send_status_sms(self, request, queryset):
        for case in queryset:
            notify_status(case)
        self.message_user(request, f"Status SMS sent for {queryset.count()} case(s).")


@admin.register(SuspectNumber)
class SuspectNumberAdmin(admin.ModelAdmin):
    list_display = ("identifier", "local_format", "status", "status_locked", "reporters", "check_count", "last_reported")
    list_filter = ("status", "status_locked")
    search_fields = ("identifier", "notes")
    readonly_fields = ("first_reported", "last_reported", "check_count", "reporters")
    actions = ["confirm", "mark_disputed", "clear", "unlock"]

    @admin.display(description="Local format")
    def local_format(self, obj):
        return display_phone(obj.identifier)

    @admin.display(description="Independent reporters")
    def reporters(self, obj):
        return obj.independent_reporters

    def _lock(self, request, queryset, status, label):
        queryset.update(status=status, status_locked=True)
        self.message_user(request, f"{queryset.count()} number(s) {label}. Automatic updates are off for them.")

    @admin.action(description="Confirm as scam (staff decision)")
    def confirm(self, request, queryset):
        self._lock(request, queryset, SuspectNumber.Status.CONFIRMED, "confirmed")

    @admin.action(description="Mark as disputed (owner appeal)")
    def mark_disputed(self, request, queryset):
        self._lock(request, queryset, SuspectNumber.Status.DISPUTED, "marked disputed")

    @admin.action(description="Clear (wrongly reported)")
    def clear(self, request, queryset):
        self._lock(request, queryset, SuspectNumber.Status.CLEARED, "cleared")

    @admin.action(description="Return to automatic status")
    def unlock(self, request, queryset):
        for s in queryset:
            s.status_locked = False
            s.save(update_fields=["status_locked"])
            s.recompute_status()
        self.message_user(request, "Status recalculated from reports.")


@admin.register(CommunityAgent)
class CommunityAgentAdmin(admin.ModelAdmin):
    list_display = ("name", "phone", "organisation", "district", "active", "trained_on", "case_count")
    list_filter = ("active", "district")
    search_fields = ("name", "phone", "organisation")

    @admin.display(description="Cases filed")
    def case_count(self, obj):
        return obj.cases.count()


@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
    list_display = ("created", "direction", "phone", "short_body", "status", "case")
    list_filter = ("direction", "status")
    search_fields = ("phone", "body")
    readonly_fields = [f.name for f in Message._meta.fields]

    @admin.display(description="Message")
    def short_body(self, obj):
        return obj.body[:80]

    def has_add_permission(self, request):
        return False


@admin.register(Subscriber)
class SubscriberAdmin(admin.ModelAdmin):
    list_display = ("phone", "language", "first_seen", "last_seen")
    list_filter = ("language",)
    search_fields = ("phone",)


class CampaignNumberInline(admin.TabularInline):
    model = CampaignNumber
    extra = 0
    fields = ("identifier", "local_format", "times_seen", "excluded")
    readonly_fields = ("identifier", "local_format", "times_seen")
    can_delete = False

    @admin.display(description="Local format")
    def local_format(self, obj):
        return display_phone(obj.identifier)

    def has_add_permission(self, request, obj=None):
        return False


class ForwardedMessageInline(admin.TabularInline):
    model = ForwardedMessage
    extra = 0
    fields = ("created", "text", "similarity", "links")
    readonly_fields = fields
    can_delete = False
    ordering = ("-created",)

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Campaign)
class CampaignAdmin(admin.ModelAdmin):
    list_display = ("name", "status", "ai_suspected", "message_count", "number_count", "first_seen", "last_seen")
    list_filter = ("status", "ai_suspected")
    search_fields = ("name", "example_text", "notes", "numbers__identifier")
    readonly_fields = ("example_text", "message_count", "first_seen", "last_seen")
    fields = (
        "name", "status", "ai_suspected", "public_summary", "notes",
        "example_text", "message_count", "first_seen", "last_seen",
    )
    inlines = [CampaignNumberInline, ForwardedMessageInline]
    actions = ["confirm_scam", "mark_harmless", "mark_ai_suspected", "merge_selected"]

    @admin.display(description="Numbers used")
    def number_count(self, obj):
        return obj.numbers.count()

    @admin.action(description="Confirm as scam campaign (numbers in it will warn on checks)")
    def confirm_scam(self, request, queryset):
        n = queryset.update(status=Campaign.Status.CONFIRMED)
        self.message_user(request, f"{n} campaign(s) confirmed. Every number in them now returns a warning.")

    @admin.action(description="Mark as not a scam")
    def mark_harmless(self, request, queryset):
        n = queryset.update(status=Campaign.Status.HARMLESS)
        self.message_user(request, f"{n} campaign(s) marked not a scam.")

    @admin.action(description="Flag as AI suspected")
    def mark_ai_suspected(self, request, queryset):
        n = queryset.update(ai_suspected=True)
        self.message_user(request, f"{n} campaign(s) flagged as AI suspected.")

    @admin.action(description="Merge selected into the oldest one (same scam)")
    def merge_selected(self, request, queryset):
        items = list(queryset.order_by("first_seen"))
        if len(items) < 2:
            self.message_user(request, "Select at least two campaigns to merge.")
            return
        target = merge_campaigns(items[0], items[1:])
        self.message_user(request, f"Merged {len(items) - 1} campaign(s) into '{target.name}'.")


@admin.register(ForwardedMessage)
class ForwardedMessageAdmin(admin.ModelAdmin):
    list_display = ("created", "short_text", "campaign", "similarity", "numbers")
    list_filter = ("campaign__status",)
    search_fields = ("text",)
    readonly_fields = ("phone", "text", "campaign", "similarity", "numbers", "links", "created")

    @admin.display(description="Message")
    def short_text(self, obj):
        return obj.text[:90]

    def has_add_permission(self, request):
        return False
