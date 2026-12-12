"""Load demo data for training and pitching. Never run this on production."""
from django.core.management.base import BaseCommand

from cases.models import Case, Channel, CommunityAgent
from cases.services import create_case


class Command(BaseCommand):
    help = "Create demo community agents and scam reports."

    def handle(self, *args, **options):
        agent, _ = CommunityAgent.objects.get_or_create(
            phone="260971000099",
            defaults={"name": "Demo Agent", "organisation": "Demo Church Group", "district": "Chongwe"},
        )
        # Three different people report the same number -> confirmed scam.
        for i, phone in enumerate(["0971000101", "0961000102", "0771000103"]):
            create_case(
                reporter_phone=phone,
                category=Case.Category.MOBILE_MONEY,
                suspect_raw="0965550001",
                amount=["350", "1200", None][i],
                when=Case.When.THIS_WEEK,
                consent=True,
                send_confirmation=False,
            )
        # One report -> suspicious only.
        create_case(
            reporter_phone="0951000104",
            category=Case.Category.FAKE_CALL_SMS,
            suspect_raw="0975550002",
            when=Case.When.TODAY,
            send_confirmation=False,
        )
        # A threat case filed by a community agent -> needs call-back.
        create_case(
            reporter_phone="0761000105",
            category=Case.Category.THREAT,
            agent=agent,
            channel=Channel.AGENT,
            district=agent.district,
            consent=True,
            send_confirmation=False,
        )
        # A "family voice" call report (possible voice clone).
        create_case(
            reporter_phone="0951000106",
            category=Case.Category.VOICE_IMPERSONATION,
            suspect_raw="0955550003",
            amount="2000",
            when=Case.When.TODAY,
            consent=True,
            send_confirmation=False,
        )
        # Forwarded scam SMS: two versions of one promotion scam and one other.
        from cases.campaigns import record_forwarded_message
        from cases.models import Campaign

        record_forwarded_message("260971000201", "Dear Mary, you have won K5,000 in the airtime promotion. To claim send K150 fee to 0965550010 now. Offer ends today.")
        record_forwarded_message("260971000202", "Dear Peter, you have won K8,000 in the airtime promotion. To claim send K200 fee to 0975550011 now. Offer ends today.")
        record_forwarded_message("260971000203", "Hello Grace, you have won K3,500 in the airtime promotion. To claim send K100 fee to 0775550012 now. Offer ends today.")
        record_forwarded_message("260971000204", "Your electricity account will be disconnected tonight. Pay arrears at www.power-pay.xyz to avoid disconnection.")
        promo = Campaign.objects.order_by("first_seen").first()
        promo.name, promo.status, promo.ai_suspected = "Fake airtime promotion prize", Campaign.Status.CONFIRMED, True
        promo.public_summary = (
            "An SMS says you have won money in an airtime promotion and asks you to send a small "
            "fee to claim it. There is no prize. Don't send the fee."
        )
        promo.save()

        self.stdout.write(self.style.SUCCESS(
            "Demo data loaded. Try checking 0965550001 (confirmed) and 0975550002 (suspicious) in the simulator. "
            "Demo agent phone: 0971000099. Check 0775550012 to see a campaign warning."
        ))
