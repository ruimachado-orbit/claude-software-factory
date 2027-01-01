import unittest
from decimal import Decimal

from valores import ler_valor


class Valores(unittest.TestCase):
    def test_simples(self):
        self.assertEqual(ler_valor("0,99"), Decimal("0.99"))

    def test_milhares(self):
        self.assertEqual(ler_valor("1.234,56"), Decimal("1234.56"))


if __name__ == "__main__":
    unittest.main()
