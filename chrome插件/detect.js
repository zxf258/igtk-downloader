/* 作品链接识别：作品详情页直接用 location.href；feed 页取视口中央最近的作品链接。
   纯逻辑，无 DOM 依赖的业务部分可在 Node 下测试。 */
(function (global) {
  'use strict';

  // 判断一个 URL 是否作品详情页（IG reel / IG post / TK video）
  function isWorkUrl(url) {
    if (!url) return false;
    try {
      const u = new URL(url);
      const h = u.hostname.replace(/^www\./, '');
      const p = u.pathname;
      if (h === 'instagram.com') {
        return /^\/(reel|reels|p)\/[^/]+/.test(p);
      }
      if (h === 'tiktok.com') {
        return /\/video\/\d+/.test(p);
      }
    } catch (e) { /* 解析失败 */ }
    return false;
  }

  // 从页面 DOM 里找视口中央最近的作品链接（用于 feed / 主页信息流）
  function pickFromDom() {
    const cx = window.innerWidth / 2;
    const cy = window.innerHeight / 2;
    // IG: a[href*="/reel/"] / a[href*="/p/"]；TK: a[href*="/video/"]
    const anchors = document.querySelectorAll('a[href*="/reel/"], a[href*="/reels/"], a[href*="/p/"], a[href*="/video/"]');
    let best = null, bestDist = Infinity;
    for (const a of anchors) {
      let href;
      try {
        const u = new URL(a.href, location.href);
        const h = u.hostname.replace(/^www\./, '');
        if (h !== 'instagram.com' && h !== 'tiktok.com') continue;
        if (!isWorkUrl(u.href)) continue;
        href = u.href;
      } catch (e) { continue; }
      const r = a.getBoundingClientRect();
      if (r.width === 0 && r.height === 0) continue;
      const dx = (r.left + r.width / 2) - cx;
      const dy = (r.top + r.height / 2) - cy;
      const dist = dx * dx + dy * dy;
      if (dist < bestDist) { bestDist = dist; best = href; }
    }
    return best;
  }

  // TikTok 推荐流（/foryou）：作品链接是隐藏的，改从 DOM 里取当前卡片
  // 的视频 ID（more-menu 按钮）和作者名（头像链接）拼成作品地址。
  function fromTikTokFeed() {
    try {
      const cx = window.innerWidth / 2;
      const cy = window.innerHeight / 2;
      function nearest(sel) {
        let best = null, bestDist = Infinity;
        for (const el of document.querySelectorAll(sel)) {
          const r = el.getBoundingClientRect();
          if (r.width === 0 && r.height === 0) continue;
          const dx = (r.left + r.width / 2) - cx;
          const dy = (r.top + r.height / 2) - cy;
          const d = dx * dx + dy * dy;
          if (d < bestDist) { bestDist = d; best = el; }
        }
        return best;
      }
      const more = nearest('[data-e2e="more-menu-icon"][data-more-menu-item-id]');
      const avatar = nearest('a[data-e2e="video-author-avatar"][href^="/@"]');
      if (!more || !avatar) return null;
      const id = more.getAttribute('data-more-menu-item-id');
      const m = avatar.getAttribute('href').match(/^\/@([^?/]+)/);
      if (!id || !m) return null;
      return 'https://www.tiktok.com/@' + m[1] + '/video/' + id;
    } catch (e) { return null; }
  }

  // 当前应该下载的作品链接
  function currentWorkUrl() {
    const href = location.href;
    if (isWorkUrl(href)) return href;          // 作品详情页：直接用当前地址
    const fromDom = pickFromDom();             // 信息流页：取视口中央的作品
    if (fromDom) return fromDom;
    try {
      if (new URL(href).hostname.replace(/^www\./, '') === 'tiktok.com') {
        return fromTikTokFeed();               // TikTok 推荐流专用兜底
      }
    } catch (e) { /* 忽略 */ }
    return null;
  }

  const api = { isWorkUrl, pickFromDom, fromTikTokFeed, currentWorkUrl };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  global.WorkDetect = api;
})(typeof window !== 'undefined' ? window : globalThis);
