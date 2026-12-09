from django import forms
from .models import Donation, FundAllocation, Expense, Project, Donor


class DonationForm(forms.ModelForm):
    donor_name = forms.CharField(max_length=200, required=False)
    donor_email = forms.EmailField(required=False)
    donor_phone = forms.CharField(max_length=20, required=False)
    
    class Meta:
        model = Donation
        fields = ['category', 'project', 'amount', 'payment_method', 'payment_status', 'payment_date', 'notes', 'is_tax_exempt']
        widgets = {
            'payment_date': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
            'amount': forms.NumberInput(attrs={'min': '1', 'step': '0.01'}),
        }
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['project'].queryset = Project.objects.filter(status='active')
        self.fields['project'].required = False
        for field in self.fields.values():
            field.widget.attrs.setdefault('class', 'form-control')


class OnlineDonationForm(forms.Form):
    """Validate donor details before creating a Razorpay payment order."""
    amount = forms.DecimalField(min_value=1, decimal_places=2, widget=forms.NumberInput(attrs={
        'class': 'form-control form-control-lg',
        'placeholder': 'Enter amount',
    }))
    category = forms.ChoiceField(choices=Donation.CATEGORY_CHOICES, widget=forms.Select(attrs={'class': 'form-select'}))
    project = forms.ModelChoiceField(queryset=Project.objects.filter(status='active'), required=False, widget=forms.Select(attrs={'class': 'form-select'}))
    notes = forms.CharField(required=False, widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3}))
    is_anonymous = forms.BooleanField(required=False)

    def clean(self):
        cleaned_data = super().clean()
        if cleaned_data.get('category') == 'project_specific' and not cleaned_data.get('project'):
            self.add_error('project', 'Select a project for a project-specific donation.')
        return cleaned_data


class ProjectForm(forms.ModelForm):
    class Meta:
        model = Project
        fields = ['name', 'description', 'status', 'start_date', 'end_date', 'estimated_budget', 'location', 'manager']
        widgets = {
            'start_date': forms.DateInput(attrs={'type': 'date'}),
            'end_date': forms.DateInput(attrs={'type': 'date'}),
            'description': forms.Textarea(attrs={'rows': 4}),
        }
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from accounts.models import CustomUser
        self.fields['manager'].queryset = CustomUser.objects.filter(role='project_manager')
        for field in self.fields.values():
            field.widget.attrs.setdefault('class', 'form-control')


class FundAllocationForm(forms.ModelForm):
    class Meta:
        model = FundAllocation
        fields = ['project', 'amount', 'allocation_date', 'purpose', 'notes']
        widgets = {
            'allocation_date': forms.DateInput(attrs={'type': 'date'}),
            'purpose': forms.Textarea(attrs={'rows': 3}),
            'notes': forms.Textarea(attrs={'rows': 3}),
        }
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.setdefault('class', 'form-control')
    
    def clean_amount(self):
        amount = self.cleaned_data['amount']
        from .models import AvailableBalance
        balance = AvailableBalance.get_balance()
        if amount > balance.available:
            raise forms.ValidationError(
                f"Insufficient funds. Available balance: ₹{balance.available:.2f}"
            )
        return amount


class ExpenseForm(forms.ModelForm):
    class Meta:
        model = Expense
        fields = ['project', 'title', 'description', 'amount', 'category', 'expense_date', 'receipt_file']
        widgets = {
            'expense_date': forms.DateInput(attrs={'type': 'date'}),
            'description': forms.Textarea(attrs={'rows': 3}),
        }
    
    def __init__(self, *args, project=None, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if project:
            self.fields['project'].initial = project
            self.fields['project'].queryset = Project.objects.filter(pk=project.pk)
        elif user and user.role == 'project_manager':
            self.fields['project'].queryset = Project.objects.filter(manager=user)
        for field in self.fields.values():
            field.widget.attrs.setdefault('class', 'form-control')
    
    def clean_amount(self):
        amount = self.cleaned_data.get('amount')
        project = self.cleaned_data.get('project')
        if project and amount:
            if amount > project.remaining_budget:
                raise forms.ValidationError(
                    f"Amount exceeds project remaining budget of ₹{project.remaining_budget:.2f}"
                )
        return amount
