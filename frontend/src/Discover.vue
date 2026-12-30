<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import {
  BookOpen,
  ChevronLeft,
  ChevronRight,
  CircleAlert,
  Download,
  Flame,
  RefreshCw,
  Search,
  Shuffle,
} from 'lucide-vue-next'
import Cover from './Cover.vue'
import { call, useDesk, type Category, type DiscoverPage } from './store'

const props = defineProps<{ active: boolean; showCovers: boolean }>()
const emit = defineEmits<{ download: [ids: string[]] }>()
const desk = useDesk()
const modes = { tag: '热门标签', category: '分类排行', rank: '排行', random: '随机推荐' }
const periods = { day: '日排行', week: '周排行', month: '月排行', all: '总排行' }
type Mode = keyof typeof modes
const mode = ref<Mode>('rank')
const period = ref<keyof typeof periods>('week')
const ranking = computed(() => mode.value === 'category' || mode.value === 'rank')
const categories = ref<Category[]>([])
const category = ref('')
const sub = ref('')
const subs = computed(() => categories.value.find((c) => c.slug === category.value)?.subs ?? [])
const tags = ref<string[]>([])
const input = ref<HTMLInputElement>()
const draft = ref('')
const tag = ref('')
const matches = computed(() =>
  tags.value.filter((t) => t.toLowerCase().includes(draft.value.trim().toLowerCase())),
)
const page = ref(1)
const result = ref<DiscoverPage>()
const selected = ref<string[]>([])
const list = ref<HTMLElement>()
const loading = ref(false)
const error = ref('')
const all = computed(
  () => !!result.value?.items.length && selected.value.length === result.value.items.length,
)

let request = 0
async function load(number = 1, refresh = false) {
  const id = ++request
  selected.value = []
  error.value = ''
  result.value = undefined
  page.value = number
  if (list.value) list.value.scrollTop = 0
  if (!desk.ready || !props.active) return
  loading.value = true
  try {
    if (mode.value === 'tag' && !tag.value) {
      if (!tags.value.length || refresh) {
        const data = await call('discover.tags')
        if (id === request) tags.value = data
      }
      return
    }
    if (mode.value === 'category' && (!categories.value.length || refresh)) {
      const data = await call('discover.categories')
      if (id !== request) return
      if (!data.length) throw new Error('暂时没有可用分类，请稍后刷新')
      categories.value = data
      if (!data.some((c) => c.slug === category.value)) {
        category.value = data[0].slug
        sub.value = ''
      }
      if (!subs.value.some((s) => s.slug === sub.value)) sub.value = ''
      if (!props.active) return
    }
    const data = await call('discover.list', {
      mode: mode.value,
      page: number,
      ...(ranking.value && { period: period.value }),
      ...(mode.value === 'category' && { category: category.value, sub: sub.value }),
      ...(mode.value === 'tag' && { tag: tag.value }),
    })
    if (id === request) result.value = data
  } catch (e) {
    if (id === request) error.value = String(e)
  } finally {
    if (id === request) loading.value = false
  }
}
function switchMode(next: Mode) {
  mode.value = next
  if (next === 'tag') draft.value = tag.value = ''
  void load()
}
function changeCategory() {
  sub.value = ''
  void load()
}
function changePeriod(next: keyof typeof periods) {
  period.value = next
  void load()
}
function search(value: string) {
  draft.value = tag.value = value.trim()
  void load()
}
function focusSearch() {
  if (mode.value !== 'tag') switchMode('tag')
  nextTick(() => input.value?.select())
}
defineExpose({ focusSearch })
watch(
  [() => desk.ready, () => props.active],
  ([ready, active]) => {
    if (!ready) {
      request++
      loading.value = false
      error.value = ''
      result.value = undefined
    } else if (active && !result.value && !loading.value && !error.value) {
      void load(page.value)
    }
  },
  { immediate: true },
)
</script>

