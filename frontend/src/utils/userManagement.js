export const USER_ROLES = ['ADMIN', 'SALES_PERSON', 'WAREHOUSE_PERSON']

export function countActiveAdmins(users = []) {
  return (users || []).filter(
    (u) => String(u?.role || '').toUpperCase().trim() === 'ADMIN' && Boolean(u?.is_active)
  ).length
}

export function canDeactivateUser(user, currentUserId, activeAdminCount) {
  if (!user || !user.is_active) {
    return { allowed: true, reason: '' }
  }

  if (currentUserId && user.id === currentUserId) {
    return {
      allowed: false,
      reason: 'You cannot deactivate your own active account.',
    }
  }

  const isAdminUser = String(user.role || '').toUpperCase().trim() === 'ADMIN'
  if (isAdminUser && activeAdminCount <= 1) {
    return {
      allowed: false,
      reason: 'At least one active administrator account is required.',
    }
  }

  return { allowed: true, reason: '' }
}

export function canChangeUserRole(user, currentUserId, activeAdminCount) {
  if (!user) {
    return { allowed: true, reason: '' }
  }

  const isAdminUser = String(user.role || '').toUpperCase().trim() === 'ADMIN'
  if (!isAdminUser) {
    return { allowed: true, reason: '' }
  }

  if (currentUserId && user.id === currentUserId) {
    return {
      allowed: false,
      reason: 'You cannot change your own administrator role.',
    }
  }

  if (user.is_active && activeAdminCount <= 1) {
    return {
      allowed: false,
      reason: 'Cannot change role of the last active administrator.',
    }
  }

  return { allowed: true, reason: '' }
}

export function filterUsers(users = [], filterRole = 'ALL', searchQuery = '') {
  const query = String(searchQuery || '').trim().toLowerCase()
  return (users || []).filter((u) => {
    const matchesRole =
      filterRole === 'ALL'
        ? true
        : filterRole === 'INACTIVE'
        ? !u.is_active
        : u.role === filterRole

    const matchesSearch =
      !query ||
      String(u.name || '').toLowerCase().includes(query) ||
      String(u.email || '').toLowerCase().includes(query)

    return matchesRole && matchesSearch
  })
}

export function validateUserForm({ name, email, password, role, isEditing }) {
  const trimmedName = String(name || '').trim()
  if (!trimmedName) {
    return 'Name is required'
  }

  const normalizedRole = String(role || '').toUpperCase().trim()
  if (!USER_ROLES.includes(normalizedRole)) {
    return 'Please select a valid role'
  }

  if (!isEditing) {
    const trimmedEmail = String(email || '').trim().toLowerCase()
    if (!trimmedEmail || !/\S+@\S+\.\S+/.test(trimmedEmail)) {
      return 'A valid work email is required'
    }
    if (!password || String(password).length < 6) {
      return 'Password must be at least 6 characters in length'
    }
  }

  return ''
}
