<template>
  <div class="reports">
    <div class="page-header">
      <h2>{{ t('reports.title') }}</h2>
      <p>{{ t('reports.description') }}</p>
    </div>

    <div v-if="loading" class="loading">{{ t('reports.loading') }}</div>
    <div v-else-if="error" class="error">{{ error }}</div>
    <div v-else-if="isEmpty" class="empty">{{ t('reports.empty') }}</div>
    <div v-else>
      <!-- Quarterly Performance -->
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('reports.quarterly.title') }}</h3>
        </div>
        <div class="table-container">
          <table>
            <thead>
              <tr>
                <th>{{ t('reports.quarterly.quarter') }}</th>
                <th>{{ t('reports.quarterly.totalOrders') }}</th>
                <th>{{ t('reports.quarterly.totalRevenue') }}</th>
                <th>{{ t('reports.quarterly.avgOrderValue') }}</th>
                <th>{{ t('reports.quarterly.fulfillmentRate') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="q in quarterRows" :key="q.quarter">
                <td><strong>{{ q.label }}</strong></td>
                <td>{{ q.orders }}</td>
                <td>{{ q.revenue }}</td>
                <td>{{ q.avgOrderValue }}</td>
                <td>
                  <span :class="['badge', q.fulfillmentClass]">{{ q.fulfillmentRate }}%</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <!-- Monthly Trends Chart -->
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('reports.monthlyTrend.title') }}</h3>
        </div>
        <!-- The month-over-month table below carries the same data for screen readers -->
        <div class="chart-container" role="img" :aria-label="t('reports.monthlyTrend.chartLabel')">
          <div class="bar-chart">
            <div v-for="month in monthRows" :key="month.month" class="bar-wrapper">
              <div class="bar-container">
                <div
                  class="bar"
                  :style="{ height: month.barHeight + 'px' }"
                  :title="month.label + ': ' + month.revenue"
                ></div>
              </div>
              <div class="bar-label">{{ month.label }}</div>
            </div>
          </div>
        </div>
      </div>

      <!-- Month-over-Month Comparison -->
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('reports.monthOverMonth.title') }}</h3>
        </div>
        <div class="table-container">
          <table>
            <thead>
              <tr>
                <th>{{ t('reports.monthOverMonth.month') }}</th>
                <th>{{ t('reports.monthOverMonth.orders') }}</th>
                <th>{{ t('reports.monthOverMonth.revenue') }}</th>
                <th>{{ t('reports.monthOverMonth.change') }}</th>
                <th>{{ t('reports.monthOverMonth.growthRate') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="month in monthRows" :key="month.month">
                <td><strong>{{ month.label }}</strong></td>
                <td>{{ month.orders }}</td>
                <td>{{ month.revenue }}</td>
                <td><span :class="month.changeClass">{{ month.change }}</span></td>
                <td><span :class="month.changeClass">{{ month.growth }}</span></td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <!-- Summary Stats -->
      <div class="stats-grid">
        <div class="stat-card">
          <div class="stat-label">{{ t('reports.summary.totalRevenue') }}</div>
          <div class="stat-value">{{ formatMoney(totalRevenue) }}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">{{ t('reports.summary.avgMonthlyRevenue') }}</div>
          <div class="stat-value">{{ formatMoney(avgMonthlyRevenue) }}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">{{ t('reports.summary.totalOrders') }}</div>
          <div class="stat-value">{{ totalOrders.toLocaleString(numberLocale) }}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">{{ t('reports.summary.bestQuarter') }}</div>
          <div class="stat-value">{{ bestQuarter }}</div>
        </div>
      </div>
    </div>
  </div>
</template>

<script>
import { ref, computed, watch, onMounted } from 'vue'
import { api } from '../api'
import { useFilters } from '../composables/useFilters'
import { useI18n } from '../composables/useI18n'
import { formatCurrencyWithDecimals } from '../utils/currency'

export default {
  name: 'Reports',
  setup() {
    const { t, currentLocale, currentCurrency } = useI18n()
    const {
      selectedPeriod,
      selectedLocation,
      selectedCategory,
      selectedStatus,
      getCurrentFilters
    } = useFilters()

    const loading = ref(true)
    const error = ref(null)
    const quarterlyData = ref([])
    const monthlyData = ref([])

    const numberLocale = computed(() => (currentLocale.value === 'ja' ? 'ja-JP' : 'en-US'))

    const formatMoney = (amount) => formatCurrencyWithDecimals(amount, currentCurrency.value, 2)

    // Filters can change faster than the API responds; only the latest request may write state
    let latestRequestId = 0

    const loadData = async () => {
      const requestId = ++latestRequestId
      loading.value = true
      error.value = null
      try {
        const filters = getCurrentFilters()
        const [quarterly, monthly] = await Promise.all([
          api.getQuarterlyReports(filters),
          api.getMonthlyTrends(filters)
        ])
        if (requestId !== latestRequestId) return
        quarterlyData.value = quarterly
        monthlyData.value = monthly
      } catch (err) {
        if (requestId !== latestRequestId) return
        console.error('Failed to load reports:', err)
        error.value = t('reports.loadError') + ': ' + err.message
      } finally {
        if (requestId === latestRequestId) {
          loading.value = false
        }
      }
    }

    const formatMonth = (monthStr) => {
      const match = /^(\d{4})-(\d{2})$/.exec(monthStr)
      if (!match) return monthStr
      const year = Number(match[1])
      const month = Number(match[2])
      if (month < 1 || month > 12) return monthStr
      return new Date(year, month - 1, 1).toLocaleDateString(numberLocale.value, {
        year: 'numeric',
        month: 'short'
      })
    }

    const formatQuarter = (quarterStr) => {
      const match = /^Q([1-4])-(\d{4})$/.exec(quarterStr)
      if (!match) return quarterStr
      return t('reports.quarterLabel', { quarter: match[1], year: match[2] })
    }

    const getFulfillmentClass = (rate) => {
      if (rate >= 90) return 'success'
      if (rate >= 75) return 'warning'
      return 'danger'
    }

    const isEmpty = computed(() => {
      return quarterlyData.value.length === 0 && monthlyData.value.length === 0
    })

    const maxRevenue = computed(() => {
      return monthlyData.value.reduce((max, m) => Math.max(max, m.revenue), 0)
    })

    const totalRevenue = computed(() => {
      return monthlyData.value.reduce((sum, m) => sum + m.revenue, 0)
    })

    const avgMonthlyRevenue = computed(() => {
      return monthlyData.value.length > 0 ? totalRevenue.value / monthlyData.value.length : 0
    })

    const totalOrders = computed(() => {
      return monthlyData.value.reduce((sum, m) => sum + m.order_count, 0)
    })

    const bestQuarter = computed(() => {
      let best = null
      for (const q of quarterlyData.value) {
        if (q.total_revenue > 0 && (best === null || q.total_revenue > best.total_revenue)) {
          best = q
        }
      }
      return best ? formatQuarter(best.quarter) : '-'
    })

    const quarterRows = computed(() => {
      return quarterlyData.value.map(q => ({
        quarter: q.quarter,
        label: formatQuarter(q.quarter),
        orders: q.total_orders.toLocaleString(numberLocale.value),
        revenue: formatMoney(q.total_revenue),
        avgOrderValue: formatMoney(q.avg_order_value),
        fulfillmentRate: q.fulfillment_rate,
        fulfillmentClass: getFulfillmentClass(q.fulfillment_rate)
      }))
    })

    const monthRows = computed(() => {
      return monthlyData.value.map((m, index) => {
        const row = {
          month: m.month,
          label: formatMonth(m.month),
          orders: m.order_count.toLocaleString(numberLocale.value),
          revenue: formatMoney(m.revenue),
          barHeight: maxRevenue.value > 0 ? (m.revenue / maxRevenue.value) * 200 : 0,
          change: '-',
          growth: '-',
          changeClass: ''
        }

        if (index > 0) {
          const previous = monthlyData.value[index - 1].revenue
          const diff = m.revenue - previous
          const sign = diff > 0 ? '+' : diff < 0 ? '-' : ''

          row.change = sign + formatMoney(Math.abs(diff))
          row.changeClass = diff > 0 ? 'positive-change' : diff < 0 ? 'negative-change' : ''

          if (previous === 0) {
            row.growth = t('reports.monthOverMonth.notAvailable')
          } else {
            const rate = (diff / previous) * 100
            row.growth = (rate > 0 ? '+' : '') + rate.toFixed(1) + '%'
          }
        }

        return row
      })
    })

    watch([selectedPeriod, selectedLocation, selectedCategory, selectedStatus], loadData)

    onMounted(loadData)

    return {
      t,
      loading,
      error,
      isEmpty,
      numberLocale,
      formatMoney,
      quarterRows,
      monthRows,
      totalRevenue,
      avgMonthlyRevenue,
      totalOrders,
      bestQuarter
    }
  }
}
</script>

<style scoped>
.chart-container {
  padding: 2rem 1rem;
  min-height: 300px;
}

.bar-chart {
  display: flex;
  align-items: flex-end;
  justify-content: space-around;
  height: 250px;
  gap: 0.5rem;
}

.bar-wrapper {
  display: flex;
  flex-direction: column;
  align-items: center;
  flex: 1;
  max-width: 80px;
}

.bar-container {
  height: 200px;
  display: flex;
  align-items: flex-end;
  width: 100%;
}

.bar {
  width: 100%;
  background: linear-gradient(to top, #3b82f6, #60a5fa);
  border-radius: 4px 4px 0 0;
  transition: all 0.3s;
}

.bar:hover {
  background: linear-gradient(to top, #2563eb, #3b82f6);
}

.bar-label {
  font-size: 0.75rem;
  color: #64748b;
  text-align: center;
  transform: rotate(-45deg);
  white-space: nowrap;
  margin-top: 1.5rem;
}

.positive-change {
  color: #16a34a;
  font-weight: 600;
}

.negative-change {
  color: #dc2626;
  font-weight: 600;
}

.empty {
  padding: 2rem;
  text-align: center;
  color: #94a3b8;
  font-size: 0.875rem;
}
</style>
