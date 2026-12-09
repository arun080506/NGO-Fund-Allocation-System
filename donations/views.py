from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.db.models import Sum, Count, Q
from django.http import JsonResponse, HttpResponse
from django.utils import timezone
from django.core.paginator import Paginator
from .models import (Donation, Project, FundAllocation, Expense, AuditLog, 
                      AvailableBalance, Donor, Receipt, AllocationApproval, PaymentTransaction)
from .forms import DonationForm, ProjectForm, FundAllocationForm, ExpenseForm, OnlineDonationForm
import base64
import hashlib
import hmac
import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal

from django.conf import settings
from django.db import transaction as db_transaction
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from django.core.serializers.json import DjangoJSONEncoder
logger = logging.getLogger(__name__)


def log_action(user, action_type, description, request=None, model_name='', object_id='',
               previous_value=None, new_value=None):
    ip = None
    if request:
        x_forwarded = request.META.get('HTTP_X_FORWARDED_FOR')
        ip = x_forwarded.split(',')[0] if x_forwarded else request.META.get('REMOTE_ADDR')
    
    AuditLog.objects.create(
        user=user,
        action_type=action_type,
        model_name=model_name,
        object_id=str(object_id),
        previous_value=previous_value,
        new_value=new_value,
        ip_address=ip,
        description=description
    )


def home(request):
    """Public home page with transparency dashboard"""
    balance = AvailableBalance.update_balance()
    projects = Project.objects.filter(status='active')[:6]
    recent_donations = Donation.objects.filter(
        payment_status='completed'
    ).order_by('-created_at')[:5]
    
    total_donors = Donor.objects.count()
    total_projects = Project.objects.count()
    
    context = {
        'balance': balance,
        'projects': projects,
        'recent_donations': recent_donations,
        'total_donors': total_donors,
        'total_projects': total_projects,
    }
    return render(request, 'donations/home.html', context)


# ==================== DONOR PORTAL ====================

@login_required
def donor_dashboard(request):
    """Dashboard for donor users"""
    if not request.user.is_donor_role and not request.user.is_superuser:
        return redirect('ngo_dashboard')
    
    try:
        donor = Donor.objects.get(user=request.user)
        donations = Donation.objects.filter(donor=donor).order_by('-created_at')
        total_donated = donations.filter(payment_status='completed').aggregate(Sum('amount'))['amount__sum'] or 0
        
        # Fund usage for donor's donations
        project_donations = donations.filter(
            payment_status='completed',
            project__isnull=False
        ).values('project__name').annotate(total=Sum('amount'))
        
        context = {
            'donor': donor,
            'donations': donations[:10],
            'total_donated': total_donated,
            'donation_count': donations.count(),
            'project_donations': project_donations,
            'recent_receipts': Receipt.objects.filter(donation__donor=donor).order_by('-generated_at')[:5],
        }
    except Donor.DoesNotExist:
        context = {'donor': None, 'donations': [], 'total_donated': 0}
    
    return render(request, 'donations/donor_dashboard.html', context)


@login_required
def make_donation(request):
    return render(request, 'donations/make_donation.html', {
        'form': OnlineDonationForm(),
        'projects': Project.objects.filter(status='active'),
        'quick_amounts': [100, 500, 1000, 2500, 5000, 10000],
        'razorpay_enabled': _razorpay_is_configured(),
    })


class RazorpayGatewayError(Exception):
    pass


