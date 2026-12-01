/* eslint-disable react/prop-types */
export default function Status({ value }) {
  const normalizedClass = (value || '').toLowerCase().replaceAll(' ', '-')
  return (
    <span className={`status ${normalizedClass}`}>
      <span />
      {value}
    </span>
  )
}
