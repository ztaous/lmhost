TAX = 0.2


def item_price(net):
    return round(net * (1 + TAX), 2)


def shipping_price(weight_kg):
    net = 4.0 + 1.5 * weight_kg
    return round(net * (1 + TAX), 2)


def total_price(nets):
    net = sum(nets)
    return round(net * (1 + TAX), 2)
