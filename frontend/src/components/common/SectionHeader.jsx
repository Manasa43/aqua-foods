/* eslint-disable react/prop-types */
export default function SectionHeader({ count, action, alert }) {
  return (
    <div className="section-toolbar">
      <div>
        <span className="record-count">{count} records</span>
        <span className="sync-label">{alert || 'Live operations data'}</span>
      </div>
      {action && (
        <button type="button" className="quiet-button" onClick={action.onClick}>
          + {action.label}
        </button>
      )}
    </div>
  )
}
