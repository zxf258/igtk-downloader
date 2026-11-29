// 后台 Service Worker：负责把请求转发到本地下载器。
// 为什么不直接在页面里 fetch：Instagram/TikTok 是 https 页面，
// 直接 fetch http://127.0.0.1 会被「混合内容 + CORS」双重拦截。
// 扩展后台持有 host_permissions，可以合法跨域访问本地接口。

const BASE = 'http://127.0.0.1:8765';

async function api(path) {
  const res = await fetch(BASE + path, { cache: 'no-store' });
  return await res.json();
}

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  (async () => {
    try {
      if (msg.type === 'submit') {
        // 插件任务走专用接口：不会混进网页下载器的下载列表
        let path = '/ext/start?url=' + encodeURIComponent(msg.url);
        if (msg.images && msg.images.length) {
          path += '&images=' + encodeURIComponent(JSON.stringify(msg.images));
        }
        const data = await api(path);
        sendResponse(data);
      } else if (msg.type === 'status') {
        const data = await api('/ext/status?id=' + encodeURIComponent(msg.id));
        sendResponse(data);
      } else {
        sendResponse({ ok: false, err: '未知请求' });
      }
    } catch (e) {
      sendResponse({ ok: false, err: '连不上下载器，请确认「启动下载器.bat」已打开' });
    }
  })();
  return true; // 保持消息通道，异步 sendResponse
});

// 点工具栏图标 = 让当前标签页的悬浮按钮执行下载（不弹 popup、不跳页）
chrome.action.onClicked.addListener((tab) => {
  if (!tab || !tab.id) return;
  chrome.tabs.sendMessage(tab.id, { type: 'click' }).catch(() => {});
});
