/* eslint-disable react/prop-types */
import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { getSectionScreenshot } from './sectionScreenshots'

/**
 * Reusable Minimal Section Preview Component.
 * STRICTLY DISPLAYS ONLY:
 * 1. Section name
 * 2. One actual screenshot/image preview of that section from AquaFoods
 * 3. One simple instruction: "Click image to view full preview"
 * 4. One navigation button: "Click to go to [Section Name]"
 *
 * NO KPI cards, NO charts, NO tables, NO summaries, NO extra text.
 */
export default function SectionPreview({ visual, onNavigate }) {
  const [fullSizeOpen, setFullSizeOpen] = useState(false)
  const [windowMode, setWindowMode] = useState('normal') // 'normal' | 'maximized' | 'minimized'
  const [imageDimensions, setImageDimensions] = useState({ width: '100%', height: '100%' })

  const modalRef = useRef(null)
  const headerRef = useRef(null)

  const sectionId = visual?.section_id || visual?.screenshot_target || 'orders'
  const sectionName = visual?.section_name || 'Section'
  const path = visual?.path || `/${sectionId}`
  const filter = visual?.filter

  const imageSrc = getSectionScreenshot(sectionId)

  // Dynamically calculate available image space after accounting for top toolbar
  useEffect(() => {
    if (!fullSizeOpen) return

    const updateDimensions = () => {
      if (windowMode === 'minimized') {
        setImageDimensions({ width: '100%', height: '100%' })
        return
      }

      // Height of toolbar (48px standard)
      const headerH = headerRef.current ? headerRef.current.offsetHeight : 48

      let availW = 0
      let availH = 0

      if (windowMode === 'maximized') {
        // Maximized mode: 95vw width and 90vh height
        availW = Math.max(280, window.innerWidth * 0.95)
        availH = Math.max(180, window.innerHeight * 0.90 - headerH)
      } else {
        // Normal mode: min(92vw, 1240px) width and min(86vh, 820px) height
        const modalW = Math.min(window.innerWidth * 0.92, 1240)
        const modalH = Math.min(window.innerHeight * 0.86, 820)
        availW = Math.max(280, modalW)
        availH = Math.max(180, modalH - headerH)
      }

      // Screenshot has 16:9 aspect ratio (1.77778)
      const targetRatio = 16 / 9
      let finalW
      let finalH

      if (availW / availH > targetRatio) {
        // Height is the limiting factor -> occupy full available height
        finalH = Math.floor(availH)
        finalW = Math.floor(availH * targetRatio)
      } else {
        // Width is the limiting factor -> occupy full available width
        finalW = Math.floor(availW)
        finalH = Math.floor(availW / targetRatio)
      }

      setImageDimensions({
        width: `${finalW}px`,
        height: `${finalH}px`,
      })
    }

    updateDimensions()
    const rafId = requestAnimationFrame(updateDimensions)
    const timerId = setTimeout(updateDimensions, 220)

    window.addEventListener('resize', updateDimensions)
    return () => {
      cancelAnimationFrame(rafId)
      clearTimeout(timerId)
      window.removeEventListener('resize', updateDimensions)
    }
  }, [fullSizeOpen, windowMode])

  // ESC key closes full size modal
  useEffect(() => {
    if (!fullSizeOpen) return
    const handleKeyDown = (e) => {
      if (e.key === 'Escape') setFullSizeOpen(false)
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [fullSizeOpen])

  const handleOpenPreview = () => {
    setWindowMode('normal')
    setFullSizeOpen(true)
  }

  const handleNavigate = () => {
    setFullSizeOpen(false)
    if (onNavigate) {
      onNavigate({ path, filter })
    }
  }

  const modalContent = fullSizeOpen && (
    <div
      className={`section-fullsize-backdrop ${windowMode === 'minimized' ? 'is-minimized' : ''} ${windowMode === 'maximized' ? 'is-maximized' : ''}`}
      onClick={(e) => {
        if (e.target === e.currentTarget && windowMode !== 'minimized') {
          setFullSizeOpen(false)
        }
      }}
      role="dialog"
      aria-modal={windowMode !== 'minimized'}
      aria-label={`${sectionName} Preview`}
    >
      <div
        ref={modalRef}
        className={`section-fullsize-modal mode-${windowMode}`}
        onClick={(e) => e.stopPropagation()}
      >
        {/* Window Header */}
        <div
          ref={headerRef}
          className="section-fullsize-header"
          onDoubleClick={() => {
            if (windowMode === 'normal') setWindowMode('maximized')
            else if (windowMode === 'maximized') setWindowMode('normal')
            else if (windowMode === 'minimized') setWindowMode('normal')
          }}
        >
          <div className="section-fullsize-title-group">
            <span className="section-fullsize-dot" />
            <h4>
              {windowMode === 'minimized'
                ? sectionName
                : `${sectionName} — Full Application Preview`}
            </h4>
          </div>

          <div className="section-fullsize-actions">
            {windowMode !== 'minimized' && (
              <button
                type="button"
                className="section-fullsize-nav-btn"
                onClick={handleNavigate}
              >
                Click to go to {sectionName} →
              </button>
            )}

            {/* Professional Window-Style Controls: Minimize, Restore/Maximize, Close */}
            <div className="section-window-controls" role="toolbar" aria-label="Window controls">
              {/* Minimize Button */}
              {windowMode !== 'minimized' && (
                <button
                  type="button"
                  className="section-window-btn"
                  onClick={() => setWindowMode('minimized')}
                  aria-label="Minimize"
                  title="Minimize into small floating window"
                >
                  <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">
                    <path d="M2 9h8" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
                  </svg>
                </button>
              )}

              {/* Restore Button (when maximized or minimized) */}
              {(windowMode === 'maximized' || windowMode === 'minimized') && (
                <button
                  type="button"
                  className="section-window-btn"
                  onClick={() => setWindowMode('normal')}
                  aria-label="Restore"
                  title="Restore window size"
                >
                  <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">
                    <rect x="1.5" y="3.5" width="6.5" height="6.5" rx="1" fill="none" stroke="currentColor" strokeWidth="1.4" />
                    <path d="M4 3.5V2a1 1 0 0 1 1-1h5a1 1 0 0 1 1 1v5a1 1 0 0 1-1 1H8.5" fill="none" stroke="currentColor" strokeWidth="1.4" />
                  </svg>
                </button>
              )}

              {/* Maximize Button (when normal or minimized) */}
              {(windowMode === 'normal' || windowMode === 'minimized') && (
                <button
                  type="button"
                  className="section-window-btn"
                  onClick={() => setWindowMode('maximized')}
                  aria-label="Maximize"
                  title="Maximize to fill screen"
                >
                  <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">
                    <rect x="2" y="2" width="8" height="8" rx="1.2" fill="none" stroke="currentColor" strokeWidth="1.5" />
                  </svg>
                </button>
              )}

              {/* Close Button */}
              <button
                type="button"
                className="section-window-btn close-btn"
                onClick={() => setFullSizeOpen(false)}
                aria-label="Close"
                title="Close preview (Esc)"
              >
                <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">
                  <path d="M2.5 2.5l7 7M9.5 2.5l-7 7" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
                </svg>
              </button>
            </div>
          </div>
        </div>

        {/* Window Body: Full Uncropped Image occupying maximum available space */}
        <div
          className="section-fullsize-body"
          onClick={windowMode === 'minimized' ? () => setWindowMode('normal') : undefined}
          title={windowMode === 'minimized' ? 'Click to restore full preview' : undefined}
        >
          <div
            className="section-fullsize-img-container"
            style={
              windowMode !== 'minimized'
                ? {
                    width: imageDimensions.width,
                    height: imageDimensions.height,
                    maxWidth: '100%',
                    maxHeight: '100%',
                  }
                : { width: '100%', height: '100%' }
            }
          >
            <img
              src={imageSrc}
              alt={`${sectionName} Full Screenshot`}
              className="section-fullsize-img"
              style={{
                width: '100%',
                height: '100%',
                objectFit: 'contain',
                objectPosition: 'center',
                display: 'block',
              }}
            />
          </div>
        </div>
      </div>
    </div>
  )

  return (
    <div className="section-preview-card" data-testid="section-preview-card">
      {/* 1. Section Name */}
      <h3 className="section-preview-name">{sectionName}</h3>

      {/* 2. One Actual Screenshot / Image Preview */}
      <div
        className="section-preview-image-box"
        onClick={handleOpenPreview}
        role="button"
        tabIndex={0}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault()
            handleOpenPreview()
          }
        }}
        title="Click image to view full preview"
      >
        <img
          src={imageSrc}
          alt={`${sectionName} preview`}
          className="section-preview-img"
        />
        <div className="section-preview-hover-hint">
          <span>🔍 Click to view full preview</span>
        </div>
      </div>

      {/* 3. One Simple Instruction */}
      <p className="section-preview-instruction">Click image to view full preview</p>

      {/* 4. One Navigation Button */}
      <button
        type="button"
        className="section-preview-button"
        onClick={handleNavigate}
        title={`Go to ${sectionName}`}
      >
        Click to go to {sectionName}
      </button>

      {/* Portal to document.body for true full-screen overlay */}
      {fullSizeOpen && typeof document !== 'undefined'
        ? createPortal(modalContent, document.body)
        : null}
    </div>
  )
}
