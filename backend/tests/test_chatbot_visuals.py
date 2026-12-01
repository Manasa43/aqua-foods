"""
Comprehensive unit test suite for AquaFoods Minimal Section Preview & Navigation Feature.
Verifies that section requests ("Show inventory", "Show orders", "Show shipments", "Show payments")
return ONLY:
  - Section name
  - Genuine screenshot preview target
  - Instruction: "Click image to view full preview"
  - Navigation button: "Click to go to [Section Name]"
Strictly verifies that KPI cards, charts, and tables are NOT returned.
Verifies RBAC enforcement and route validity.
"""

import os
import sys
import unittest

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.chatbot.visuals import generate_visual_response, match_section


class SectionPreviewAndNavigationTests(unittest.TestCase):
    """Test minimal section preview and navigation responses."""

    def test_show_orders_section(self):
        """Verify 'Show orders' returns minimal section preview."""
        visual = generate_visual_response("Show orders", "order_status", {}, {'role': 'ADMIN'})
        self.assertIsNotNone(visual)
        self.assertEqual(visual['type'], 'section_preview')
        self.assertEqual(visual['section_id'], 'orders')
        self.assertEqual(visual['section_name'], 'Order Operations')
        self.assertEqual(visual['instruction'], 'Click image to view full preview')
        self.assertEqual(visual['button_label'], 'Click to go to Order Operations')
        self.assertEqual(visual['path'], '/orders')
        self.assertEqual(visual['screenshot_target'], 'orders')
        # Strictly verify no KPIs, charts, or tables
        self.assertNotIn('kpis', visual)
        self.assertNotIn('chart', visual)
        self.assertNotIn('table', visual)

    def test_show_inventory_section(self):
        """Verify 'Show inventory' returns minimal section preview."""
        visual = generate_visual_response("Show inventory", "inventory_query", {}, {'role': 'ADMIN'})
        self.assertIsNotNone(visual)
        self.assertEqual(visual['type'], 'section_preview')
        self.assertEqual(visual['section_id'], 'inventory')
        self.assertEqual(visual['section_name'], 'Inventory')
        self.assertEqual(visual['instruction'], 'Click image to view full preview')
        self.assertEqual(visual['button_label'], 'Click to go to Inventory')
        self.assertEqual(visual['path'], '/inventory')
        self.assertNotIn('kpis', visual)
        self.assertNotIn('chart', visual)
        self.assertNotIn('table', visual)

    def test_show_shipments_section(self):
        """Verify 'Show shipments' returns minimal section preview."""
        visual = generate_visual_response("Show shipments", "shipment_tracking", {}, {'role': 'ADMIN'})
        self.assertIsNotNone(visual)
        self.assertEqual(visual['type'], 'section_preview')
        self.assertEqual(visual['section_id'], 'shipments')
        self.assertEqual(visual['section_name'], 'Shipments')
        self.assertEqual(visual['instruction'], 'Click image to view full preview')
        self.assertEqual(visual['button_label'], 'Click to go to Shipments')
        self.assertEqual(visual['path'], '/shipments')
        self.assertNotIn('kpis', visual)
        self.assertNotIn('chart', visual)
        self.assertNotIn('table', visual)

    def test_show_payments_section(self):
        """Verify 'Show payments' returns minimal section preview."""
        visual = generate_visual_response("Show payments", "payment_status", {}, {'role': 'ADMIN'})
        self.assertIsNotNone(visual)
        self.assertEqual(visual['type'], 'section_preview')
        self.assertEqual(visual['section_id'], 'payments')
        self.assertEqual(visual['section_name'], 'Payments')
        self.assertEqual(visual['instruction'], 'Click image to view full preview')
        self.assertEqual(visual['button_label'], 'Click to go to Payments')
        self.assertEqual(visual['path'], '/accounts')
        self.assertEqual(visual['filter'], 'payments')
        self.assertNotIn('kpis', visual)
        self.assertNotIn('chart', visual)
        self.assertNotIn('table', visual)

    def test_show_warehouses_section(self):
        """Verify 'Show warehouses' returns minimal section preview."""
        visual = generate_visual_response("Show warehouses", "warehouse_information", {}, {'role': 'ADMIN'})
        self.assertIsNotNone(visual)
        self.assertEqual(visual['type'], 'section_preview')
        self.assertEqual(visual['section_id'], 'warehouses')
        self.assertEqual(visual['section_name'], 'Warehouses')
        self.assertEqual(visual['instruction'], 'Click image to view full preview')
        self.assertEqual(visual['button_label'], 'Click to go to Warehouses')
        self.assertEqual(visual['path'], '/warehouses')
        self.assertNotIn('kpis', visual)

    def test_show_dashboard_section(self):
        """Verify 'Show dashboard' or 'Show sales summary' returns Dashboard preview."""
        visual = generate_visual_response("Show dashboard", "sales_summary", {}, {'role': 'ADMIN'})
        self.assertIsNotNone(visual)
        self.assertEqual(visual['type'], 'section_preview')
        self.assertEqual(visual['section_id'], 'dashboard')
        self.assertEqual(visual['section_name'], 'Dashboard')
        self.assertEqual(visual['instruction'], 'Click image to view full preview')
        self.assertEqual(visual['button_label'], 'Click to go to Dashboard')
        self.assertEqual(visual['path'], '/dashboard')

    def test_orders_filter_preservation(self):
        """Verify sub-filters like 'pending' or 'today' are attached to the section preview."""
        pending_visual = generate_visual_response("Show pending orders", "order_status", {}, {'role': 'ADMIN'})
        self.assertIsNotNone(pending_visual)
        self.assertEqual(pending_visual['filter'], 'pending')

        today_visual = generate_visual_response("Show today's orders", "order_status", {}, {'role': 'ADMIN'})
        self.assertIsNotNone(today_visual)
        self.assertEqual(today_visual['filter'], 'today')

    def test_rbac_warehouse_person_denied_payments(self):
        """Verify WAREHOUSE_PERSON is denied payments section preview."""
        visual = generate_visual_response("Show payments", "payment_status", {}, {'role': 'WAREHOUSE_PERSON'})
        self.assertIsNone(visual, "WAREHOUSE_PERSON must not receive payments section preview")

    def test_rbac_sales_person_denied_warehouses(self):
        """Verify SALES_PERSON is denied warehouse section preview."""
        visual = generate_visual_response("Show warehouses", "warehouse_information", {}, {'role': 'SALES_PERSON'})
        self.assertIsNone(visual, "SALES_PERSON must not receive warehouse section preview")

    def test_rbac_sales_person_denied_shipments(self):
        """Verify SALES_PERSON is denied shipments section preview."""
        visual = generate_visual_response("Show shipments", "shipment_tracking", {}, {'role': 'SALES_PERSON'})
        self.assertIsNone(visual, "SALES_PERSON must not receive shipments section preview")

    def test_unrelated_questions_return_no_section_preview(self):
        """Verify non-section inquiries return None so normal chatbot answers proceed."""
        visual = generate_visual_response("What does AquaFoods do?", "company_information", {})
        self.assertIsNone(visual)
        visual = generate_visual_response("Hello, how are you?", "conversation", {})
        self.assertIsNone(visual)

    def test_resilience_to_none_and_empty(self):
        """Verify graceful handling of None arguments."""
        self.assertIsNone(generate_visual_response("", "conversation", None))
        self.assertIsNone(generate_visual_response(None, None, None))


if __name__ == '__main__':
    unittest.main()
