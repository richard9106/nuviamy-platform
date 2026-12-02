from django.core.management.base import BaseCommand
from django.utils import timezone
from apps.practice_ai.models import ActionPlan


class Command(BaseCommand):
    help = "Clear expired local AI selections without deleting the action ledger."

    def handle(self, *args, **options):
        query = ActionPlan.objects.filter(expires_at__lte=timezone.now()).exclude(
            local_payload=""
        )
        count = query.update(local_payload="")
        ActionPlan.objects.filter(
            expires_at__lte=timezone.now(), status__in=["ready", "generating"]
        ).update(status="failed")
        self.stdout.write(f"Cleared {count} expired local selections.")
