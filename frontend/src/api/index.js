const BASE = '/api/v1'

export async function sendMessage(query, sessionId) {
  const res = await fetch(`${BASE}/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query, session_id: sessionId }),
  })
  if (!res.ok) throw new Error(`HTTP ${res.status}`)
  return res.json()
}

export function streamMessage(query, sessionId, onEvent, onDone, onError) {
  const controller = new AbortController()

  fetch(`${BASE}/chat/stream`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query, session_id: sessionId }),
    signal: controller.signal,
  }).then(async (res) => {
    if (!res.ok) { onError(new Error(`HTTP ${res.status}`)); return }
    const reader = res.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''

    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      const lines = buffer.split('\n')
      buffer = lines.pop() || ''
      for (const line of lines) {
        if (!line.startsWith('data: ')) continue
        const data = line.slice(6).trim()
        if (data === '[DONE]') { onDone(); return }
        try {
          const event = JSON.parse(data)
          onEvent(event)
        } catch { /* skip */ }
      }
    }
    onDone()
  }).catch((err) => {
    if (err.name !== 'AbortError') onError(err)
  })

  return controller
}

export async function clearSession(sessionId) {
  const res = await fetch(`${BASE}/session/clear`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ session_id: sessionId }),
  })
  return res.json()
}

export async function fetchSessions() {
  const res = await fetch(`${BASE}/conversations/sessions`)
  return res.json()
}

export async function fetchMessages(sessionId) {
  const res = await fetch(`${BASE}/conversations?session_id=${sessionId}&limit=100`)
  return res.json()
}

export async function pinSession(sessionId, pinned) {
  const res = await fetch(`${BASE}/sessions/${sessionId}/pin?pinned=${pinned}`, { method: 'PATCH' })
  return res.json()
}

export async function renameSession(sessionId, title) {
  const res = await fetch(`${BASE}/sessions/${sessionId}/rename?title=${encodeURIComponent(title)}`, { method: 'PATCH' })
  return res.json()
}

export async function deleteSession(sessionId) {
  const res = await fetch(`${BASE}/sessions/${sessionId}`, { method: 'DELETE' })
  return res.json()
}
