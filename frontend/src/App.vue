<script setup lang="ts">
import { computed, ref, onMounted, onBeforeUnmount, defineAsyncComponent, watch, nextTick } from 'vue'
import { invoke } from '@tauri-apps/api/core'
import { getCurrentWindow } from '@tauri-apps/api/window'
import {
  Plus,
  Download,
  History,
  Clock,
  LayoutGrid,
  Settings,
  Eye,
  EyeOff,
  Sun,
  Moon,
  Monitor,
  Minus,
  Square,
  X,
  Pause,
  Play,
  RotateCw,
  FolderOpen,
  Trash2,
  Search,
  ArrowDownWideNarrow,
  ChevronLeft,
  ChevronRight,
  CirclePause,
  CircleCheck,
  CircleAlert,
  BookOpen,
  Compass,
} from 'lucide-vue-next'
import {
  views,
  states,
  formats,
  useDesk,
  speed,
  control,
  write,
  type Task,
  type Action,
  type View,
} from './store'
import Cover from './Cover.vue'
import NewTask from './NewTask.vue'
const SettingsPanel = defineAsyncComponent(() => import('./SettingsPanel.vue'))
const TaskDialog = defineAsyncComponent(() => import('./TaskDialog.vue'))
const Discover = defineAsyncComponent(() => import('./Discover.vue'))
const discovery = ref<InstanceType<typeof Discover>>()
const exploring = ref(false)
const visited = ref(false)
const desk = useDesk(),
  win = getCurrentWindow()
const navIcons = {
  all: LayoutGrid,
  running: Download,
  queued: Clock,
  paused: CirclePause,
  pausing: CirclePause,
  done: CircleCheck,
  failed: CircleAlert,
  history: History,
}
const colors = {
  running: 'run',
  queued: 'wait',
  paused: 'pause',
  pausing: 'pause',
  done: 'done',
  failed: 'fail',
}
const actions = {
  pause: { text: '暂停', icon: Pause },
  resume: { text: '继续', icon: Play },
  retry: { text: '重试', icon: RotateCw },
}
const create = ref<InstanceType<typeof NewTask>>()
const showCovers = ref(false),
  panel = ref(false),
  detail = ref<Task>(),
  deleting = ref<string[]>([])
const search = ref<HTMLInputElement>(),
  list = ref<HTMLElement>(),
  newBtn = ref<HTMLButtonElement>()
