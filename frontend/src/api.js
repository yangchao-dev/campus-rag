import axios from 'axios'
import { auth, logout } from './auth'

const api = axios.create({ baseURL: '/api', timeout: 120000 })

// 自动携带登录 token
api.interceptors.request.use((config) => {
  if (auth.token) config.headers.Authorization = `Bearer ${auth.token}`
  return config
})

// token 失效自动退回登录页
api.interceptors.response.use(
  (r) => r,
  (err) => {
    if (err?.response?.status === 401 && auth.token) {
      logout()
      location.reload()
    }
    return Promise.reject(err)
  }
)

// 认证
export const register = (payload) => api.post('/auth/register', payload)
export const login = (payload) => api.post('/auth/login', payload)
// 问答
export const ask = (payload) => api.post('/chat/ask', payload)
// 会话列表
export const listConversations = () => api.get('/chat/conversations')
// 会话详情
export const getConversation = (id) => api.get(`/chat/conversations/${id}`)
// 知识库
export const listDocuments = () => api.get('/kb/documents')
export const getStats = () => api.get('/kb/stats')
export const uploadDoc = (file, strategy) => {
  const fd = new FormData()
  fd.append('file', file)
  if (strategy) fd.append('strategy', strategy)
  return api.post('/kb/upload', fd, { timeout: 300000 })
}
export const deleteDoc = (id) => api.delete(`/kb/documents/${id}`)
export const retrieveOnly = (payload) => api.post('/kb/retrieve', payload)
