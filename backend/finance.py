from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP


def decimal_value(value):
    try:
        result = Decimal(str(value))
        if not result.is_finite():
            raise ValueError("Financial values must be finite numbers.")
        return result
    except (ArithmeticError, TypeError, ValueError) as error:
        raise ValueError("Financial values must be valid finite numbers.") from error


def money(value):
    return float(decimal_value(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def sum_money(values):
    return money(sum((decimal_value(value) for value in values), Decimal("0")))


def calculate_landed_cost(
    product_cost,
    shipping,
    customs_duty,
    taxes,
    other_costs,
    quantity
):
    costs = [decimal_value(v) for v in (
        product_cost, shipping, customs_duty, taxes, other_costs
    )]
    qty_value = decimal_value(quantity)
    if any(v < 0 for v in costs) or qty_value < 0:
        raise ValueError("Costs and quantity cannot be negative.")
    if qty_value <= 0 or qty_value != qty_value.to_integral_value():
        raise ValueError("Quantity must be greater than zero.")
    total_cost = sum(costs, Decimal("0"))
    per_unit_cost = total_cost / qty_value

    return {
        "total_landed_cost": money(total_cost),
        "landed_cost_per_unit": money(per_unit_cost),
        "quantity": int(qty_value)
    }


def calculate_profit(cost_per_unit, selling_price, quantity=1):
    cost = decimal_value(cost_per_unit)
    price = decimal_value(selling_price)
    qty_value = decimal_value(quantity)

    if cost < 0 or price < 0 or qty_value <= 0 or qty_value != qty_value.to_integral_value():
        raise ValueError("Invalid cost, price, or quantity.")

    profit_per_unit = price - cost
    total_profit = profit_per_unit * qty_value

    margin_percent = (profit_per_unit / price * 100) if price else Decimal("0")
    markup_percent = (profit_per_unit / cost * 100) if cost else None

    return {
        "cost_per_unit": money(cost),
        "selling_price": money(price),
        "profit_per_unit": money(profit_per_unit),
        "total_profit": money(total_profit),
        "margin_percent": money(margin_percent),
        "markup_percent": money(markup_percent) if markup_percent is not None else None,
        "quantity": int(qty_value)
    }


def calculate_selling_price(cost_per_unit, target_margin_percent):
    cost = decimal_value(cost_per_unit)
    margin = decimal_value(target_margin_percent)

    if cost < 0:
        raise ValueError("Cost cannot be negative.")

    if margin < 0 or margin >= 100:
        raise ValueError("Margin must be between 0 and 99.99%.")

    price = cost / (Decimal("1") - margin / Decimal("100"))

    return {
        "cost_per_unit": money(cost),
        "target_margin_percent": money(margin),
        "recommended_selling_price": money(price),
        "expected_profit_per_unit": money(price - cost)
    }


def calculate_break_even(fixed_costs, selling_price, variable_cost_per_unit):
    fixed = decimal_value(fixed_costs)
    price = decimal_value(selling_price)
    variable = decimal_value(variable_cost_per_unit)

    if fixed < 0 or variable < 0 or price < 0:
        raise ValueError("Values cannot be negative.")

    contribution = price - variable

    if contribution <= 0:
        return {
            "break_even_units": None,
            "message": "Selling price must exceed variable cost."
        }

    # Break-even units must round up: rounding to nearest can understate the
    # number of units needed to cover fixed costs.
    units = int((fixed / contribution).quantize(
        Decimal("1"), rounding=ROUND_CEILING
    ))

    return {
        "break_even_units": max(0, units),
        "break_even_revenue": money(max(0, units) * price),
        "contribution_per_unit": money(contribution)
    }
