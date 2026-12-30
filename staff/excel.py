"""The reports as one Excel workbook, a sheet per report, built from the
same functions as the page so each sheet holds the page's rows (4.28).
Money is written in pounds as numbers, so the cells add up in Excel."""

from decimal import Decimal
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Font

from . import reports as report

MONEY = '£#,##0.00'
DATE = 'd mmm yyyy'


def pounds(pence):
    return Decimal(pence) / 100


def add_table(sheet, title, headings, rows, money=()):
    """A titled table on a sheet, below anything already there, with
    its money columns (counted from 0) shown as pounds."""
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


def workbook(start, end):
    """The workbook for a range of dates, as the bytes of an .xlsx file."""
    book = Workbook()
    book.remove(book.active)
    for sheet in (takings_sheet, tickets_sheet, food_sheet,
                  discounts_sheet):
        sheet(book, start, end)
    out = BytesIO()
    book.save(out)
    return out.getvalue()
