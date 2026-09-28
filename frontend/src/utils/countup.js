import { onBeforeUnmount, ref, watch } from 'vue'

// 统计数字 count-up（动效清单见 ADR 0011 / DESIGN.md）：数据到达后从当前值
// 三次方缓动到目标值，约 0.7s。仅用于整数口径；null/undefined（未加载）原样
// 透传为 null，由模板自行决定占位符（如 '-'）。
export function useCountUp(source, duration = 700) {
  const display = ref(null)
  let raf = null

  watch(
    source,
    (to) => {
      cancelAnimationFrame(raf)
      const target = Number(to)
      if (to === null || to === undefined || Number.isNaN(target)) {
        display.value = null
        return
      }
      const from = display.value === null ? 0 : display.value
      if (from === target) {
        display.value = target
        return
      }
      const start = performance.now()
      const step = (t) => {
        const p = Math.min(1, (t - start) / duration)
        const eased = 1 - Math.pow(1 - p, 3)
        display.value = Math.round(from + (target - from) * eased)
        if (p < 1) raf = requestAnimationFrame(step)
      }
      raf = requestAnimationFrame(step)
    },
    { immediate: true },
  )

  onBeforeUnmount(() => cancelAnimationFrame(raf))
  return display
}
