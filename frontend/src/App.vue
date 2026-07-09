<template>
  <div class="app-container">

    <aside class="sidebar" :style="{ width: sidebarWidth + 'px' }">
      <div class="sidebar-header">
        <h2>Enterprise Agent</h2>
        <p class="subtitle">企业级智能决策助手</p>
      </div>
      <div class="sidebar-actions">
        <button class="btn-new" @click="newConversation">+ 新对话</button>
      </div>
      <div class="conversation-list">
        <div v-for="(s, i) in sessions" :key="i" :class="['conv-item', { active: s.session_id === sessionId, pinned: s.pinned }]" @click="selectSession(s)">
          <div class="conv-row">
            <span class="pin-icon" :class="{ active: s.pinned }" @click.stop="togglePin(s)" title="置顶">📌</span>
            <div v-if="editingTitle === s.session_id" class="conv-edit" @click.stop>
              <input v-model="editingText" @keydown.enter="saveRename(s)" @keydown.escape="cancelRename" @blur="saveRename(s)" />
            </div>
            <div v-else class="conv-text">{{ s.title?.slice(0, 30) || '新对话' }}</div>
            <span v-if="editingTitle !== s.session_id" class="edit-icon" @click.stop="startRename(s)" title="重命名">✏️</span>
            <span class="del-icon" @click.stop="removeSession(s)" title="删除">🗑️</span>
          </div>
          <div class="conv-time">{{ formatTime(s.created_at) }}</div>
        </div>
      </div>
    </aside>

    <div class="resizer" @mousedown.prevent="startResize">
      <div class="resizer-line"></div>
      <div class="resizer-handle" title="拖拽调整面板宽度">
        <span class="resizer-arrows">↔</span>
        <span class="resizer-dashes">⋮⋮</span>
      </div>
      <div class="resizer-line"></div>
    </div>

    <main class="main-area">
      <div class="chat-header">
        <span>会话: {{ sessionId?.slice(0, 8) || '新会话' }}...</span>
        <button class="btn-clear" @click="clearCurrentSession" :disabled="!sessionId">清除记忆</button>
      </div>

      <div class="messages" ref="messagesRef">
        <div v-for="(msg, i) in messages" :key="i" :class="['message', msg.role]">
          <div class="avatar">{{ msg.role === 'user' ? 'U' : 'A' }}</div>
          <div class="bubble">
            <div v-html="renderMarkdown(msg.content)" class="markdown-body"></div>
            <div v-if="msg.trace && msg.trace.length" class="trace-toggle" @click="toggleTrace(i)">
              {{ expandedTrace === i ? '收起' : '展开' }}推理过程 ({{ msg.trace.length }}步)
            </div>
            <div v-if="expandedTrace === i && msg.trace" class="trace-steps">
              <div v-for="(step, si) in msg.trace" :key="si" class="trace-step">
                <span class="step-tool">{{ step.tool }}</span>
                <div class="step-input">{{ step.tool_input }}</div>
                <div v-if="step.observation" class="step-obs">{{ step.observation }}</div>
              </div>
            </div>
          </div>
        </div>
        <div v-if="loading" class="message assistant">
          <div class="avatar">A</div>
          <div class="bubble typing"><span class="dot-pulse"></span> 思考中...</div>
        </div>
      </div>

      <div class="input-area">
        <textarea
          v-model="inputText"
          @keydown.enter.exact="send"
          placeholder="输入你的问题，按 Enter 发送..."
          :disabled="loading"
          rows="2"
        ></textarea>
        <button @click="send" :disabled="loading || !inputText.trim()">发送</button>
      </div>
    </main>
  </div>
</template>

<script setup>
import { ref, onMounted, nextTick, watch } from 'vue'
import { marked } from 'marked'
import { sendMessage, streamMessage, clearSession, fetchSessions, fetchMessages, pinSession, renameSession, deleteSession } from './api/index.js'

const sessionId = ref('')
const inputText = ref('')
const messages = ref([])
const loading = ref(false)
const sessions = ref([])
const expandedTrace = ref(null)
const messagesRef = ref(null)
const editingTitle = ref(null)
const editingText = ref('')
const sidebarWidth = ref(parseInt(localStorage.getItem('sidebarWidth') || '260'))

marked.setOptions({ breaks: true, gfm: true })

function renderMarkdown(text) {
  return marked.parse(text || '')
}

