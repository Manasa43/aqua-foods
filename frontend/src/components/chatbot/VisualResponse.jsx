/* eslint-disable react/prop-types */
import ScreenshotPreview from './ScreenshotPreview'

const STATUS_PILL_STYLES = {
  'Approved': { bg: '#ecfdf5', text: '#059669', border: '#a7f3d0' },
  'Pending review': { bg: '#fffbeb', text: '#d97706', border: '#fde68a' },
  'Pending': { bg: '#fffbeb', text: '#d97706', border: '#fde68a' },
  'Rejected': { bg: '#fef2f2', text: '#dc2626', border: '#fecaca' },
  'In Transit': { bg: '#f0f9ff', text: '#0284c7', border: '#bae6fd' },
  'In transit': { bg: '#f0f9ff', text: '#0284c7', border: '#bae6fd' },
  'Out for Delivery': { bg: '#f0fdfa', text: '#0d9488', border: '#99f6e4' },
  'Delivered': { bg: '#ecfdf5', text: '#059669', border: '#a7f3d0' },
  'Completed': { bg: '#ecfdf5', text: '#059669', border: '#a7f3d0' },
  'Ordered': { bg: '#fffbeb', text: '#d97706', border: '#fde68a' },
  'Packed': { bg: '#eef2ff', text: '#6366f1', border: '#c7d2fe' },
  'Low Stock': { bg: '#fef2f2', text: '#dc2626', border: '#fecaca' },
  'In Stock': { bg: '#ecfdf5', text: '#059669', border: '#a7f3d0' },
  'Cleared': { bg: '#ecfdf5', text: '#059669', border: '#a7f3d0' },
  'Open': { bg: '#fffbeb', text: '#d97706', border: '#fde68a' },
}

function StatusBadge({ status }) {
  const normalized = status || 'N/A'
  const style = STATUS_PILL_STYLES[normalized] || { bg: '#f1f5f9', text: '#475569', border: '#e2e8f0' }

  return (
    <span
      className="visual-status-pill"
      style={{
        backgroundColor: style.bg,
        color: style.text,
        borderColor: style.border,
      }}
    >
      <span className="visual-status-dot" style={{ backgroundColor: style.text }} />
      {normalized}
    </span>
  )
}

function SvgDonutChart({ chart }) {
  const { title, data = [] } = chart
  const validData = data.filter((d) => d.value > 0)
  const total = validData.reduce((sum, d) => sum + Number(d.value || 0), 0)

  if (total === 0 || validData.length === 0) {
    return null
  }

  const radius = 38
  const circumference = 2 * Math.PI * radius
  let cumulativePercent = 0

  return (
    <div className="visual-chart-wrap">
      {title && <h5 className="visual-chart-title">{title}</h5>}
      <div className="visual-donut-layout">
        <div className="visual-donut-svg-wrap">
          <svg viewBox="0 0 100 100" width="104" height="104" style={{ transform: 'rotate(-90deg)' }}>
            <circle
              cx="50"
              cy="50"
              r={radius}
              fill="none"
              stroke="#e2e8f0"
              strokeWidth="12"
            />
            {validData.map((item, idx) => {
              const val = Number(item.value || 0)
              const percent = val / total
              const strokeDasharray = `${percent * circumference} ${circumference}`
              const strokeDashoffset = -cumulativePercent * circumference
              cumulativePercent += percent
              const color = item.color || ['#0d9488', '#0284c7', '#f59e0b', '#6366f1'][idx % 4]

              return (
                <circle
                  key={item.label || idx}
                  cx="50"
                  cy="50"
                  r={radius}
                  fill="none"
                  stroke={color}
                  strokeWidth="12"
                  strokeDasharray={strokeDasharray}
                  strokeDashoffset={strokeDashoffset}
                  strokeLinecap="round"
                />
              )
            })}
          </svg>
          <div className="visual-donut-center">
            <strong>{typeof total === 'number' && total % 1 === 0 ? total : total.toFixed(1)}</strong>
            <small>Total</small>
          </div>
        </div>
        <div className="visual-donut-legend">
          {validData.map((item, idx) => {
            const color = item.color || ['#0d9488', '#0284c7', '#f59e0b', '#6366f1'][idx % 4]
            const val = Number(item.value || 0)
            const pct = Math.round((val / total) * 100)
            return (
              <div key={item.label || idx} className="visual-legend-item">
                <span className="visual-legend-swatch" style={{ backgroundColor: color }} />
                <span className="visual-legend-label">{item.label}</span>
                <span className="visual-legend-val">
                  {typeof val === 'number' && val % 1 === 0 ? val : val.toLocaleString()} ({pct}%)
                </span>
              </div>
            )
          })}
        </div>
      </div>
    </div>
  )
}

function SvgBarChart({ chart }) {
  const { title, data = [] } = chart
  if (!data || data.length === 0) return null

  const maxVal = Math.max(...data.map((d) => Number(d.value || 0)), 1)

  return (
    <div className="visual-chart-wrap">
      {title && <h5 className="visual-chart-title">{title}</h5>}
      <div className="visual-bar-list">
        {data.map((item, idx) => {
          const val = Number(item.value || 0)
          const pct = Math.min(100, Math.max(8, Math.round((val / maxVal) * 100)))
          const color = item.color || '#0284c7'

          return (
            <div key={item.label || idx} className="visual-bar-row">
              <span className="visual-bar-label" title={item.label}>{item.label}</span>
              <div className="visual-bar-track">
                <div
                  className="visual-bar-fill"
                  style={{ width: `${pct}%`, backgroundColor: color }}
                />
              </div>
              <span className="visual-bar-val">
                {typeof val === 'number' && val >= 1000 ? val.toLocaleString() : val}
              </span>
            </div>
          )
        })}
      </div>
    </div>
  )
}

