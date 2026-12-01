/* eslint-disable react/prop-types */
import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { sendChatMessage } from '../../services/api'
import SectionPreview from './SectionPreview'
import './Chatbot.css'

const SUGGESTIONS = [
  'Show inventory',
  'Show orders',
  'Show shipments',
  'Show payments',
  'Show warehouses',
  'Show dashboard',
]

function BotIcon({ size = 26, className = '' }) {
  return (
    <svg
      className={className}
      width={size}
      height={size}
      viewBox="0 0 32 32"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      aria-hidden="true"
    >
      {/* Outer audio / neural pulse ring */}
      <circle cx="16" cy="16" r="15" fill="none" stroke="currentColor" strokeWidth="1" strokeOpacity="0.15" />

      {/* Antenna with glowing beacon */}
      <path d="M16 7V3" stroke="#71d39b" strokeWidth="2" strokeLinecap="round" />
      <circle cx="16" cy="3" r="2.2" fill="#e77d47" />

      {/* Headset top arch */}
      <path
        d="M7 16C7 11.0294 11.0294 7 16 7C20.9706 7 25 11.0294 25 16"
        stroke="#71d39b"
        strokeWidth="1.8"
        strokeLinecap="round"
      />

      {/* Bot Head Body */}
      <rect
        x="6"
        y="9.5"
        width="20"
        height="16.5"
        rx="7"
        fill="#ffffff"
        stroke="#0d9488"
        strokeWidth="1.6"
      />

      {/* Headphone Ear Cushions */}
      <rect x="3.5" y="13.5" width="3" height="8" rx="1.5" fill="#0284c7" />
      <rect x="25.5" y="13.5" width="3" height="8" rx="1.5" fill="#0284c7" />

      {/* High-tech Curved Visor Screen */}
      <rect x="8.5" y="12.5" width="15" height="10" rx="4" fill="#132a2e" />

      {/* Friendly Glowing Expressive Eyes */}
      <ellipse cx="12.2" cy="16.8" rx="1.8" ry="2.2" fill="#5eead4" />
      <ellipse cx="19.8" cy="16.8" rx="1.8" ry="2.2" fill="#5eead4" />

      {/* Eye Reflection Catchlights */}
      <circle cx="12.9" cy="16" r="0.65" fill="#ffffff" />
      <circle cx="20.5" cy="16" r="0.65" fill="#ffffff" />

      {/* Friendly Voice Wave / Smile */}
      <path
        d="M14 20C14.7 20.8 17.3 20.8 18 20"
        stroke="#5eead4"
        strokeWidth="1.3"
        strokeLinecap="round"
      />
    </svg>
  )
}

function UserIcon({ size = 14, className = '' }) {
  return (
    <svg
      className={className}
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2" />
      <circle cx="12" cy="7" r="4" />
    </svg>
  )
}

function SendIcon({ size = 16, className = '' }) {
  return (
    <svg
      className={className}
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <line x1="22" y1="2" x2="11" y2="13" />
      <polygon points="22 2 15 22 11 13 2 9 22 2" fill="currentColor" />
    </svg>
  )
}