function formatTime(ts) {
  if (!ts) return ''
  const d = new Date(ts)
  return `${d.getMonth() + 1}/${d.getDate()} ${d.getHours().toString().padStart(2, '0')}:${d.getMinutes().toString().padStart(2, '0')}`
}

function newConversation() {
  cancelRename()
  sessionId.value = ''
  messages.value = []
  expandedTrace.value = null
  inputText.value = ''
}

async function selectSession(s) {
  if (s.session_id === sessionId.value) return
  cancelRename()
  sessionId.value = s.session_id
  messages.value = []
  expandedTrace.value = null
  try {
    const data = await fetchMessages(s.session_id)
    const logs = data.data || []
    const msgs = []
    for (let i = logs.length - 1; i >= 0; i--) {
      const log = logs[i]
      msgs.push({ role: 'user', content: log.query, trace: [] })
      msgs.push({ role: 'assistant', content: log.answer, trace: log.tools_used || [] })
    }
    messages.value = msgs
  } catch { /* ignore */ }
}

function toggleTrace(i) {
  expandedTrace.value = expandedTrace.value === i ? null : i
}

async function clearCurrentSession() {
  if (!sessionId.value) return
  cancelRename()
  await clearSession(sessionId.value)
  messages.value = []
  expandedTrace.value = null
  await loadSessions()
}

async function send() {
  const text = inputText.value.trim()
  if (!text || loading.value) return

  cancelRename()
  messages.value.push({ role: 'user', content: text })
  inputText.value = ''
  loading.value = true
  expandedTrace.value = null

  const curSessionId = sessionId.value || crypto.randomUUID()
  sessionId.value = curSessionId

  const msgIndex = messages.value.length
  messages.value.push({ role: 'assistant', content: '', trace: [] })
  let answer = ''

  streamMessage(text, curSessionId,
    (event) => {
      if (event.type === 'token') {
        answer += event.content
        messages.value[msgIndex].content = answer
      } else if (event.type === 'tool_call') {
        messages.value[msgIndex].trace.push({
          tool: event.tool,
          tool_input: event.input,
          observation: '',
        })
      } else if (event.type === 'tool_result') {
        const traces = messages.value[msgIndex].trace
        if (traces.length) traces[traces.length - 1].observation = event.output?.slice(0, 300)
      }
    },
    () => {
      loading.value = false
      loadSessions()
    },
    (err) => {
      messages.value[msgIndex].content = `请求失败: ${err.message}`
      loading.value = false
    },
  )
}

async function togglePin(s) {
  const newPinned = !s.pinned
  s.pinned = newPinned
  await pinSession(s.session_id, newPinned)
  sortSessions()
}

async function removeSession(s) {
  if (!s?.session_id) return
  if (!confirm(`确认删除会话「${s.title?.slice(0, 20) || '新对话'}」？`)) return
  cancelRename()
  const isCurrent = sessionId.value === s.session_id
  if (isCurrent) {
    sessionId.value = ''
    messages.value = []
    expandedTrace.value = null
  }
  await deleteSession(s.session_id)
  sessions.value = sessions.value.filter(x => x.session_id !== s.session_id)
  sortSessions()
}

function startResize(e) {
  const startX = e.clientX
  const startWidth = sidebarWidth.value

  function onMove(ev) {
    const w = startWidth + ev.clientX - startX
    sidebarWidth.value = Math.min(600, Math.max(180, w))
  }

  function onUp() {
    localStorage.setItem('sidebarWidth', String(sidebarWidth.value))
    document.removeEventListener('mousemove', onMove)
    document.removeEventListener('mouseup', onUp)
    document.body.style.cursor = ''
    document.body.style.userSelect = ''
  }

  document.addEventListener('mousemove', onMove)
  document.addEventListener('mouseup', onUp)
  document.body.style.cursor = 'col-resize'
  document.body.style.userSelect = 'none'
}

function startRename(s) {
  editingTitle.value = s.session_id
  editingText.value = s.title || ''
  nextTick(() => {
    document.querySelector('.conv-edit input')?.focus()
  })
}

function cancelRename() {
  editingTitle.value = null
  editingText.value = ''
}

async function saveRename(s) {
  if (editingTitle.value !== s.session_id) return
  const title = editingText.value.trim()
  if (!title) { cancelRename(); return }
  s.title = title
  editingTitle.value = null
  editingText.value = ''
  await renameSession(s.session_id, title)
}

