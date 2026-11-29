/* 注入到 IG/TK 页面：右下角悬浮「一键下载」按钮。
   全程无弹窗、无跳转——状态直接显示在按钮上。 */
(function () {
  'use strict';
  if (window.__igdlReady) return;
  window.__igdlReady = true;

  const BTN_ID = '__igdl_fab';
  let busy = false;

  // ---------- 样式（内联，避免额外 css 文件）----------
  const css = `
    #${BTN_ID}{
      position:fixed; right:22px; bottom:26px; z-index:2147483647;
      display:flex; align-items:center; justify-content:center; gap:7px;
      min-width:52px; height:52px; padding:0 14px; border:none; border-radius:26px;
      background:linear-gradient(135deg,#b8a2d8,#9b86c4);
      color:#fff; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;
      font-size:13px; font-weight:600; letter-spacing:.3px; cursor:pointer;
      box-shadow:0 6px 20px rgba(90,70,130,.38); user-select:none;
      transition:transform .15s ease, box-shadow .15s ease, opacity .2s;
    }
    #${BTN_ID}:hover{transform:translateY(-2px); box-shadow:0 9px 26px rgba(90,70,130,.5)}
    #${BTN_ID}:active{transform:translateY(0) scale(.96)}
    #${BTN_ID}.busy{background:linear-gradient(135deg,#c3b6dc,#ab9acd); cursor:wait}
    #${BTN_ID}.ok{background:linear-gradient(135deg,#7fb98a,#5da56d)}
    #${BTN_ID}.err{background:linear-gradient(135deg,#d68b8b,#c26a6a)}
    #${BTN_ID} svg{width:20px;height:20px;flex:none;fill:none;stroke:#fff;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
    #${BTN_ID} .spin{display:none}
    #${BTN_ID}.busy .dl{display:none}
    #${BTN_ID}.busy .spin{display:block;animation:__igdlspin .9s linear infinite}
    @keyframes __igdlspin{to{transform:rotate(360deg)}}
  `;

  const ICON_DL = '<svg class="dl" viewBox="0 0 24 24"><path d="M12 3v12m0 0l-5-5m5 5l5-5M4 20h16"/></svg>'
                + '<svg class="spin" viewBox="0 0 24 24"><path d="M12 3a9 9 0 1 0 9 9"/></svg>';
  const ICON_OK = '<svg viewBox="0 0 24 24"><path d="M4 12l5 5L20 6"/></svg>';
  const ICON_ERR = '<svg viewBox="0 0 24 24"><path d="M12 4v10m0 4h.01"/></svg>';

  function makeBtn() {
    const s = document.createElement('style');
    s.textContent = css;
    (document.head || document.documentElement).appendChild(s);
    const b = document.createElement('button');
    b.id = BTN_ID;
    b.type = 'button';
    b.title = '一键下载原画质到电脑';
    b.innerHTML = ICON_DL + '<span class="label">下载原图</span>';
    (document.body || document.documentElement).appendChild(b);
    return b;
  }

  function setBtn(btn, state, text, icon) {
    btn.className = state || '';
    btn.innerHTML = (icon || ICON_DL) + '<span class="label">' + text + '</span>';
  }

  function flash(btn, state, text, icon, ms) {
    setBtn(btn, state, text, icon);
    setTimeout(() => { if (!busy) reset(btn); }, ms || 2200);
  }

  function reset(btn) {
    setBtn(btn, '', '下载原图', ICON_DL);
  }

  // ---------- 与后台通信 ----------
  function send(msg, timeoutMs) {
    return new Promise((resolve) => {
      let done = false;
      const timer = setTimeout(() => {
        if (done) return;
        done = true;
        resolve({ ok: false, err: '后台无响应' });
      }, timeoutMs || 12000);
      chrome.runtime.sendMessage(msg, (resp) => {
        if (done) return;
        done = true;
        clearTimeout(timer);
        resolve(resp || { ok: false, err: '无响应' });
      });
    });
  }

  // TikTok 图文作品：页面里的原图是 img[data-position="photo"]，
  // 绝不能把它当视频交给解析器（会下到别的视频）。
  function tkPhotoImages() {
    if (!/tiktok\.com/.test(location.href)) return null;
    const urls = [];
    for (const im of document.querySelectorAll('img[data-position="photo"]')) {
      if (im.src && im.src.includes('origin.image') && !urls.includes(im.src)) urls.push(im.src);
    }
    return urls.length ? urls : null;
  }

  async function doDownload(btn) {
    if (busy) return;
    const url = (window.WorkDetect && window.WorkDetect.currentWorkUrl()) || null;
    if (!url) {
      flash(btn, 'err', '请打开作品页', ICON_ERR, 2500);
      return;
    }
    // 图文作品：必须拿到真实原图链接才提交；拿不到就明确报错，绝不误下视频
    const isPhoto = /[?&]image_index=/.test(location.href);
    const images = tkPhotoImages();
    if (isPhoto && !images) {
      flash(btn, 'err', '图片加载中，请稍候', ICON_ERR, 2800);
      return;
    }

    busy = true;
    setBtn(btn, 'busy', '提交中…');

    const r = await send({ type: 'submit', url, images });
    if (!r || !r.ok) {
      busy = false;
      flash(btn, 'err', '提交失败', ICON_ERR, 2800);
      return;
    }

    setBtn(btn, 'busy', '下载中…');
    // 轮询任务状态，进度直接显示在按钮文字上
    let last = 0;
    const timer = setInterval(async () => {
      const s = await send({ type: 'status', id: r.id });
      last++;
      if (s && s.state === 'done') {
        clearInterval(timer);
        busy = false;
        const ok = s.result && s.result.ok;
        if (ok) flash(btn, 'ok', '已保存', ICON_OK, 2600);
        else flash(btn, 'err', '下载失败', ICON_ERR, 3000);
        return;
      }
      if (last > 90) { // 最多约 3 分钟
        clearInterval(timer);
        busy = false;
        flash(btn, 'err', '超时', ICON_ERR, 2500);
        return;
      }
      if (s && typeof s.percent === 'number') {
        btn.querySelector('.label').textContent = '下载中 ' + s.percent + '%';
      }
    }, 2000);
  }

  // ---------- 初始化（等 DOM 就绪）----------
  function init() {
    const btn = makeBtn();
    btn.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      doDownload(btn);
    });
    // 工具栏图标点击 → background 转发 {type:'click'} 到这里
    chrome.runtime.onMessage.addListener((msg, sender, reply) => {
      if (msg && msg.type === 'click') {
        doDownload(btn);
        if (reply) reply({ ok: true });
      }
    });
  }

  if (document.body) init();
  else document.addEventListener('DOMContentLoaded', init);
})();