<template>
  <main class="discover">
    <div class="bar">
      <h1>发现</h1>
      <div class="switches flex" role="group" aria-label="发现栏目">
        <button
          v-for="(name, key) in modes"
          :key="key"
          :aria-pressed="mode === key"
          @click="switchMode(key)"
        >
          {{ name }}
        </button>
      </div>
      <div class="fill"></div>
      <button class="outline" :disabled="loading || !desk.ready" @click="load(page, true)">
        <template v-if="mode === 'random'"><Shuffle />换一批</template>
        <template v-else><RefreshCw />刷新</template>
      </button>
    </div>
    <div v-if="ranking" class="filters flex">
      <template v-if="mode === 'category' && categories.length">
        <select
          v-model="category"
          aria-label="主分类"
          @change="changeCategory"
        >
          <option v-for="item in categories" :key="item.slug" :value="item.slug">
            {{ item.name }}
          </option>
        </select>
        <select v-if="subs.length" v-model="sub" aria-label="副分类" @change="load()">
          <option value="">全部副分类</option>
          <option v-for="item in subs" :key="item.slug" :value="item.slug">{{ item.name }}</option>
        </select>
      </template>
      <div class="periods flex" role="group" aria-label="排行范围">
        <button
          v-for="(label, key) in periods"
          :key="key"
          :aria-pressed="period === key"
          @click="changePeriod(key)"
        >
          {{ label }}
        </button>
      </div>
    </div>
    <form v-if="mode === 'tag'" class="filters flex" @submit.prevent="search(draft)">
      <label class="search">
        <Search /><input
          ref="input"
          v-model="draft"
          type="search"
          maxlength="100"
          placeholder="筛选热门标签，或输入标签按回车搜索"
          aria-label="搜索标签"
          @input="!($event.target as HTMLInputElement).value && tag && search('')"
        />
      </label>
      <button class="primary" :disabled="!draft.trim() || !desk.ready">搜索</button>
      <button v-if="tag" type="button" class="outline" @click="search('')">返回热门标签</button>
    </form>
    <div v-if="!desk.ready" class="empty">
      <h3>{{ desk.failure || '正在准备下载引擎' }}</h3>
      <button v-if="desk.failure" class="outline" @click="desk.init(true)">重新连接</button>
    </div>
    <div v-else-if="loading" class="empty" role="status">正在加载{{ modes[mode] }}…</div>
    <div v-else-if="error" class="empty" role="alert">
      <CircleAlert />
      <p>{{ error }}</p>
      <button class="outline" @click="load(page)">重试</button>
    </div>
    <section v-else-if="mode === 'tag' && !tag" class="hot">
      <h3 class="flex"><Flame />热门标签</h3>
      <div class="tag-list">
        <button v-for="item in matches" :key="item" @click="search(item)">
          <span>#</span>{{ item }}
        </button>
      </div>
      <p v-if="!matches.length">
        {{
          draft.trim()
            ? '热门标签中没有匹配项，按回车搜索该标签的作品。'
            : '暂无热门标签，可直接输入标签搜索。'
        }}
      </p>
    </section>
    <template v-else-if="result">
      <div class="results-head flex">
        <input
          type="checkbox"
          aria-label="选择本页作品"
          :disabled="!result.items.length"
          :checked="all"
          :indeterminate="!!selected.length && !all"
          @change="selected = all ? [] : result.items.map((item) => item.aid)"
        />
        <span class="cut">{{
          ranking ? '按浏览量排名' : tag && mode === 'tag' ? '标签「' + tag + '」' : '随机推荐'
        }}</span>
        <span class="count">共 {{ result.total }} 部</span>
        <div class="fill"></div>
        <button v-if="selected.length" class="link" @click="emit('download', selected)">
          <Download />下载所选（{{ selected.length }}）
        </button>
        <div v-if="mode !== 'random' && (result.pages > 1 || page > 1)" class="pages">
          <button class="icon" title="上一页" :disabled="page <= 1" @click="load(page - 1)">
            <ChevronLeft />
          </button>
          {{ page }} / {{ result.pages }}
          <button
            class="icon"
            title="下一页"
            :disabled="page >= result.pages"
            @click="load(page + 1)"
          >
            <ChevronRight />
          </button>
        </div>
      </div>
      <div ref="list" class="albums">
        <div v-if="!result.items.length" class="empty">
          <BookOpen />
          <h3>
            {{
              ranking
                ? '该榜单暂无作品，请切换排行范围'
                : mode === 'tag'
                  ? '没有找到作品，请换个标签'
                  : '暂无推荐，请换一批'
            }}
          </h3>
        </div>
        <div
          v-for="item in result.items"
          :key="item.aid"
          class="album flex"
          :class="{ chosen: selected.includes(item.aid) }"
        >
          <input
            v-model="selected"
            type="checkbox"
            :value="item.aid"
            :aria-label="'选择 JM' + item.aid"
          />
          <b v-if="ranking" class="position" :class="{ podium: item.position <= 3 }">{{
            item.position
          }}</b>
          <Cover v-if="active && showCovers" :aid="item.aid" />
          <div class="fill">
            <h3 :title="item.title" class="cut">{{ item.title }}</h3>
            <div class="byline flex">
              <span>JM{{ item.aid }}</span>
              <span v-if="item.category" class="tag">{{ item.category }}</span>
              <span class="cut" :title="item.author">{{ item.author }}</span>
            </div>
          </div>
          <button
            class="outline"
            :aria-label="'下载 JM' + item.aid"
            @click="emit('download', [item.aid])"
          >
            <Download />下载
          </button>
        </div>
      </div>
    </template>
  </main>