const all = computed(
  () => desk.result.items.length > 0 && desk.result.items.length === desk.selected.length,
)
const current = computed(
  () => desk.result.items.find((t) => t.key === detail.value?.key) ?? detail.value,
)
const bulk = computed<Action | null>(() => {
  const c = desk.result.counts
  if (desk.filter.q || ['history', 'done'].includes(desk.filter.view)) return null
  if (desk.filter.view === 'failed') return c.failed ? 'retry' : null
  if (desk.filter.view === 'paused') return c.paused ? 'resume' : null
  if (desk.filter.view === 'all' ? c.running || c.queued : c[desk.filter.view]) return 'pause'
  return c.paused && desk.filter.view === 'all' ? 'resume' : null
})
const media = matchMedia('(prefers-color-scheme:dark)')
function setTheme() {
  const mode = desk.prefs.theme
  document.documentElement.classList.toggle(
    'dark',
    mode === 'moon' || (mode === 'auto' && media.matches),
  )
}
watch(() => desk.prefs.theme, setTheme, { immediate: true })
media.addEventListener('change', setTheme)
function theme() {
  const theme =
    desk.prefs.theme === 'auto'
      ? media.matches
        ? 'sun'
        : 'moon'
      : desk.prefs.theme === 'moon'
        ? 'sun'
        : 'auto'
  void desk.perform(async () => {
    desk.prefs = await write('preferences.set', { ...desk.prefs, theme })
  })
}
function navigate(v: View, page = 0) {
  exploring.value = false
  desk.navigate(v, page)
  if (list.value) list.value.scrollTop = 0
}
function explore() {
  clearTimeout(debounce)
  visited.value = exploring.value = true
}
function key(e: KeyboardEvent) {
  if (!e.ctrlKey || document.querySelector('dialog[open]')) return
  if (e.key.toLowerCase() === 'n') {
    e.preventDefault()
    create.value?.open()
  }
  if (e.key.toLowerCase() === 'f') {
    e.preventDefault()
    if (exploring.value) return discovery.value?.focusSearch()
    desk.selected = []
    nextTick(() => search.value?.focus())
  }
}
function openFolder(t: Task) {
  invoke('folder_open', { key: t.key }).catch(desk.notify)
}
let debounce = 0
function find() {
  clearTimeout(debounce)
  debounce = window.setTimeout(() => navigate(desk.filter.view), 180)
}
async function actAll(op: Action) {
  await desk.perform(async () => {
    const { processed } = await write('tasks.action', { op, view: desk.filter.view })
    desk.notify('已处理 ' + processed + ' 项')
    await desk.reload()
  })
}
onMounted(async () => {
  document.addEventListener('keydown', key)
  const started = desk.init()
  const bench = await invoke<boolean>('benchmark')
  if (bench) {
    requestAnimationFrame(() =>
      requestAnimationFrame(async () => {
        await invoke('mark', { stage: 'paint' })
        newBtn.value?.click()
        await nextTick()
        if (document.activeElement?.tagName === 'TEXTAREA')
          requestAnimationFrame(() => invoke('mark', { stage: 'input' }))
      }),
    )
    await started
    if (desk.ready) await invoke('mark', { stage: 'ready' })
  }
})
onBeforeUnmount(() => {
  document.removeEventListener('keydown', key)
  media.removeEventListener('change', setTheme)
})
</script>
<template>
  <header data-tauri-drag-region>
    <img class="mark" src="./brand.svg" alt="" /><strong data-tauri-drag-region>JMComicDownload</strong>
    <div class="fill" data-tauri-drag-region></div>
    <button class="cover-toggle" :class="{ active: showCovers }" @click="showCovers = !showCovers">
      <Eye v-if="showCovers" /><EyeOff v-else />
      {{ showCovers ? '隐藏封面' : '显示封面' }}
    </button>
    <button class="icon" title="切换主题" :disabled="!desk.ready" @click="theme">
      <component :is="{ auto: Monitor, sun: Sun, moon: Moon }[desk.prefs.theme]" />
    </button>
    <div class="sep"></div>
    <button class="win" title="最小化" @click="win.minimize()"><Minus /></button>
    <button class="win" title="最大化或还原" @click="win.toggleMaximize()"><Square /></button>
    <button class="win exit" title="关闭" @click="win.close()"><X /></button>
  </header>
  <div class="shell">
    <aside>
      <button class="primary create" title="新建下载 (Ctrl+N)" ref="newBtn" @click="create?.open()">
        <Plus /><span>新建下载</span>
      </button>
      <div id="nav">
        <button class="nav" title="发现" :class="{ active: exploring }" @click="explore">
          <Compass /><span>发现</span>
        </button>
        <template v-for="(label, v) in views" :key="v">
          <div class="rule" v-if="v === 'history'"></div>
          <button
            class="nav"
            :title="label"
            :class="{ active: !exploring && desk.filter.view === v }"
            @click="navigate(v)"
          >
            <component :is="navIcons[v]" /><span>{{ label }}</span
            ><span v-if="v !== 'history'">{{ desk.ready ? desk.result.counts[v] || 0 : '—' }}</span>
          </button>
        </template>
      </div>
      <div class="art"><img src="./coast.svg" alt="" /></div>
      <button class="nav" title="设置中心" @click="panel = true">
        <Settings /><span>设置中心</span>
      </button>
    </aside>
    <Discover
      v-if="visited"
      v-show="exploring"
      ref="discovery"
      :active="exploring"
      :show-covers="showCovers"
      @download="create?.open($event)"
    />
    <main v-if="!exploring">
      <div class="bar" v-if="!desk.selected.length">
        <h1>{{ views[desk.filter.view] }}</h1>
        <div class="fill"></div>
        <label class="search"
          ><Search /><input
            ref="search"
            type="search"
            placeholder="搜索作品名或编号"
            aria-label="搜索作品"
            v-model="desk.filter.q"
            @input="find"
          /><kbd v-if="!desk.filter.q">Ctrl F</kbd></label
        >
        <button v-if="bulk" class="outline mass" :disabled="desk.busy" @click="actAll(bulk)">
          <component :is="actions[bulk].icon" /><span>全部{{ actions[bulk].text }}</span>
        </button>
        <label class="outline flex sorter" title="排序"
          ><ArrowDownWideNarrow /><select
            v-model="desk.filter.sort"
            aria-label="排序"
            @change="navigate(desk.filter.view)"
          >
            <option value="smart">排序</option>
            <option value="new">最新创建</option>
            <option value="old">最早创建</option>
            <option value="title">作品名称</option>
          </select></label
        >
      </div>
      <div v-else class="bar">
        <b>已选 {{ desk.selected.length }} 项</b>
        <div class="fill"></div>
        <div class="actions">
          <button
            v-for="(a, op) in actions"
            :key="op"
            :disabled="desk.busy"
            @click="desk.act(op, desk.selected)"
          >
            <component :is="a.icon" />{{ a.text }}
          </button>
          <button class="bad" :disabled="desk.busy" @click="deleting = [...desk.selected]">
            <Trash2 />批量删除
          </button>
          <button class="icon" title="取消选择" @click="desk.selected = []"><X /></button>
        </div>
      </div>
      <div class="head grid">
        <input
          type="checkbox"
          aria-label="选择本页"
          :checked="all"
          :indeterminate="!!desk.selected.length && !all"
          :disabled="!desk.result.items.length"
          @change="desk.selected = all ? [] : desk.result.items.map((t) => t.key)"
        />
        <div>作品信息</div>
        <div>下载进度</div>
        <div>状态</div>
        <div>操作</div>
      </div>
      <div id="list" ref="list">
        <div class="empty" v-if="desk.failure">
          <CircleAlert />
          <h3>下载引擎不可用</h3>
          <p>{{ desk.failure }}</p>
          <button class="outline" @click="desk.init(true)">重新连接</button>
        </div>
        <div class="empty" v-else-if="!desk.ready">
          <Clock />
          <h3>正在准备下载引擎</h3>
          <p class="muted">可先新建下载，准备就绪后即可提交。</p>
        </div>
        <div v-else-if="!desk.result.items.length" class="empty">
          <BookOpen />
          <h3>{{ desk.filter.q ? '没有匹配的作品' : '当前分类暂无任务' }}</h3>
          <button
            v-if="desk.filter.q"
            class="outline"
            @click="() => { desk.filter.q = ''; find() }"
          >
            清空搜索
          </button>
          <button v-else class="primary" @click="create?.open()">新建下载</button>
        </div>
        <div
          v-else
          v-for="t in desk.result.items"
          :key="t.key"
          class="row grid"
          :class="{ selected: desk.selected.includes(t.key) }"
        >
          <input
            type="checkbox"
            :aria-label="'选择 JM' + t.aid"
            :value="t.key"
            v-model="desk.selected"
          />
          <div class="info">
            <Cover v-if="showCovers" :task="t" />
            <div class="fill">
              <button class="name cut" :title="t.title || '等待读取作品信息'" @click="detail = t">
                {{ t.title || 'JM' + t.aid }}
              </button>
              <div class="meta">
                <span>JM{{ t.aid }}</span
                ><b class="tag" v-for="f in t.formats" :key="f">{{ formats[f] }}</b>
              </div>
              <span class="path cut" :title="t.folder">{{
                desk.filter.view === 'history' ? t.created : t.folder
              }}</span>
            </div>
          </div>
          <div class="prog" :class="colors[t.state]" title="包含导出时，下载占 80%，导出占 20%">
            <div class="numbers">
              <span>{{ t.total ? t.count + ' / ' + t.total + ' 页' : '页数待获取' }}</span
              ><b>{{ t.percent == null ? '—' : t.percent + '%' }}</b>
            </div>
            <div class="rail"><div :style="{ width: (t.percent ?? 0) + '%' }"></div></div>
          </div>
          <div class="status" :class="colors[t.state]" :title="t.detail">
            <div class="flex"><component :is="navIcons[t.state]" />{{ states[t.state] }}</div>
            <small class="cut" v-if="t.state === 'running' || t.state === 'failed'">{{
              t.speedBps != null ? speed(t.speedBps) : t.detail || '—'
            }}</small>
          </div>
          <div class="ops">
            <button
              v-if="control(t)"
              class="icon first"
              :title="actions[control(t)!].text"
              :disabled="desk.busy"
              @click="desk.act(control(t)!, [t.key])"
            >
              <component :is="actions[control(t)!].icon" />
            </button>
            <button class="icon" title="打开目录" @click="openFolder(t)"><FolderOpen /></button>
            <button class="icon detailBtn" @click="detail = t">详情</button>
          </div>
        </div>
      </div>
    </main>
  </div>
  <footer>
    <i class="dot" :class="{ waiting: !desk.ready }"></i
    ><span class="engine">{{ desk.ready ? '引擎就绪' : desk.failure ? '连接失败' : '初始化中' }}</span>
    <div class="sep"></div>
    <div class="flex totalSpeed" title="近 5 秒有效图片接收均速">
      <Download />{{ speed(desk.result.speedBps)
      }}<span class="secondary" v-if="desk.ready">{{ desk.result.counts.running || 0 }} 项下载中</span>
    </div>
    <div class="fill"></div>
    <span v-if="desk.result.issues" class="bad">已隔离 {{ desk.result.issues }} 条异常记录</span>
    <div class="pages" v-if="!exploring">
      <span>共 {{ desk.ready ? desk.result.total : '—' }} 项</span>
      <button
        class="icon"
        title="上一页"
        :disabled="!desk.filter.page"
        @click="navigate(desk.filter.view, desk.filter.page - 1)"
      >
        <ChevronLeft />
      </button>
      {{ desk.filter.page + 1 }} / {{ desk.pages }}
      <button
        class="icon"
        title="下一页"
        :disabled="desk.filter.page + 1 >= desk.pages"
        @click="navigate(desk.filter.view, desk.filter.page + 1)"
      >
        <ChevronRight />
      </button>
    </div>
  </footer>
  <NewTask ref="create" />
  <SettingsPanel v-if="panel" @close="panel = false" />
  <TaskDialog
    v-if="detail || deleting.length"
    :task="current"
    :keys="deleting"
    @close="() => { detail = undefined; deleting = [] }"
  />
  <div id="toast" role="status" v-if="desk.message">{{ desk.message }}</div>
</template>
