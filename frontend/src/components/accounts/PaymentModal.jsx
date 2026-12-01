/* eslint-disable react/prop-types */
import Modal from '../common/Modal'
import Status from '../common/Status'

const fmt = (val) =>
  Number(val || 0).toLocaleString('en-US', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })

export default function PaymentModal({ account, onClose }) {
  const bal = Number(account?.balance || 0)
  const isSettled = bal <= 0 || account?.status === 'Cleared'

  return (
    <Modal
      title="QuickBooks Payment Information"
      className="payment-modal-container"
      onClose={onClose}
    >
      <div className="payment-simple-card" style={{ padding: '24px', display: 'grid', gap: '16px' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <div>
            <h3 style={{ margin: 0 }}>{account?.customer}</h3>
            <span className="account-code-tag">{account?.id}</span>
          </div>
          <Status value={account?.status || 'Payment due'} />
        </div>

        <div style={{ background: '#f8fafc', padding: '16px', borderRadius: '8px', border: '1px solid var(--line)' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '8px' }}>
            <span style={{ color: 'var(--muted)' }}>Total Invoiced:</span>
            <strong>USD {fmt(account?.invoiced)}</strong>
          </div>
          <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '8px' }}>
            <span style={{ color: 'var(--muted)' }}>Confirmed Paid:</span>
            <strong style={{ color: '#059669' }}>USD {fmt(account?.paid)}</strong>
          </div>
          <div style={{ display: 'flex', justifyContent: 'space-between', borderTop: '1px solid var(--line)', paddingTop: '8px' }}>
            <span style={{ fontWeight: 600 }}>Outstanding Balance:</span>
            <strong style={{ color: isSettled ? '#059669' : '#b45309', fontSize: '1.1rem' }}>
              USD {fmt(bal)}
            </strong>
          </div>
        </div>

        <div
          style={{
            padding: '12px 16px',
            background: '#eff6ff',
            border: '1px solid #bfdbfe',
            borderRadius: '8px',
            fontSize: '0.85rem',
            color: '#1e40af',
            lineHeight: 1.45,
          }}
        >
          <strong>QuickBooks Payment Integration:</strong>
          <p style={{ margin: '6px 0 0 0' }}>
            In accordance with confirmed business decisions, payments originate directly in QuickBooks Online.
            AquaFoods automatically retrieves payments, matches invoices, and recalculates balances upon synchronization.
          </p>
        </div>

        <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: '12px' }}>
          <button type="button" className="primary-action" onClick={onClose}>
            Close
          </button>
        </div>
      </div>
    </Modal>
  )
}
