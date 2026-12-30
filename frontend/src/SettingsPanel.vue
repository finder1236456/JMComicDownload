<script setup lang="ts">
import { ref, onMounted, watch } from 'vue'
import { invoke } from '@tauri-apps/api/core'
import { X } from 'lucide-vue-next'
import { ElInputNumber } from 'element-plus'
import { version } from '../package.json'
import 'element-plus/es/components/input-number/style/css'
import 'element-plus/theme-chalk/dark/css-vars.css'
import ChoiceFields from './ChoiceFields.vue'
import { call, write, useDesk, type Prefs } from './store'
const desk = useDesk(),
  emit = defineEmits<{ close: [] }>()
const dialog = ref<HTMLDialogElement>(),
  tab = ref('下载'),
  note = ref(''),
  cache = ref<number>(),
  newer = ref(false)
const draft = ref<Prefs>(JSON.parse(JSON.stringify(desk.prefs)))
const fields = [
  ['tasks', '并发任务', 1, 4],
  ['images', '图片并发', 1, 8],
  ['retries', '失败重试', 0, 8],
  ['timeout', '超时（秒）', 5, 120],
] as const
const modes = { auto: '跟随系统', sun: '浅色', moon: '深色' }
onMounted(() => dialog.value!.showModal())
watch(
  () => desk.prefs,
  (p) => {
    draft.value = JSON.parse(JSON.stringify(p))
  },
)
watch(tab, async (t) => {
  note.value = ''
  if (t === '系统与缓存' && desk.ready)
    try {
      cache.value = await call('cache.info')
    } catch (e) {
      note.value = String(e)
    }
})
async function save() {
  try {
    desk.prefs = await write('preferences.set', draft.value)
    emit('close')
    desk.notify('设置已保存')
  } catch (e) {
    note.value = String(e)
  }
}
async function clearCovers() {
  try {
    cache.value = await call('cache.clear')
    desk.coverEpoch++
    note.value = '已清理封面缓存'
  } catch (e) {
    note.value = String(e)
  }
}
async function clearVersions() {
  try {
    note.value = '已清理 ' + (await invoke<number>('clear_versions')) + ' 个旧版运行库'
  } catch (e) {
    note.value = String(e)
  }
}
async function check() {
  note.value = '正在检查版本…'
  try {
    const r = await invoke<{ newer: boolean; latest: string }>('check_release')
    newer.value = r.newer
    note.value = r.newer ? '发现更新 ' + r.latest : '当前版本无需更新'
  } catch (e) {
    note.value = '检查失败，请检查网络。' + String(e)
  }
}
function open(project: string) {
  invoke('open_project', { project }).catch((e) => (note.value = String(e)))
}
</script>
<template>
  <dialog ref="dialog" aria-label="设置中心" @cancel.prevent="emit('close')">
    <div class="dlghead">
      <h2 class="fill">设置中心</h2>
      <button class="icon" title="关闭" @click="emit('close')"><X /></button>
    </div>
    <div class="body">
      <div class="tabs">
        <button
          v-for="t in ['下载', '系统与缓存', '关于']"
          :key="t"
          :class="{ active: tab === t }"
          @click="tab = t"
        >
          {{ t }}
        </button>
      </div>
      <template v-if="tab === '关于'">
        <h2>JMComicDownload {{ version }}</h2>
        <div class="line">
          <button class="link" @click="open('origin')">finder1236456 / JMComicDownload</button
          ><button class="outline" @click="check">检查更新</button>
        </div>
        <div class="note">
          <p>
            发现和下载由 hect0x7 的
            <button class="link" @click="open('upstream')">JMComic-Crawler-Python</button>
            2.7.19（MIT）提供。
          </p>
          <p>使用 Pillow 和 ReportLab 处理图片和生成 PDF。</p>
        </div>
        <p>请仅下载有权保存的内容。</p>
        <button v-if="newer" class="link" @click="open('release')">查看 GitHub Releases</button>
      </template>
      <p v-else-if="!desk.ready">{{ desk.failure || '正在加载设置…' }}</p>
      <template v-else-if="tab === '下载'">
        <ChoiceFields :model="draft" @error="note = $event" />
        <div class="two">
          <label class="line" v-for="[key, label, min, max] of fields" :key="key"
            >{{ label }}
            <ElInputNumber
              v-model="draft[key]"
              :min="min"
              :max="max"
              :step="1"
              step-strictly
              controls-position="right"
              size="small"
            />
          </label>
        </div>
        <small
          >图片并发为全局上限，在当前运行任务结束后生效。修改默认目录或格式会重置上次新建时的选择。</small
        >
      </template>
      <template v-else>
        <label class="line"
          >外观主题<select v-model="draft.theme">
            <option v-for="(label, k) in modes" :key="k" :value="k">{{ label }}</option>
          </select></label
        >
        <label class="line"
          >关闭窗口时最小化到系统托盘<input type="checkbox" v-model="draft.tray"
        /></label>
        <p class="note">启用后，关闭窗口时下载将继续。请从托盘菜单选择「退出」来关闭程序。</p>
        <div class="line">
          本地封面缓存 {{ cache == null ? '—' : (cache / 1048576).toFixed(2) + ' MiB'
          }}<button class="outline" @click="clearCovers">清理封面</button>
        </div>
        <div class="line">
          旧版运行时<button class="outline" @click="clearVersions">清理旧版本</button>
        </div>
        <small>保留当前运行时、历史记录、下载文件和断点。</small>
      </template>
      <p v-if="note" role="status">{{ note }}</p>
    </div>
    <div class="dlgfoot">
      <button class="outline" @click="emit('close')">取消</button
      ><button class="primary" :disabled="!desk.ready" @click="save">保存设置</button>
    </div>
  </dialog>
</template>