function sortSessions() {
  sessions.value.sort((a, b) => (b.pinned || 0) - (a.pinned || 0))
}

async function loadSessions() {
  try {
    const data = await fetchSessions()
    sessions.value = data.data || []
    sortSessions()
  } catch { /* ignore */ }
}

onMounted(() => {
  const saved = localStorage.getItem('sessionId')
  if (saved) {
    sessionId.value = saved
    fetchMessages(saved).then(data => {
      const logs = data.data || []
      const msgs = []
      for (let i = logs.length - 1; i >= 0; i--) {
        const log = logs[i]
        msgs.push({ role: 'user', content: log.query, trace: [] })
        msgs.push({ role: 'assistant', content: log.answer, trace: log.tools_used || [] })
      }
      messages.value = msgs
    }).catch(() => {})
  }
  loadSessions()
})

watch(sessionId, (val) => {
  if (val) localStorage.setItem('sessionId', val)
  else localStorage.removeItem('sessionId')
})

watch(messages, () => {
  nextTick(() => {
    if (messagesRef.value) {
      messagesRef.value.scrollTop = messagesRef.value.scrollHeight
    }
  })
}, { deep: true })
</script>

<style>
html, body { margin: 0; padding: 0; }

.app-container {
  display: flex;
  height: 100vh;
  max-height: 100vh;
}

