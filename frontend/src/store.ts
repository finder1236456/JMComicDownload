import { defineStore } from 'pinia'
import { ref, reactive, computed } from 'vue'
import { invoke, Channel } from '@tauri-apps/api/core'

export const formats = { images: '原始图片', zip: 'ZIP', pdf: 'PDF', png: '长图 PNG' }
export const states = {
  queued: '等待中',
  running: '下载中',
  pausing: '暂停中',
  paused: '已暂停',
  done: '已完成',
  failed: '下载失败',
}
export const views = {
  all: '全部任务',
  running: '下载中',
  queued: '等待中',
  paused: '已暂停',
  done: '已完成',
  failed: '下载失败',
  history: '下载历史',
}
export type View = keyof typeof views
export type Format = keyof typeof formats
export type Action = 'pause' | 'resume' | 'retry'
export interface Task {
  key: string
  aid: string
  title: string
  state: keyof typeof states
  folder: string
  formats: Format[]
  created: string
  count: number | null
  total: number | null
  percent: number | null
  detail: string
  attempts: number
  speedBps: number | null
  rev: number
}
export interface Choice {
  path: string
  formats: Format[]
}
export interface Prefs extends Choice {
  tasks: number
  images: number
  retries: number
  timeout: number
  theme: 'auto' | 'sun' | 'moon'
  tray: boolean
  last: Choice | null
}
interface Page {
  items: Task[]
  counts: Record<string, number>
  total: number
  page: number
  speedBps: number | null
  issues: number
  revision: number
}
export interface DeletePreview {
  items: (Pick<Task, 'key' | 'title' | 'aid' | 'state' | 'folder'> & {
    files: number | null
    legacy: boolean
    warning: string
    sample: string[]
  })[]
  token: string
}
export interface Category {
  name: string
  slug: string
  subs: { name: string; slug: string }[]
}
export interface DiscoverPage {
  items: { aid: string; title: string; author: string; category: string; position: number }[]
  total: number
  pages: number
}
interface Methods {
  'discover.tags': string[]
  'discover.categories': Category[]
  'discover.list': DiscoverPage
  'discover.cover': string | null
  'tasks.list': Page
  'tasks.add': { added: string[]; skipped: string[]; errors: string[] }
  'tasks.action': { ok: string[]; processed: number }
  'preferences.get': Prefs
  'preferences.set': Prefs
  'deletion.preview': DeletePreview
  'deletion.files': string[]
  'deletion.confirm': { ok: string[]; errors: string[] }
  'cover.get': string | null
  'cache.info': number
  'cache.clear': number
}
export const call = <K extends keyof Methods>(method: K, params: object = {}) =>
  invoke<Methods[K]>('query', { method, params })
export function write<K extends keyof Methods>(method: K, params: object) {
  return call(method, { ...params, requestId: crypto.randomUUID() })
}
export function speed(bytes: number | null) {
  if (bytes === null || bytes === undefined) return '—'
  return bytes >= 1e6 ? (bytes / 1e6).toFixed(2) + ' MB/s' : (bytes / 1e3).toFixed(1) + ' KB/s'
}
export function control(task: Task): Action | null {
  return task.state === 'running' || task.state === 'queued'
    ? 'pause'
    : task.state === 'failed'
      ? 'retry'
      : task.state === 'paused'
        ? 'resume'
        : null
}
export function parseIds(text: string) {
  const ids = new Set<string>(),
    invalid: string[] = []
  let duplicates = 0
  for (const word of text
    .trim()
    .split(/[\s,，、;；]+/)
    .filter(Boolean)) {
    const m =
      word.match(/^(?:jm)?([0-9]{1,15})$/i) ||
      word.match(/^https?:\/\/[^/?#]+\/(?:[^/?#]+\/)*album\/([0-9]{1,15})(?:[/?#].*)?$/i)
    if (!m || !Number(m[1])) {
      invalid.push(word.slice(0, 60))
      continue
    }
    const id = String(Number(m[1]))
    if (ids.has(id)) duplicates++
    ids.add(id)
  }
  return { ids: [...ids], invalid, duplicates }
}

export const useDesk = defineStore('desk', () => {
  const prefs = ref<Prefs>({
    formats: ['images'],
    path: '',
    tasks: 2,
    images: 3,
    retries: 2,
    timeout: 25,
    tray: false,
    theme: 'auto',
    last: null,
  })
  const result = ref<Page>({
    items: [],
    counts: {},
    page: 0,
    total: 0,
    speedBps: null,
    issues: 0,
    revision: 0,
  })
  const filter = reactive({ view: 'all' as View, q: '', sort: 'smart', page: 0, limit: 50 })
  const busy = ref(false),
    selected = ref<string[]>([]),
    message = ref(''),
    failure = ref(''),
    ready = ref(false),
    coverEpoch = ref(0)
  const pages = computed(() => Math.max(1, Math.ceil(result.value.total / filter.limit)))
  let generation = 0,
    timer = 0,
    toastTimer = 0,
    ratesTimer = 0
  const stream = new Channel<number>()
  function notify(s: unknown) {
    message.value = String(s)
    clearTimeout(toastTimer)
    toastTimer = window.setTimeout(() => (message.value = ''), 5000)
  }
  async function reload() {
    const id = ++generation
    try {
      const page = await call('tasks.list', { ...filter })
      if (id !== generation) return
      result.value = page
      filter.page = page.page
      selected.value = selected.value.filter((k) => page.items.some((t) => t.key === k))
      failure.value = ''
      ready.value = true
    } catch (e) {
      if (id === generation) {
        failure.value = String(e)
        ready.value = false
      }
    }
  }
  function queue() {
    if (timer) return
    timer = window.setTimeout(() => {
      timer = 0
      void reload()
    }, 160)
  }
  stream.onmessage = (rev) => {
    if (rev < 0) {
      ready.value = false
      failure.value = '下载引擎已退出，请重新连接'
      return
    }
    if (ready.value) queue()
  }
  async function init(recover = false) {
    failure.value = ''
    ready.value = false
    try {
      if (recover) await invoke('reconnect')
      await invoke('watch', { channel: stream })
      await Promise.all([reload(), call('preferences.get').then((c) => (prefs.value = c))])
      clearInterval(ratesTimer)
      ratesTimer = window.setInterval(() => {
        if (ready.value && result.value.counts.running) queue()
      }, 1000)
    } catch (e) {
      failure.value = String(e)
      ready.value = false
    }
  }
  function navigate(view: View, page = 0) {
    if (view !== filter.view) {
      filter.q = ''
      filter.sort = 'smart'
    }
    filter.view = view
    filter.page = page
    selected.value = []
    if (ready.value) void reload()
  }
  async function perform(fn: () => Promise<void>) {
    if (busy.value) return
    busy.value = true
    try {
      await fn()
    } catch (e) {
      notify(e)
    } finally {
      busy.value = false
    }
  }
  async function act(op: Action, keys: string[]) {
    await perform(async () => {
      const { ok } = await write('tasks.action', { op, keys })
      selected.value = []
      notify('已处理 ' + ok.length + ' 项，跳过 ' + (keys.length - ok.length) + ' 项')
      await reload()
    })
  }
  return {
    prefs,
    result,
    filter,
    busy,
    selected,
    message,
    failure,
    ready,
    pages,
    coverEpoch,
    notify,
    reload,
    init,
    navigate,
    act,
    perform,
  }
})
