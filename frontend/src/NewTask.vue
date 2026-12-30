<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { invoke } from '@tauri-apps/api/core'
import { ClipboardPaste, X } from 'lucide-vue-next'
import ChoiceFields from './ChoiceFields.vue'
import { useDesk, parseIds, write, type Choice } from './store'
const desk = useDesk(),
  dialog = ref<HTMLDialogElement>(),
  text = ref(''),
  error = ref('')
const choice = ref<Choice>({ path: '', formats: ['images'] })
const parsed = computed(() => parseIds(text.value))
const valid = computed(
  () =>
    desk.ready &&
    parsed.value.ids.length > 0 &&
    parsed.value.ids.length <= 500 &&
    !parsed.value.invalid.length &&
    choice.value.path &&
    choice.value.formats.length &&
    !desk.busy,
)
let touched = false
function defaults() {
  const d = desk.prefs.last || desk.prefs
  choice.value = { path: d.path, formats: [...d.formats] }
}
watch(
  () => desk.prefs,
  () => {
    if (!touched) defaults()
  },
)
let draft: string | undefined
function open(ids?: string[]) {
  if (!touched) defaults()
  if (ids) {
    draft = text.value
    text.value = ids.map((id) => 'JM' + id).join('\n')
  }
  error.value = ''
  dialog.value?.showModal()
}
function restoreDraft() {
  if (draft !== undefined) text.value = draft
  draft = undefined
}
async function paste() {
  try {
    text.value += (text.value ? '\n' : '') + (await invoke<string>('clipboard_text'))
  } catch {
    error.value = '请使用 Ctrl+V 粘贴'
  }
}
async function submit() {
  if (!valid.value) return
  await desk.perform(async () => {
    try {
      const r = await write('tasks.add', { text: text.value, ...choice.value })
      if (r.added.length) desk.prefs.last = { ...choice.value }
      if (r.errors.length) {
        error.value = r.errors.join('，')
        return
      }
      text.value = ''
      touched = false
      dialog.value?.close()
      desk.filter.q = ''
      desk.filter.sort = 'smart'
      desk.navigate('all')
      desk.notify('已添加 ' + r.added.length + ' 项，跳过 ' + r.skipped.length + ' 项未完成的重复任务')
    } catch (e) {
      error.value = String(e)
    }
  })
}
defineExpose({ open })
</script>
<template>
  <dialog ref="dialog" aria-label="新建下载" @close="restoreDraft" @keydown.ctrl.enter.prevent="submit">
    <div class="dlghead">
      <h2 class="fill">新建下载</h2>
      <button class="icon" title="关闭" @click="dialog?.close()"><X /></button>
    </div>
    <div class="body">
      <div>
        <div class="label">
          <label for="ids">作品编号或链接</label
          ><button class="link" @click="paste"><ClipboardPaste />粘贴</button>
        </div>
        <textarea
          id="ids"
          autofocus
          v-model="text"
          maxlength="100000"
          placeholder="例如 JM12345、67890 或含 /album/ 的链接&#10;多个作品可用空格、逗号或换行分隔"
        ></textarea>
        <p
          class="hint"
          :class="{ bad: parsed.invalid.length || parsed.ids.length > 500 }"
          aria-live="polite"
        >
          已识别 {{ parsed.ids.length }} 部作品<span v-if="parsed.duplicates"
            >，已去重 {{ parsed.duplicates }} 项</span
          ><span v-if="parsed.invalid.length">，无法识别「{{ parsed.invalid[0] }}」</span
          ><span v-if="parsed.ids.length > 500">，每批最多 500 部</span>
        </p>
      </div>
      <div class="contents" @input="touched = true" @click="touched = true">
        <ChoiceFields :model="choice" @error="error = $event" />
      </div>
      <p v-if="error || !desk.ready || desk.busy" :class="{ bad: error || desk.failure }">
        {{ error || desk.failure || (desk.busy ? '正在准备下载组件并添加任务…' : '正在启动下载引擎…') }}
      </p>
    </div>
    <div class="dlgfoot">
      <small class="fill">Ctrl + Enter 提交</small
      ><button class="outline" @click="dialog?.close()">取消</button
      ><button class="primary" :disabled="!valid" @click="submit">加入下载队列</button>
    </div>
  </dialog>
</template>
