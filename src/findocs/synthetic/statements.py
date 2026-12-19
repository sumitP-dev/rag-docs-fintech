"""Synthetic credit-card statements (CLAUDE.md rule 6: no real financial data).

Safety rules:
- Fictional banks and people only: nothing impersonates a real bank.
- Card numbers are ALWAYS masked (XXXX XXXX XXXX 1234). We never generate a
  full 16-digit number: it could pass the Luhn check and look like leaked
  card data to scanners.
- Seeded RNG, so every clone produces the same statements and ground truth.
"""

import datetime as dt
import random
from dataclasses import asdict, dataclass, field
from decimal import ROUND_HALF_UP, Decimal

BANKS = ["Banyan Bank", "Kestrel Card Services"]  # fictional
FIRST = ["Aarav", "Diya", "Kabir", "Meera", "Rohan", "Isha", "Vikram", "Ananya"]
LAST = ["Testwala", "Sampleson", "Demokar", "Mockerjee"]  # obviously fake
MERCHANTS = [  # (description, min amount, max amount)
    ("GROCERY MART BENGALURU", 300, 4000),
    ("FOOD DELIVERY APP", 150, 1200),
    ("METRO FUEL STATION", 500, 3500),
    ("ONLINE MARKETPLACE", 400, 15000),
    ("CITY PHARMACY", 100, 2000),
    ("ELECTRICITY BILL PAY", 800, 4500),
]

# Simplified fee rules, loosely modelled on typical MITC slabs (illustrative).
MONTHLY_INTEREST_RATE = Decimal("0.0375")  # 3.75% per month on unpaid balance
GST_RATE = Decimal("0.18")  # GST applies to fees and interest in India
MIN_DUE_RATE = Decimal("0.05")
MIN_DUE_FLOOR = Decimal("200")
# (balance up to, fee). Above the last slab: LATE_FEE_MAX.
LATE_FEE_SLABS = [(Decimal("500"), 0), (Decimal("5000"), 500), (Decimal("10000"), 750)]
LATE_FEE_MAX = 1200


def money(x: Decimal | int | str) -> Decimal:
    # Decimal, not float: 0.1 + 0.2 != 0.3 in float, and statements must add up.
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def late_fee_for(balance: Decimal) -> Decimal:
    for upper, fee in LATE_FEE_SLABS:
        if balance <= upper:
            return money(fee)
    return money(LATE_FEE_MAX)


@dataclass
class Txn:
    date: dt.date
    description: str
    amount: Decimal
    credit: bool = False  # True = payment/refund


@dataclass
class Statement:
    id: str
    bank: str
    customer: str
    card_last4: str
    statement_date: dt.date
    due_date: dt.date
    credit_limit: Decimal
    previous_balance: Decimal
    payment_received: Decimal
    paid_late: bool
    txns: list[Txn] = field(default_factory=list)
    purchases: Decimal = Decimal(0)
    interest: Decimal = Decimal(0)
    late_fee: Decimal = Decimal(0)
    gst: Decimal = Decimal(0)
    total_due: Decimal = Decimal(0)
    minimum_due: Decimal = Decimal(0)

    @property
    def masked_card(self) -> str:
        return f"XXXX XXXX XXXX {self.card_last4}"

    def ground_truth(self) -> dict:
        """Correct answers for eval questions (Phase 4)."""
        d = asdict(self)
        d.pop("txns")
        d["masked_card"] = self.masked_card
        return {k: v if isinstance(v, bool) else str(v) for k, v in d.items()}


def compute_totals(s: Statement) -> None:
    unpaid = s.previous_balance - s.payment_received
    s.purchases = money(sum((t.amount for t in s.txns if not t.credit), Decimal(0)))
    s.interest = money(unpaid * MONTHLY_INTEREST_RATE) if unpaid > 0 else money(0)
    s.late_fee = late_fee_for(s.previous_balance) if s.paid_late and unpaid > 0 else money(0)
    s.gst = money((s.interest + s.late_fee) * GST_RATE)
    s.total_due = money(max(unpaid, Decimal(0)) + s.purchases + s.interest + s.late_fee + s.gst)
    s.minimum_due = money(max(s.total_due * MIN_DUE_RATE, min(MIN_DUE_FLOOR, s.total_due)))


def make_statement(rng: random.Random, idx: int) -> Statement:
    stmt_date = dt.date(2026, 1, 15) + dt.timedelta(days=30 * idx)
    prev = money(rng.randrange(0, 60000, 50))
    # Paid in full, half, or only the minimum: the interesting cases for questions.
    payment = money(rng.choice([prev, prev / 2, prev * MIN_DUE_RATE]))
    s = Statement(
        id=f"stmt-{idx + 1:02d}",
        bank=rng.choice(BANKS),
        customer=f"{rng.choice(FIRST)} {rng.choice(LAST)}",
        card_last4=f"{rng.randrange(10000):04d}",
        statement_date=stmt_date,
        due_date=stmt_date + dt.timedelta(days=20),
        credit_limit=money(rng.choice([50000, 100000, 150000, 250000])),
        previous_balance=prev,
        payment_received=payment,
        paid_late=rng.random() < 0.4,
    )
    start = stmt_date - dt.timedelta(days=30)
    if payment > 0:
        s.txns.append(
            Txn(start + dt.timedelta(days=5), "PAYMENT RECEIVED - THANK YOU", payment, True)
        )
    for _ in range(rng.randint(6, 14)):
        name, lo, hi = rng.choice(MERCHANTS)
        day = start + dt.timedelta(days=rng.randint(1, 29))
        s.txns.append(Txn(day, name, money(rng.randint(lo, hi))))
    s.txns.sort(key=lambda t: t.date)
    compute_totals(s)
    return s


def generate(n: int, seed: int = 42) -> list[Statement]:
    rng = random.Random(seed)  # noqa: S311  (fake data, not cryptography)
    return [make_statement(rng, i) for i in range(n)]
