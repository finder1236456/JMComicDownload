<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { invoke } from '@tauri-apps/api/core'
import { FolderOpen, Trash2, X } from 'lucide-vue-next'
import {
  useDesk,
  call,
  write,
  states,
  formats,
  speed,
  control,
  type Task,
  type DeletePreview,
} from './store'
const props = defineProps<{ task?: Task; keys: string[] }>()
const emit = defineEmits<{ close: [] }>()
const desk = useDesk(),
  dialog = ref<HTMLDialogElement>(),
  error = ref(''),
  preview = ref<DeletePreview>(),
  files = ref(false),
  loading = ref(false)
const current = ref(props.task)
const names = { pause: '暂停', resume: '继续', retry: '重试' }
function act(task:Task) {
  const op=control(task)
  if(op) void desk.act(op,[task.key])
  close()
}
function close() {
  if (!loading.value) emit('close')
}
onMounted(() => {
  dialog.value!.showModal()
  if (props.keys.length) prepare(props.keys)
})
async function prepare(keys: string[]) {
  loading.value = true
  error.value = ''
  files.value = false
  try {
    preview.value = await call('deletion.preview', { keys })
  } catch (e) {
    error.value = String(e)
  } finally {
    loading.value = false
  }
}
async function remove() {
  if (!preview.value || loading.value) return
  loading.value = true
  try {
    const r = await write('deletion.confirm', { token: preview.value.token, deleteFiles: files.value })
    desk.selected = []
    await desk.reload()
    if (r.errors.length) {
      error.value = '已删除 ' + r.ok.length + ' 项。以下记录已保留。' + r.errors.join('，')
      preview.value = undefined
      current.value = undefined
      return
    }
    desk.notify(
      '已删除 ' + r.ok.length + ' 条记录' + (files.value ? '及对应的本地文件' : '，本地文件已保留'),
    )
    emit('close')
  } catch (e) {
    error.value = String(e)
  } finally {
    loading.value = false
  }
}
async function folder() {
  try {
    await invoke('folder_open', { key: props.task!.key })
  } catch (e) {
    error.value = String(e)
  }
}
</script>
<template>
  <dialog ref="dialog" @cancel.prevent="close">
    <div class="dlghead">
      <h2 class="fill">
        {{
          preview
            ? preview.items.length > 1
              ? '批量删除 ' + preview.items.length + ' 条记录？'
              : '删除这条下载记录？'
            : current
              ? '任务详情'
              : '删除记录'
        }}
      </h2>
      <button class="icon" title="关闭" :disabled="loading" @click="close"><X /></button>
    </div>
    <div class="body">
      <template v-if="preview">
        <p>确认后将停止所选任务。删除后无法通过原记录继续下载。</p>
        <div class="deleteList">
          <div v-for="item in preview.items" :key="item.key" class="deleteItem">
            <div class="line">
              <b>{{ item.title || 'JM' + item.aid }}</b
              ><small>JM{{ item.aid }} · {{ states[item.state] }}</small>
            </div>
            <p>{{ item.folder }}</p>
            <p class="files" v-if="files">
              {{
                item.files === null
                  ? '归属不明，将跳过此项并保留记录'
                  : item.files
                    ? '共 ' + item.files + ' 个文件，含 ' + item.sample.join('、')
                    : '暂无本地文件'
              }}
            </p>
          </div>
        </div>
        <div>
          <label class="flex deleteChoice"
            ><input type="checkbox" :disabled="loading" v-model="files" />同时删除本地文件</label
          >
          <p class="hint" id="deleteInfo" :class="{ bad: files }">
            {{
              files
                ? '仅处理已确认归属的图片、断点缓存和导出文件，请核对上方范围。'
                : '保留本地文件，包括已下载的图片、导出文件和断点缓存。'
            }}
          </p>
        </div>
      </template>
      <template v-else-if="current && task">
        <div>
          <h3>{{ task.title || '等待读取作品信息' }}</h3>
          <p class="hint">
            JM{{ task.aid }}　{{ states[task.state] }}　{{ task.created }}　尝试 {{ task.attempts }} 次
          </p>
        </div>
        <div class="note">
          <p>{{ task.formats.map((f) => formats[f]).join('　') }}</p>
          <p>
            {{ task.total ? task.count + ' / ' + task.total + ' 页' : '页数待获取' }}　{{
              speed(task.speedBps)
            }}
          </p>
          <p>{{ task.folder }}</p>
        </div>
        <p :class="{ bad: task.state === 'failed' }">{{ task.detail }}</p>
      </template>
      <p v-if="loading">正在处理，请稍候…</p>
      <p class="bad" v-if="error">{{ error }}</p>
    </div>
    <div class="dlgfoot" v-if="preview">
      <button class="outline" :disabled="loading" @click="close">取消</button>
      <button class="danger" :disabled="loading" @click="remove">
        {{ files ? '删除记录及本地文件' : '仅删除记录' }}
      </button>
    </div>
    <div class="dlgfoot" v-else-if="current && task">
      <button class="outline deleteLink" :disabled="loading" @click="prepare([task.key])">
        <Trash2 />删除
      </button>
      <button class="outline" @click="folder"><FolderOpen />打开目录</button>
      <button
        v-if="control(task)"
        class="primary"
        :disabled="desk.busy || loading"
        @click="act(task)"
      >
        {{ names[control(task)!] }}
      </button>
      <button v-else class="outline" @click="close">关闭</button>
    </div>
  </dialog>
</template>
