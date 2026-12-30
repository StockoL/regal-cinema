"""The reports as one Excel workbook, a sheet per report, built from the
same functions as the page so each sheet holds the page's rows (4.28).
Money is written in pounds as numbers, so the cells add up in Excel."""

from decimal import Decimal
from io import BytesIO

from openpyxl import Workbook
from django.utils import timezone
from openpyxl.styles import Font

from . import reports as report

MONEY = '£#,##0.00'
DATE = 'd mmm yyyy'
PERCENT = '0.0%'
DATE_TIME = 'd mmm yyyy hh:mm'


def pounds(pence):
    return Decimal(pence) / 100


def add_table(sheet, title, headings, rows, money=(), percent=(),
              times=()):
    """A titled table on a sheet, below anything already there, with
    its money columns (counted from 0) shown as pounds and its percent
    columns as percentages."""
    if sheet.max_row > 1:
        sheet.append([])
    sheet.append([title])
    sheet.cell(sheet.max_row, 1).font = Font(bold=True)
    sheet.append(headings)
    for cell in sheet[sheet.max_row]:
        cell.font = Font(bold=True)
    for row in rows:
        sheet.append(row)
        for index, cell in enumerate(sheet[sheet.max_row]):
            if index in money:
                cell.number_format = MONEY
            elif index in percent:
                cell.number_format = PERCENT
            elif index in times:
                cell.number_format = DATE_TIME
            elif index == 0 and not isinstance(cell.value, str):
                cell.number_format = DATE


def takings_rows(rows, total=None):
    lines = [[row['period'], row['bookings'], pounds(row['card']),
              pounds(row['voucher']), pounds(row['total'])] for row in rows]
    if total:
        lines.append(['Total', total['bookings'], pounds(total['card']),
                      pounds(total['voucher']), pounds(total['total'])])
    return lines


def takings_sheet(book, start, end):
    sheet = book.create_sheet('Takings')
    daily = report.takings(start, end, 'day')
    total = report.totals(daily, 'bookings', 'card', 'voucher', 'total')
    for title, heading, period in (('By day', 'Day', 'day'),
                                   ('By week', 'Week from', 'week'),
                                   ('By month', 'Month', 'month')):
        rows = daily if period == 'day' else report.takings(start, end,
                                                            period)
        add_table(sheet, title,
                  [heading, 'Bookings', 'Card', 'Voucher', 'Total'],
                  takings_rows(rows, total), money=(2, 3, 4))


def tickets_sheet(book, start, end):
    tickets, infants = report.ticket_mix(start, end)
    total = report.totals(tickets, 'tickets', 'value')
    rows = [[row['ticket_type__name'], row['tickets'], pounds(row['value'])]
            for row in tickets]
    if infants:
        rows.append(['Under 2, on a lap', infants, pounds(0)])
    rows.append(['Total with seats', total['tickets'],
                 pounds(total['value'])])
    add_table(book.create_sheet('Tickets'), 'Tickets by type',
              ['Ticket', 'Sold', 'Value'], rows, money=(2,))


def food_sheet(book, start, end):
    food = report.food_sales(start, end)
    total = report.totals(food, 'quantity', 'value')
    rows = [[row['product'], row['quantity'], pounds(row['value'])]
            for row in food]
    rows.append(['Total', total['quantity'], pounds(total['value'])])
    add_table(book.create_sheet('Food and drink'), 'Food and drink',
              ['Item', 'Sold', 'Value'], rows, money=(2,))


def discounts_sheet(book, start, end):
    figures = report.discounts(start, end)
    rows = [
        ['Promo codes', figures['promo_bookings'],
         pounds(figures['promo_pence'])],
        ["Members' ticket discount", figures['member_bookings'],
         'Not stored'],
        ['Free tickets for members', figures['free_tickets'],
         'One ticket each'],
        ["Members' food and drink discount",
         figures['member_food_bookings'],
         pounds(figures['member_food_pence'])],
        ['Paid by voucher', figures['voucher_bookings'],
         pounds(figures['voucher_pence'])],
    ]
    add_table(book.create_sheet('Discounts'), 'Discounts and vouchers',
              ['What', 'Bookings', 'Amount'], rows, money=(2,))


