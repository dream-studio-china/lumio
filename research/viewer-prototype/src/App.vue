<script setup lang="ts">
import { watch } from 'vue'
import { RouterView, useRoute } from 'vue-router'
import { api } from '@/data'
import { invalidateAccess } from '@/state/access'
import { ui } from '@/state/ui'
import AccessSheet from '@/components/AccessSheet.vue'
import EpisodePicker from '@/components/EpisodePicker.vue'
import Toast from '@/components/Toast.vue'

const route = useRoute()
watch(() => route.fullPath, () => (ui.accountMenu = false))
watch(() => api.activeAccountId(), () => invalidateAccess())
</script>

<template>
  <a href="#main" class="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-[70] focus:rounded focus:bg-raised focus:px-3 focus:py-2">Skip to content</a>
  <RouterView v-slot="{ Component }">
    <component :is="Component" id="main" />
  </RouterView>
  <AccessSheet />
  <EpisodePicker />
  <Toast />
</template>
