/* eslint-disable react/prop-types */
export default function DashboardMetricCard({
  label,
  value,
  subtext,
  variant = 'default',
  icon = '📊',
  onClick,
}) {
  return (
    <article
      className={`kpi-metric-card ${variant}`}
      onClick={onClick}
      style={{ cursor: onClick ? 'pointer' : 'default' }}
    >
      <div className="kpi-header">
        <span className="kpi-label-text">{label}</span>
        <span className="kpi-icon-pill">{icon}</span>
      </div>
      <div className="kpi-value">{value}</div>
      {subtext && <div className="kpi-subtext">{subtext}</div>}
    </article>
  )
}
