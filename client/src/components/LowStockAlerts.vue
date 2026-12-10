<template>
  <section :class="['card', { 'has-alerts': alerts.length > 0 }]" role="region" :aria-label="t('alerts.lowStock.ariaLabel')">
    <div class="card-header">
      <h3 class="card-title">{{ t('alerts.lowStock.title', { count: alerts.length }) }}</h3>
      <router-link to="/restocking" class="restock-link">{{ t('alerts.lowStock.restock') }}</router-link>
    </div>

    <div v-if="error" class="error" role="alert">{{ t('alerts.lowStock.error') }}</div>
    <div v-else-if="loading && !loaded" class="loading">{{ t('common.loading') }}</div>
    <p v-else-if="alerts.length === 0" class="all-stocked">{{ t('alerts.lowStock.empty') }}</p>
    <template v-else>
      <div class="table-container">
        <table>
          <thead>
            <tr>
              <th>{{ t('inventory.table.sku') }}</th>
              <th>{{ t('inventory.table.itemName') }}</th>
              <th>{{ t('inventory.table.warehouse') }}</th>
              <th>{{ t('alerts.lowStock.onHand') }} / {{ t('alerts.lowStock.reorderPoint') }}</th>
              <th>{{ t('inventory.table.status') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in visibleAlerts" :key="item.id">
              <td><strong>{{ item.sku }}</strong></td>
              <td>{{ translateProductName(item.name) }}</td>
              <td>{{ translateWarehouse(item.warehouse) }}</td>
              <td><strong>{{ item.quantity_on_hand }}</strong> / {{ item.reorder_point }}</td>
              <td>
                <span :class="['badge', severityClass(item)]">
                  {{ t('alerts.lowStock.shortfall', { count: item.shortfall }) }}
                </span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <router-link v-if="hiddenCount > 0" to="/inventory" class="more-link">
        {{ t('alerts.lowStock.viewAll', { count: hiddenCount }) }}
      </router-link>
    </template>
  </section>
</template>

<script>
import { ref, computed, watch, onMounted } from 'vue'
import { api } from '../api'
import { useFilters } from '../composables/useFilters'
import { useI18n } from '../composables/useI18n'

const MAX_ROWS = 5

export default {
  name: 'LowStockAlerts',
  setup() {
    const { t, translateProductName, translateWarehouse } = useI18n()
    const { selectedLocation, selectedCategory, getCurrentFilters } = useFilters()

    const alerts = ref([])
    const loading = ref(false)
    const loaded = ref(false)
    const error = ref(false)

    // Only the latest request may write state, so a slow earlier response can't overwrite newer filters
    let requestId = 0

    const loadAlerts = async () => {
      const id = ++requestId
      loading.value = true
      try {
        const { warehouse, category } = getCurrentFilters()
        const data = await api.getLowStockAlerts({ warehouse, category })
        if (id !== requestId) return
        alerts.value = data
        error.value = false
        loaded.value = true
      } catch (err) {
        if (id !== requestId) return
        alerts.value = []
        error.value = true
        console.error('Failed to load low stock alerts:', err)
      } finally {
        if (id === requestId) loading.value = false
      }
    }

    const visibleAlerts = computed(() => alerts.value.slice(0, MAX_ROWS))
    const hiddenCount = computed(() => Math.max(0, alerts.value.length - MAX_ROWS))

    // At or below half the reorder point is critical; the label text carries the meaning too
    const severityClass = (item) => (item.quantity_on_hand * 2 <= item.reorder_point ? 'danger' : 'warning')

    watch([selectedLocation, selectedCategory], loadAlerts)
    onMounted(loadAlerts)

    return {
      t,
      alerts,
      loading,
      loaded,
      error,
      visibleAlerts,
      hiddenCount,
      severityClass,
      translateProductName,
      translateWarehouse
    }
  }
}
</script>

<style scoped>
.has-alerts {
  border-left: 4px solid #ef4444;
}

.restock-link,
.more-link {
  font-size: 0.875rem;
  font-weight: 600;
  color: #2563eb;
  text-decoration: none;
}

.restock-link:hover,
.more-link:hover {
  text-decoration: underline;
}

.more-link {
  display: inline-block;
  margin-top: 0.75rem;
}

.all-stocked {
  margin: 0;
  font-size: 0.875rem;
  color: #64748b;
}

.error {
  margin: 0;
}
</style>
