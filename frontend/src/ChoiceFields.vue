<script setup lang="ts">
import { FolderOpen } from 'lucide-vue-next'
import { invoke } from '@tauri-apps/api/core'
import { formats, type Choice } from './store'
const props = defineProps<{ model: Choice }>()
const emit = defineEmits<{ error: [string] }>()
async function browse() {
  try {
    const path = await invoke<string | null>('choose_directory')
    if (path) props.model.path = path
  } catch (e) {
    emit('error', String(e))
  }
}
</script>
<template>
  <div>
    <label class="label">保存目录</label>
    <div class="flex">
      <input
        class="field"
        aria-label="保存目录"
        v-model.trim="model.path"
        placeholder="选择或输入保存目录"
      />
      <button type="button" class="outline" @click="browse"><FolderOpen />浏览</button>
    </div>
  </div>
  <div>
    <div class="label">导出格式<small>可多选</small></div>
    <div class="formats">
      <label v-for="(label, key) in formats" :key="key"
        ><input type="checkbox" :value="key" v-model="model.formats" />{{ label }}</label
      >
    </div>
    <p class="hint">ZIP 内逐页转为真实 PNG。勾选原始图片可另存原图，长图按页码顺序纵向拼接。</p>
  </div>
</template>
