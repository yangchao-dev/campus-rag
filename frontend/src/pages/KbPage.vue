<template>
  <div class="kb-page">
    <div class="card stats">
      <div class="stat"><b>{{ stats.documents ?? '-' }}</b><span>文档数</span></div>
      <div class="stat"><b>{{ stats.vector_count ?? '-' }}</b><span>向量片段</span></div>
      <div class="stat"><b>{{ stats.bm25_count ?? '-' }}</b><span>BM25 索引</span></div>
      <div class="stat"><b>{{ stats.chunk_strategy ?? '-' }}</b><span>切分策略</span></div>
      <button class="refresh" @click="load" :disabled="loading">{{ loading ? '加载中…' : '刷新' }}</button>
    </div>

    <div class="card upload">
      <h3>上传文档加入知识库</h3>
      <p class="hint">支持 MD / TXT / PDF / DOCX，建议按「# 标题 → ## 第X章 → 第X条」排版；口语化提问可在文末补充 FAQ 问答段。</p>
      <div class="row">
        <input ref="fileInput" type="file" accept=".md,.txt,.pdf,.docx" @change="onFile">
        <button class="primary" :disabled="!file || uploading" @click="doUpload">
          {{ uploading ? '上传索引中…' : '上传并索引' }}
        </button>
      </div>
      <p v-if="uploadMsg" :class="['msg', uploadOk ? 'ok' : 'err']">{{ uploadMsg }}</p>
    </div>

    <div class="card docs">
      <h3>文档列表（{{ docs.length }} 篇）</h3>
      <table>
        <thead><tr><th>编号</th><th>标题</th><th>片段数</th><th>操作</th></tr></thead>
        <tbody>
          <tr v-for="d in docs" :key="d.id">
            <td>{{ d.id }}</td>
            <td>{{ d.title }}</td>
            <td>{{ d.chunk_count }}</td>
            <td><button class="danger" @click="remove(d)" :disabled="deleting === d.id">
              {{ deleting === d.id ? '删除中…' : '删除' }}</button></td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { listDocuments, getStats, uploadDoc, deleteDoc } from '../api'

const docs = ref([])
const stats = ref({})
const loading = ref(false)
const file = ref(null)
const fileInput = ref(null)
const uploading = ref(false)
const uploadMsg = ref('')
const uploadOk = ref(false)
const deleting = ref(null)

async function load() {
  loading.value = true
  try {
    const [a, b] = await Promise.all([listDocuments(), getStats()])
    docs.value = a.data
    stats.value = b.data
  } catch (e) {
    stats.value = { documents: '!', vector_count: '!', bm25_count: '!' }
  }
  loading.value = false
}

function onFile(ev) {
  file.value = ev.target.files[0] || null
  uploadMsg.value = ''
}

async function doUpload() {
  if (!file.value) return
  uploading.value = true
  uploadMsg.value = ''
  try {
    const { data } = await uploadDoc(file.value)
    uploadOk.value = true
    uploadMsg.value = `上传成功：${data.details[0]?.title ?? ''}，共 ${data.total_chunks} 个片段`
    file.value = null
    if (fileInput.value) fileInput.value.value = ''
    await load()
  } catch (e) {
    uploadOk.value = false
    uploadMsg.value = '上传失败：' + (e?.response?.data?.detail || e.message)
  }
  uploading.value = false
}

async function remove(d) {
  if (!confirm(`确定删除「${d.title}」及其全部片段？此操作不可恢复。`)) return
  deleting.value = d.id
  try {
    await deleteDoc(d.id)
    await load()
  } catch (e) {
    alert('删除失败：' + (e?.response?.data?.detail || e.message))
  }
  deleting.value = null
}

onMounted(load)
</script>

<style scoped>
.card { background: #fff; border-radius: 10px; padding: 16px 20px; margin-bottom: 14px;
        box-shadow: 0 1px 4px rgba(0,0,0,.07); }
.card h3 { font-size: 15px; margin-bottom: 10px; color: #1f3a5f; }
.stats { display: flex; gap: 26px; align-items: center; flex-wrap: wrap; }
.stat { text-align: center; }
.stat b { display: block; font-size: 22px; color: #1f3a5f; }
.stat span { font-size: 12px; color: #8a97a5; }
.refresh { margin-left: auto; border: 1px solid #b9c7d6; background: #fff; color: #35507a;
           border-radius: 8px; padding: 7px 16px; font-size: 13px; }
.upload .hint { font-size: 13px; color: #8a97a5; margin-bottom: 10px; }
.row { display: flex; gap: 12px; align-items: center; }
.row input[type=file] { font-size: 13px; }
.primary { background: #1f3a5f; color: #fff; border: none; border-radius: 8px; padding: 9px 20px; font-size: 14px; }
.primary:disabled { background: #94a7bf; cursor: wait; }
.msg { margin-top: 10px; font-size: 13px; }
.msg.ok { color: #2f855a; } .msg.err { color: #c53030; }
table { width: 100%; border-collapse: collapse; font-size: 13px; }
th, td { border-bottom: 1px solid #e3e9f0; padding: 7px 10px; text-align: left; }
th { background: #eef3f8; color: #43556b; }
td:first-child, td:nth-child(3) { width: 80px; }
.danger { background: #fdf0ef; color: #c53030; border: 1px solid #f0c7c3; border-radius: 6px; padding: 4px 12px; font-size: 12px; }
.danger:hover { background: #c53030; color: #fff; }
</style>
