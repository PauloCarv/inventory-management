<template>
  <div class="restocking">
    <div class="page-header">
      <h2>{{ t('restocking.title') }}</h2>
      <p>{{ t('restocking.description') }}</p>
    </div>

    <div v-if="loading" class="loading">{{ t('common.loading') }}</div>
    <div v-else-if="error" class="error">{{ error }}</div>
    <div v-else>
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.budget') }}</h3>
          <span class="budget-value">{{ formatMoney(budget) }}</span>
        </div>
        <input
          v-model.number="budget"
          type="range"
          min="0"
          :max="maxBudget"
          :step="BUDGET_STEP"
          class="budget-slider"
          :aria-label="t('restocking.budget')"
        />
        <div class="budget-hint">{{ t('restocking.budgetHint', { max: formatMoney(maxBudget) }) }}</div>
      </div>

      <div class="stats-grid">
        <div class="stat-card">
          <div class="stat-label">{{ t('restocking.stats.totalCost') }}</div>
          <div class="stat-value">{{ formatMoney(totalCost) }}</div>
        </div>
        <div class="stat-card success">
          <div class="stat-label">{{ t('restocking.stats.remainingBudget') }}</div>
          <div class="stat-value">{{ formatMoney(remainingBudget) }}</div>
        </div>
        <div class="stat-card info">
          <div class="stat-label">{{ t('restocking.stats.leadTime') }}</div>
          <div class="stat-value">{{ t('restocking.days', { count: orderLeadTime }) }}</div>
        </div>
        <div class="stat-card warning">
          <div class="stat-label">{{ t('restocking.stats.itemCount') }}</div>
          <div class="stat-value">{{ recommendations.length }}</div>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.recommendedItems') }} ({{ recommendations.length }})</h3>
          <button
            type="button"
            class="place-order-btn"
            :disabled="recommendations.length === 0 || submitting || placedOrder !== null"
            @click="placeOrder"
          >
            {{ submitting ? t('restocking.placing') : t('restocking.placeOrder') }}
          </button>
        </div>

        <div v-if="submitError" class="error submit-message">{{ submitError }}</div>
        <div v-if="placedOrder" class="submit-success submit-message">
          {{ t('restocking.orderPlaced', { orderNumber: placedOrder.order_number }) }}
          <router-link to="/orders">{{ t('restocking.viewOrders') }}</router-link>
        </div>

        <div v-if="recommendations.length === 0" class="empty-state">
          {{ candidateCount === 0 ? t('restocking.noCandidates') : t('restocking.empty') }}
        </div>
        <div v-else class="table-container">
          <table>
            <thead>
              <tr>
                <th>{{ t('restocking.table.sku') }}</th>
                <th>{{ t('restocking.table.item') }}</th>
                <th>{{ t('restocking.table.trend') }}</th>
                <th class="num">{{ t('restocking.table.quantity') }}</th>
                <th class="num">{{ t('restocking.table.unitCost') }}</th>
                <th class="num">{{ t('restocking.table.lineTotal') }}</th>
                <th class="num">{{ t('restocking.table.leadTime') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="rec in recommendations" :key="rec.item_sku">
                <td><strong>{{ rec.item_sku }}</strong></td>
                <td>{{ translateProductName(rec.item_name) }}</td>
                <td>
                  <span :class="['badge', rec.trend]">{{ t(`trends.${rec.trend}`) }}</span>
                </td>
                <td class="num">{{ rec.quantity.toLocaleString() }}</td>
                <td class="num">{{ formatMoney(rec.unit_cost) }}</td>
                <td class="num"><strong>{{ formatMoney(rec.line_total) }}</strong></td>
                <td class="num">{{ rec.lead_time_days }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  </div>
</template>

<script>
import { ref, computed, watch, onMounted } from 'vue'
import { api } from '../api'
import { useI18n } from '../composables/useI18n'
import { formatCurrencyWithDecimals } from '../utils/currency'

const BUDGET_STEP = 500
const TREND_RANK = { increasing: 0, stable: 1, decreasing: 2 }

export default {
  name: 'Restocking',
  setup() {
    const { t, currentCurrency, translateProductName } = useI18n()

    // Budget, slider and API payload stay in USD; only the displayed amounts are converted.
    const formatMoney = (usd) => formatCurrencyWithDecimals(usd, currentCurrency.value, 2)

    const loading = ref(true)
    const error = ref(null)
    const forecasts = ref([])
    const budget = ref(0)
    const submitting = ref(false)
    const submitError = ref(null)
    const placedOrder = ref(null)

    // Items forecast to exceed current demand, ranked by priority.
    const candidates = computed(() => {
      return forecasts.value
        .map(f => {
          const quantity = Math.max(0, f.forecasted_demand - f.current_demand)
          // Guard against division by zero when there is no current demand:
          // such items have unbounded growth, so rank them first within their trend.
          const growth = f.current_demand > 0 ? quantity / f.current_demand : Infinity
          return { ...f, quantity, growth }
        })
        .filter(c => c.quantity > 0)
        .sort((a, b) => {
          const rank = (TREND_RANK[a.trend] ?? 3) - (TREND_RANK[b.trend] ?? 3)
          if (rank !== 0) return rank
          if (a.growth === b.growth) return 0
          return b.growth > a.growth ? 1 : -1
        })
    })

    const candidateCount = computed(() => candidates.value.length)

    // Slider max is the cost of fully stocking every candidate, rounded up so the
    // top of the slider always funds everything.
    const maxBudget = computed(() => {
      const full = candidates.value.reduce((sum, c) => sum + c.quantity * c.unit_cost, 0)
      return Math.ceil(full / BUDGET_STEP) * BUDGET_STEP
    })

    const recommendations = computed(() => {
      let remaining = budget.value
      const picked = []
      for (const c of candidates.value) {
        const fullCost = c.quantity * c.unit_cost
        let quantity = 0
        if (fullCost <= remaining) {
          quantity = c.quantity
        } else if (c.unit_cost > 0) {
          // Partial fill; keep walking since cheaper later items may still fit.
          quantity = Math.floor(remaining / c.unit_cost)
        }
        if (quantity < 1) continue
        const lineTotal = quantity * c.unit_cost
        // Round to cents to avoid float drift accumulating in the remaining budget.
        remaining = Math.round((remaining - lineTotal) * 100) / 100
        picked.push({
          item_sku: c.item_sku,
          item_name: c.item_name,
          trend: c.trend,
          quantity,
          unit_cost: c.unit_cost,
          line_total: Math.round(lineTotal * 100) / 100,
          lead_time_days: c.lead_time_days
        })
      }
      return picked
    })

    const totalCost = computed(() => {
      const sum = recommendations.value.reduce((s, r) => s + r.line_total, 0)
      return Math.round(sum * 100) / 100
    })
    const remainingBudget = computed(() => Math.round((budget.value - totalCost.value) * 100) / 100)
    // Parts ship in parallel, so the order arrives when the slowest item does.
    const orderLeadTime = computed(() =>
      recommendations.value.reduce((max, r) => Math.max(max, r.lead_time_days), 0)
    )

    // A changed budget means a new selection, so the previous result no longer applies
    // and re-enables Place Order.
    watch(budget, () => {
      placedOrder.value = null
      submitError.value = null
    })

    const loadForecasts = async () => {
      try {
        loading.value = true
        error.value = null
        forecasts.value = await api.getDemandForecasts()
        // Set once after load so later slider moves are not overwritten.
        budget.value = Math.round(maxBudget.value / 2 / BUDGET_STEP) * BUDGET_STEP
      } catch (err) {
        error.value = t('restocking.loadFailed', { message: err.message })
        console.error('Failed to load demand forecasts:', err)
      } finally {
        loading.value = false
      }
    }

    const placeOrder = async () => {
      submitting.value = true
      submitError.value = null
      placedOrder.value = null
      try {
        placedOrder.value = await api.createRestockingOrder({
          budget: budget.value,
          items: recommendations.value.map(r => ({ item_sku: r.item_sku, quantity: r.quantity }))
        })
      } catch (err) {
        // FastAPI returns detail as an array of {msg} objects for 422 validation errors.
        const detail = err.response?.data?.detail
        const message = Array.isArray(detail) ? detail.map(e => e.msg).join('; ') : (detail || err.message)
        submitError.value = t('restocking.orderFailed', { message })
        console.error('Failed to place restocking order:', err)
      } finally {
        submitting.value = false
      }
    }

    onMounted(loadForecasts)

    return {
      t,
      BUDGET_STEP,
      formatMoney,
      translateProductName,
      loading,
      error,
      budget,
      maxBudget,
      candidateCount,
      recommendations,
      totalCost,
      remainingBudget,
      orderLeadTime,
      submitting,
      submitError,
      placedOrder,
      placeOrder
    }
  }
}
</script>

<style scoped>
.budget-value {
  font-size: 1.25rem;
  font-weight: 600;
  color: #0f172a;
}

.budget-slider {
  width: 100%;
  accent-color: #0f172a;
}

.budget-hint {
  margin-top: 0.5rem;
  font-size: 0.813rem;
  color: #64748b;
}

.num {
  text-align: right;
}

.place-order-btn {
  padding: 0.5rem 1.25rem;
  background: #0f172a;
  color: white;
  border: none;
  border-radius: 6px;
  font-weight: 500;
  cursor: pointer;
}

.place-order-btn:hover:not(:disabled) {
  background: #1e293b;
}

.place-order-btn:disabled {
  background: #cbd5e1;
  cursor: not-allowed;
}

.submit-message {
  margin-bottom: 1rem;
}

.submit-success {
  padding: 0.75rem 1rem;
  background: #f0fdf4;
  border: 1px solid #bbf7d0;
  border-radius: 6px;
  color: #166534;
}

.submit-success a {
  margin-left: 0.5rem;
  color: #2563eb;
  font-weight: 500;
}

.empty-state {
  padding: 2rem 1rem;
  text-align: center;
  color: #64748b;
}
</style>