export default function VisualResponse({ visual, onNavigate }) {
  if (!visual) return null

  const {
    type,
    title,
    badge,
    filter,
    kpis = [],
    chart,
    table,
    actions = [],
    preview,
    show_screenshot = false,
  } = visual

  const handleKpiClick = (nav) => {
    if (nav && onNavigate) {
      onNavigate(nav)
    }
  }

  const handleRowClick = (nav) => {
    if (nav && onNavigate) {
      onNavigate(nav)
    }
  }

  const handleActionClick = (action) => {
    if (action && onNavigate) {
      onNavigate({ path: action.path, filter: action.filter })
    }
  }

  return (
    <div className={`chatbot-visual-response ${type}`} data-testid="chatbot-visual-response">
      {/* Visual Header */}
      <div className="visual-header">
        <div className="visual-header-title-wrap">
          <span className="visual-type-dot" />
          <h4 className="visual-title">{title || 'Live Operations Intelligence'}</h4>
          {badge && <span className="visual-badge">{badge}</span>}
          {filter && filter !== 'all' && (
            <span className="visual-filter-tag">Filter: {filter}</span>
          )}
        </div>
      </div>

      {/* KPI Metric Cards */}
      {kpis.length > 0 && (
        <div className="visual-kpis-grid">
          {kpis.map((kpi, idx) => {
            const hasNav = Boolean(kpi.nav)
            return (
              <div
                key={idx}
                className={`visual-kpi-card ${kpi.variant || 'default'} ${hasNav ? 'clickable' : ''}`}
                onClick={() => hasNav && handleKpiClick(kpi.nav)}
                role={hasNav ? 'button' : undefined}
                tabIndex={hasNav ? 0 : undefined}
                onKeyDown={(e) => {
                  if (hasNav && (e.key === 'Enter' || e.key === ' ')) {
                    e.preventDefault()
                    handleKpiClick(kpi.nav)
                  }
                }}
                title={hasNav ? `Click to view ${kpi.label} in ${kpi.nav.path}` : undefined}
              >
                <div className="visual-kpi-header">
                  <span className="visual-kpi-label">{kpi.label}</span>
                  {hasNav && <span className="visual-kpi-arrow" aria-hidden="true">→</span>}
                </div>
                <div className="visual-kpi-val">{kpi.value}</div>
                {kpi.subtext && <div className="visual-kpi-sub">{kpi.subtext}</div>}
              </div>
            )
          })}
        </div>
      )}

      {/* Visual Charts */}
      {chart && (
        <div className="visual-chart-container">
          {chart.type === 'donut' ? (
            <SvgDonutChart chart={chart} />
          ) : (
            <SvgBarChart chart={chart} />
          )}
        </div>
      )}

      {/* Compact Data Table */}
      {table && (
        <div className="visual-table-wrap">
          {table.rows && table.rows.length > 0 ? (
            <div className="visual-table-scroll">
              <table className="visual-data-table">
                <thead>
                  <tr>
                    {table.columns.map((col) => (
                      <th key={col.key}>{col.label}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {table.rows.map((row, rIdx) => {
                    const hasNav = Boolean(row.nav)
                    return (
                      <tr
                        key={rIdx}
                        className={hasNav ? 'clickable-row' : ''}
                        onClick={() => hasNav && handleRowClick(row.nav)}
                        title={hasNav ? `Click to inspect record in ${row.nav.path}` : undefined}
                      >
                        {table.columns.map((col) => {
                          const val = row[col.key]
                          if (col.key === 'status') {
                            return (
                              <td key={col.key}>
                                <StatusBadge status={val} />
                              </td>
                            )
                          }
                          if (col.key === 'id') {
                            return (
                              <td key={col.key}>
                                <span className="visual-table-id-link">
                                  {val}
                                  {hasNav && <span className="mini-arrow"> ↗</span>}
                                </span>
                              </td>
                            )
                          }
                          return (
                            <td key={col.key}>
                              {val !== undefined && val !== null ? String(val) : '—'}
                            </td>
                          )
                        })}
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="visual-table-empty">
              <span>{table.emptyText || 'No records found matching criteria.'}</span>
            </div>
          )}
          {table.note && <div className="visual-table-note">{table.note}</div>}
        </div>
      )}

      {/* Interactive Navigation Actions */}
      {actions.length > 0 && (
        <div className="visual-actions-bar">
          {actions.map((act, aIdx) => (
            <button
              key={aIdx}
              type="button"
              className={`visual-action-btn ${act.primary ? 'primary' : 'secondary'}`}
              onClick={() => handleActionClick(act)}
            >
              <span>{act.label}</span>
              <svg width="13" height="13" viewBox="0 0 20 20" fill="currentColor">
                <path fillRule="evenodd" d="M10.293 3.293a1 1 0 011.414 0l6 6a1 1 0 010 1.414l-6 6a1 1 0 01-1.414-1.414L14.586 11H3a1 1 0 110-2h11.586l-4.293-4.293a1 1 0 010-1.414z" clipRule="evenodd" />
              </svg>
            </button>
          ))}
        </div>
      )}

      {/* Genuine Screenshot / Image Preview Component */}
      {preview && (
        <ScreenshotPreview
          preview={preview}
          showScreenshot={show_screenshot}
          onNavigate={onNavigate}
        />
      )}
    </div>
  )
}
