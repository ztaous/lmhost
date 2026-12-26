TAX = 0.2


def apply_tax(net):
    return round(net * (1 + TAX), 2)


def item_price(net):
    return apply_tax(net)


def shipping_price(weight_kg):
    return apply_tax(4.0 + 1.5 * weight_kg)


def total_price(nets):
    return apply_tax(sum(nets))
