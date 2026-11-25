<template>
  <div class="chat-page">
    <div class="chat-box" ref="box">
      <div v-if="messages.length === 0" class="empty">
        <p>你好！我是校园规章问答助手，答案均标注引用来源。</p>
        <p class="sub">覆盖学籍、奖学金、处分、宿舍、图书馆等 137 篇规章文档。</p>
        <div class="suggest">
          <button v-for="q in suggestions" :key="q" @click="ask(q)">{{ q }}</button>
        </div>
      </div>
      <div v-for="(m, i) in messages" :key="i" :class="['bubble', m.role]">
        <div class="text" v-html="m.html"></div>
        <div v-if="m.sources && m.sources.length" class="sources">
          <b>引用来源：</b>
          <div v-for="s in m.sources" :key="s.index" class="src">
            [{{ s.index }}] {{ s.document_title }} · {{ s.section_path }}
            <span class="score">（相似度 {{ fmt(s.score) }}<template v-if="s.rerank_score != null">，重排 {{ fmt(s.rerank_score) }}</template>）</span>
          </div>
        </div>
      </div>
      <div v-if="loading" class="bubble assistant"><span class="loading">正在检索知识库并生成答案</span></div>
    </div>
    <form class="input-bar" @submit.prevent="submit">
      <input v-model="draft" type="text" placeholder="请输入校园规章相关问题，回车发送…" autocomplete="off">
      <button type="submit" :disabled="loading">发送</button>
    </form>
  </div>
</template>

<script setup>
import { ref, nextTick } from 'vue'
import { ask as askApi } from '../api'
import { auth } from '../auth'

const messages = ref([])
const draft = ref('')
const loading = ref(false)
const box = ref(null)
const suggestions = [
  '休学的最长期限是几年？',
  '国家奖学金的申请条件是什么？',
  '宿舍晚上几点断电？',
  '考试作弊会受到什么处分？'
]

const esc = (s) => {
  const d = document.createElement('div')
  d.textContent = s
  return d.innerHTML
}
const fmt = (n) => Number(n).toFixed(4)
const scroll = () => nextTick(() => box.value && (box.value.scrollTop = box.value.scrollHeight))

async function ask(q) {
  if (!q || loading.value) return
  messages.value.push({ role: 'user', html: esc(q) })
  loading.value = true
  scroll()
  try {
    const { data } = await askApi({ question: q, user_id: auth.user?.id ?? 1 })
    let html = data.refused
      ? '<span class="refuse">【拒答】</span>' + esc(data.answer)
      : esc(data.answer)
    messages.value.push({ role: 'assistant', html, sources: data.sources })
  } catch (e) {
    const detail = e?.response?.data?.detail || e.message
    messages.value.push({
      role: 'assistant',
      html: '<span class="refuse">出错了：</span>' + esc(String(detail)) + '（请确认后端服务已启动）'
    })
  }
  loading.value = false
  scroll()
}

function submit() {
  const q = draft.value.trim()
  if (!q) return
  draft.value = ''
  ask(q)
}
</script>

<style scoped>
.chat-page { display: flex; flex-direction: column; height: calc(100vh - 110px); }
.chat-box { flex: 1; overflow-y: auto; padding: 6px 4px; }
.empty { text-align: center; color: #67788c; margin: 40px 0 10px; }
.empty .sub { font-size: 13px; color: #93a1b0; margin-top: 6px; }
.suggest { display: flex; flex-wrap: wrap; gap: 8px; justify-content: center; margin-top: 16px; }
.suggest button {
  border: 1px solid #b9c7d6; background: #fff; color: #35507a; border-radius: 16px;
  padding: 7px 15px; font-size: 13px;
}
.suggest button:hover { background: #e8f0f9; }
.bubble { max-width: 84%; margin: 12px 0; padding: 12px 16px; border-radius: 12px;
          line-height: 1.75; font-size: 15px; box-shadow: 0 1px 3px rgba(0,0,0,.08); }
.bubble.user { background: #1f3a5f; color: #fff; margin-left: auto; border-bottom-right-radius: 3px; white-space: pre-wrap; }
.bubble.assistant { background: #fff; border-bottom-left-radius: 3px; }
.refuse { color: #b0561a; font-weight: 600; }
.loading::after { content: "…"; animation: dots 1s steps(4) infinite; }
@keyframes dots { 0% {content:"";} 50% {content:"…";} 100% {content:"……";} }
.sources { margin-top: 10px; border-top: 1px dashed #cdd6e0; padding-top: 8px; font-size: 13px; color: #51606f; }
.sources b { color: #1f3a5f; }
.src { margin: 5px 0; }
.score { color: #8895a3; font-size: 12px; }
.input-bar { display: flex; gap: 10px; padding: 12px 0 4px; }
.input-bar input {
  flex: 1; border: 1px solid #b9c7d6; border-radius: 10px; padding: 13px 16px;
  font-size: 15px; outline: none;
}
.input-bar input:focus { border-color: #1f3a5f; }
.input-bar button {
  background: #1f3a5f; color: #fff; border: none; border-radius: 10px;
  padding: 0 30px; font-size: 15px;
}
.input-bar button:disabled { background: #94a7bf; cursor: wait; }
</style>
