import { reactive } from 'vue'

const KEY = 'campus-rag-auth'

function load() {
  try {
    return JSON.parse(localStorage.getItem(KEY)) || null
  } catch {
    return null
  }
}

export const auth = reactive({
  token: null,
  user: null,
  ...load()
})

export function saveAuth(token, user) {
  auth.token = token
  auth.user = user
  localStorage.setItem(KEY, JSON.stringify({ token, user }))
}

export function logout() {
  auth.token = null
  auth.user = null
  localStorage.removeItem(KEY)
}
