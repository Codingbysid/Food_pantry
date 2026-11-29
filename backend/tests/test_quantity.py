from decimal import Decimal
import unittest

from services.quantity import (
    QuantityError,
    add_amounts,
    assess_stock,
    canonical_unit,
    dimension,
    estimate_spice_grams,
    from_base,
    has_incompatible_measured_unit,
    interpret_label,
    is_unspecified_quantity,
    packages_to_remaining,
    parse_recipe_amount,
    parse_recipe_amount_details,
    scale_amount,
    stock_fields_from_input,
    subtract_amounts,
    to_base,
)


class QuantityArithmeticTests(unittest.TestCase):
    def test_canonical_units_and_dimensions(self):
        self.assertEqual(canonical_unit("g"), "g")
        self.assertEqual(canonical_unit("grams"), "g")
        self.assertEqual(canonical_unit("kg"), "kg")
        self.assertEqual(canonical_unit("kilograms"), "kg")
        self.assertEqual(canonical_unit("ml"), "ml")
        self.assertEqual(canonical_unit("L"), "L")
        self.assertEqual(canonical_unit("litres"), "L")
        self.assertEqual(canonical_unit("eggs"), "count")
        self.assertEqual(canonical_unit("count"), "count")

        self.assertEqual(dimension("g"), "mass")
        self.assertEqual(dimension("kg"), "mass")
        self.assertEqual(dimension("ml"), "volume")
        self.assertEqual(dimension("L"), "volume")
        self.assertEqual(dimension("cups"), "volume")
        self.assertEqual(dimension("tablespoon"), "volume")
        self.assertEqual(dimension("tsp"), "volume")
        self.assertEqual(dimension("fl oz"), "volume")
        self.assertEqual(dimension("count"), "count")

        with self.assertRaises(QuantityError):
            dimension("pinches")
        with self.assertRaises(QuantityError):
            dimension("bunch")

    def test_to_base_and_from_base(self):
        # Mass
        base_g, fam_mass = to_base(1.5, "kg")
        self.assertEqual(base_g, Decimal("1500"))
        self.assertEqual(fam_mass, "mass")
        amt, unit = from_base(Decimal("1500"), "mass")
        self.assertEqual(amt, Decimal("1.5"))
        self.assertEqual(unit, "kg")

        amt_g, unit_g = from_base(Decimal("450"), "mass")
        self.assertEqual(amt_g, Decimal("450"))
        self.assertEqual(unit_g, "g")

        # Volume
        base_ml, fam_vol = to_base(2, "L")
        self.assertEqual(base_ml, Decimal("2000"))
        self.assertEqual(fam_vol, "volume")
        amt_l, unit_l = from_base(Decimal("2500"), "volume")
        self.assertEqual(amt_l, Decimal("2.5"))
        self.assertEqual(unit_l, "L")

        # Count
        base_cnt, fam_cnt = to_base(6, "eggs")
        self.assertEqual(base_cnt, Decimal("6"))
        self.assertEqual(fam_cnt, "count")
        amt_cnt, unit_cnt = from_base(Decimal("6"), "count")
        self.assertEqual(amt_cnt, Decimal("6"))
        self.assertEqual(unit_cnt, "count")

    def test_add_amounts(self):
        # 1 kg + 250 g = 1.25 kg
        qty, unit = add_amounts("1", "kg", "250", "g")
        self.assertEqual(qty, "1.25")
        self.assertEqual(unit, "kg")

        # 250 g + 500 g = 750 g
        qty, unit = add_amounts("250", "g", "500", "g")
        self.assertEqual(qty, "750")
        self.assertEqual(unit, "g")

        # 1 L + 500 ml = 1.5 L
        qty, unit = add_amounts("1", "L", "500", "ml")
        self.assertEqual(qty, "1.5")
        self.assertEqual(unit, "L")

        # 6 eggs + 2 count = 8 count
        qty, unit = add_amounts("6", "eggs", "2", "count")
        self.assertEqual(qty, "8")
        self.assertEqual(unit, "count")

        # Cross-family addition raises QuantityError
        with self.assertRaises(QuantityError):
            add_amounts("500", "g", "1", "L")

    def test_subtract_amounts(self):
        # 1 L - 250 ml = 750 ml
        qty, unit = subtract_amounts("1", "L", "250", "ml")
        self.assertEqual(qty, "750")
        self.assertEqual(unit, "ml")

        # 1.5 kg - 500 g = 1 kg
        qty, unit = subtract_amounts("1.5", "kg", "500", "g")
        self.assertEqual(qty, "1")
        self.assertEqual(unit, "kg")

        # 6 count - 2 count = 4 count
        qty, unit = subtract_amounts("6", "count", "2", "count")
        self.assertEqual(qty, "4")
        self.assertEqual(unit, "count")

        # Subtracting more than available raises QuantityError
        with self.assertRaises(QuantityError):
            subtract_amounts("2", "count", "5", "count")

    def test_scale_amount(self):
        # 250 g scaled from 2 to 4 servings
        qty, unit = scale_amount("250", "g", 2, 4)
        self.assertEqual(qty, "500")
        self.assertEqual(unit, "g")

        # 500 g scaled from 2 to 4 servings -> 1 kg
        qty, unit = scale_amount("500", "g", 2, 4)
        self.assertEqual(qty, "1")
        self.assertEqual(unit, "kg")

        # Invalid servings raises QuantityError
        with self.assertRaises(QuantityError):
            scale_amount("250", "g", 0, 4)
        with self.assertRaises(QuantityError):
            scale_amount("250", "g", 2, -1)

    def test_packages_to_remaining(self):
        # 2 cartons of 1 L milk
        qty, unit = packages_to_remaining(2, 1, "L")
        self.assertEqual(qty, "2")
        self.assertEqual(unit, "L")

        # 3 packs of 250 g
        qty, unit = packages_to_remaining(3, 250, "g")
        self.assertEqual(qty, "750")
        self.assertEqual(unit, "g")

    def test_interpret_label(self):
        # Approximate: never converted to numbers
        enough = interpret_label("enough")
        self.assertEqual(enough["tracking_mode"], "approximate")
        self.assertIsNone(enough["quantity"])
        self.assertEqual(enough["stock_status"], "enough")

        low = interpret_label("low")
        self.assertEqual(low["tracking_mode"], "approximate")
        self.assertIsNone(low["quantity"])
        self.assertEqual(low["stock_status"], "low")

        out = interpret_label("out")
        self.assertEqual(out["tracking_mode"], "approximate")
        self.assertIsNone(out["quantity"])
        self.assertEqual(out["stock_status"], "out")

        # Exact forms: "500 g rice", "1.5 L milk", "6 eggs"
        rice = interpret_label("500 g rice")
        self.assertEqual(rice["tracking_mode"], "exact")
        self.assertEqual(rice["quantity"], "500")
        self.assertEqual(rice["unit"], "g")
        self.assertEqual(rice["stock_status"], "enough")

        milk = interpret_label("1.5 L milk")
        self.assertEqual(milk["tracking_mode"], "exact")
        self.assertEqual(milk["quantity"], "1.5")
        self.assertEqual(milk["unit"], "L")
        self.assertEqual(milk["stock_status"], "enough")

        eggs = interpret_label("6 eggs")
        self.assertEqual(eggs["tracking_mode"], "exact")
        self.assertEqual(eggs["quantity"], "6")
        self.assertEqual(eggs["unit"], "count")
        self.assertEqual(eggs["stock_status"], "enough")

        # Attached unit: 1L, 500g
        attached_l = interpret_label("1L")
        self.assertEqual(attached_l["tracking_mode"], "exact")
        self.assertEqual(attached_l["quantity"], "1")
        self.assertEqual(attached_l["unit"], "L")

        attached_g = interpret_label("500g")
        self.assertEqual(attached_g["tracking_mode"], "exact")
        self.assertEqual(attached_g["quantity"], "500")
        self.assertEqual(attached_g["unit"], "g")

        # Ambiguous label stays approximate with original label
        ambiguous = interpret_label("about half a jar")
        self.assertEqual(ambiguous["tracking_mode"], "approximate")
        self.assertIsNone(ambiguous["quantity"])
        self.assertEqual(ambiguous["quantity_label"], "about half a jar")

    def test_assess_stock(self):
        # 1. Exact stock is enough: required 250 g, pantry has 500 g
        res = assess_stock(("250", "g"), [{"quantity": "500", "unit": "g", "stock_status": "enough"}])
        self.assertEqual(res["state"], "enough")
        self.assertIsNone(res["shortfall"])

        # 2. Exact stock is short: required 500 g, pantry has 300 g
        res = assess_stock(("500", "g"), [{"quantity": "300", "unit": "g", "stock_status": "enough"}])
        self.assertEqual(res["state"], "short")
        self.assertEqual(res["shortfall"], {"quantity": "200", "unit": "g"})

        # 3. Unit conversion in assessment: required 750 g, pantry has 1 kg
        res = assess_stock(("750", "g"), [{"quantity": "1", "unit": "kg", "stock_status": "enough"}])
        self.assertEqual(res["state"], "enough")

        # 4. Unconvertible vague units (e.g. pinches) vs culinary volume conversions (2 tbsp = 30 ml)
        unparseable = parse_recipe_amount("2", "pinches")
        self.assertIsNone(unparseable)
        res = assess_stock(None, [{"quantity": "500", "unit": "g", "stock_status": "enough"}])
        self.assertEqual(res["state"], "check")

        tbsp_req = parse_recipe_amount("2", "tbsp")
        self.assertEqual(tbsp_req, ("2", "tbsp"))
        res_olive = assess_stock(tbsp_req, [{"quantity": "500", "unit": "ml", "stock_status": "enough"}])
        self.assertEqual(res_olive["state"], "enough")
        qty_after_tbsp, unit_after_tbsp = subtract_amounts("500", "ml", "2", "tbsp")
        self.assertEqual((qty_after_tbsp, unit_after_tbsp), ("470", "ml"))
        qty_after_cup, unit_after_cup = subtract_amounts("500", "ml", "1", "cup")
        self.assertEqual((qty_after_cup, unit_after_cup), ("260", "ml"))
        qty_after_floz, unit_after_floz = subtract_amounts("500", "ml", "2", "fl oz")
        self.assertEqual((qty_after_floz, unit_after_floz), ("440.86", "ml"))

        # 5. Approximate stock check
        res_approx = assess_stock(("250", "g"), [{"stock_status": "enough"}])
        self.assertEqual(res_approx["state"], "check")

        # 6. Out of stock item is not treated as available
        res_out = assess_stock(("250", "g"), [{"stock_status": "out"}])
        self.assertEqual(res_out["state"], "missing")

        # 7. Incompatible unit families (g vs ml) never silently convert; flagged as unit_mismatch
        res_mismatch = assess_stock(
            ("250", "ml"),
            [{"id": "p-yogurt", "tracking_mode": "exact", "quantity": "500", "unit": "g", "stock_status": "enough"}],
        )
        self.assertEqual(res_mismatch["state"], "unit_mismatch")
        self.assertTrue(res_mismatch["unit_mismatch"])
        self.assertEqual(res_mismatch["available"], {"quantity": "500", "unit": "g"})
        with self.assertRaises(QuantityError):
            subtract_amounts("500", "g", "250", "ml")

        # 8. Unknown / missing pantry quantity is never treated as sufficient; flagged as unknown_quantity
        res_unknown = assess_stock(("200", "g"), [{"id": "p-spinach", "stock_status": "unknown", "quantity": None}])
        self.assertEqual(res_unknown["state"], "unknown_quantity")
        self.assertTrue(res_unknown["unknown_quantity"])
        self.assertNotEqual(res_unknown["state"], "enough")

    def test_stock_fields_from_input(self):
        # Setting exact quantity and unit
        fields = stock_fields_from_input({"quantity": "750", "unit": "g"})
        self.assertEqual(fields["tracking_mode"], "exact")
        self.assertEqual(fields["quantity"], "750")
        self.assertEqual(fields["unit"], "g")
        self.assertEqual(fields["stock_status"], "enough")

        # Zero quantity marks item as "out"
        fields_zero = stock_fields_from_input({"quantity": "0", "unit": "g"})
        self.assertEqual(fields_zero["stock_status"], "out")
        self.assertEqual(fields_zero["quantity"], "0")

        # Low threshold (<= 200g of low_stock_threshold)
        fields_low = stock_fields_from_input({
            "quantity": "100",
            "unit": "g",
            "low_stock_threshold": "200",
            "low_stock_unit": "g",
        })
        self.assertEqual(fields_low["stock_status"], "low")

    def test_qualitative_and_unspecified_quantities_are_not_incompatible_measured_units(self):
        for qty, unit in (
            ("to taste", None),
            ("a pinch", None),
            ("2", "pinches"),
            ("as needed", None),
            ("a splash", None),
            ("dash", None),
            ("handful", None),
            (None, None),
        ):
            self.assertTrue(is_unspecified_quantity(qty, unit), f"Expected unspecified for {qty!r}, {unit!r}")
            self.assertFalse(has_incompatible_measured_unit(qty, unit))

        self.assertFalse(is_unspecified_quantity("8", "oz"))
        self.assertTrue(has_incompatible_measured_unit("8", "oz"))

    def test_parenthetical_estimate_parsing_and_spice_estimates(self):
        details_onion = parse_recipe_amount_details("1 medium (approx 100g)", None)
        self.assertEqual(details_onion["display_quantity"], "1 medium (approx 100g)")
        self.assertIsNone(details_onion["primary"])
        self.assertEqual(details_onion["estimated_amount"], "100")
        self.assertEqual(details_onion["estimated_unit"], "g")
        self.assertEqual(parse_recipe_amount("1 medium (approx 100g)", None), ("100", "g"))
        self.assertFalse(has_incompatible_measured_unit("1 medium (approx 100g)", None))

        details_garlic = parse_recipe_amount_details("2 cloves (~10 g)", None)
        self.assertEqual(details_garlic["primary"], ("2", "count"))
        self.assertEqual(details_garlic["estimated_amount"], "10")
        self.assertEqual(details_garlic["estimated_unit"], "g")

        details_cup = parse_recipe_amount_details("1 cup (240ml)", None)
        self.assertEqual(details_cup["primary"], ("1", "cup"))
        self.assertEqual(details_cup["estimated_amount"], "240")
        self.assertEqual(details_cup["estimated_unit"], "ml")

        # Spice estimate is strictly an opt-in helper; assess_stock still flags g vs tsp as unit_mismatch
        mismatch = assess_stock(
            ("1", "tsp"),
            [{"id": "p-turmeric", "tracking_mode": "exact", "quantity": "50", "unit": "g", "stock_status": "enough"}],
        )
        self.assertTrue(mismatch["unit_mismatch"])
        est = estimate_spice_grams("turmeric", "1", "tsp", "g")
        self.assertEqual(est, {"grams": "3", "unit": "g", "label": "Use ~3 g est. (1 tsp)"})
        cumin_est = estimate_spice_grams("cumin powder", "1", "tsp", "g")
        self.assertEqual(cumin_est["grams"], "2.5")


if __name__ == "__main__":
    unittest.main()
