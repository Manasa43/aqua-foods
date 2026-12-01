import { useEffect } from 'react'
import { useNavigate } from 'react-router-dom'
import { useAuth } from '../../context/AuthContext'
import Chatbot from '../chatbot/Chatbot'
import './WelcomePage.css'

export default function WelcomePage() {
  const { isAuthenticated } = useAuth()
  const navigate = useNavigate()

  // Redirect if already authenticated
  useEffect(() => {
    if (isAuthenticated) {
      navigate('/dashboard', { replace: true })
    }
  }, [isAuthenticated, navigate])

  const handleSignIn = () => {
    navigate('/login')
  }

  const scrollToSection = (id) => {
    const el = document.getElementById(id)
    if (el) {
      el.scrollIntoView({ behavior: 'smooth' })
    }
  }

  return (
    <div className="welcome-root">
      {/* Background ambient lighting glows */}
      <div className="ambient-glow glow-top-left" aria-hidden="true" />
      <div className="ambient-glow glow-hero-right" aria-hidden="true" />

      {/* Floating Modern Header */}
      <header className="welcome-navbar">
        <div className="navbar-container">
          <div
            className="brand-group"
            onClick={() => window.scrollTo({ top: 0, behavior: 'smooth' })}
            role="button"
            tabIndex={0}
            onKeyDown={(e) => e.key === 'Enter' && window.scrollTo({ top: 0, behavior: 'smooth' })}
          >
            <div className="brand-crest" aria-hidden="true">
              <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                <path d="M2 12c3-2 6-2 9 0s6 2 9 0" />
                <path d="M2 17c3-2 6-2 9 0s6 2 9 0" />
                <circle cx="17" cy="7" r="3" />
                <path d="M12 2a10 10 0 0 0-4 1" />
              </svg>
            </div>
            <div className="brand-titles">
              <span className="brand-name">AQUAFOODS</span>
              <span className="brand-tagline">Ocean Fresh &bull; Cold-Chain Care</span>
            </div>
          </div>

          <nav className="nav-menu" aria-label="Main Navigation">
            <button type="button" className="nav-link" onClick={() => scrollToSection('about')}>
              About Us
            </button>
            <button type="button" className="nav-link" onClick={() => scrollToSection('values')}>
              Our Promise
            </button>
            <button type="button" className="nav-link" onClick={() => scrollToSection('showcase')}>
              Craft &amp; Care
            </button>
          </nav>

          <div className="nav-actions">
            <button
              type="button"
              id="top-signin-btn"
              data-testid="top-signin-btn"
              aria-label="Sign In / Login"
              className="navbar-signin-btn"
              onClick={handleSignIn}
            >
              <span>Sign In</span>
              <svg width="15" height="15" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true">
                <path fillRule="evenodd" d="M10.293 3.293a1 1 0 011.414 0l6 6a1 1 0 010 1.414l-6 6a1 1 0 01-1.414-1.414L14.586 11H3a1 1 0 110-2h11.586l-4.293-4.293a1 1 0 010-1.414z" clipRule="evenodd" />
              </svg>
            </button>
          </div>
        </div>
      </header>

      {/* Hero Section */}
      <section className="welcome-hero-section">
        <div className="hero-shell">
          <div className="hero-text-col">
            <div className="welcome-pill">
              <span className="pill-dot" />
              <span>Pure Ocean Harvest &bull; Sub-Zero Protected</span>
            </div>

            <h1 className="hero-heading">
              Pure Ocean Freshness. <br />
              <span className="gradient-text">Delivered With Care.</span>
            </h1>

            <p className="hero-lead">
              Welcome to <strong>AquaFoods</strong>. We bring the natural purity and vibrant taste of the sea directly from sustainable coastal waters to your table, protected every second by an uninterrupted cold chain.
            </p>

            <div className="hero-btn-row">
              <button
                type="button"
                id="hero-signin-btn"
                className="btn-ocean-glow"
                onClick={handleSignIn}
              >
                <span>Sign In to Console</span>
                <svg width="18" height="18" viewBox="0 0 20 20" fill="currentColor">
                  <path fillRule="evenodd" d="M10.293 3.293a1 1 0 011.414 0l6 6a1 1 0 010 1.414l-6 6a1 1 0 01-1.414-1.414L14.586 11H3a1 1 0 110-2h11.586l-4.293-4.293a1 1 0 010-1.414z" clipRule="evenodd" />
                </svg>
              </button>

              <button
                type="button"
                className="btn-ocean-outline"
                onClick={() => scrollToSection('about')}
              >
                <span>About Our Journey</span>
                <svg width="16" height="16" viewBox="0 0 20 20" fill="currentColor">
                  <path fillRule="evenodd" d="M5.293 7.293a1 1 0 011.414 0L10 10.586l3.293-3.293a1 1 0 111.414 1.414l-4 4a1 1 0 01-1.414 0l-4-4a1 1 0 010-1.414z" clipRule="evenodd" />
                </svg>
              </button>
            </div>

            <div className="hero-badges-row">
              <div className="trust-badge">
                <span className="trust-icon">🌊</span>
                <div>
                  <strong>Direct Coastal Sourcing</strong>
                  <p>Certified coastal waters</p>
                </div>
              </div>
              <div className="trust-badge">
                <span className="trust-icon">❄️</span>
                <div>
                  <strong>-18°C Cold Chain</strong>
                  <p>Sub-zero guaranteed</p>
                </div>
              </div>
              <div className="trust-badge">
                <span className="trust-icon">🛡️</span>
                <div>
                  <strong>Quality Verified</strong>
                  <p>Pure &amp; antibiotic-free</p>
                </div>
              </div>
            </div>
          </div>

          <div className="hero-visual-col">
            <div className="hero-card-frame">
              <div className="visual-image-wrapper">
                <img
                  src="/images/shrimp_hero.jpg"
                  alt="AquaFoods fresh ocean harvest"
                  className="hero-main-img"
                  loading="eager"
                />
                <div className="hero-img-gradient" />
              </div>

              {/* Floating frosted badge */}
              <div className="floating-badge badge-top-right">
                <span className="pulse-dot green" />
                <span>Pond-to-Pack Traceable</span>
              </div>

              {/* Floating bottom badge */}
              <div className="floating-badge badge-bottom-left">
                <span className="badge-symbol">❄️</span>
                <div>
                  <div className="badge-title">Continuous Cold Chain</div>
                  <div className="badge-subtitle">Locked-in freshness from shore to destination</div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* About AquaFoods Section */}
      <section className="welcome-about-section" id="about">
        <div className="content-container">
          <div className="section-intro">
            <span className="section-badge">About AquaFoods</span>
            <h2 className="section-title">
              A Passion for the Ocean. <br />
              <span className="title-highlight">A Standard of Pure Excellence.</span>
            </h2>
            <p className="section-desc">
              AquaFoods is dedicated to delivering the world&rsquo;s finest seafood with uncompromised freshness. 
              By partnering with responsible coastal aquaculture and utilizing state-of-the-art cold-chain logistics, 
              we safeguard the delicate taste and wholesome purity of every single catch.
            </p>
          </div>

          {/* Three Core Brand Values */}
          <div className="values-grid" id="values">
            <div className="value-card">
              <div className="value-icon-box">
                <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M2 6c.6.5 1.2 1 2.5 1C7 7 7 5 9.5 5c2.6 0 2.4 2 5 2 2.5 0 2.5-2 5-2 1.3 0 1.9.5 2.5 1" />
                  <path d="M2 12c.6.5 1.2 1 2.5 1 2.5 0 2.5-2 5-2 2.6 0 2.4 2 5 2 2.5 0 2.5-2 5-2 1.3 0 1.9.5 2.5 1" />
                  <path d="M2 18c.6.5 1.2 1 2.5 1 2.5 0 2.5-2 5-2 2.6 0 2.4 2 5 2 2.5 0 2.5-2 5-2 1.3 0 1.9.5 2.5 1" />
                </svg>
              </div>
              <h3>Pristine Coastal Sourcing</h3>
              <p>
                We carefully select our catch from certified coastal belts, honoring sustainable aquaculture and ensuring transparency from pond to packaging.
              </p>
            </div>

            <div className="value-card featured">
              <div className="value-icon-box">
                <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M12 2v20M2 12h20M4.93 4.93l14.14 14.14M4.93 19.07l14.14-14.14" />
                </svg>
              </div>
              <h3>Sub-Zero Cold Chain</h3>
              <p>
                Every product is maintained at consistent -18&deg;C temperatures throughout handling, storage, and transport to preserve texture, natural sweetness, and nutrition.
              </p>
            </div>

            <div className="value-card">
              <div className="value-icon-box">
                <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
                  <path d="m9 12 2 2 4-4" />
                </svg>
              </div>
              <h3>Certified Quality &amp; Trust</h3>
              <p>
                Rigorous testing, antibiotic-free standards, and international compliance guarantee peace of mind for chefs, retailers, and seafood enthusiasts alike.
              </p>
            </div>
          </div>

          {/* Inspirational Mission Bar */}
          <div className="mission-banner">
            <div className="quote-mark">&ldquo;</div>
            <div className="mission-content">
              <p className="mission-quote">
                Our mission is simple: honor the ocean&rsquo;s natural bounty by delivering it in its purest, freshest state &mdash; every single day.
              </p>
              <span className="mission-author">&mdash; AquaFoods Commitment</span>
            </div>
          </div>
        </div>
      </section>

      {/* Visual Showcase: Story & Care */}
      <section className="welcome-showcase-section" id="showcase">
        <div className="content-container">
          <div className="showcase-dual-grid">
            <div className="showcase-card">
              <div className="showcase-img-wrap">
                <img
                  src="/images/seafood_hero.jpg"
                  alt="Coastal sourcing and premium selection"
                  className="showcase-img"
                  loading="lazy"
                />
                <div className="showcase-img-shade" />
                <span className="showcase-tag">Sourcing Excellence</span>
              </div>
              <div className="showcase-info">
                <h4>Coastal Selection &amp; Grading</h4>
                <p>
                  Only premium-grade seafood meeting exacting size, texture, and clarity benchmarks is selected for our clients and partners.
                </p>
              </div>
            </div>

            <div className="showcase-card">
              <div className="showcase-img-wrap">
                <img
                  src="/images/shrimp_catalog.jpg"
                  alt="Cold chain preservation and packaging"
                  className="showcase-img"
                  loading="lazy"
                />
                <div className="showcase-img-shade" />
                <span className="showcase-tag">Cold-Chain Care</span>
              </div>
              <div className="showcase-info">
                <h4>Preserved At The Peak Of Flavor</h4>
                <p>
                  Flash-frozen and sealed under strict hygienic protocols, locking in the ocean&rsquo;s natural freshness for distribution worldwide.
                </p>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Simple, Welcoming Portal Callout */}
      <section className="portal-callout-section">
        <div className="content-container">
          <div className="portal-callout-card">
            <div className="portal-callout-content">
              <span className="portal-badge">Authorized Access</span>
              <h3 className="portal-title">AquaFoods Operations Console</h3>
              <p className="portal-description">
                Authorized team members and logistics partners can sign in to view active inventory, real-time shipment updates, and order workflows.
              </p>
            </div>
            <div className="portal-callout-action">
              <button
                type="button"
                id="portal-signin-btn"
                className="btn-ocean-glow"
                onClick={handleSignIn}
              >
                <span>Sign In to Console</span>
                <svg width="18" height="18" viewBox="0 0 20 20" fill="currentColor">
                  <path fillRule="evenodd" d="M10.293 3.293a1 1 0 011.414 0l6 6a1 1 0 010 1.414l-6 6a1 1 0 01-1.414-1.414L14.586 11H3a1 1 0 110-2h11.586l-4.293-4.293a1 1 0 010-1.414z" clipRule="evenodd" />
                </svg>
              </button>
            </div>
          </div>
        </div>
      </section>

      {/* Modern, Refined Footer */}
      <footer className="welcome-footer">
        <div className="footer-container">
          <div className="footer-top-row">
            <div className="footer-brand-side">
              <div className="brand-group" onClick={() => window.scrollTo({ top: 0, behavior: 'smooth' })}>
                <div className="brand-crest small" aria-hidden="true">
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2">
                    <path d="M2 12c3-2 6-2 9 0s6 2 9 0" />
                    <path d="M2 17c3-2 6-2 9 0s6 2 9 0" />
                    <circle cx="17" cy="7" r="3" />
                  </svg>
                </div>
                <div className="brand-titles">
                  <span className="brand-name">AQUAFOODS</span>
                  <span className="brand-tagline">Freshness In Every Wave</span>
                </div>
              </div>
              <p className="footer-blurb">
                Dedicated to superior seafood quality, responsible ocean sourcing, and uninterrupted cold-chain integrity.
              </p>
            </div>

            <div className="footer-nav-col">
              <h4>Quick Links</h4>
              <button type="button" onClick={() => scrollToSection('about')}>About Us</button>
              <button type="button" onClick={() => scrollToSection('values')}>Our Promise</button>
              <button type="button" onClick={() => scrollToSection('showcase')}>Craft &amp; Care</button>
              <button type="button" onClick={handleSignIn}>Sign In</button>
            </div>

            <div className="footer-nav-col">
              <h4>Standards</h4>
              <span>&bull; US FDA Compliant</span>
              <span>&bull; HACCP Certified</span>
              <span>&bull; Antibiotic-Free</span>
              <span>&bull; Sub-Zero Preservation</span>
            </div>
          </div>

          <div className="footer-bottom-row">
            <p>&copy; {new Date().getFullYear()} AquaFoods. All rights reserved.</p>
            <p className="footer-sub-note">Pristine Ocean Sourcing &bull; Cold-Chain Excellence</p>
          </div>
        </div>
      </footer>

      {/* Floating AI Assistant */}
      <Chatbot />
    </div>
  )
}