/* Sidebar */
.sidebar {
  background: rgba(0, 21, 41, 0.88);
  color: #fff;
  display: flex;
  flex-direction: column;
  flex-shrink: 0;
  backdrop-filter: blur(6px);
}
.sidebar-header {
  padding: 20px 16px;
  border-bottom: 1px solid rgba(255,255,255,.1);
}
.sidebar-header h2 { font-size: 16px; margin: 0; }
.subtitle { font-size: 11px; color: rgba(255,255,255,.5); margin-top: 4px; }
.sidebar-actions { padding: 12px 16px; }
.btn-new {
  width: 100%;
  padding: 8px;
  background: #1677ff;
  color: #fff;
  border: none;
  border-radius: 6px;
  cursor: pointer;
  font-size: 13px;
}
.btn-new:hover { background: #4096ff; }
.conversation-list { flex: 1; overflow-y: auto; padding: 0 8px; }
.conv-item {
  padding: 10px 8px;
  border-radius: 6px;
  cursor: pointer;
  margin-bottom: 2px;
}
.conv-item:hover { background: rgba(255,255,255,.08); }
.conv-item.active { background: rgba(22,119,255,.25); }
.conv-row { display: flex; align-items: center; gap: 4px; }
.conv-text { font-size: 13px; color: rgba(255,255,255,.85); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; flex: 1; cursor: text; }
.conv-edit { flex: 1; }
.conv-edit input { width: 100%; padding: 2px 6px; font-size: 13px; border: 1px solid #1677ff; border-radius: 4px; background: #fff; color: #333; outline: none; }
.conv-item.pinned { background: rgba(22,119,255,.12); }
.conv-time { font-size: 11px; color: rgba(255,255,255,.35); margin-top: 2px; }
.pin-icon { font-size: 12px; cursor: pointer; opacity: .35; transition: opacity .2s; user-select: none; line-height: 1; }
.conv-item:hover .pin-icon { opacity: .7; }
.pin-icon.active { opacity: 1; }
.edit-icon, .del-icon { font-size: 11px; cursor: pointer; opacity: 0; transition: opacity .2s; user-select: none; line-height: 1; }
.conv-item:hover .edit-icon, .conv-item:hover .del-icon { opacity: .5; }
.conv-item .edit-icon:hover, .conv-item .del-icon:hover { opacity: 1; }
.del-icon { margin-left: 2px; }

/* Resizer */
.resizer {
  position: relative;
  width: 10px;
  cursor: col-resize;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
  flex-shrink: 0;
  background: transparent;
  z-index: 10;
  user-select: none;
}
.resizer::after {
  content: '';
  position: absolute;
  top: 0; bottom: 0; left: 3px; right: 3px;
  background: transparent;
  transition: background .15s;
  pointer-events: none;
}
.resizer:hover::after { background: rgba(22,119,255,.06); }
.resizer-line {
  width: 1px;
  height: 40%;
  background: rgba(0,0,0,.08);
  transition: background .2s;
  pointer-events: none;
}
.resizer:hover .resizer-line { background: rgba(22,119,255,.3); }
.resizer-handle {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 0;
  line-height: 1;
  color: rgba(0,0,0,.2);
  transition: color .2s;
  pointer-events: none;
}
.resizer:hover .resizer-handle { color: #1677ff; }
.resizer-arrows { font-size: 10px; }
.resizer-dashes { font-size: 9px; letter-spacing: -1px; }

/* Main */
.main-area {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-width: 0;
  background: rgba(255, 255, 255, 0.85);
  backdrop-filter: blur(8px);
}
.chat-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 20px;
  border-bottom: 1px solid rgba(232, 232, 232, 0.6);
  background: rgba(255, 255, 255, 0.7);
  font-size: 13px;
  color: #666;
}
.btn-clear {
  padding: 4px 12px;
  background: #fff;
  border: 1px solid #d9d9d9;
  border-radius: 4px;
  cursor: pointer;
  font-size: 12px;
}
.btn-clear:hover { border-color: #1677ff; color: #1677ff; }
.btn-clear:disabled { opacity: .4; cursor: not-allowed; }

/* Messages */
.messages {
  flex: 1;
  overflow-y: auto;
  padding: 20px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.message {
  display: flex;
  gap: 10px;
  max-width: 80%;
}
.message.user { align-self: flex-end; flex-direction: row-reverse; }
.message.assistant { align-self: flex-start; }
.avatar {
  width: 32px;
  height: 32px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 13px;
  font-weight: 600;
  flex-shrink: 0;
}
.message.user .avatar { background: #1677ff; color: #fff; }
.message.assistant .avatar { background: #52c41a; color: #fff; }
.bubble {
  padding: 10px 14px;
  border-radius: 8px;
  font-size: 14px;
  line-height: 1.6;
  word-break: break-word;
}
.message.user .bubble { background: #1677ff; color: #fff; border-radius: 8px 2px 8px 8px; }
.message.assistant .bubble { background: rgba(255, 255, 255, 0.9); color: #333; border: 1px solid rgba(232, 232, 232, 0.6); border-radius: 2px 8px 8px 8px; }
.typing { color: #999; font-style: italic; }
.dot-pulse::after { content: ''; animation: pulse 1.4s infinite; }
@keyframes pulse { 0%, 100% { opacity: 1; } 50% { opacity: .3; } }

/* Markdown */
.markdown-body pre { background: #f6f8fa; padding: 12px; border-radius: 6px; overflow-x: auto; font-size: 13px; }
.markdown-body code { background: #f6f8fa; padding: 2px 6px; border-radius: 3px; font-size: 13px; }
.markdown-body pre code { background: none; padding: 0; }
.markdown-body p { margin: 4px 0; }
.markdown-body ul, .markdown-body ol { padding-left: 20px; }
.markdown-body h1, .markdown-body h2, .markdown-body h3 { margin: 8px 0 4px; }

/* Trace */
.trace-toggle {
  margin-top: 8px;
  font-size: 12px;
  color: #1677ff;
  cursor: pointer;
}
.trace-steps {
  margin-top: 8px;
  border-top: 1px solid #eee;
  padding-top: 8px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.trace-step { font-size: 12px; }
.step-tool {
  display: inline-block;
  padding: 1px 6px;
  background: #e6f4ff;
  color: #1677ff;
  border-radius: 3px;
  font-weight: 600;
}
.step-input { color: #666; margin: 2px 0; font-family: monospace; font-size: 11px; }
.step-obs { color: #999; font-size: 11px; }

/* Input */
.input-area {
  display: flex;
  gap: 10px;
  padding: 16px 20px;
  border-top: 1px solid rgba(232, 232, 232, 0.6);
  background: rgba(255, 255, 255, 0.7);
}
.input-area textarea {
  flex: 1;
  resize: none;
  border: 1px solid #d9d9d9;
  border-radius: 6px;
  padding: 10px 12px;
  font-size: 14px;
  outline: none;
  font-family: inherit;
}
.input-area textarea:focus { border-color: #1677ff; }
.input-area button {
  padding: 8px 20px;
  background: #1677ff;
  color: #fff;
  border: none;
  border-radius: 6px;
  cursor: pointer;
  font-size: 14px;
  align-self: flex-end;
}
.input-area button:hover { background: #4096ff; }
.input-area button:disabled { background: #a0c4ff; cursor: not-allowed; }
</style>
