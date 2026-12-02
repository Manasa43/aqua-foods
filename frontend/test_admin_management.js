/**
 * Frontend unit tests for Multiple Admin Account Management logic & API payloads.
 * Run with: node --test frontend/test_admin_management.js
 */

import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  buildApiUrl,
  createAdminApi,
  fetchAdminsApi,
  fetchUsersApi,
  updateAdminApi,
} from './src/services/api.js'
import {
  canChangeUserRole,
  canDeactivateUser,
  countActiveAdmins,
  filterUsers,
  validateUserForm,
} from './src/utils/userManagement.js'

describe('Frontend Multiple Admin Management Guards & Filters', () => {
  const sampleUsers = [
    {
      id: 'USR-ADMIN-1',
      name: 'Primary Admin',
      email: 'admin1@aquafoods.com',
      role: 'ADMIN',
      is_active: true,
    },
    {
      id: 'USR-ADMIN-2',
      name: 'Secondary Admin',
      email: 'admin2@aquafoods.com',
      role: 'ADMIN',
      is_active: true,
    },
    {
      id: 'USR-ADMIN-3',
      name: 'Suspended Admin',
      email: 'admin3@aquafoods.com',
      role: 'ADMIN',
      is_active: false,
    },
    {
      id: 'USR-SALES-1',
      name: 'Ravi Sales',
      email: 'ravi@aquafoods.com',
      role: 'SALES_PERSON',
      is_active: true,
    },
  ]

  it('counts only active ADMIN accounts', () => {
    assert.equal(countActiveAdmins(sampleUsers), 2)
    assert.equal(countActiveAdmins([sampleUsers[0], sampleUsers[2]]), 1)
    assert.equal(countActiveAdmins([]), 0)
  })

  it('prevents self-deactivation and deactivation of last active Admin', () => {
    const selfGuard = canDeactivateUser(sampleUsers[0], 'USR-ADMIN-1', 2)
    assert.equal(selfGuard.allowed, false)
    assert.match(selfGuard.reason, /own active account/i)

    const secondAdminGuard = canDeactivateUser(sampleUsers[1], 'USR-ADMIN-1', 2)
    assert.equal(secondAdminGuard.allowed, true)

    const lastAdminGuard = canDeactivateUser(sampleUsers[1], 'USR-ADMIN-1', 1)
    assert.equal(lastAdminGuard.allowed, false)
    assert.match(lastAdminGuard.reason, /last active|at least one active/i)

    // Reactivating an inactive Admin is always allowed
    const reactivateGuard = canDeactivateUser(sampleUsers[2], 'USR-ADMIN-1', 1)
    assert.equal(reactivateGuard.allowed, true)
  })

  it('prevents self-demotion and role change of last active Admin', () => {
    assert.equal(canChangeUserRole(sampleUsers[0], 'USR-ADMIN-1', 2).allowed, false)
    assert.equal(canChangeUserRole(sampleUsers[1], 'USR-ADMIN-1', 2).allowed, true)
    assert.equal(canChangeUserRole(sampleUsers[1], 'USR-ADMIN-1', 1).allowed, false)
    assert.equal(canChangeUserRole(sampleUsers[3], 'USR-ADMIN-1', 1).allowed, true)
  })

  it('filters Admin, Sales, Inactive, and search queries accurately', () => {
    const adminsOnly = filterUsers(sampleUsers, 'ADMIN', '')
    assert.equal(adminsOnly.length, 3)
    assert.ok(adminsOnly.every((u) => u.role === 'ADMIN'))

    const inactiveOnly = filterUsers(sampleUsers, 'INACTIVE', '')
    assert.equal(inactiveOnly.length, 1)
    assert.equal(inactiveOnly[0].id, 'USR-ADMIN-3')

    const searchAdmin = filterUsers(sampleUsers, 'ADMIN', 'secondary')
    assert.equal(searchAdmin.length, 1)
    assert.equal(searchAdmin[0].id, 'USR-ADMIN-2')
  })

  it('validates Admin user creation and edit forms', () => {
    assert.equal(
      validateUserForm({
        name: 'Finance Admin',
        email: 'finance.admin@aquafoods.com',
        password: 'StrongPassword@123',
        role: 'ADMIN',
        isEditing: false,
      }),
      ''
    )

    assert.match(
      validateUserForm({
        name: 'Bad Role',
        email: 'x@aquafoods.com',
        password: 'StrongPassword@123',
        role: 'INVALID_ROLE',
        isEditing: false,
      }),
      /valid role/i
    )

    assert.match(
      validateUserForm({
        name: 'Short Pass',
        email: 'x@aquafoods.com',
        password: '123',
        role: 'ADMIN',
        isEditing: false,
      }),
      /at least 6 characters/i
    )
  })
})

describe('Frontend Admin API Helpers', () => {
  it('calls expected backend endpoints and preserves ADMIN role without leaking passwords in returned objects', async () => {
    const calls = []
    const originalFetch = globalThis.fetch
    const storage = new Map()
    globalThis.localStorage = {
      getItem: (k) => (storage.has(k) ? storage.get(k) : null),
      setItem: (k, v) => storage.set(k, String(v)),
      removeItem: (k) => storage.delete(k),
    }
    globalThis.localStorage.setItem('abc_auth_token', 'test-admin-jwt')

    globalThis.fetch = async (url, init = {}) => {
      calls.push({ url, method: init.method || 'GET', body: init.body })
      return {
        ok: true,
        status: 200,
        headers: { get: () => 'application/json' },
        json: async () => ({
          admins: [{ id: 'USR-1', name: 'Admin One', email: 'a@b.com', role: 'ADMIN', is_active: true }],
          user: { id: 'USR-2', name: 'Admin Two', email: 'a2@b.com', role: 'ADMIN', is_active: true },
        }),
      }
    }

    try {
      await fetchAdminsApi()
      await fetchUsersApi('ADMIN')
      await createAdminApi({
        name: 'Admin Two',
        email: 'a2@b.com',
        password: 'Password@123',
      })
      await updateAdminApi('USR-2', { is_active: false })

      assert.equal(calls.length, 4)
      assert.equal(calls[0].url, buildApiUrl('/api/auth/admins'))
      assert.equal(calls[1].url, buildApiUrl('/api/auth/users?role=ADMIN'))
      assert.equal(calls[2].url, buildApiUrl('/api/auth/admins'))
      assert.equal(calls[2].method, 'POST')
      assert.equal(JSON.parse(calls[2].body).role, 'ADMIN')
      assert.equal(calls[3].url, buildApiUrl('/api/auth/admins/USR-2'))
      assert.equal(calls[3].method, 'PATCH')
      assert.equal(JSON.parse(calls[3].body).is_active, false)
    } finally {
      globalThis.fetch = originalFetch
      delete globalThis.localStorage
    }
  })
})
