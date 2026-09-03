import AMapLoader from '@amap/amap-jsapi-loader'

// 全部地图组件共用的默认中心（GCJ-02 [lng, lat]）：历史数据在上海，
// 骑行兜底视野 / 热力图 / 车辆监控都以全市粒度起步
export const SHANGHAI_CENTER = [121.47, 31.23]

// 高德 JS API 2.0 共享装载器：所有地图组件（骑行 / 监控 / 热力图）统一经此加载，
// 避免多次注入 script。Key 与安全密钥来自仓库根 .env（vite envDir/envPrefix 暴露，
// 见 vite.config.js）。安全密钥必须在 JS API 加载前挂到 window（高德 2.0 要求）。
window._AMapSecurityConfig = {
  securityJsCode: import.meta.env.AMAP_SECURITY_JS_CODE,
}

let amapPromise = null

/**
 * 加载高德 JS API（幂等，全局一次）。
 * @param {string[]} plugins 需要的插件（如 ['AMap.Geolocation', 'AMap.HeatMap', 'AMap.MarkerCluster']），
 *   多次调用会按需补装缺失插件
 * @returns {Promise<object>} AMap 命名空间
 */
export function loadAMap(plugins = []) {
  if (!amapPromise) {
    amapPromise = AMapLoader.load({
      key: import.meta.env.AMAP_JS_KEY,
      version: '2.0',
    })
  }
  return amapPromise.then((AMap) => {
    const missing = plugins.filter((name) => !AMap[name])
    if (missing.length === 0) return AMap
    return new Promise((resolve, reject) => {
      AMap.plugin(missing, () => resolve(AMap))
    })
  })
}
