from django.db import models
from django.conf import settings
from django.utils import timezone
import uuid
import hashlib
import json


class Donor(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True)
    name = models.CharField(max_length=200)
    email = models.EmailField(unique=True)
    phone = models.CharField(max_length=20, blank=True)
    address = models.TextField(blank=True)
    organization = models.CharField(max_length=200, blank=True)
    pan_number = models.CharField(max_length=20, blank=True, help_text="PAN/Tax ID for receipts")
    is_anonymous = models.BooleanField(default=False)
    total_donated = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    
    def __str__(self):
        if self.is_anonymous:
            return "Anonymous Donor"
        return self.name
    
    def update_total(self):
        from django.db.models import Sum
        total = self.donation_set.filter(payment_status='completed').aggregate(Sum('amount'))['amount__sum'] or 0
        self.total_donated = total
        self.save(update_fields=['total_donated'])


class Project(models.Model):
    STATUS_CHOICES = [
        ('planning', 'Planning'),
        ('active', 'Active'),
        ('completed', 'Completed'),
        ('suspended', 'Suspended'),
    ]
    
    name = models.CharField(max_length=200)
    description = models.TextField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='planning')
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    estimated_budget = models.DecimalField(max_digits=15, decimal_places=2)
    allocated_budget = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    spent_amount = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    location = models.CharField(max_length=200, blank=True)
    manager = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='managed_projects')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='created_projects')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    def __str__(self):
        return self.name
    
    @property
    def remaining_budget(self):
        return self.allocated_budget - self.spent_amount
    
    @property
    def utilization_percentage(self):
        if self.allocated_budget > 0:
            return round((self.spent_amount / self.allocated_budget) * 100, 2)
        return 0
    
    @property
    def budget_alert(self):
        pct = self.utilization_percentage
        if pct >= 100:
            return 'danger'
        elif pct >= 80:
            return 'warning'
        return 'success'
    
    def update_spent(self):
        from django.db.models import Sum
        total = self.expense_set.filter(status='approved').aggregate(Sum('amount'))['amount__sum'] or 0
        self.spent_amount = total
        self.save(update_fields=['spent_amount'])


class Donation(models.Model):
    CATEGORY_CHOICES = [
        ('general', 'General Fund'),
        ('project_specific', 'Project Specific'),
        ('emergency', 'Emergency Fund'),
    ]
    
    PAYMENT_METHOD_CHOICES = [
        ('online', 'Online Payment'),
        ('bank_transfer', 'Bank Transfer'),
        ('cheque', 'Cheque'),
        ('cash', 'Cash'),
        ('upi', 'UPI'),
    ]
    
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('completed', 'Completed'),
        ('failed', 'Failed'),
        ('refunded', 'Refunded'),
    ]
    
    transaction_id = models.CharField(max_length=100, unique=True, editable=False)
    donor = models.ForeignKey(Donor, on_delete=models.CASCADE)
    project = models.ForeignKey(Project, on_delete=models.SET_NULL, null=True, blank=True)
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES, default='general')
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    payment_method = models.CharField(max_length=20, choices=PAYMENT_METHOD_CHOICES, default='online')
    payment_status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    payment_date = models.DateTimeField(default=timezone.now)
    notes = models.TextField(blank=True)
    is_anonymous = models.BooleanField(default=False)
    is_tax_exempt = models.BooleanField(default=True)
    hash_chain = models.CharField(max_length=64, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='recorded_donations')
    
    class Meta:
        ordering = ['-created_at']
    
    def __str__(self):
        return f"Donation {self.transaction_id} - ₹{self.amount}"
    
    def save(self, *args, **kwargs):
        if not self.transaction_id:
            self.transaction_id = f"NGO-{timezone.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:8].upper()}"
        
        # Generate blockchain-style hash
        prev_hash = Donation.objects.order_by('-id').first()
        prev_hash_val = prev_hash.hash_chain if prev_hash else '0' * 64
        data = f"{self.transaction_id}{self.amount}{self.donor_id}{prev_hash_val}"
        self.hash_chain = hashlib.sha256(data.encode()).hexdigest()
        
        super().save(*args, **kwargs)
        
        # Update totals
        if self.payment_status == 'completed':
            self.donor.update_total()
            self._update_available_balance()
    
    def _update_available_balance(self):
        AvailableBalance.update_balance()


