<script lang="ts">
// Share the limit across pages. A hidden or unmounted row skips its pending request.
const waiting: (() => void)[] = []
let active = 0
async function remoteCover(aid: string, visible: () => boolean) {
  if (active >= 4) await new Promise<void>((resolve) => waiting.push(resolve))
  else active++
  try {
    return visible() ? await call('discover.cover', { aid }) : null
  } finally {
    const resume = waiting.shift()
    if (resume) resume()
    else active--
  }
}
</script>
<script setup lang="ts">
import { ref, onMounted, onBeforeUnmount, watch } from 'vue'
import { BookOpen } from 'lucide-vue-next'
import { call, useDesk, type Task } from './store'
const props = defineProps<{ task?: Task; aid?: string }>(),
  store = useDesk()
const box = ref<HTMLElement>(),
  src = ref(''),
  visible = ref(false)
let loading = false
async function load() {
  if (loading || !visible.value || src.value || !(props.aid || props.task?.count)) return
  loading = true
  try {
    const data = props.aid
      ? await remoteCover(props.aid, () => visible.value)
      : await call('cover.get', { key: props.task!.key })
    src.value = data || ''
  } catch {
  } finally {
    loading = false
  }
}
const observer = new IntersectionObserver((entries) => {
  visible.value = entries[0].isIntersecting
  void load()
})
onMounted(() => observer.observe(box.value!))
onBeforeUnmount(() => {
  visible.value = false
  observer.disconnect()
})
watch(() => [props.task?.state, !!props.task?.count], load)
watch(
  () => store.coverEpoch,
  () => {
    if (props.aid) return
    src.value = ''
    void load()
  },
)
</script>
<template>
  <div ref="box" class="cover flex muted" style="justify-content: center">
    <img v-if="src" class="cover" :src="src" loading="lazy" alt="" /><BookOpen v-else />
  </div>
</template>
