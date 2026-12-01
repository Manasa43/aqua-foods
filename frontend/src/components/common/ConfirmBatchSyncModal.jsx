/* eslint-disable react/prop-types */
import Modal from './Modal'

/**
 * ConfirmBatchSyncModal
 * Requires explicit administrator confirmation before executing batch
 * invoice synchronization or batch payment synchronization with QuickBooks Online.
 */
export default function ConfirmBatchSyncModal({
  isOpen,
  title,
  category,
  description,
  impactDetails = [],
  confirmLabel = 'Confirm & Synchronize',
  isLoading = false,
  error = '',
  onConfirm,
  onCancel,
}) {
  if (!isOpen) return null

  return (
    <Modal title={title} onClose={isLoading ? () => {} : onCancel}>
      <div style={{ display: 'grid', gap: '16px', padding: '10px 4px 6px' }}>
        {/* Category Header Badge */}
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '10px' }}>
          <span
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: '6px',
              padding: '4px 10px',
              borderRadius: '20px',
              fontSize: '0.74rem',
              fontWeight: 700,
              letterSpacing: '0.06em',
              textTransform: 'uppercase',
              background: '#e0f2fe',
              color: '#0369a1',
              border: '1px solid #bae6fd',
            }}
          >
            <span>⚡</span> {category || 'QuickBooks Integration'}
          </span>
          <span style={{ fontSize: '0.75rem', color: 'var(--muted)' }}>
            Admin Action
          </span>
        </div>

        {/* Description */}
        <p style={{ margin: 0, fontSize: '0.9rem', color: '#1e293b', lineHeight: 1.5 }}>
          {description}
        </p>

        {/* Impact Highlights */}
        {impactDetails.length > 0 && (
          <div
            style={{
              background: '#f8fafc',
              border: '1px solid #e2e8f0',
              borderRadius: '8px',
              padding: '12px 14px',
            }}
          >
            <span
              style={{
                display: 'block',
                fontSize: '0.72rem',
                fontWeight: 700,
                textTransform: 'uppercase',
                color: '#64748b',
                letterSpacing: '0.05em',
                marginBottom: '8px',
              }}
            >
              Batch Execution Scope &amp; Impact
            </span>
            <ul style={{ margin: 0, paddingLeft: '18px', fontSize: '0.82rem', color: '#334155', lineHeight: 1.5 }}>
              {impactDetails.map((detail, idx) => (
                <li key={idx} style={{ marginBottom: idx === impactDetails.length - 1 ? 0 : '4px' }}>
                  {detail}
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* Warning / Safety Notice */}
        <div
          style={{
            background: '#fffbeb',
            border: '1px solid #fef3c7',
            borderRadius: '6px',
            padding: '10px 12px',
            fontSize: '0.78rem',
            color: '#92400e',
            display: 'flex',
            alignItems: 'flex-start',
            gap: '8px',
          }}
        >
          <span style={{ fontSize: '1rem', lineHeight: 1 }}>ℹ️</span>
          <span>
            This operation communicates directly with your connected Intuit QuickBooks Online Sandbox. Historical payments and existing database records will not be modified or overwritten.
          </span>
        </div>

        {/* Error message if execution fails */}
        {error && (
          <div className="alert" style={{ margin: 0, fontSize: '0.85rem' }}>
            {error}
          </div>
        )}

        {/* Modal Actions */}
        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '10px', marginTop: '10px' }}>
          <button
            type="button"
            className="secondary-action"
            onClick={onCancel}
            disabled={isLoading}
          >
            Cancel
          </button>
          <button
            type="button"
            className="primary-action"
            onClick={onConfirm}
            disabled={isLoading}
            style={{ minWidth: '150px' }}
          >
            {isLoading ? 'Synchronizing...' : confirmLabel}
          </button>
        </div>
      </div>
    </Modal>
  )
}