</template>

<style scoped>
.switches {
  margin-left: 16px;
  gap: 18px;
}
.switches button {
  color: var(--mute);
  font-size: 15px;
  border-radius: 0;
  padding: 6px 3px;
}
.switches button[aria-pressed='true'] {
  box-shadow: inset 0 -3px var(--accent);
  color: var(--accent);
  font-weight: 600;
}
.filters {
  margin-bottom: 16px;
  flex-wrap: wrap;
}
.filters select {
  max-width: 160px;
  padding: 6px 9px;
  height: 36px;
}
.periods {
  gap: 3px;
  padding: 3px;
  background: var(--bg);
  border-radius: 7px;
}
.periods button {
  min-height: 30px;
  padding: 0 14px;
}
.periods button[aria-pressed='true'] {
  background: var(--soft);
  color: var(--accent);
  font-weight: 600;
}
.search {
  width: min(420px, 100%);
}
.hot,
.albums {
  overflow: auto;
  scrollbar-width: thin;
  scrollbar-color: var(--track) transparent;
}
.hot {
  padding: 14px 3px;
  border-top: 1px solid var(--line);
}
.tag-list {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  margin: 18px 0;
}
.tag-list button {
  padding: 5px 14px;
  background: var(--bg);
  max-width: 100%;
  white-space: normal;
  overflow-wrap: anywhere;
}
.tag-list button:hover {
  background: var(--soft);
}
.hot svg,
.tag-list span {
  color: var(--accent);
}
.results-head,
.album {
  padding-inline: 12px;
  gap: 16px;
}
.results-head {
  background: var(--bg);
  border-radius: 5px;
  min-height: 40px;
  color: var(--mute);
  font-size: 13px;
}
.count,
.pages {
  white-space: nowrap;
}
.album {
  border-bottom: 1px solid var(--line);
  padding-block: 12px;
}
.album:hover {
  background: var(--bg);
}
.album.chosen {
  background: color-mix(in srgb, var(--soft) 55%, var(--paper));
}
.position {
  width: 42px;
  text-align: center;
  font-size: 16px;
  color: var(--mute);
}
.position.podium {
  color: var(--accent);
  font-size: 20px;
}
.byline {
  margin-top: 5px;
  color: var(--mute);
  font-size: 13px;
  white-space: nowrap;
}
.album .outline {
  color: var(--accent);
}
@media (max-width: 1100px) {
  .periods button {
    padding-inline: 9px;
  }
  .switches {
    gap: 12px;
    margin-left: 8px;
  }
  .album,
  .results-head {
    gap: 10px;
    padding-inline: 8px;
  }
}
@media (max-width: 775px) {
  .switches {
    order: 1;
    width: 100%;
    margin: 0;
    gap: 6px;
    justify-content: space-between;
  }
  .switches button {
    font-size: 13px;
  }
  .filters {
    margin-bottom: 8px;
    gap: 6px;
  }
  .results-head {
    flex-wrap: wrap;
    gap: 6px;
    padding-block: 5px;
  }
  .results-head .cut {
    max-width: 25vw;
  }
  .position {
    width: 32px;
  }
  .album .outline {
    padding: 0 6px;
  }
  .album .outline svg {
    display: none;
  }
}
</style>
