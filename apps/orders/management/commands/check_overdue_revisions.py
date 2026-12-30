from django.core.management.base import BaseCommand
from django.utils import timezone
from datetime import timedelta
from apps.orders.models import Order, OrderStatus, OrderStatusHistory
from apps.writers.models import WriterAssignment, AssignmentStatus
from django.db import transaction
import logging

logger = logging.getLogger(__name__)

class Command(BaseCommand):
    help = 'Checks for overdue revisions and reassigns them back to the unassigned pool.'

    def handle(self, *args, **kwargs):
        self.stdout.write("Starting check for overdue revisions...")
        
        # 1. Find all orders currently waiting for a revision
        orders = Order.objects.filter(status=OrderStatus.REVISION_REQUESTED)
        
        now = timezone.now()
        threshold = now - timedelta(hours=24)
        
        reassigned_count = 0
        
        for order in orders:
            active_assignment = WriterAssignment.objects.filter(
                order=order,
                writer=order.writer,
                status=AssignmentStatus.ACCEPTED,
            ).first() if order.writer else None

            is_overdue = False
            if active_assignment and active_assignment.submission_due_at:
                is_overdue = active_assignment.submission_due_at < now
            else:
                latest_history = OrderStatusHistory.objects.filter(
                    order=order,
                    new_status=OrderStatus.REVISION_REQUESTED,
                ).order_by('-created_at').first()
                is_overdue = bool(latest_history and latest_history.created_at < threshold)

            if is_overdue:
                with transaction.atomic():
                    locked_order = Order.objects.select_for_update().get(pk=order.pk)
                    if locked_order.status != OrderStatus.REVISION_REQUESTED:
                        continue

                    old_writer = locked_order.writer
                    if old_writer:
                        from django.db.models import F
                        from apps.accounts.models import Writer
                        Writer.objects.filter(pk=old_writer.pk).update(
                            delayed_submissions_count=F('delayed_submissions_count') + 1
                        )
                        WriterAssignment.objects.filter(
                            order=locked_order,
                            writer=old_writer,
                            status=AssignmentStatus.ACCEPTED,
                        ).update(status=AssignmentStatus.CANCELLED)

                    OrderStatusHistory.objects.create(
                        order=locked_order,
                        old_status=OrderStatus.REVISION_REQUESTED,
                        new_status=OrderStatus.ORDER_PLACED,
                        changed_by_role='system',
                        note='Automatically pulled from writer due to 24-hour revision SLA breach.',
                    )

                    locked_order.writer = None
                    locked_order.status = OrderStatus.ORDER_PLACED
                    locked_order.save(update_fields=['writer', 'status'])

                    from apps.writers.services import _notify_active_admins
                    _notify_active_admins(
                        ntype='revision',
                        title='Overdue Revision Unassigned',
                        message=f'Order {locked_order.id} was automatically returned to the unassigned pool after a 24h revision SLA breach.',
                        order_id=locked_order.id,
                    )

                    reassigned_count += 1
                    self.stdout.write(f"Order {locked_order.id} pulled from {old_writer.full_name if old_writer else 'Unknown'} and set back to ORDER_PLACED.")
        
        self.stdout.write(f"Finished. Reassigned {reassigned_count} overdue orders.")
