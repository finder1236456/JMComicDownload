<script setup lang="ts">
import { computed, ref, onMounted } from 'vue'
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
const eligible = computed(
  () => preview.value?.items.filter((item) => item.files !== null).length ?? 0,
)
const current = ref(props.task)
const names = { pause: '暂停', resume: '继续', retry: '重试' }
function act(task: Task) {
  const op = control(task)
  if (op) void desk.act(op, [task.key])
  close()
}
function close() {
  if (!loading.value) emit('close')
}
onMounted(() => {
  dialog.value!.showModal()
  if (props.keys.length) prepare(props.keys)
})
async function prepare(keys: string[], includeFiles = false) {
  loading.value = true
  error.value = ''
  try {
    preview.value = await call('deletion.preview', { keys, includeFiles })
    files.value = includeFiles
  } catch (e) {
    files.value = false
    error.value = String(e)
  } finally {
    loading.value = false
  }
}
function toggleFiles() {
  if (files.value && preview.value) {
    void prepare(
      preview.value.items.map((item) => item.key),
      true,
    )
  }
}
async function showMore(item: DeletePreview['items'][number]) {
  if (!preview.value || loading.value) return
  loading.value = true
  try {
    const names = await call('deletion.files', {
      token: preview.value.token,
      key: item.key,
      offset: item.sample.length,
    })
    item.sample.push(...names)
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
    const r = await write('deletion.confirm', {
      token: preview.value.token,
      deleteFiles: files.value,
    })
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
        <p>删除记录会停止对应任务，之后无法通过原记录继续下载。</p>
        <div class="deleteList">
          <div v-for="item in preview.items" :key="item.key" class="deleteItem">
            <div class="line">
              <b>{{ item.title || 'JM' + item.aid }}</b><small
                >JM{{ item.aid }} · {{ states[item.state] }}</small
              >
            </div>
            <p>{{ item.folder }}</p>
            <template v-if="files">
              <p class="files" v-if="item.warning">{{ item.warning }}。将保留记录和文件。</p>
              <template v-else-if="item.files">
                <p>
                  {{ item.legacy ? '旧版记录，按名称匹配到' : '将移入回收站' }}
                  {{ item.files }} 个文件
                </p>
                <ul class="file-list">
                  <li v-for="name in item.sample" :key="name">{{ name }}</li>
                </ul>
                <button
                  v-if="item.sample.length < item.files"
                  class="link"
                  :disabled="loading"
                  @click="showMore(item)"
                >
                  查看更多（已显示 {{ item.sample.length }} / {{ item.files }}）
                </button>
              </template>
              <p v-else-if="item.files === 0">没有已登记的本地文件，仅删除记录。</p>
            </template>
          </div>
        </div>
        <div>
          <label class="flex deleteChoice"
            ><input
              type="checkbox"
              :disabled="loading"
              v-model="files"
              @change="toggleFiles"
            />同时删除本地文件</label
          >
          <p class="hint" id="deleteInfo" :class="{ bad: files }">
            {{
              files
                ? '请核对上方清单。只回收列出的文件，保留其他文件和文件夹。'
                : '保留本地文件，包括已下载的图片、导出文件和断点缓存。'
            }}
          </p>
          <p class="hint" v-if="files && !loading && eligible < preview.items.length">
            将删除 {{ eligible }} 条记录，保留 {{ preview.items.length - eligible }} 条。
          </p>
        </div>
      </template>
      <template v-else-if="current && task">
        <div>
          <h3>{{ task.title || '等待读取作品信息' }}</h3>
          <p class="hint">
            JM{{ task.aid }}　{{ states[task.state] }}　{{ task.created }}　尝试
            {{ task.attempts }} 次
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
      <button class="danger" :disabled="loading || (files && !eligible)" @click="remove">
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
