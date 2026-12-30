from datetime import timedelta
from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from . import reports as report
from .excel import workbook
from .forms import ReportRangeForm


def staff_required(view):
    """The staff area is for staff accounts. A visitor goes to the staff
    login; a customer is refused. What each member of staff may do
    inside is then decided by their permissions (4.9)."""
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path(),
                                     reverse('staff:login'))
        if not request.user.is_staff:
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return wrapped


def staff_permission_required(permission):
    """A staff page for one action: staff only, and then only those
    holding that action's permission. Never a role (4.9)."""
    def decorator(view):
        @staff_required
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if not request.user.has_perm(permission):
                raise PermissionDenied
            return view(request, *args, **kwargs)
        return wrapped
    return decorator


@staff_required
def home(request):
    """The staff area's front page, offering the tools this member of
    staff's permissions allow."""
    return render(request, 'staff/home.html')


def report_range(request):
    """The form for the dates in the address, or the last 30 days."""
    today = timezone.localdate()
    return ReportRangeForm(request.GET or {
        'start': today - timedelta(days=29), 'end': today})


@staff_permission_required('staff.view_sales_dashboard')
def reports(request):
    """The reports for a range of dates, the last 30 days unless others
    are chosen. The range is in the address, so a report can be kept or
    shared (4.28)."""
    form = report_range(request)
    context = {'form': form, 'start': None, 'end': None}
    if form.is_valid():
        start, end = form.cleaned_data['start'], form.cleaned_data['end']
        daily = report.takings(start, end, 'day')
        context.update(
            start=start, end=end,
            takings={'day': daily,
                     'week': report.takings(start, end, 'week'),
                     'month': report.takings(start, end, 'month')},
            takings_total=report.totals(daily, 'bookings', 'card',
                                        'voucher', 'total'),
        )
        tickets, infants = report.ticket_mix(start, end)
        context.update(tickets=tickets, infants=infants,
                       tickets_total=report.totals(tickets, 'tickets',
                                                   'value'))
        food = report.food_sales(start, end)
        context.update(food=food, food_total=report.totals(
            food, 'quantity', 'value'),
            discounts=report.discounts(start, end))
        attendance = report.attendance(start, end)
        context.update(attendance=attendance, attendance_by={
            group: report.attendance_by(attendance, group)
            for group in ('film', 'day', 'all')})
        ledger = report.reconciliation(start, end)
        context.update(
            reconciliation=ledger,
            reconciliation_total=report.totals(
                ledger, 'bookings', 'card', 'voucher', 'fee', 'net',
                'fee_unknown'),
            refunds=report.refunds_and_disputes(start, end),
            memberships=report.memberships(start, end),
            payment_cost=report.payment_cost(start, end),
        )
        occupancy = report.occupancy(attendance)
        context.update(occupancy=occupancy, occupancy_by={
            group: report.occupancy_by(occupancy, group)
            for group in ('film', 'day', 'all')})
    return render(request, 'staff/reports.html', context)


@staff_permission_required('staff.view_sales_dashboard')
def reports_excel(request):
    """The reports for the same dates as one Excel workbook (4.28). A
    range that isn't one goes back to the page, which says why."""
    form = report_range(request)
    if not form.is_valid():
        return redirect(f"{reverse('staff:reports')}?"
                        f"{request.GET.urlencode()}")
    start, end = form.cleaned_data['start'], form.cleaned_data['end']
    response = HttpResponse(
        workbook(start, end),
        content_type='application/vnd.openxmlformats-officedocument.'
                     'spreadsheetml.sheet')
    response['Content-Disposition'] = (
        f'attachment; filename="regal-reports-{start}-to-{end}.xlsx"')
    return response
