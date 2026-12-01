/* eslint-disable react/prop-types */
import OrderTable from './orders/OrderTable'
import InventoryTable from './inventory/InventoryTable'
import WarehouseTable from './warehouses/WarehouseTable'
import ShipmentTable from './shipments/ShipmentTable'
import AccountTable from './accounts/AccountTable'
import InvoiceTable from './invoices/InvoiceTable'
import CustomerTable from './master-data/CustomerTable'
import ProductTable from './master-data/ProductTable'
import UserManagement from './users/UserManagement'

export default function ModuleView({
  active,
  data,
  loading = false,
  error = '',
  onOrderClick,
  onNewOrder,
  onPriceChange,
  onPayment,
  onUpdateShipment,
  onAdvanceShipment,
  onNewShipment,
  canManageShipment,
  onCustomersSynced,
  onCustomerAdded,
  onProductsSynced,
  onInvoicesChanged,
  onDeleteOrderClick,
}) {
  if (active === 'orders') {
    return (
      <OrderTable
        orders={data.orders}
        invoices={data.invoices || []}
        onOrderClick={onOrderClick}
        onNewOrder={onNewOrder}
        onDeleteOrderClick={onDeleteOrderClick}
      />
    )
  }
  if (active === 'inventory') {
    return (
      <InventoryTable
        inventory={data.inventory}
        products={data.products}
        warehouses={data.warehouses}
      />
    )
  }
  if (active === 'warehouses') {
    return (
      <WarehouseTable
        warehouses={data.warehouses}
        inventory={data.inventory}
        products={data.products}
      />
    )
  }
  if (active === 'shipments') {
    return (
      <ShipmentTable
        shipments={data.shipments}
        onUpdateShipment={onUpdateShipment}
        onAdvanceShipment={onAdvanceShipment}
        onNewShipment={onNewShipment}
        canManageShipment={canManageShipment}
      />
    )
  }
  if (active === 'accounts') {
    return (
      <AccountTable
        accounts={data.accounts}
        orders={data.orders}
        payments={data.payments || []}
        invoices={data.invoices || []}
        loading={loading}
        error={error}
        onPayment={onPayment}
        onPaymentsSynced={onInvoicesChanged || onPayment}
      />
    )
  }
  if (active === 'invoices') {
    return (
      <InvoiceTable
        invoices={data.invoices || []}
        onInvoicesChanged={onInvoicesChanged}
      />
    )
  }
  if (active === 'customers') {
    return (
      <CustomerTable
        customers={data.customers}
        onCustomersSynced={onCustomersSynced}
        onCustomerAdded={onCustomerAdded || onCustomersSynced}
      />
    )
  }
  if (active === 'products') {
    return (
      <ProductTable
        products={data.products}
        onPriceChange={onPriceChange}
        onProductsSynced={onProductsSynced}
      />
    )
  }
  if (active === 'users') {
    return <UserManagement />
  }
  return null
}
