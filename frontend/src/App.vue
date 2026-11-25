<template>
  <LoginPage v-if="!auth.user" @done="onLogin" />
  <div v-else class="shell">
    <header class="topbar">
      <div class="brand">
        <h1>CampusRAG 校园知识问答系统</h1>
        <span>语义切分 · 混合检索 · 重排序 · 引用溯源</span>
      </div>
      <nav>
        <button
          v-for="t in tabs" :key="t.key"
          :class="{ active: tab === t.key }"
          @click="tab = t.key"
        >{{ t.label }}</button>
        <span class="user">👤 {{ auth.user.real_name || auth.user.username }}</span>
        <button class="logout" @click="quit">退出</button>
      </nav>
    </header>
    <main>
      <ChatPage v-show="tab === 'chat'" />
      <KbPage v-show="tab === 'kb'" />
      <HistoryPage v-show="tab === 'history'" />
    </main>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import ChatPage from './pages/ChatPage.vue'
import KbPage from './pages/KbPage.vue'
import HistoryPage from './pages/HistoryPage.vue'
import LoginPage from './pages/LoginPage.vue'
import { auth, logout } from './auth'

const tabs = [
  { key: 'chat', label: '💬 智能问答' },
  { key: 'kb', label: '📚 知识库管理' },
  { key: 'history', label: '🕘 会话历史' }
]
const tab = ref('chat')

function onLogin() { /* auth.user 变化后模板自动切换 */ }
function quit() {
  logout()
  location.reload()
}
</script>

<style scoped>
.shell { min-height: 100vh; display: flex; flex-direction: column; }
.topbar {
  background: #1f3a5f; color: #fff; padding: 14px 26px;
  display: flex; align-items: center; justify-content: space-between;
  flex-wrap: wrap; gap: 10px; box-shadow: 0 2px 8px rgba(0,0,0,.15);
}
.brand h1 { font-size: 19px; font-weight: 600; }
.brand span { font-size: 12px; opacity: .75; margin-left: 12px; }
nav { display: flex; gap: 8px; }
nav button {
  background: rgba(255,255,255,.12); color: #dfe8f3; border: none;
  padding: 9px 18px; border-radius: 8px; font-size: 14px; transition: background .15s;
}
nav button:hover { background: rgba(255,255,255,.22); }
nav button.active { background: #fff; color: #1f3a5f; font-weight: 600; }
.user { font-size: 13px; opacity: .9; margin-left: 6px; }
.logout {
  background: transparent; border: 1px solid rgba(255,255,255,.4); color: #fff;
  padding: 8px 14px; border-radius: 8px; font-size: 13px;
}
.logout:hover { background: rgba(255,255,255,.15); }
main { flex: 1; width: min(960px, 96vw); margin: 0 auto; padding: 18px 0 30px; }
</style>
