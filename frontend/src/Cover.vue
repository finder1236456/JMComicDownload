<script setup lang="ts">
import { ref, onMounted, onBeforeUnmount, watch } from 'vue'
import { BookOpen } from 'lucide-vue-next'
import { call, useDesk, type Task } from './store'
const props = defineProps<{ task: Task }>(),
  store = useDesk()
const box = ref<HTMLElement>(),
  src = ref(''),
  visible = ref(false)
let loading = false
async function load() {
  if (loading || !visible.value || src.value || !props.task.count) return
  loading = true
  try {
    src.value = (await call('cover.get', { key: props.task.key })) || ''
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
onBeforeUnmount(() => observer.disconnect())
watch(() => [props.task.state, !!props.task.count], load)
watch(
  () => store.coverEpoch,
  () => {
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
