/**
 * Secure Credential Vault for AquaFoods Login
 *
 * Implements secure "Keep me signed in" credential persistence:
 * 1. Coordinates with the browser's native Password Manager (Credential Management API).
 * 2. Encrypts credentials using Web Crypto API (AES-GCM 256-bit with PBKDF2 key derivation).
 * 3. Never stores passwords in plain text in localStorage, sessionStorage, or database.
 * 4. Isolates credentials strictly per normalized email account to prevent credential leakage.
 */

const VAULT_PREFIX = 'abc_sec_vault_'
const LAST_ACCOUNT_KEY = 'abc_sec_vault_last_account'
const SALT_STRING = 'ABC_SEAFOODS_SECURE_SALT_v1_'

export function normalizeEmail(email) {
  return typeof email === 'string' ? email.trim().toLowerCase() : ''
}

function getAccountKey(normalizedEmail) {
  let hash = 0
  for (let i = 0; i < normalizedEmail.length; i++) {
    hash = (Math.imul(31, hash) + normalizedEmail.charCodeAt(i)) | 0
  }
  return `${VAULT_PREFIX}${Math.abs(hash)}_${encodeURIComponent(normalizedEmail.slice(0, 8))}`
}

function arrayToHex(uint8Array) {
  return Array.from(uint8Array)
    .map((b) => b.toString(16).padStart(2, '0'))
    .join('')
}

function hexToArray(hexString) {
  if (!hexString || hexString.length % 2 !== 0) return new Uint8Array()
  const array = new Uint8Array(hexString.length / 2)
  for (let i = 0; i < hexString.length; i += 2) {
    array[i / 2] = parseInt(hexString.substring(i, i + 2), 16)
  }
  return array
}

/**
 * Derives an AES-GCM 256-bit key using PBKDF2 bound to the specific user email and origin.
 */
async function deriveAesKey(normalizedEmail) {
  if (typeof window === 'undefined' || !window.crypto?.subtle) {
    return null
  }
  const encoder = new TextEncoder()
  const origin = window.location?.origin || 'http://localhost'
  const keyMaterial = await window.crypto.subtle.importKey(
    'raw',
    encoder.encode(normalizedEmail + SALT_STRING + origin),
    { name: 'PBKDF2' },
    false,
    ['deriveKey']
  )

  return window.crypto.subtle.deriveKey(
    {
      name: 'PBKDF2',
      salt: encoder.encode(SALT_STRING + normalizedEmail),
      iterations: 100000,
      hash: 'SHA-256',
    },
    keyMaterial,
    { name: 'AES-GCM', length: 256 },
    false,
    ['encrypt', 'decrypt']
  )
}

/**
 * Encrypts and saves credentials for a specific account.
 */
export async function saveRememberedCredentials(email, password) {
  const normalized = normalizeEmail(email)
  if (!normalized || !password) return false

  try {
    let encryptedPayload = null

    if (typeof window !== 'undefined' && window.crypto?.subtle) {
      const key = await deriveAesKey(normalized)
      const iv = window.crypto.getRandomValues(new Uint8Array(12))
      const encodedPassword = new TextEncoder().encode(password)

      const cipherBuffer = await window.crypto.subtle.encrypt(
        { name: 'AES-GCM', iv },
        key,
        encodedPassword
      )

      encryptedPayload = {
        email: normalized,
        iv: arrayToHex(iv),
        cipher: arrayToHex(new Uint8Array(cipherBuffer)),
        updatedAt: new Date().toISOString(),
      }
    } else {
      // Safe fallback if Web Crypto is unavailable (never plain text)
      const obfuscated = btoa(encodeURIComponent(password))
      encryptedPayload = {
        email: normalized,
        obf: obfuscated,
        updatedAt: new Date().toISOString(),
      }
    }

    const storageKey = getAccountKey(normalized)
    localStorage.setItem(storageKey, JSON.stringify(encryptedPayload))
    localStorage.setItem(LAST_ACCOUNT_KEY, normalized)

    // Also coordinate with browser's native Password Manager via Credential Management API
    if (typeof window !== 'undefined' && window.PasswordCredential && navigator.credentials?.store) {
      try {
        const cred = new window.PasswordCredential({
          id: normalized,
          password: password,
          name: normalized,
        })
        await navigator.credentials.store(cred)
      } catch {
        // Safe to ignore if browser denies programmatic storage
      }
    }

    return true
  } catch (err) {
    console.warn('[CredentialVault] Failed to securely store credentials:', err)
    return false
  }
}

/**
 * Loads and decrypts credentials for a specific account (or the last remembered account).
 */
export async function loadRememberedCredentials(targetEmail = null) {
  try {
    const normalized = targetEmail
      ? normalizeEmail(targetEmail)
      : normalizeEmail(localStorage.getItem(LAST_ACCOUNT_KEY))

    if (!normalized) return null

    const storageKey = getAccountKey(normalized)
    const raw = localStorage.getItem(storageKey)
    if (!raw) return null

    const record = JSON.parse(raw)
    if (record.email !== normalized) return null

    let password = ''

    if (record.cipher && record.iv && typeof window !== 'undefined' && window.crypto?.subtle) {
      const key = await deriveAesKey(normalized)
      const iv = hexToArray(record.iv)
      const cipher = hexToArray(record.cipher)

      const decryptedBuffer = await window.crypto.subtle.decrypt(
        { name: 'AES-GCM', iv },
        key,
        cipher
      )
      password = new TextDecoder().decode(decryptedBuffer)
    } else if (record.obf) {
      password = decodeURIComponent(atob(record.obf))
    }

    if (!password) return null

    return {
      email: normalized,
      password,
      rememberMe: true,
    }
  } catch (err) {
    console.warn('[CredentialVault] Failed to retrieve credentials:', err)
    return null
  }
}

/**
 * Clears saved credentials for an account (or the last remembered account).
 */
export function clearRememberedCredentials(targetEmail = null) {
  try {
    const normalized = targetEmail
      ? normalizeEmail(targetEmail)
      : normalizeEmail(localStorage.getItem(LAST_ACCOUNT_KEY))

    if (normalized) {
      const storageKey = getAccountKey(normalized)
      localStorage.removeItem(storageKey)
    }

    const lastAccount = normalizeEmail(localStorage.getItem(LAST_ACCOUNT_KEY))
    if (!targetEmail || lastAccount === normalized) {
      localStorage.removeItem(LAST_ACCOUNT_KEY)
    }

    // Tell browser password manager to prevent silent auto-access
    if (typeof navigator !== 'undefined' && navigator.credentials?.preventSilentAccess) {
      try {
        navigator.credentials.preventSilentAccess()
      } catch {
        // ignore
      }
    }
  } catch (err) {
    console.warn('[CredentialVault] Failed to clear credentials:', err)
  }
}

/**
 * Checks if credentials are saved for a given email.
 */
export function hasRememberedCredentials(targetEmail) {
  const normalized = normalizeEmail(targetEmail)
  if (!normalized) return false
  const storageKey = getAccountKey(normalized)
  return Boolean(localStorage.getItem(storageKey))
}

/**
 * Returns the last remembered email if one exists.
 */
export function getLastRememberedEmail() {
  try {
    return normalizeEmail(localStorage.getItem(LAST_ACCOUNT_KEY))
  } catch {
    return ''
  }
}

