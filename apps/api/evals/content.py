"""What the made-up documents say, per document type. Nothing here refers to a real person, bank
or company, and the file never says which answer is wanted: the model has to read the document."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta

Period = tuple[date, date]
Line = tuple[str, str]
Row = tuple[str, ...]


@dataclass(frozen=True)
class Person:
    name: str  # as the practice wrote it down
    printed: str  # as documents print it
    address: str


@dataclass(frozen=True)
class Content:
    issuer: str
    title: str
    facts: tuple[Line, ...]
    rows: tuple[Row, ...]  # the first one is the header
    note: str
    covers: Period | None


BANKS = ("Larkspur Bank plc", "Tamar & Vale Bank", "Northgate Mutual Building Society")
EMPLOYERS = ("Hollybrook Logistics Ltd", "Quillon Software Ltd", "St Aldric's Academy Trust")
AGENTS = ("Keystone Lettings", "Harbour & Hythe Property Management")
SHOPS = ("Dunmere Timber & Trade Supplies", "Penlarrow Catering Wholesale", "Alderby Print Stock")


def build(kind: str, who: Person, period: Period, n: int) -> Content:
    """The `n`th variation: other issuers, dates written another way, part of the period."""
    return _BUILDERS[kind](who, period, n)


def _day(day: date, n: int) -> str:
    """Three ways a British document writes a date."""
    return (f"{day.day} {day:%B %Y}", f"{day:%d/%m/%Y}", f"{day:%d %b %Y}")[n % 3]


def _span(period: Period, n: int) -> str:
    return f"{_day(period[0], n)} to {_day(period[1], n)}"


def _pick(options: tuple[str, ...], n: int) -> str:
    return options[n % len(options)]


def _inside(period: Period, n: int) -> date:
    return period[0] + timedelta(days=20 + 9 * (n % 6))


def _month(period: Period, n: int) -> Period:
    """One whole month of a quarter, for documents issued monthly."""
    first = period[0].replace(day=1)
    for _ in range(n % 3):
        first = (first + timedelta(days=32)).replace(day=1)
    return first, (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)


def _bank_statement(who: Person, period: Period, n: int) -> Content:
    covers = _month(period, n) if n % 2 else period
    start, end = covers
    middle = start + (end - start) / 2
    return Content(
        _pick(BANKS, n),
        _pick(("Current account statement", "Your statement", "Account summary"), n),
        (
            ("Account holder", who.printed),
            ("Address", who.address),
            ("Sort code / account", "00-00-00 / 00000000"),
            ("Statement period", _span(covers, n)),
        ),
        (
            ("Date", "Description", "Paid out", "Paid in", "Balance"),
            (_day(start, n), "Balance brought forward", "", "", "2,418.07"),
            (_day(middle, n), "Card payment - Cafe", "18.40", "", "2,399.67"),
            (_day(middle + timedelta(days=2), n), "Faster payment in", "", "950.00", "3,349.67"),
            (_day(end, n), "Balance carried forward", "", "", "3,349.67"),
        ),
        "Please check your statement and tell us about anything you do not recognise.",
        covers,
    )


def _sales_invoice(who: Person, period: Period, n: int) -> Content:
    """Issued by the client, so the person it is addressed to is the client's customer."""
    day = _inside(period, n)
    customer = _pick(("Harbour Lights Cafe", "Dunmere Parish Hall", "Mr L Okonjo-Pike"), n)
    return Content(
        who.printed,
        "INVOICE",
        (
            ("From", f"{who.printed}, {who.address}"),
            ("Bill to", customer),
            ("Invoice number", f"INV-{1040 + n}"),
            ("Invoice date", _day(day, n)),
            ("Payment terms", "30 days"),
        ),
        (
            ("Description", "Qty", "Unit price", "Amount"),
            ("Goods and services supplied", "3", "140.00", "420.00"),
            ("VAT at 20%", "", "", "84.00"),
            ("Total due", "", "", "504.00"),
        ),
        f"Thank you for your business. Please pay {who.printed} within 30 days.",
        (day, day),
    )


def _purchase_receipt(who: Person, period: Period, n: int) -> Content:
    day = _inside(period, n)
    return Content(
        _pick(SHOPS, n),
        _pick(("Purchase receipt", "Trade counter receipt", "Receipt for goods"), n),
        (
            ("Sold to", who.printed),
            ("Date", _day(day, n)),
            ("Receipt number", f"R{7001 + n}"),
            ("Paid by", "Business debit card"),
        ),
        (
            ("Stock item", "Qty", "Amount"),
            ("Materials for resale, box of 50", "4", "96.00"),
            ("Packaging, roll", "2", "14.50"),
            ("Total paid", "", "110.50"),
        ),
        "Goods remain the property of the seller until paid for in full.",
        (day, day),
    )


