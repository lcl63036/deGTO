import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// 构建时把入口 JS 改为「先带进度下载，再动态导入」，避免慢网络下长时间白屏
function entryProgressPlugin() {
  return {
    name: 'entry-progress',
    apply: 'build',
    transformIndexHtml: {
      order: 'post',
      handler(html, ctx) {
        const bundle = (ctx && ctx.bundle) || {}
        const entry = Object.values(bundle).find((c) => c && c.type === 'chunk' && c.isEntry)
        if (!entry) return html
        const src = '/' + entry.fileName
        // 把样式内联进 HTML，避免样式资源被 ngrok 浏览器警告页拦截
        let inlined = html
        const cssEntry = Object.entries(bundle).find(([k, v]) => v && v.type === 'asset' && k.endsWith('.css'))
        if (cssEntry) {
          const cssText = typeof cssEntry[1].source === 'string'
            ? cssEntry[1].source
            : Buffer.from(cssEntry[1].source).toString('utf8')
          inlined = inlined.replace(
            /<link\s+rel="stylesheet"[^>]*href="\/assets\/[^"]+\.css"[^>]*>/i,
            '<style>\n' + cssText + '\n</style>'
          )
        }
        // 去掉自动注入的入口脚本与预加载，改由下面的加载器控制
        const cleaned = inlined
          .replace(/<script\s+type="module"[^>]*src="[^"]*"[^>]*><\/script>\s*/i, '')
          .replace(/<link\s+rel="modulepreload"[^>]*>\s*/gi, '')
        const boot = [
          '<script>',
          '(function () {',
          '  var src = ' + JSON.stringify(src) + ';',
          '  var bar = document.getElementById("boot-bar");',
          '  var pct = document.getElementById("boot-pct");',
          '  var tip = document.getElementById("boot-tip");',
          '  function set(p, text) {',
          '    if (bar) bar.style.width = p + "%";',
          '    if (pct) pct.textContent = Math.round(p) + "%";',
          '    if (text && tip) tip.textContent = text;',
          '  }',
          '  function fail(reason) {',
          '    if (tip) tip.textContent = "资源加载失败，请刷新重试" + (reason ? "（" + String(reason).slice(0, 100) + "）" : "");',
          '    if (bar) bar.style.background = "#dc2626";',
          '  }',
          '  function fallback(err) {',
          '    // 动态导入被拦截时，退回标准模块脚本加载',
          '    var s = document.createElement("script");',
          '    s.type = "module";',
          '    s.src = src;',
          '    s.async = true;',
          '    s.onerror = function () { fail(err || "脚本被浏览器拦截"); };',
          '    document.body.appendChild(s);',
          '  }',
          '  function boot(text) {',
          '    // 用已下载的文本创建 Blob 再导入，不再发起第二次请求，避开缓存/MIME 问题',
          '    try {',
          '      var url = URL.createObjectURL(new Blob([text], { type: "text/javascript" }));',
          '      import(url).then(function () { URL.revokeObjectURL(url); set(100, "加载完成"); })',
          '        .catch(function (e) { URL.revokeObjectURL(url); fallback(e && e.message); });',
          '    } catch (e) { fallback(e && e.message); }',
          '  }',
          '  function begin() {',
          '    if (!window.fetch || !window.ReadableStream || !URL || !URL.createObjectURL) {',
          '      import(src).then(function () { set(100, "加载完成"); }).catch(function (e) { fallback(e && e.message); });',
          '      return;',
          '    }',
          '    fetch(src, { credentials: "same-origin", cache: "no-store", headers: { "ngrok-skip-browser-warning": "true" } }).then(function (res) {',
          '      if (!res.ok) throw new Error("HTTP " + res.status);',
          '      var ct = res.headers.get("content-type") || "";',
          '      if (ct && ct.indexOf("javascript") < 0 && ct.indexOf("ecmascript") < 0) {',
          '        return res.text().then(function (t) { fail("HTTP " + res.status + " " + ct + " " + t.slice(0, 60)); });',
          '      }',
          '      if (!res.body) return res.text().then(boot);',
          '      var total = Number(res.headers.get("content-length")) || 0;',
          '      var loaded = 0;',
          '      var chunks = [];',
          '      var reader = res.body.getReader();',
          '      function read() {',
          '        return reader.read().then(function (r) {',
          '          if (r.done) return;',
          '          chunks.push(r.value);',
          '          loaded += r.value.length;',
          '          var p = total ? Math.min(95, loaded / total * 95) : Math.min(90, loaded / 150000 * 90);',
          '          set(Math.max(5, p));',
          '          return read();',
          '        });',
          '      }',
          '      return read().then(function () {',
          '        var text = new TextDecoder("utf-8").decode(concat(chunks));',
          '        set(96);',
          '        boot(text);',
          '      });',
          '    }).catch(function (e) {',
          '      import(src).then(function () { set(100, "加载完成"); }).catch(function () { fallback(e && e.message); });',
          '    });',
          '  }',
          '  function concat(list) {',
          '    var len = 0, i;',
          '    for (i = 0; i < list.length; i++) len += list[i].length;',
          '    var out = new Uint8Array(len), off = 0;',
          '    for (i = 0; i < list.length; i++) { out.set(list[i], off); off += list[i].length; }',
          '    return out;',
          '  }',
          '  begin();',
          '})();',
          '</script>'
        ].join('\n')
        return cleaned.replace('</body>', boot + '\n</body>')
      }
    }
  }
}

export default defineConfig({
  plugins: [vue(), entryProgressPlugin()],
  server: {
    port: 5173,
    proxy: {
      '/api': { target: 'http://127.0.0.1:8003', changeOrigin: true },
      '/ws': { target: 'ws://127.0.0.1:8003', ws: true }
    }
  }
})
