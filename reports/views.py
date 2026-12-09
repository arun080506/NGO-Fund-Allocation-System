from django.shortcuts import render
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.db.models import Sum, Count
from django.utils import timezone
from donations.models import Donation, Project, Expense, FundAllocation, AuditLog, AvailableBalance, Donor
from donations.views import log_action
import csv
import io


@login_required
def reports_home(request):
    if not request.user.can_view_all():
        from django.contrib import messages
        messages.error(request, 'Access denied.')
        from django.shortcuts import redirect
        return redirect('ngo_dashboard')
    
    return render(request, 'reports/reports_home.html')


@login_required
def donation_report(request):
    donations = Donation.objects.filter(payment_status='completed').select_related('donor', 'project')
    
    start_date = request.GET.get('start_date')
    end_date = request.GET.get('end_date')
    if start_date:
        donations = donations.filter(payment_date__date__gte=start_date)
    if end_date:
        donations = donations.filter(payment_date__date__lte=end_date)
    
    total = donations.aggregate(Sum('amount'))['amount__sum'] or 0
    by_category = donations.values('category').annotate(total=Sum('amount'), count=Count('id'))
    by_method = donations.values('payment_method').annotate(total=Sum('amount'))
    
    context = {
        'donations': donations[:100],
        'total': total,
        'by_category': by_category,
        'by_method': by_method,
        'start_date': start_date,
        'end_date': end_date,
    }
    return render(request, 'reports/donation_report.html', context)


@login_required
def project_report(request):
    projects = Project.objects.all()
    context = {
        'projects': projects,
        'total_allocated': projects.aggregate(Sum('allocated_budget'))['allocated_budget__sum'] or 0,
        'total_spent': projects.aggregate(Sum('spent_amount'))['spent_amount__sum'] or 0,
    }
    return render(request, 'reports/project_report.html', context)


@login_required  
def financial_summary(request):
    balance = AvailableBalance.update_balance()
    
    # Monthly breakdown
    monthly = []
    for i in range(12):
        month = timezone.now() - timezone.timedelta(days=30 * i)
        donated = Donation.objects.filter(
            payment_status='completed',
            created_at__month=month.month,
            created_at__year=month.year
        ).aggregate(Sum('amount'))['amount__sum'] or 0
        spent = Expense.objects.filter(
            status='approved',
            created_at__month=month.month,
            created_at__year=month.year
        ).aggregate(Sum('amount'))['amount__sum'] or 0
        monthly.insert(0, {
            'month': month.strftime('%b %Y'),
            'donated': float(donated),
            'spent': float(spent),
        })
    
    return render(request, 'reports/financial_summary.html', {
        'balance': balance,
        'monthly': monthly,
        'total_donors': Donor.objects.count(),
        'total_projects': Project.objects.count(),
    })


@login_required
def export_csv(request, report_type):
    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = f'attachment; filename="{report_type}_{timezone.now().strftime("%Y%m%d")}.csv"'
    
    writer = csv.writer(response)
    
    if report_type == 'donations':
        writer.writerow(['Transaction ID', 'Donor', 'Amount', 'Category', 'Project', 'Status', 'Date'])
        for d in Donation.objects.filter(payment_status='completed').select_related('donor', 'project'):
            writer.writerow([
                d.transaction_id, d.donor.name, d.amount, d.get_category_display(),
                d.project.name if d.project else 'General', d.payment_status,
                d.payment_date.strftime('%Y-%m-%d')
            ])
    
    elif report_type == 'projects':
        writer.writerow(['Project', 'Status', 'Estimated Budget', 'Allocated', 'Spent', 'Remaining', 'Utilization %'])
        for p in Project.objects.all():
            writer.writerow([
                p.name, p.status, p.estimated_budget, p.allocated_budget,
                p.spent_amount, p.remaining_budget, f"{p.utilization_percentage}%"
            ])
    
    elif report_type == 'audit':
        writer.writerow(['Timestamp', 'User', 'Action', 'Description', 'IP Address'])
        for log in AuditLog.objects.select_related('user').order_by('-timestamp')[:500]:
            writer.writerow([
                log.timestamp.strftime('%Y-%m-%d %H:%M:%S'),
                log.user.username if log.user else 'System',
                log.action_type, log.description, log.ip_address or ''
            ])
    
    log_action(request.user, 'report_generated', f"CSV report '{report_type}' exported", request)
    return response