def reconciliation_sheet(book, start, end):
    sheet = book.create_sheet('Reconciliation')
    ledger = report.reconciliation(start, end)
    total = report.totals(ledger, 'bookings', 'card', 'voucher', 'fee',
                          'net', 'fee_unknown')
    rows = [[row['period'], row['bookings'], pounds(row['card']),
             pounds(row['voucher']), pounds(row['fee']), pounds(row['net']),
             row['fee_unknown']] for row in ledger]
    rows.append(['Total', total['bookings'], pounds(total['card']),
                 pounds(total['voucher']), pounds(total['fee']),
                 pounds(total['net']), total['fee_unknown']])
    add_table(sheet, 'By payment day',
              ['Day', 'Bookings', 'Card', 'Voucher', 'Stripe fees', 'Net',
               'Waiting for a fee'], rows, money=(2, 3, 4, 5))
    refunds = report.refunds_and_disputes(start, end)
    members = report.memberships(start, end)
    add_table(sheet, 'Refunds and disputes', ['What', 'How many', 'Amount'], [
        ['Refunds to customers', refunds['refunds'],
         pounds(refunds['refunded_pence'])],
        ['Refunds of second payments', refunds['second_refunds'],
         pounds(refunds['second_refunded_pence'])],
        ['Refunds not made yet', refunds['unsettled_refunds'], None],
        ['Memberships paid for', members['memberships'],
         pounds(members['membership_pence'])],
        ['Membership refunds', members['membership_refunds'],
         pounds(members['membership_refunded_pence'])],
        ['Disputes opened', refunds['disputes'],
         pounds(refunds['disputed_pence'])],
        ['Disputes closed', refunds['disputes_closed'], None],
        ['Card takings less refunds', None,
         pounds(refunds['card_less_refunds_pence'])],
    ], money=(2,))


def cost_rows(rows):
    return [[row['label'], pounds(row['card']),
             None if row['fee'] is None else pounds(row['fee']),
             None if row['rate'] is None else round(row['rate'] / 100, 3)]
            for row in rows]


def payment_cost_sheet(book, start, end):
    sheet = book.create_sheet('Payment cost')
    figures = report.payment_cost(start, end)
    headings = ['Card', 'Stripe fees', 'Rate']
    for title, heading, group in (('By month', 'Month', 'month'),
                                  ('By order size', 'Card payment', 'size'),
                                  ('By payment method', 'Method',
                                   'method')):
        add_table(sheet, title, [heading] + headings,
                  cost_rows(figures[group]), money=(1, 2), percent=(3,))
    add_table(sheet, 'Not counted yet', ['What', 'How many'],
              [['Payments waiting for a fee', figures['waiting']]])


def share(percent, none):
    """A whole percent as a fraction for a percent cell, or the words
    the page shows when there's nothing to compare."""
    return none if percent is None else percent / 100


def screening_sheet(book, title, rows, grouped, columns, none):
    """A sheet of per-screening rows with their total, then by film and
    by day, for attendance or occupancy. columns pairs each count and
    the share's key with its heading on the page."""
    sheet = book.create_sheet(title)
    keys = [key for key, _ in columns]
    headings = [heading for _, heading in columns]

    def counts(row):
        return [row[keys[0]], row[keys[1]], share(row[keys[2]], none)]

    lines = [[row['screening'].film.title,
              timezone.localtime(row['screening'].date_time).replace(
                  tzinfo=None)] + counts(row) for row in rows]
    lines += [['Total', None] + counts(row) for row in grouped['all']]
    add_table(sheet, 'By screening', ['Film', 'Starts'] + headings, lines,
              percent=(4,), times=(1,))
    for group_title, label, group in (('By film', 'Film', 'film'),
                                      ('By day', 'Day', 'day')):
        add_table(sheet, group_title, [label] + headings,
                  [[row['label']] + counts(row) for row in grouped[group]],
                  percent=(3,))


def screening_sheets(book, start, end):
    attendance = report.attendance(start, end)
    screening_sheet(book, 'Attendance', attendance, {
        group: report.attendance_by(attendance, group)
        for group in ('film', 'day', 'all')},
        (('sold', 'Sold'), ('checked_in', 'Checked in'),
         ('no_show_percent', 'No-shows')), 'None sold')
    occupancy = report.occupancy(attendance)
    screening_sheet(book, 'Occupancy', occupancy, {
        group: report.occupancy_by(occupancy, group)
        for group in ('film', 'day', 'all')},
        (('sold', 'Sold'), ('bookable', 'Seats'), ('percent', 'Full')),
        'No seats on sale')


def workbook(start, end):
    """The workbook for a range of dates, as the bytes of an .xlsx file."""
    book = Workbook()
    book.remove(book.active)
    for sheet in (takings_sheet, tickets_sheet, food_sheet,
                  discounts_sheet, reconciliation_sheet,
                  payment_cost_sheet, screening_sheets):
        sheet(book, start, end)
    out = BytesIO()
    book.save(out)
    return out.getvalue()