def _expense_receipt(who: Person, period: Period, n: int) -> Content:
    day = _inside(period, n)
    spent_on = _pick(("Return ticket, Dunmere to Alderby", "Room, one night, business trip"), n)
    return Content(
        _pick(("Wexcombe Rail", "The Plover Inn"), n),
        _pick(("Ticket receipt", "Guest receipt"), n),
        (("Customer", who.printed), ("Date", _day(day, n)), ("Paid by", "Card")),
        (
            ("Item", "Amount"),
            (spent_on, "64.00"),
            ("Evening meal while travelling", "17.20"),
            ("Total", "81.20"),
        ),
        "Keep this receipt for your travel expenses claim.",
        (day, day),
    )


def _payslip(who: Person, period: Period, n: int) -> Content:
    covers = _month(period, n)
    return Content(
        _pick(EMPLOYERS, n),
        _pick(("Payslip", "Pay advice"), n),
        (
            ("Employee", who.printed),
            ("Pay period", _span(covers, n)),
            ("Pay date", _day(covers[1], n)),
            ("Tax code", "0000X"),
        ),
        (
            ("Payments", "Amount", "Deductions", "Amount"),
            ("Basic pay", "2,650.00", "PAYE tax", "320.40"),
            ("Overtime", "112.00", "National Ins.", "137.10"),
            ("Gross pay", "2,762.00", "Net pay", "2,304.50"),
        ),
        "Queries about your pay: speak to the payroll team.",
        covers,
    )


def _p60(who: Person, period: Period, n: int) -> Content:
    return Content(
        _pick(EMPLOYERS, n),
        "P60 End of Year Certificate",
        (
            ("Employee", who.printed),
            ("Tax year to 5 April", str(period[1].year)),
            ("Employer", _pick(EMPLOYERS, n)),
        ),
        (
            ("In this employment", "Pay", "Tax deducted"),
            ("Total for year", "33,144.00", "3,844.80"),
            ("National Insurance contributions", "", "1,645.20"),
        ),
        "Keep this certificate: you may need it for a tax return.",
        period,
    )


def _p11d(who: Person, period: Period, n: int) -> Content:
    return Content(
        _pick(EMPLOYERS, n),
        "P11D Expenses and benefits",
        (("Employee", who.printed), ("Tax year", f"{period[0].year} to {period[1].year}")),
        (
            ("Benefit", "Section", "Cash equivalent"),
            ("Car provided for private use", "F", "3,120.00"),
            ("Private medical insurance", "I", "640.00"),
        ),
        "Return of expenses payments and benefits provided to the employee.",
        period,
    )


def _rental_statement(who: Person, period: Period, n: int) -> Content:
    covers = _month(period, n) if n % 2 else period
    return Content(
        _pick(AGENTS, n),
        _pick(("Landlord statement", "Rental income statement"), n),
        (
            ("Landlord", who.printed),
            ("Property", "5 Lantern Mews, Alderby"),
            ("Period", _span(covers, n)),
        ),
        (
            ("Description", "Amount"),
            ("Rent received from tenant", "1,150.00"),
            ("Management fee at 10%", "-115.00"),
            ("Boiler repair", "-84.00"),
            ("Paid to landlord", "951.00"),
        ),
        "Rent collected on your behalf, less our fees and costs.",
        covers,
    )


def _mortgage_statement(who: Person, period: Period, n: int) -> Content:
    return Content(
        _pick(BANKS, n + 1),
        "Mortgage statement",
        (
            ("Borrower", who.printed),
            ("Mortgaged property", who.address),
            ("Statement period", _span(period, n)),
        ),
        (
            ("Description", "Amount"),
            ("Balance at start", "148,220.10"),
            ("Interest charged", "1,611.90"),
            ("Payments received", "-2,490.00"),
            ("Balance at end", "147,342.00"),
        ),
        "Your home may be repossessed if you do not keep up repayments on your mortgage.",
        period,
    )


def _pension_statement(who: Person, period: Period, n: int) -> Content:
    return Content(
        _pick(("Evergreen Pensions", "Wayfarer Retirement Trust"), n),
        "Annual pension statement",
        (("Member", who.printed), ("Statement year", _span(period, n))),
        (
            ("Description", "Amount"),
            ("Value at start", "41,870.00"),
            ("Contributions paid in", "3,600.00"),
            ("Investment growth", "1,904.00"),
            ("Value at end", "47,374.00"),
        ),
        "This is not a guarantee of your income in retirement.",
        period,
    )


