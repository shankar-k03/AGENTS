
from decimal import Decimal, ROUND_HALF_UP


def D(value) -> Decimal:
    return Decimal(str(value or 0))


def money(value) -> float:
    return float(D(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def calculate_landed_cost(
    quantity,
    purchase_cost,
    shipping,
    customs,
    local_transport,
    other_costs
):
    quantity = D(quantity)

    if quantity <= 0:
        raise ValueError("Quantity must be greater than zero.")

    purchase_cost = D(purchase_cost)
    shipping = D(shipping)
    customs = D(customs)
    local_transport = D(local_transport)
    other_costs = D(other_costs)

    total = (
        purchase_cost
        + shipping
        + customs
        + local_transport
        + other_costs
    )

    unit_cost = total / quantity

    return {
        "quantity": int(quantity),
        "purchase_cost": money(purchase_cost),
        "shipping": money(shipping),
        "customs": money(customs),
        "local_transport": money(local_transport),
        "other_costs": money(other_costs),
        "total_landed_cost": money(total),
        "landed_cost_per_unit": money(unit_cost)
    }


def calculate_price_scenarios(
    landed_cost_per_unit,
    selling_prices,
    quantity
):
    cost = D(landed_cost_per_unit)
    quantity = D(quantity)

    if cost < 0 or quantity <= 0:
        raise ValueError("Invalid cost or quantity.")

    scenarios = []

    for price in selling_prices:
        price = D(price)

        profit_per_unit = price - cost
        total_profit = profit_per_unit * quantity

        margin = (
            (profit_per_unit / price) * 100
            if price > 0
            else Decimal("0")
        )

        markup = (
            (profit_per_unit / cost) * 100
            if cost > 0
            else Decimal("0")
        )

        scenarios.append({
            "selling_price": money(price),
            "profit_per_unit": money(profit_per_unit),
            "total_profit": money(total_profit),
            "margin_percent": money(margin),
            "markup_percent": money(markup)
        })

    return scenarios


def calculate_break_even(
    fixed_costs,
    selling_price,
    unit_cost
):
    fixed_costs = D(fixed_costs)
    selling_price = D(selling_price)
    unit_cost = D(unit_cost)

    contribution = selling_price - unit_cost

    if contribution <= 0:
        return {
            "break_even_units": None,
            "break_even_revenue": None,
            "message": "Selling price must exceed unit cost."
        }

    units = (fixed_costs / contribution).to_integral_value(
        rounding="ROUND_CEILING"
    )

    return {
        "break_even_units": int(units),
        "break_even_revenue": money(units * selling_price),
        "contribution_per_unit": money(contribution),
        "message": "Break-even calculated."
    }


def calculate_cash_position(
    opening_cash,
    income,
    expenses,
    inventory_investment=0
):
    opening_cash = D(opening_cash)
    income = D(income)
    expenses = D(expenses)
    inventory_investment = D(inventory_investment)

    remaining = (
        opening_cash
        + income
        - expenses
        - inventory_investment
    )

    return {
        "opening_cash": money(opening_cash),
        "income": money(income),
        "expenses": money(expenses),
        "inventory_investment": money(inventory_investment),
        "estimated_cash_remaining": money(remaining)
    }