def _razorpay_api_request(path, payload=None):
    if not _razorpay_is_configured():
        raise RazorpayGatewayError('Razorpay credentials are not configured.')

    credentials = base64.b64encode(
        f'{settings.RAZORPAY_KEY_ID}:{settings.RAZORPAY_KEY_SECRET}'.encode()
    ).decode()
    body = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(
        f'https://api.razorpay.com/v1/{path.lstrip("/")}',
        data=body,
        headers={
            'Authorization': f'Basic {credentials}',
            'Content-Type': 'application/json',
        },
        method='POST' if body is not None else 'GET',
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.loads(response.read().decode())
    except urllib.error.HTTPError as exc:
        logger.warning('Razorpay API returned HTTP %s.', exc.code)
        raise RazorpayGatewayError('Razorpay could not process this request.') from exc
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        logger.exception('Could not complete the Razorpay API request.')
        raise RazorpayGatewayError('Could not connect to Razorpay. Please try again.') from exc


def _payment_matches_donation(payment, payment_transaction):
    if not isinstance(payment, dict):
        return False
    donation = payment_transaction.donation
    return (
        payment.get('order_id') == payment_transaction.gateway_order_id
        and payment.get('currency') == 'INR'
        and payment.get('amount') == int(donation.amount * 100)
    )


def _razorpay_is_configured():
    return bool(
        settings.RAZORPAY_KEY_ID
        and settings.RAZORPAY_KEY_SECRET
        and settings.RAZORPAY_WEBHOOK_SECRET
    )


def _complete_donation_payment(payment_transaction_id, payment):
    with db_transaction.atomic():
        payment_transaction = (
            PaymentTransaction.objects.select_for_update()
            .select_related('donation')
            .get(pk=payment_transaction_id)
        )
        donation = Donation.objects.select_for_update().get(pk=payment_transaction.donation_id)
        payment_id = payment.get('id', '')
        if not payment_id:
            return False
        if payment_transaction.gateway_transaction_id not in ('', payment_id):
            return False
        if donation.payment_status == 'refunded':
            return False

        if donation.payment_status != 'completed':
            donation.payment_status = 'completed'
            donation.payment_date = timezone.now()
            donation.save(update_fields=['payment_status', 'payment_date', 'hash_chain'])

        payment_transaction.gateway_transaction_id = payment_id
        payment_transaction.gateway_response = {
            'payment_id': payment_id,
            'status': payment.get('status'),
            'method': payment.get('method', ''),
            'amount': payment.get('amount'),
            'currency': payment.get('currency'),
        }
        payment_transaction.processed_at = timezone.now()
        payment_transaction.save(update_fields=[
            'gateway_transaction_id', 'gateway_response', 'processed_at',
        ])
        Receipt.objects.get_or_create(donation=donation)
        return True


def _mark_donation_payment_failed(payment_transaction_id, payment):
    with db_transaction.atomic():
        payment_transaction = PaymentTransaction.objects.select_for_update().get(
            pk=payment_transaction_id
        )
        donation = Donation.objects.select_for_update().get(pk=payment_transaction.donation_id)
        if donation.payment_status != 'completed':
            donation.payment_status = 'failed'
            donation.save(update_fields=['payment_status', 'hash_chain'])
        payment_transaction.gateway_response = {
            'payment_id': payment.get('id', ''),
            'status': payment.get('status', 'failed'),
        }
        payment_transaction.processed_at = timezone.now()
        payment_transaction.save(update_fields=['gateway_response', 'processed_at'])


def _get_or_create_donor(user):
    donor = Donor.objects.filter(user=user).first()
    if donor:
        return donor
    if not user.email:
        raise ValueError('Add an email address to your account before donating.')

    donor = Donor.objects.filter(email__iexact=user.email).first()
    if donor:
        if donor.user_id and donor.user_id != user.pk:
            raise ValueError('This email address is associated with another donor account.')
        donor.user = user
        donor.name = user.get_full_name() or user.username
        donor.phone = user.phone
        donor.save(update_fields=['user', 'name', 'phone'])
        return donor

    return Donor.objects.create(
        user=user,
        name=user.get_full_name() or user.username,
        email=user.email,
        phone=user.phone,
    )


@login_required
@require_POST
def create_razorpay_order(request):
    if not _razorpay_is_configured():
        return JsonResponse({'error': 'Online donations are not configured yet.'}, status=503)

    form = OnlineDonationForm(request.POST)
    if not form.is_valid():
        return JsonResponse({'errors': form.errors.get_json_data()}, status=400)

    try:
        donor = _get_or_create_donor(request.user)
    except ValueError as exc:
        return JsonResponse({'error': str(exc)}, status=400)

    donation = Donation.objects.create(
        donor=donor,
        amount=form.cleaned_data['amount'],
        category=form.cleaned_data['category'],
        project=form.cleaned_data.get('project'),
        payment_method='online',
        payment_status='pending',
        notes=form.cleaned_data.get('notes', ''),
        is_anonymous=form.cleaned_data.get('is_anonymous', False),
        created_by=request.user,
    )
    amount_paise = int(donation.amount * 100)

    try:
        order = _razorpay_api_request('orders', {
            'amount': amount_paise,
            'currency': 'INR',
            'receipt': donation.transaction_id,
            'notes': {'donation_id': str(donation.pk)},
        })
        if not isinstance(order, dict) or not order.get('id'):
            raise RazorpayGatewayError('Razorpay returned an invalid order response.')
    except RazorpayGatewayError as exc:
        donation.payment_status = 'failed'
        donation.save(update_fields=['payment_status', 'hash_chain'])
        return JsonResponse({'error': str(exc)}, status=502)

    PaymentTransaction.objects.create(
        donation=donation,
        gateway_order_id=order['id'],
        gateway_name='Razorpay',
        gateway_response={
            'order_id': order['id'],
            'amount': amount_paise,
            'currency': 'INR',
            'status': order.get('status'),
        },
    )
    return JsonResponse({
        'key_id': settings.RAZORPAY_KEY_ID,
        'order_id': order['id'],
        'amount': amount_paise,
        'currency': 'INR',
        'donation_id': donation.pk,
        'donation_url': reverse('donor_donation_detail', kwargs={'pk': donation.pk}),
        'prefill': {
            'name': request.user.get_full_name() or request.user.username,
            'email': request.user.email,
            'contact': request.user.phone,
        },
    })


@login_required
@require_POST
def verify_razorpay_payment(request):
    if not settings.RAZORPAY_KEY_SECRET:
        return JsonResponse({'error': 'Payment verification is unavailable.'}, status=503)
    try:
        data = json.loads(request.body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({'error': 'Invalid payment response.'}, status=400)

    if not isinstance(data, dict):
        return JsonResponse({'error': 'Invalid payment response.'}, status=400)
    donation_id = data.get('donation_id')
    order_id = data.get('razorpay_order_id')
    payment_id = data.get('razorpay_payment_id')
    signature = data.get('razorpay_signature')
    if not isinstance(donation_id, int) or donation_id < 1:
        return JsonResponse({'error': 'Invalid donation reference.'}, status=400)
    if not all(isinstance(value, str) and value for value in (order_id, payment_id, signature)):
        return JsonResponse({'error': 'Incomplete payment response.'}, status=400)

    payment_transaction = get_object_or_404(
        PaymentTransaction.objects.select_related('donation'),
        donation_id=donation_id,
        donation__donor__user=request.user,
    )
    if payment_transaction.gateway_order_id != order_id:
        return JsonResponse({'error': 'Payment order does not match this donation.'}, status=400)

    message = f'{order_id}|{payment_id}'.encode()
    expected_signature = hmac.new(
        settings.RAZORPAY_KEY_SECRET.encode(), message, hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(expected_signature, signature):
        return JsonResponse({'error': 'Payment signature could not be verified.'}, status=400)

    try:
        payment = _razorpay_api_request(
            f'payments/{urllib.parse.quote(payment_id, safe="")}'
        )
    except RazorpayGatewayError as exc:
        return JsonResponse({'error': str(exc)}, status=502)

    if not _payment_matches_donation(payment, payment_transaction):
        return JsonResponse({'error': 'Payment details do not match this donation.'}, status=400)

    if payment.get('status') == 'captured' and payment.get('captured') is True:
        if not _complete_donation_payment(payment_transaction.pk, payment):
            return JsonResponse({'error': 'Payment could not be applied to this donation.'}, status=409)
        log_action(
            request.user,
            'donation_created',
            f'Donation of ₹{payment_transaction.donation.amount} paid',
            request,
            'Donation',
            payment_transaction.donation_id,
            new_value={'amount': str(payment_transaction.donation.amount)},
        )
        return JsonResponse({
            'status': 'completed',
            'donation_url': reverse(
                'donor_donation_detail', kwargs={'pk': payment_transaction.donation_id}
            ),
        })

    if payment.get('status') == 'failed':
        _mark_donation_payment_failed(payment_transaction.pk, payment)
        return JsonResponse({'status': 'failed'}, status=402)

    return JsonResponse({'status': 'pending'}, status=202)


@csrf_exempt
@require_POST
def razorpay_webhook(request):
    webhook_secret = settings.RAZORPAY_WEBHOOK_SECRET
    signature = request.headers.get('X-Razorpay-Signature', '')
    if not webhook_secret or not signature:
        return HttpResponse(status=400)

    expected_signature = hmac.new(
        webhook_secret.encode(), request.body, hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(expected_signature, signature):
        return HttpResponse(status=400)

    try:
        event_data = json.loads(request.body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return HttpResponse(status=400)

    if not isinstance(event_data, dict):
        return HttpResponse(status=400)
    event = event_data.get('event')
    payload = event_data.get('payload')
    payment_payload = payload.get('payment') if isinstance(payload, dict) else None
    payment = payment_payload.get('entity') if isinstance(payment_payload, dict) else None
    if event not in {'payment.captured', 'payment.failed'}:
        return HttpResponse(status=200)

    if not isinstance(payment, dict):
        return HttpResponse(status=400)
    payment_transaction = (
        PaymentTransaction.objects.select_related('donation')
        .filter(gateway_order_id=payment.get('order_id'))
        .first()
    )
    if not payment_transaction or not _payment_matches_donation(payment, payment_transaction):
        return HttpResponse(status=200)

    if event == 'payment.captured' and payment.get('captured') is True:
        _complete_donation_payment(payment_transaction.pk, payment)
    elif event == 'payment.failed':
        _mark_donation_payment_failed(payment_transaction.pk, payment)
    return HttpResponse(status=200)


@login_required
def donor_donation_detail(request, pk):
    donation = get_object_or_404(Donation, pk=pk)
    if not request.user.is_admin and donation.donor.user != request.user:
        messages.error(request, 'Access denied.')
        return redirect('donor_dashboard')
    return render(request, 'donations/donation_detail.html', {'donation': donation})


@login_required  
def my_donations(request):
    if not request.user.is_donor_role:
        return redirect('ngo_dashboard')
    
    try:
        donor = Donor.objects.get(user=request.user)
        donations = Donation.objects.filter(donor=donor).order_by('-created_at')
    except Donor.DoesNotExist:
        donations = []
    
    paginator = Paginator(donations, 10)
    page = paginator.get_page(request.GET.get('page'))
    return render(request, 'donations/my_donations.html', {'page_obj': page})


# ==================== NGO STAFF PORTAL ====================

@login_required
def ngo_dashboard(request):
    """Dashboard for NGO staff"""
    if request.user.is_donor_role and not request.user.is_superuser:
        return redirect('donor_dashboard')
    
    balance = AvailableBalance.update_balance()
    
    # Recent data
    recent_donations = Donation.objects.order_by('-created_at')[:5]
    pending_allocations = FundAllocation.objects.filter(status='pending').count()
    pending_expenses = Expense.objects.filter(status='pending').count()
    active_projects = Project.objects.filter(status='active')
    
    # Chart data
    monthly_donations = []
    for i in range(6):
        month = timezone.now() - timezone.timedelta(days=30 * i)
        total = Donation.objects.filter(
            payment_status='completed',
            created_at__month=month.month,
            created_at__year=month.year
        ).aggregate(Sum('amount'))['amount__sum'] or 0
        monthly_donations.insert(0, {'month': month.strftime('%b %Y'), 'total': float(total)})
    
    project_utilization = []
    for p in active_projects[:5]:
        project_utilization.append({
            'name': p.name,
            'allocated': float(p.allocated_budget),
            'spent': float(p.spent_amount),
            'pct': float(p.utilization_percentage),
        })

    context = {
        'balance': balance,
        'recent_donations': recent_donations,
        'pending_allocations': pending_allocations,
        'pending_expenses': pending_expenses,
        'active_projects': active_projects,
        'total_donors': Donor.objects.count(),
        'total_projects': Project.objects.count(),
        'monthly_donations': json.dumps(monthly_donations, cls=DjangoJSONEncoder),
        'project_utilization': json.dumps(project_utilization, cls=DjangoJSONEncoder),
        'recent_audit': AuditLog.objects.order_by('-timestamp')[:5],
    }
    return render(request, 'donations/ngo_dashboard.html', context)


# ==================== DONATIONS MANAGEMENT ====================

@login_required
def donation_list(request):
    if not request.user.can_view_all():
        messages.error(request, 'Access denied.')
        return redirect('ngo_dashboard')
    
    donations = Donation.objects.select_related('donor', 'project').order_by('-created_at')
    
    # Filters
    status = request.GET.get('status')
    category = request.GET.get('category')
    if status:
        donations = donations.filter(payment_status=status)
    if category:
        donations = donations.filter(category=category)
    
    paginator = Paginator(donations, 15)
    page = paginator.get_page(request.GET.get('page'))
    
    total = donations.filter(payment_status='completed').aggregate(Sum('amount'))['amount__sum'] or 0
    
    return render(request, 'donations/donation_list.html', {
        'page_obj': page, 
        'total': total,
        'status_filter': status,
        'category_filter': category,
    })


@login_required
def add_donation(request):
    if not request.user.can_view_all():
        messages.error(request, 'Access denied.')
        return redirect('ngo_dashboard')
    
    if request.method == 'POST':
        form = DonationForm(request.POST)
        if form.is_valid():
            # Get or create donor
            donor_email = request.POST.get('donor_email')
            donor_name = request.POST.get('donor_name', '')
            
            if donor_email:
                donor, _ = Donor.objects.get_or_create(
                    email=donor_email,
                    defaults={'name': donor_name, 'phone': request.POST.get('donor_phone', '')}
                )
            else:
                messages.error(request, 'Donor email is required.')
                return render(request, 'donations/add_donation.html', {'form': form})
            
            donation = form.save(commit=False)
            donation.donor = donor
            donation.created_by = request.user
            donation.save()
            
            Receipt.objects.create(donation=donation)
            log_action(request.user, 'donation_created', 
                      f"Offline donation of ₹{donation.amount} recorded for {donor.name}", 
                      request, 'Donation', donation.id)
            
            messages.success(request, f'Donation recorded. Transaction ID: {donation.transaction_id}')
            return redirect('donation_list')
    else:
        form = DonationForm()
    
    return render(request, 'donations/add_donation.html', {'form': form})


# ==================== PROJECTS ====================

@login_required
def project_list(request):
    projects = Project.objects.annotate(
        expense_count=Count('expense')
    ).order_by('-created_at')
    
    return render(request, 'donations/project_list.html', {'projects': projects})


@login_required
def project_detail(request, pk):
    project = get_object_or_404(Project, pk=pk)
    
    # Role-based access
    if request.user.is_project_manager and project.manager != request.user:
        messages.error(request, 'Access denied to this project.')
        return redirect('project_list')
    
    allocations = project.allocations.order_by('-created_at')
    expenses = project.expense_set.order_by('-created_at')
    
    return render(request, 'donations/project_detail.html', {
        'project': project,
        'allocations': allocations,
        'expenses': expenses,
    })


@login_required
def add_project(request):
    if not request.user.can_manage_projects():
        messages.error(request, 'Access denied.')
        return redirect('project_list')
    
    if request.method == 'POST':
        form = ProjectForm(request.POST)
        if form.is_valid():
            project = form.save(commit=False)
            project.created_by = request.user
            project.save()
            log_action(request.user, 'project_created', f"Project '{project.name}' created", request, 'Project', project.id)
            messages.success(request, f"Project '{project.name}' created successfully!")
            return redirect('project_detail', pk=project.pk)
    else:
        form = ProjectForm()
    
    return render(request, 'donations/add_project.html', {'form': form})


@login_required
def edit_project(request, pk):
    project = get_object_or_404(Project, pk=pk)
    if not request.user.can_manage_projects():
        messages.error(request, 'Access denied.')
        return redirect('project_list')
    
    if request.method == 'POST':
        old_data = {'budget': str(project.estimated_budget), 'status': project.status}
        form = ProjectForm(request.POST, instance=project)
        if form.is_valid():
            project = form.save()
            log_action(request.user, 'project_updated', f"Project '{project.name}' updated", 
                      request, 'Project', project.id, previous_value=old_data)
            messages.success(request, 'Project updated successfully!')
            return redirect('project_detail', pk=project.pk)
    else:
        form = ProjectForm(instance=project)
    
    return render(request, 'donations/add_project.html', {'form': form, 'project': project})


# ==================== FUND ALLOCATIONS ====================

@login_required
def allocation_list(request):
    if not request.user.can_view_all():
        messages.error(request, 'Access denied.')
        return redirect('ngo_dashboard')
    
    allocations = FundAllocation.objects.select_related('project', 'requested_by', 'approved_by').order_by('-created_at')
    return render(request, 'donations/allocation_list.html', {'allocations': allocations})


@login_required
def add_allocation(request):
    if not request.user.can_manage_projects():
        messages.error(request, 'Access denied.')
        return redirect('ngo_dashboard')
    
    if request.method == 'POST':
        form = FundAllocationForm(request.POST)
        if form.is_valid():
            allocation = form.save(commit=False)
            allocation.requested_by = request.user
            allocation.save()
            
            log_action(request.user, 'allocation_created',
                      f"Fund allocation of ₹{allocation.amount} requested for {allocation.project.name}",
                      request, 'FundAllocation', allocation.id)
            
            messages.success(request, f'Fund allocation of ₹{allocation.amount} submitted for approval.')
            return redirect('allocation_list')
    else:
        form = FundAllocationForm()
    
    balance = AvailableBalance.get_balance()
    return render(request, 'donations/add_allocation.html', {'form': form, 'balance': balance})


@login_required
def approve_allocation(request, pk):
    if not request.user.can_approve_allocations():
        messages.error(request, 'Access denied.')
        return redirect('ngo_dashboard')
    
    allocation = get_object_or_404(FundAllocation, pk=pk)
    
    if request.method == 'POST':
        action = request.POST.get('action')
        comments = request.POST.get('comments', '')
        
        if action == 'approve':
            if allocation.requires_second_approval and not allocation.approved_by:
                allocation.status = 'pending_second'
                allocation.approved_by = request.user
            else:
                allocation.status = 'approved'
                allocation.approved_by = allocation.approved_by or request.user
                allocation.second_approver = request.user if allocation.requires_second_approval else None
                allocation.approval_date = timezone.now()
            
            AllocationApproval.objects.create(
                allocation=allocation, approver=request.user,
                action='approved', comments=comments
            )
            log_action(request.user, 'allocation_approved',
                      f"Allocation of ₹{allocation.amount} approved for {allocation.project.name}",
                      request, 'FundAllocation', allocation.id)
            messages.success(request, 'Allocation approved successfully!')
        
        elif action == 'reject':
            allocation.status = 'rejected'
            allocation.rejection_reason = comments
            AllocationApproval.objects.create(
                allocation=allocation, approver=request.user,
                action='rejected', comments=comments
            )
            log_action(request.user, 'allocation_rejected',
                      f"Allocation of ₹{allocation.amount} rejected", request)
            messages.warning(request, 'Allocation rejected.')
        
        allocation.save()
        return redirect('allocation_list')
    
    return render(request, 'donations/approve_allocation.html', {'allocation': allocation})


# ==================== EXPENSES ====================

@login_required
def expense_list(request):
    if request.user.is_project_manager:
        expenses = Expense.objects.filter(project__manager=request.user)
    else:
        expenses = Expense.objects.all()
    
    expenses = expenses.select_related('project', 'submitted_by').order_by('-created_at')
    paginator = Paginator(expenses, 15)
    page = paginator.get_page(request.GET.get('page'))
    
    return render(request, 'donations/expense_list.html', {'page_obj': page})


@login_required
def add_expense(request):
    if request.method == 'POST':
        form = ExpenseForm(request.POST, request.FILES, user=request.user)
        if form.is_valid():
            expense = form.save(commit=False)
            expense.submitted_by = request.user
            expense.save()
            
            log_action(request.user, 'expense_added',
                      f"Expense '{expense.title}' of ₹{expense.amount} added to {expense.project.name}",
                      request, 'Expense', expense.id)
            messages.success(request, 'Expense submitted for approval.')
            return redirect('expense_list')
    else:
        form = ExpenseForm(user=request.user)
    
    return render(request, 'donations/add_expense.html', {'form': form})


@login_required
def approve_expense(request, pk):
    if not request.user.can_approve_allocations():
        messages.error(request, 'Access denied.')
        return redirect('ngo_dashboard')
    
    expense = get_object_or_404(Expense, pk=pk)
    
    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'approve':
            expense.status = 'approved'
            expense.approved_by = request.user
            expense.save()
            log_action(request.user, 'expense_approved',
                      f"Expense '{expense.title}' approved", request)
            messages.success(request, 'Expense approved.')
        elif action == 'reject':
            expense.status = 'rejected'
            expense.save()
            messages.warning(request, 'Expense rejected.')
        return redirect('expense_list')
    
    return render(request, 'donations/approve_expense.html', {'expense': expense})


# ==================== AUDIT LOG ====================

@login_required
def audit_log(request):
    if not request.user.can_view_all():
        messages.error(request, 'Access denied.')
        return redirect('ngo_dashboard')
    
    logs = AuditLog.objects.select_related('user').order_by('-timestamp')
    paginator = Paginator(logs, 20)
    page = paginator.get_page(request.GET.get('page'))
    
    return render(request, 'donations/audit_log.html', {'page_obj': page})


# ==================== API ENDPOINTS ====================

def api_balance(request):
    """Public API for transparency dashboard"""
    total_received = Donation.objects.filter(payment_status='completed').aggregate(
        total=Sum('amount')
    )['total'] or 0
    total_allocated = FundAllocation.objects.filter(status='approved').aggregate(
        total=Sum('amount')
    )['total'] or 0
    total_spent = Expense.objects.filter(status='approved').aggregate(
        total=Sum('amount')
    )['total'] or 0
    response = JsonResponse({
        'total_received': float(total_received),
        'total_allocated': float(total_allocated),
        'total_spent': float(total_spent),
        'available': float(total_received - total_allocated),
        'total_donors': Donor.objects.count(),
        'total_projects': Project.objects.count(),
    })
    response['Cache-Control'] = 'no-store'
    return response


def api_projects(request):
    projects = Project.objects.filter(status='active').values(
        'id', 'name', 'allocated_budget', 'spent_amount', 'estimated_budget'
    )
    data = []
    for p in projects:
        pct = float(p['spent_amount']) / float(p['allocated_budget']) * 100 if p['allocated_budget'] else 0
        data.append({**{k: float(v) if hasattr(v, '__float__') else v for k, v in p.items()}, 'pct': round(pct, 2)})
    response = JsonResponse({'projects': data})
    response['Cache-Control'] = 'no-store'
    return response