def _dividend_voucher(who: Person, period: Period, n: int) -> Content:
    day = _inside(period, n)
    return Content(
        _pick(("Quillon Software Ltd", "Lantern Mews Holdings Ltd"), n),
        _pick(("Dividend voucher", "Dividend confirmation"), n),
        (
            ("Shareholder", who.printed),
            ("Payment date", _day(day, n)),
            ("Shares held", "100 ordinary shares"),
        ),
        (("Dividend per share", "Dividend payable"), ("12.50", "1,250.00")),
        "Signed by a director on behalf of the company.",
        (day, day),
    )


def _interest_certificate(who: Person, period: Period, n: int) -> Content:
    return Content(
        _pick(BANKS, n),
        "Certificate of interest",
        (("Account holder", who.printed), ("Tax year", _span(period, n))),
        (("Account", "Gross interest", "Tax deducted"), ("Savings account", "212.66", "0.00")),
        "Interest paid to you in the tax year shown.",
        period,
    )


def _vat_return(who: Person, period: Period, n: int) -> Content:
    return Content(
        "Online tax services",
        "VAT Return",
        (
            ("Business", who.printed),
            ("VAT registration", "000 0000 00"),
            ("Period covered", _span(period, n)),
        ),
        (
            ("Description", "Box", "Amount"),
            ("VAT due on sales", "1", "4,210.00"),
            ("VAT reclaimed on purchases", "4", "1,380.00"),
            ("Net VAT to pay", "5", "2,830.00"),
            ("Total sales excluding VAT", "6", "21,050"),
        ),
        "Your return was received.",
        period,
    )


def _id_document(who: Person, _period: Period, n: int) -> Content:
    return Content(
        "Republic of Samplonia",
        _pick(("PASSPORT", "DRIVING LICENCE"), n),
        (
            ("Name", who.printed),
            ("Date of birth", "1 January 1980"),
            ("Date of issue", "3 March 2022"),
            ("Date of expiry", "2 March 2032"),
            ("Document number", "X0000000"),
        ),
        (("Photo of holder", "Signature"), ("[ sample photo ]", "[ signed ]")),
        "Specimen. Not valid for travel or identification.",
        None,
    )


def _proof_of_address(who: Person, period: Period, n: int) -> Content:
    return Content(
        _pick(("Penlarrow Water", "Dunmere Borough Council"), n),
        _pick(("Water bill", "Council tax bill"), n),
        (
            ("Customer", who.printed),
            ("Service address", who.address),
            ("Bill date", _day(_inside(period, n), n)),
        ),
        (("Description", "Amount"), ("Charges for this address", "148.20")),
        "This bill shows the name and address we hold for you.",
        None,
    )


def _contract(who: Person, period: Period, n: int) -> Content:
    other = _pick(EMPLOYERS, n)
    return Content(
        other,
        _pick(("Consultancy agreement", "Tenancy agreement"), n),
        (("Between", f"{other} and {who.printed}"), ("Dated", _day(_inside(period, n), n))),
        (
            ("Terms", "Clause"),
            ("The parties agree to the terms set out below.", "1"),
            ("Either party may end this agreement with one month's notice.", "2"),
            ("This agreement is governed by the law of England and Wales.", "3"),
        ),
        f"Signed by {who.printed} and for {other}.",
        None,
    )


def _other(_who: Person, _period: Period, _n: int) -> Content:
    return Content(
        "The Plover Inn",
        "Sunday lunch menu",
        (("Served", "12 noon to 4 pm"),),
        (
            ("Dish", "Price"),
            ("Leek and potato soup", "6.50"),
            ("Roast vegetables with gravy", "14.00"),
            ("Apple crumble", "6.00"),
        ),
        "Please tell us about any allergies.",
        None,
    )


_BUILDERS: dict[str, Callable[[Person, Period, int], Content]] = {
    "bank_statement": _bank_statement,
    "sales_invoice": _sales_invoice,
    "purchase_receipt": _purchase_receipt,
    "expense_receipt": _expense_receipt,
    "rental_statement": _rental_statement,
    "mortgage_statement": _mortgage_statement,
    "p60": _p60,
    "p11d": _p11d,
    "payslip": _payslip,
    "pension_statement": _pension_statement,
    "dividend_voucher": _dividend_voucher,
    "interest_certificate": _interest_certificate,
    "vat_return": _vat_return,
    "id_document": _id_document,
    "proof_of_address": _proof_of_address,
    "contract": _contract,
    "other": _other,
}
