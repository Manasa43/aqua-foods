import unittest
try:
    from app.api.routes import app, get_connection, load_master_data
    from app.database.repository import _load_inventory, _save_inventory
except ImportError:
    from backend.app.api.routes import app, get_connection, load_master_data
    from backend.app.database.repository import _load_inventory, _save_inventory


class TestWarehouseInventoryFeatures(unittest.TestCase):
    def setUp(self):
        self.app = app
        self.client = self.app.test_client()

        # Set metadata on INV-001 and INV-003
        conn = get_connection()
        try:
            conn.execute(
                """
                UPDATE inventory
                SET lot_number = 'LOT-2026-A1',
                    pallet_number = 'PLT-08',
                    storage_location = 'Freezer Bay 2'
                WHERE id = 'INV-001'
                """
            )
            conn.execute(
                """
                UPDATE inventory
                SET lot_number = 'LOT-2026-B3',
                    pallet_number = NULL,
                    storage_location = 'Cold Storage 1'
                WHERE id = 'INV-003'
                """
            )
            conn.commit()
        finally:
            conn.close()

    def test_warehouse_products_mapping_and_metadata(self):
        """Verify warehouse-product mapping based on PostgreSQL records and optional metadata."""
        conn = get_connection()
        try:
            # Load inventory through repository
            inventory = _load_inventory(conn)
            inv1 = next(item for item in inventory if item['id'] == 'INV-001')
            self.assertEqual(inv1['lot_number'], 'LOT-2026-A1')
            self.assertEqual(inv1['pallet_number'], 'PLT-08')
            self.assertEqual(inv1['storage_location'], 'Freezer Bay 2')

            inv3 = next(item for item in inventory if item['id'] == 'INV-003')
            self.assertEqual(inv3['lot_number'], 'LOT-2026-B3')
            self.assertIsNone(inv3['pallet_number'])
            self.assertEqual(inv3['storage_location'], 'Cold Storage 1')

            # Check that unassigned metadata remains None
            inv2 = next(item for item in inventory if item['id'] == 'INV-002')
            self.assertIsNone(inv2.get('lot_number'))

            # Check warehouse to products relationship:
            # WH-001 (Kochi Cold Store) must only have products with warehouse_id == 'WH-001'
            wh1_items = [i for i in inventory if i['warehouse_id'] == 'WH-001']
            wh1_product_ids = {i['product_id'] for i in wh1_items}
            self.assertEqual(wh1_product_ids, {'PRD-001', 'PRD-002'})

            # WH-003 (Vizag Distribution Center) must only have PRD-002
            wh3_items = [i for i in inventory if i['warehouse_id'] == 'WH-003']
            self.assertEqual(len(wh3_items), 1)
            self.assertEqual(wh3_items[0]['product_id'], 'PRD-002')

            # Empty warehouse test: if warehouse_id has no inventory, items list must be empty
            empty_wh_items = [i for i in inventory if i['warehouse_id'] == 'WH-NONEXISTENT']
            self.assertEqual(len(empty_wh_items), 0)

        finally:
            conn.close()

    def test_inventory_reorder_level_logic(self):
        """Verify dynamic replenishment threshold calculations: available <= reorder_level."""
        conn = get_connection()
        try:
            inventory = _load_inventory(conn)

            for item in inventory:
                qty = float(item.get('quantity') or 0)
                reserved = max(0.0, float(item.get('reserved') or 0))
                available = max(0.0, round(qty - reserved, 2))
                reorder_threshold = float(item.get('reorder_level') or 0)

                needs_reorder = available <= reorder_threshold

                if item['id'] == 'INV-002':
                    # INV-002: qty 90, reserved 0, reorder 150 -> available 90 <= 150 -> True
                    self.assertTrue(needs_reorder, "INV-002 must trigger low stock replenishment")
                elif item['id'] == 'INV-006':
                    # INV-006: qty 72, reserved 15, reorder 100 -> available 57 <= 100 -> True
                    self.assertTrue(needs_reorder, "INV-006 must trigger low stock replenishment")
                elif item['id'] == 'INV-001':
                    # INV-001: qty ~819.96, reserved ~189, reorder 250 -> available ~630.96 > 250 -> False
                    self.assertFalse(needs_reorder, "INV-001 stock is healthy, must NOT trigger low stock")

        finally:
            conn.close()

    def test_master_data_endpoint_delivers_fresh_inventory(self):
        """Verify GET /api/master-data returns updated inventory and warehouses with metadata."""
        master_data = load_master_data()
        self.assertIn('warehouses', master_data)
        self.assertIn('inventory', master_data)
        self.assertIn('products', master_data)

        warehouses = master_data['warehouses']
        inventory = master_data['inventory']
        products = master_data['products']

        self.assertGreaterEqual(len(warehouses), 4)
        self.assertGreaterEqual(len(inventory), 6)
        self.assertGreaterEqual(len(products), 3)

        # Confirm INV-001 in master_data has lot_number
        inv1 = next(item for item in inventory if item['id'] == 'INV-001')
        self.assertEqual(inv1['lot_number'], 'LOT-2026-A1')


if __name__ == '__main__':
    unittest.main()