class AvailableBalance(models.Model):
    """Singleton model to track total available balance"""
    total_received = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    total_allocated = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    total_spent = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    last_updated = models.DateTimeField(auto_now=True)
    
    class Meta:
        verbose_name = "Available Balance"
    
    @classmethod
    def get_balance(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj
    
    @classmethod
    def update_balance(cls):
        from django.db.models import Sum
        obj = cls.get_balance()
        obj.total_received = Donation.objects.filter(payment_status='completed').aggregate(Sum('amount'))['amount__sum'] or 0
        obj.total_allocated = FundAllocation.objects.filter(status='approved').aggregate(Sum('amount'))['amount__sum'] or 0
        obj.total_spent = Expense.objects.filter(status='approved').aggregate(Sum('amount'))['amount__sum'] or 0
        obj.save()
        return obj
    
    @property
    def available(self):
        return self.total_received - self.total_allocated
    
    @property
    def unspent_allocated(self):
        return self.total_allocated - self.total_spent


class PaymentTransaction(models.Model):
    donation = models.OneToOneField(Donation, on_delete=models.CASCADE)
    gateway_transaction_id = models.CharField(max_length=200, blank=True)
    gateway_order_id = models.CharField(max_length=200, unique=True, null=True, blank=True)
    gateway_name = models.CharField(max_length=100, blank=True)
    gateway_response = models.JSONField(default=dict)
    processed_at = models.DateTimeField(null=True, blank=True)
    
    def __str__(self):
        return f"Transaction for {self.donation.transaction_id}"


class Receipt(models.Model):
    donation = models.OneToOneField(Donation, on_delete=models.CASCADE)
    receipt_number = models.CharField(max_length=50, unique=True, editable=False)
    generated_at = models.DateTimeField(auto_now_add=True)
    pdf_file = models.FileField(upload_to='receipts/', blank=True, null=True)
    
    def save(self, *args, **kwargs):
        if not self.receipt_number:
            self.receipt_number = f"RCP-{timezone.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
        super().save(*args, **kwargs)
    
    def __str__(self):
        return self.receipt_number


class FundAllocation(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending Approval'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
        ('pending_second', 'Pending Second Approval'),
    ]
    
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='allocations')
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    allocation_date = models.DateField(default=timezone.now)
    purpose = models.TextField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='requested_allocations')
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='approved_allocations')
    second_approver = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='second_approved_allocations')
    approval_date = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(blank=True)
    notes = models.TextField(blank=True)
    requires_second_approval = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    
    LARGE_ALLOCATION_THRESHOLD = 100000  # Amounts above this need second approval
    
    class Meta:
        ordering = ['-created_at']
    
    def __str__(self):
        return f"Allocation for {self.project.name} - ₹{self.amount}"
    
    def save(self, *args, **kwargs):
        if self.amount >= self.LARGE_ALLOCATION_THRESHOLD:
            self.requires_second_approval = True
        
        is_new = self.pk is None
        super().save(*args, **kwargs)
        
        if not is_new and self.status == 'approved':
            self.project.allocated_budget = FundAllocation.objects.filter(
                project=self.project, status='approved'
            ).aggregate(models.Sum('amount'))['amount__sum'] or 0
            self.project.save(update_fields=['allocated_budget'])
            AvailableBalance.update_balance()


class AllocationApproval(models.Model):
    allocation = models.ForeignKey(FundAllocation, on_delete=models.CASCADE, related_name='approvals')
    approver = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    action = models.CharField(max_length=20, choices=[('approved', 'Approved'), ('rejected', 'Rejected')])
    comments = models.TextField(blank=True)
    timestamp = models.DateTimeField(auto_now_add=True)
    level = models.IntegerField(default=1)
    
    def __str__(self):
        return f"{self.action} by {self.approver} for {self.allocation}"


class Expense(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
    ]
    
    CATEGORY_CHOICES = [
        ('materials', 'Materials & Supplies'),
        ('staff', 'Staff & Labor'),
        ('travel', 'Travel & Transport'),
        ('equipment', 'Equipment'),
        ('services', 'Professional Services'),
        ('admin', 'Administrative'),
        ('other', 'Other'),
    ]
    
    project = models.ForeignKey(Project, on_delete=models.CASCADE)
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES, default='other')
    expense_date = models.DateField(default=timezone.now)
    receipt_file = models.FileField(upload_to='expense_receipts/', blank=True, null=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='submitted_expenses')
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='approved_expenses')
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['-created_at']
    
    def __str__(self):
        return f"{self.title} - ₹{self.amount}"
    
    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        self.project.update_spent()
        AvailableBalance.update_balance()


class AuditLog(models.Model):
    ACTION_CHOICES = [
        ('donation_created', 'Donation Created'),
        ('donation_updated', 'Donation Updated'),
        ('allocation_created', 'Allocation Created'),
        ('allocation_approved', 'Allocation Approved'),
        ('allocation_rejected', 'Allocation Rejected'),
        ('expense_added', 'Expense Added'),
        ('expense_approved', 'Expense Approved'),
        ('budget_edited', 'Budget Edited'),
        ('report_generated', 'Report Generated'),
        ('user_login', 'User Login'),
        ('user_logout', 'User Logout'),
        ('project_created', 'Project Created'),
        ('project_updated', 'Project Updated'),
    ]
    
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    action_type = models.CharField(max_length=30, choices=ACTION_CHOICES)
    model_name = models.CharField(max_length=100, blank=True)
    object_id = models.CharField(max_length=50, blank=True)
    previous_value = models.JSONField(null=True, blank=True)
    new_value = models.JSONField(null=True, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    description = models.TextField(blank=True)
    timestamp = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['-timestamp']
    
    def __str__(self):
        return f"{self.action_type} by {self.user} at {self.timestamp}"
