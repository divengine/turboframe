"""A small shop: open it in examples/lsp/lsp_editor.py and try the language server."""

RATE = 0.21


class Item:
    def __init__(self, name, price):
        self.name = name
        self.price = price


def subtotal(items):
    return sum(item.price for item in items)


def total(items, discount=0.0):
    # TODO: round to cents
    return subtotal(items) * (1 + RATE) * (1 - discount)


basket = [Item("tea", 3.5), Item("cake", 4.25)]
print(total(basket))
