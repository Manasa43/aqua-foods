/* eslint-disable react/prop-types */
export default function Status({ value, label }) {
  const normalizedClass = (value || '').toLowerCase().replaceAll(' ', '-')
  return (
    <span className={`status ${normalizedClass}`}>
      <span />
      {label || value}
    </span>
  )
}
