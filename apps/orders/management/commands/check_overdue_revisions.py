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
            # 2. Find when it was put into 'revision_requested' status
            latest_history = OrderStatusHistory.objects.filter(
                order=order, 
                new_status=OrderStatus.REVISION_REQUESTED
            ).order_by('-created_at').first()
            
            if latest_history and latest_history.created_at < threshold:
                with transaction.atomic():
                    old_writer = order.writer
                    
                    if old_writer:
                        # Increment penalty for the writer
                        old_writer.delayed_submissions_count += 1
                        old_writer.save(update_fields=['delayed_submissions_count'])
                        
                        # Cancel their assignment
                        WriterAssignment.objects.filter(
                            order=order, 
                            writer=old_writer, 
                            status=AssignmentStatus.ACCEPTED
                        ).update(status=AssignmentStatus.CANCELLED)
                    
                    # Log the status change
                    OrderStatusHistory.objects.create(
                        order=order,
                        old_status=OrderStatus.REVISION_REQUESTED,
                        new_status=OrderStatus.ORDER_PLACED,
                        changed_by_role='system',
                        note='Automatically pulled from writer due to 24-hour revision SLA breach.'
                    )
                    
                    # 3. Pull the order back to the unassigned pool
                    order.writer = None
                    order.status = OrderStatus.ORDER_PLACED
                    order.save(update_fields=['writer', 'status'])
                    
                    reassigned_count += 1
                    self.stdout.write(f"Order {order.id} pulled from {old_writer.full_name if old_writer else 'Unknown'} and set back to ORDER_PLACED.")
        
        self.stdout.write(f"Finished. Reassigned {reassigned_count} overdue orders.")