function renderFormattedText(text) {
  if (!text) return null

  const lines = text.split('\n')
  const elements = []
  let listItems = []
  let keyCounter = 0

  const flushList = () => {
    if (listItems.length > 0) {
      elements.push(
        <ul key={`ul-${keyCounter++}`}>
          {listItems.map((item, idx) => (
            <li key={idx}>{parseInline(item)}</li>
          ))}
        </ul>
      )
      listItems = []
    }
  }

  const parseInline = (lineText) => {
    const parts = []
    let remaining = lineText
    let idx = 0

    while (remaining.length > 0) {
      const boldMatch = remaining.match(/\*\*(.*?)\*\*/)
      const codeMatch = remaining.match(/`([^`]+)`/)

      const firstMatch = [
        boldMatch ? { type: 'bold', index: boldMatch.index, len: boldMatch[0].length, content: boldMatch[1] } : null,
        codeMatch ? { type: 'code', index: codeMatch.index, len: codeMatch[0].length, content: codeMatch[1] } : null,
      ].filter(Boolean).sort((a, b) => a.index - b.index)[0]

      if (!firstMatch) {
        parts.push(remaining)
        break
      }

      if (firstMatch.index > 0) {
        parts.push(remaining.substring(0, firstMatch.index))
      }

      if (firstMatch.type === 'bold') {
        parts.push(<strong key={`b-${idx++}`}>{firstMatch.content}</strong>)
      } else if (firstMatch.type === 'code') {
        parts.push(<code key={`c-${idx++}`}>{firstMatch.content}</code>)
      }

      remaining = remaining.substring(firstMatch.index + firstMatch.len)
    }

    return parts
  }

  for (let i = 0; i < lines.length; i++) {
    const rawLine = lines[i].trim()

    if (!rawLine) {
      flushList()
      continue
    }

    if (rawLine.startsWith('- ') || rawLine.startsWith('* ')) {
      listItems.push(rawLine.substring(2))
    } else if (rawLine.startsWith('### ')) {
      flushList()
      elements.push(
        <h4 key={`h4-${keyCounter++}`} style={{ margin: '8px 0 4px', fontSize: '0.9rem' }}>
          {parseInline(rawLine.substring(4))}
        </h4>
      )
    } else {
      flushList()
      elements.push(
        <p key={`p-${keyCounter++}`}>
          {parseInline(rawLine)}
        </p>
      )
    }
  }

  flushList()
  return elements
}

export default function Chatbot() {
  const navigate = useNavigate()
  const [isOpen, setIsOpen] = useState(false)
  const [isExpanded, setIsExpanded] = useState(false)
  const [showWelcome, setShowWelcome] = useState(false)
  const [input, setInput] = useState('')
  const [messages, setMessages] = useState([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)
  const [lastQuery, setLastQuery] = useState('')

  const messagesEndRef = useRef(null)
  const inputRef = useRef(null)
  const messageIdRef = useRef(0)
  const isOpenRef = useRef(isOpen)
  const dismissedRef = useRef(false)

  // Keep track of isOpen state in a ref
  useEffect(() => {
    isOpenRef.current = isOpen
    if (isOpen) {
      setShowWelcome(false)
      dismissedRef.current = true
    }
  }, [isOpen])

  // Welcome popup timer: show welcome message after 2.5 seconds
  useEffect(() => {
    const timer = setTimeout(() => {
      if (!isOpenRef.current && !dismissedRef.current) {
        setShowWelcome(true)
      }
    }, 2500)

    return () => clearTimeout(timer)
  }, [])

  // Auto-dismiss: chatbot popup lasts only 5 seconds once shown
  useEffect(() => {
    if (!showWelcome) return undefined

    const dismissTimer = setTimeout(() => {
      setShowWelcome(false)
      dismissedRef.current = true
    }, 3000)

    return () => clearTimeout(dismissTimer)
  }, [showWelcome])

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }

  useEffect(() => {
    if (isOpen) {
      scrollToBottom()
      setTimeout(() => inputRef.current?.focus(), 150)
    }
  }, [isOpen, messages, loading])

  const handleOpenChat = () => {
    setShowWelcome(false)
    dismissedRef.current = true
    setIsOpen(true)
  }

  const handleCloseChat = () => {
    setIsOpen(false)
  }

  const handleDismissWelcome = (e) => {
    if (e) e.stopPropagation()
    setShowWelcome(false)
    dismissedRef.current = true
  }

  const handleVisualNavigate = (nav) => {
    if (!nav || !nav.path) return
    navigate(nav.path, {
      state: {
        filter: nav.filter,
        orderId: nav.orderId,
        shipmentId: nav.shipmentId,
      },
    })
  }

  const handleSend = async (messageText) => {
    const query = (messageText || input).trim()
    if (!query || loading) return

    setInput('')
    setError(null)
    setLastQuery(query)

    messageIdRef.current += 1
    const userMessage = {
      id: `msg-${messageIdRef.current}`,
      sender: 'user',
      text: query,
      time: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
    }

    const updatedMessages = [...messages, userMessage]
    setMessages(updatedMessages)
    setLoading(true)

    const historyPayload = messages.slice(-12).map((m) => ({
      role: m.sender === 'user' ? 'user' : 'assistant',
      content: m.text,
    }))

    try {
      const data = await sendChatMessage(query, historyPayload)
      messageIdRef.current += 1
      const assistantMessage = {
        id: `msg-${messageIdRef.current}`,
        sender: 'assistant',
        text: data.response || "I couldn't process that query. Please try again.",
        visual: data.visual || null,
        time: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
      }
      setMessages((prev) => [...prev, assistantMessage])
    } catch (err) {
      setError(err.message || 'Unable to connect to assistant backend.')
    } finally {
      setLoading(false)
    }
  }

  const handleClear = () => {
    setMessages([])
    setError(null)
    setInput('')
  }

  const handleKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      handleSend()
    }
  }

  return (
    <aside className="chatbot-wrapper" aria-label="AI Operations Chatbot">
      {!isOpen ? (
        <div className="chatbot-trigger-container">
          {showWelcome && (
            <div
              className="chatbot-welcome-popup"
              role="dialog"
              aria-label="Welcome from AI Assistant"
            >
              <button
                type="button"
                className="chatbot-welcome-popup-close"
                onClick={handleDismissWelcome}
                aria-label="Close welcome message"
                title="Close"
              >
                ✕
              </button>
              <div
                className="chatbot-welcome-popup-body"
                onClick={handleOpenChat}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault()
                    handleOpenChat()
                  }
                }}
              >
                <div className="chatbot-welcome-popup-avatar" aria-hidden="true">
                  <BotIcon size={24} />
                </div>
                <div className="chatbot-welcome-popup-text">
                  <p className="chatbot-welcome-popup-title">
                    Hey! 👋 I&apos;m your AquaFoods AI Assistant.
                  </p>
                  <p className="chatbot-welcome-popup-sub">
                    How can I help?
                  </p>
                  <span className="chatbot-welcome-popup-cta">
                    Click to ask a question &rarr;
                  </span>
                </div>
              </div>
              <div className="chatbot-welcome-popup-arrow" />
            </div>
          )}

          <button
            type="button"
            id="chat-toggle-btn"
            className="chatbot-trigger-circular"
            onClick={handleOpenChat}
            aria-expanded="false"
            aria-controls="chat-window"
            aria-label="AI Assistant"
            title="AI Assistant"
          >
            <div className="chatbot-trigger-icon-wrap" aria-hidden="true">
              <BotIcon size={30} />
            </div>
            <span className="chatbot-trigger-status-dot" title="Live data connected" />
            <span className="chatbot-tooltip" role="tooltip">
              AI Assistant
            </span>
          </button>
        </div>
      ) : (
        <section
          id="chat-window"
          className={`chatbot-panel ${isExpanded ? 'expanded' : ''}`}
          role="region"
          aria-label="Operations Assistant Chat Window"
        >
          <header className="chatbot-header">
            <div className="chatbot-header-brand">
              <div className="chatbot-avatar" aria-hidden="true">
                <BotIcon size={24} />
              </div>
              <div className="chatbot-header-info">
                <h3>AquaFoods AI Assistant</h3>
                <span className="chatbot-header-status">
                  <span className="status-dot" /> PostgreSQL Live Connected
                </span>
              </div>
            </div>
            <div className="chatbot-header-actions">
              <button
                type="button"
                id="chat-expand-btn"
                className="chatbot-btn-icon"
                onClick={() => setIsExpanded((prev) => !prev)}
                title={isExpanded ? 'Standard view' : 'Expanded visual view'}
                aria-label={isExpanded ? 'Standard view' : 'Expanded visual view'}
              >
                {isExpanded ? '⤡' : '⤢'}
              </button>
              <button
                type="button"
                id="chat-clear-btn"
                className="chatbot-btn-icon"
                onClick={handleClear}
                title="Clear conversation"
                aria-label="Clear conversation"
              >
                ↺
              </button>
              <button
                type="button"
                id="chat-close-btn"
                className="chatbot-btn-icon"
                onClick={handleCloseChat}
                title="Close chat"
                aria-label="Close chat"
              >
                ✕
              </button>
            </div>
          </header>

          <div className="chatbot-messages" tabIndex={0} aria-live="polite">
            <div className="chatbot-welcome">
              <div className="chatbot-welcome-badge">
                <BotIcon size={16} /> Operations Intelligence
              </div>
              <p>
                👋 Hello! I am your <strong>AquaFoods AI Assistant</strong>. I can query real-time warehouses, stock levels, active orders, shipments, customer records, and system modules.
              </p>
              <span className="chatbot-chips-label">Suggested Inquiries</span>
              <div className="chatbot-chips">
                {SUGGESTIONS.map((s) => (
                  <button
                    key={s}
                    type="button"
                    className="chatbot-chip"
                    onClick={() => handleSend(s)}
                  >
                    {s}
                  </button>
                ))}
              </div>
            </div>

            {messages.map((msg) => (
              <div key={msg.id} className={`chat-msg ${msg.sender}`}>
                <div className="chat-bubble-container">
                  {msg.sender === 'assistant' && (
                    <div className="chat-msg-avatar assistant-avatar" aria-hidden="true" title="AI Assistant">
                      <BotIcon size={18} />
                    </div>
                  )}
                  <div className={`chat-bubble ${msg.visual ? 'has-section-preview' : ''}`}>
                    {msg.sender === 'assistant' && msg.visual && msg.visual.type === 'section_preview' ? (
                      <SectionPreview
                        visual={msg.visual}
                        onNavigate={handleVisualNavigate}
                      />
                    ) : (
                      msg.sender === 'assistant' ? renderFormattedText(msg.text) : msg.text
                    )}
                  </div>
                  {msg.sender === 'user' && (
                    <div className="chat-msg-avatar user-avatar-badge" aria-hidden="true" title="You">
                      <UserIcon size={14} />
                    </div>
                  )}
                </div>
                <span className="chat-time">{msg.time}</span>
              </div>
            ))}

            {loading && (
              <div className="chat-msg assistant">
                <div className="chat-bubble-container">
                  <div className="chat-msg-avatar assistant-avatar" aria-hidden="true">
                    <BotIcon size={18} />
                  </div>
                  <div className="chat-loading" aria-label="Assistant is thinking">
                    <span />
                    <span />
                    <span />
                  </div>
                </div>
              </div>
            )}

            {error && (
              <div className="chat-error-banner" role="alert">
                <span>{error}</span>
                <button type="button" onClick={() => handleSend(lastQuery)}>
                  Retry
                </button>
              </div>
            )}

            <div ref={messagesEndRef} />
          </div>

          <footer className="chatbot-footer">
            <form
              className="chatbot-input-form"
              onSubmit={(e) => {
                e.preventDefault()
                handleSend()
              }}
            >
              <input
                ref={inputRef}
                type="text"
                id="chat-input"
                className="chatbot-input"
                placeholder="Ask about warehouses, stock, orders, shipments..."
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={handleKeyDown}
                disabled={loading}
                autoComplete="off"
              />
              <button
                type="submit"
                id="chat-send-btn"
                className="chatbot-send-btn"
                disabled={!input.trim() || loading}
                aria-label="Send message"
                title="Send message"
              >
                <SendIcon size={16} />
              </button>
            </form>
            <small className="chatbot-disclaimer">
              Protected operations assistant • Secrets strictly guarded
            </small>
          </footer>
        </section>
      )}
    </aside>
  )
}
