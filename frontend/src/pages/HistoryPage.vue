<template>
  <div class="history-page">
    <div class="card list">
      <h3>会话列表</h3>
      <button class="refresh" @click="load" :disabled="loading">{{ loading ? '加载中…' : '刷新' }}</button>
      <p v-if="error" class="err">{{ error }}</p>
      <table v-if="conversations.length">
        <thead><tr><th>会话编号</th><th>开始时间</th><th>消息数</th><th>首条提问</th></tr></thead>
        <tbody>
          <tr v-for="c in conversations" :key="c.id" @click="open(c.id)" :class="{ selected: c.id === currentId }">
            <td>{{ c.id }}</td>
            <td>{{ fmtTime(c.created_at) }}</td>
            <td>{{ c.message_count ?? '-' }}</td>
            <td class="title">{{ c.first_question || '（无预览）' }}</td>
          </tr>
        </tbody>
      </table>
      <p v-else-if="!loading" class="hint">暂无会话记录，去「智能问答」页提问后这里会出现记录。</p>
    </div>

    <div class="card detail" v-if="detail">
      <h3>会话 #{{ detail.id }} 详情</h3>
      <div v-for="m in detail.messages" :key="m.id" :class="['bubble', m.role]">
        <div class="text">{{ m.role === 'user' ? '问：' : '答：' }}{{ m.content }}</div>
        <div v-if="m.sources && m.sources.length" class="srcs">
          <div v-for="s in m.sources" :key="s.rank_no">
            [{{ s.rank_no }}] {{ s.document_title }} <span :class="{cited: s.cited}">{{ s.cited ? '（已引用）' : '（仅召回）' }}</span>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { listConversations, getConversation } from '../api'

const conversations = ref([])
const detail = ref(null)
const currentId = ref(null)
const loading = ref(false)
const error = ref('')

const fmtTime = (t) => (t ? String(t).replace('T', ' ').slice(0, 19) : '-')

async function load() {
  loading.value = true
  error.value = ''
  try {
    const { data } = await listConversations()
    conversations.value = Array.isArray(data) ? data : (data.conversations ?? [])
  } catch (e) {
    error.value = '加载失败：' + (e?.response?.data?.detail || e.message)
  }
  loading.value = false
}

async function open(id) {
  currentId.value = id
  try {
    const { data } = await getConversation(id)
    detail.value = data
  } catch (e) {
    alert('加载会话详情失败：' + (e?.message || e))
  }
}

onMounted(load)
</script>

<style scoped>
.card { background: #fff; border-radius: 10px; padding: 16px 20px; margin-bottom: 14px;
        box-shadow: 0 1px 4px rgba(0,0,0,.07); position: relative; }
.card h3 { font-size: 15px; margin-bottom: 10px; color: #1f3a5f; }
.refresh { position: absolute; right: 18px; top: 14px; border: 1px solid #b9c7d6; background: #fff;
           color: #35507a; border-radius: 8px; padding: 6px 14px; font-size: 13px; }
table { width: 100%; border-collapse: collapse; font-size: 13px; }
th, td { border-bottom: 1px solid #e3e9f0; padding: 7px 10px; text-align: left; }
th { background: #eef3f8; color: #43556b; }
tbody tr { cursor: pointer; }
tbody tr:hover { background: #f0f6fd; }
tr.selected { background: #e8f0f9; }
.title { color: #51606f; max-width: 380px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.hint { color: #93a1b0; font-size: 13px; }
.err { color: #c53030; font-size: 13px; }
.bubble { margin: 10px 0; padding: 10px 14px; border-radius: 10px; font-size: 14px; line-height: 1.7; }
.bubble.user { background: #eef3f8; }
.bubble.assistant { background: #f8fafc; }
.srcs { margin-top: 6px; font-size: 12px; color: #51606f; }
.cited { color: #2f855a; }
</style>
