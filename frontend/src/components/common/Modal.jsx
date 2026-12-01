/* eslint-disable react/prop-types */
export default function Modal({ title, children, onClose, className = '' }) {
  return (
    <div
      className="modal-backdrop"
      role="presentation"
      onMouseDown={(event) => event.target === event.currentTarget && onClose()}
    >
      <section className={`price-modal ${className}`.trim()} role="dialog" aria-modal="true">
        <div className="modal-heading">
          <div>
            <p className="kicker">Operations</p>
            <h2>{title}</h2>
          </div>
          <button
            type="button"
            className="close-button"
            onClick={onClose}
            aria-label="Close"
          >
            x
          </button>
        </div>
        {children}
      </section>
    </div>
  )
}
