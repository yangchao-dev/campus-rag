<template>
  <div class="login-wrap">
    <div class="login-card">
      <h1>CampusRAG</h1>
      <p class="sub">校园知识问答系统 · 请登录</p>
      <div class="switch">
        <button :class="{ active: mode === 'login' }" @click="mode = 'login'">登录</button>
        <button :class="{ active: mode === 'register' }" @click="mode = 'register'">注册</button>
      </div>
      <form @submit.prevent="submit">
        <input v-model.trim="username" placeholder="用户名（2~50 字符）" autocomplete="username">
        <input v-model="password" type="password" placeholder="密码（至少 6 位）" autocomplete="current-password">
        <input v-if="mode === 'register'" v-model.trim="realName" placeholder="真实姓名（选填）">
        <button class="submit" type="submit" :disabled="busy">
          {{ busy ? '请稍候…' : (mode === 'login' ? '登 录' : '注 册 并 登 录') }}
        </button>
      </form>
      <p v-if="msg" :class="['msg', ok ? 'ok' : 'err']">{{ msg }}</p>
      <p class="tip">默认演示账号：admin / admin123（首次使用请先注册）</p>
    </div>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import { login, register } from '../api'
import { saveAuth } from '../auth'

const mode = ref('login')
const username = ref('')
const password = ref('')
const realName = ref('')
const busy = ref(false)
const msg = ref('')
const ok = ref(false)
const emit = defineEmits(['done'])

async function submit() {
  if (!username.value || !password.value) {
    ok.value = false
    msg.value = '请填写用户名和密码'
    return
  }
  busy.value = true
  msg.value = ''
  try {
    const payload = { username: username.value, password: password.value }
    const { data } = mode.value === 'login'
      ? await login(payload)
      : await register({ ...payload, real_name: realName.value || null })
    saveAuth(data.token, data.user)
    ok.value = true
    msg.value = data.message
    emit('done')
  } catch (e) {
    ok.value = false
    msg.value = (mode.value === 'login' ? '登录失败：' : '注册失败：')
      + (e?.response?.data?.detail || e.message)
  }
  busy.value = false
}
</script>

<style scoped>
.login-wrap {
  min-height: 100vh; display: flex; align-items: center; justify-content: center;
  background: linear-gradient(160deg, #1f3a5f 0%, #35597f 60%, #4a739c 100%);
}
.login-card {
  width: min(400px, 92vw); background: #fff; border-radius: 14px;
  padding: 34px 34px 26px; box-shadow: 0 12px 40px rgba(0,0,0,.25);
  text-align: center;
}
h1 { color: #1f3a5f; font-size: 26px; letter-spacing: 1px; }
.sub { color: #8a97a5; font-size: 13px; margin: 6px 0 20px; }
.switch { display: flex; background: #eef3f8; border-radius: 9px; padding: 4px; margin-bottom: 18px; }
.switch button {
  flex: 1; border: none; background: transparent; color: #67788c;
  padding: 9px 0; border-radius: 7px; font-size: 14px;
}
.switch button.active { background: #1f3a5f; color: #fff; font-weight: 600; }
form { display: flex; flex-direction: column; gap: 12px; }
input {
  border: 1px solid #c4cfdb; border-radius: 9px; padding: 12px 14px;
  font-size: 14px; outline: none;
}
input:focus { border-color: #1f3a5f; }
.submit {
  background: #1f3a5f; color: #fff; border: none; border-radius: 9px;
  padding: 12px 0; font-size: 15px; font-weight: 600;
}
.submit:disabled { background: #94a7bf; }
.msg { margin-top: 14px; font-size: 13px; }
.msg.ok { color: #2f855a; } .msg.err { color: #c53030; }
.tip { margin-top: 16px; font-size: 12px; color: #a5b1bd; }
</style>
