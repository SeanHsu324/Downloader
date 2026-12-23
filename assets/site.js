// Downloader 官網：主題切換、截圖分頁、GitHub 資料（星數、下載次數、最新版本、更新日誌）
(() => {
  const USERNAME = 'SeanHsu324';
  const REPO = 'Downloader';
  const SHOTS = './assets/v1.3/';

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
  const root = document.documentElement;
  const repoUrl = `https://github.com/${USERNAME}/${REPO}`;
  const api = `https://api.github.com/repos/${USERNAME}/${REPO}`;

  // ---------- 主題：跟隨系統，按鈕切換後記住 ----------
  const theme = () => root.dataset.theme === 'light' ? 'light' : 'dark';
  function applyShots() {
    // 所有截圖跟著網頁主題換成深色 / 淺色版
    $$('img[data-shot]').forEach(img => {
      const src = `${SHOTS}${img.dataset.shot}_${theme()}.png`;
      if (!img.src.endsWith(src.slice(1))) img.src = src;
    });
  }
  function setTheme(value, save) {
    root.dataset.theme = value;
    if (save) { try { localStorage.setItem('theme', value); } catch (e) { /* 無痕模式 */ } }
    applyShots();
  }
  $('#themeBtn').addEventListener('click', () => setTheme(theme() === 'dark' ? 'light' : 'dark', true));
  const media = matchMedia('(prefers-color-scheme: light)');
  media.addEventListener?.('change', e => {
    let saved = null;
    try { saved = localStorage.getItem('theme'); } catch (err) { /* ignore */ }
    if (!saved) setTheme(e.matches ? 'light' : 'dark', false);
  });
  applyShots();

  // ---------- 導覽列 ----------
  const nav = $('.nav');
  const onScroll = () => nav.classList.toggle('scrolled', scrollY > 20);
  addEventListener('scroll', onScroll, { passive: true });
  onScroll();
  const links = $('.nav-links');
  $('#menuBtn').addEventListener('click', () => links.classList.toggle('open'));
  $$('a', links).forEach(a => a.addEventListener('click', () => links.classList.remove('open')));

  // ---------- 進場動畫 ----------
  const reveal = $$('.reveal, .hero-shot');
  if ('IntersectionObserver' in window) {
    const io = new IntersectionObserver(entries => entries.forEach(e => {
      if (e.isIntersecting) { e.target.classList.add('in'); io.unobserve(e.target); }
    }), { threshold: .12, rootMargin: '0px 0px -6% 0px' });
    reveal.forEach(el => io.observe(el));
    setTimeout(() => reveal.forEach(el => el.classList.add('in')), 3000);   // 保險：不讓內容一直藏著
  } else {
    reveal.forEach(el => el.classList.add('in'));
  }

  // ---------- 截圖分頁 ----------
  const tourImg = $('#tourShot');
  function showTab(name) {
    $$('.tab').forEach(b => b.setAttribute('aria-selected', String(b.dataset.tab === name)));
    $$('.tour-panel').forEach(p => { p.hidden = p.dataset.panel !== name; });
    tourImg.style.opacity = .2;
    tourImg.dataset.shot = name;
    tourImg.alt = `${$(`.tab[data-tab="${name}"]`).textContent}頁截圖`;
    applyShots();
  }
  tourImg.addEventListener('load', () => { tourImg.style.opacity = 1; });
  $$('.tab').forEach(b => b.addEventListener('click', () => showTab(b.dataset.tab)));
  // 預先載入所有截圖，切換時不會閃
  addEventListener('load', () => $$('.tab').forEach(b => {
    ['dark', 'light'].forEach(m => { new Image().src = `${SHOTS}${b.dataset.tab}_${m}.png`; });
  }));

  // ---------- GitHub ----------
  $$('[data-repo]').forEach(a => { a.href = repoUrl + (a.dataset.repo || ''); });
  $('#year').textContent = new Date().getFullYear();

  const fmt = n => n >= 1e6 ? (n / 1e6).toFixed(1).replace(/\.0$/, '') + 'M'
    : n >= 1e3 ? (n / 1e3).toFixed(1).replace(/\.0$/, '') + 'K' : String(n);
  function countUp(el, target) {
    if (!el) return;
    const t0 = performance.now(), dur = 1400;
    const step = now => {
      const p = Math.min((now - t0) / dur, 1);
      el.textContent = fmt(Math.round(target * (p === 1 ? 1 : 1 - Math.pow(2, -10 * p))));
      if (p < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }
  const esc = s => { const d = document.createElement('div'); d.textContent = s; return d.innerHTML; };

  // 發佈說明裡的平台名稱，在官網上用通稱
  const neutral = text => text.replace(/ ?YouTube ?/gi, '影音網站').replace(/ ?Shorts ?/gi, '短影片');

  // Release 說明是 Markdown：取前幾個條列項目，粗體轉成 <b>，其餘去掉標記
  function bullets(body, max = 5) {
    const all = (body || '').split(/\r?\n/).map(l => l.trim()).filter(Boolean);
    let lines = all.filter(l => /^[-*]\s+/.test(l)).map(l => l.replace(/^[-*]\s+/, ''));
    if (!lines.length) lines = all.filter(l => !/^#/.test(l)).map(l => l.replace(/^\d+[.、)]\s*/, ''));
    return lines.slice(0, max).map(l => esc(neutral(l))
      .replace(/\*\*(.+?)\*\*/g, '<b>$1</b>')
      .replace(/`([^`]+)`/g, '<code>$1</code>'));
  }

  const arrow = '<svg class="i" viewBox="0 0 24 24"><path d="M7 17 17 7M8 7h9v9"/></svg>';
  function renderTimeline(releases) {
    $('#timeline').innerHTML = releases.map((rel, i) => {
      const date = rel.published_at
        ? new Date(rel.published_at).toLocaleDateString('zh-TW', { year: 'numeric', month: 'long', day: 'numeric' }) : '';
      const list = bullets(rel.body);
      return `<div class="rel">
        <time>${date}</time>
        <h3>${esc(rel.tag_name || rel.name || '')}${i === 0 ? ' <span class="tag">最新</span>' : ''}</h3>
        ${list.length ? `<ul>${list.map(b => `<li>${b}</li>`).join('')}</ul>` : '<ul><li>沒有提供詳細說明。</li></ul>'}
        <a class="more" href="${esc(rel.html_url)}" target="_blank" rel="noopener">查看詳情 ${arrow}</a>
      </div>`;
    }).join('');
  }
  function timelineFallback() {
    $('#timeline').innerHTML = `<div class="rel"><time>暫時無法連線</time><h3>GitHub Releases</h3>
      <ul><li>暫時無法取得更新日誌，請到 <a class="link" href="${repoUrl}/releases" target="_blank" rel="noopener">Releases 頁面</a>查看。</li></ul></div>`;
  }
  function setVersion(version) {
    $$('[data-version]').forEach(el => { el.textContent = version; });
  }

  async function loadGithub() {
    const dlButtons = $$('[data-download]');
    const setDownload = href => dlButtons.forEach(a => { a.href = href; });
    try {
      const repoRes = await fetch(api);
      if (!repoRes.ok) throw new Error('repo ' + repoRes.status);
      const repo = await repoRes.json();
      countUp($('#statStars'), repo.stargazers_count ?? 0);
      countUp($('#statForks'), repo.forks_count ?? 0);
      $('#navStars').textContent = fmt(repo.stargazers_count ?? 0);

      const relRes = await fetch(api + '/releases?per_page=100');
      if (!relRes.ok) throw new Error('releases ' + relRes.status);
      const releases = await relRes.json();
      let total = 0;
      releases.forEach(r => (r.assets || []).forEach(a => { total += a.download_count || 0; }));
      countUp($('#statDownloads'), total);

      const stable = releases.filter(r => !r.draft);
      if (!stable.length) { setDownload(`${repoUrl}/releases`); timelineFallback(); return; }
      const latest = stable.find(r => !r.prerelease) || stable[0];
      setVersion(latest.tag_name || latest.name || '');
      // Release 有多個檔案（Updater.exe、app.zip…），只有 DownloadSetup.exe 是給新使用者的
      const assets = latest.assets || [];
      const setup = assets.find(a => /^DownloadS?etup.*\.exe$/i.test(a.name)) || assets.find(a => /setup.*\.exe$/i.test(a.name));
      setDownload(setup ? setup.browser_download_url : latest.html_url);
      if (setup) {
        const mb = (setup.size / 1048576).toFixed(1);
        $$('[data-size]').forEach(el => { el.textContent = `${setup.name} · ${mb} MB`; });
      }
      renderTimeline(stable.slice(0, 4));
    } catch (err) {
      console.warn('GitHub API 讀取失敗，顯示預設內容：', err);
      ['#statStars', '#statForks', '#statDownloads', '#navStars'].forEach(s => { const el = $(s); if (el) el.textContent = '—'; });
      setDownload(`${repoUrl}/releases/latest`);
      timelineFallback();
    }
  }
  loadGithub();
})();
