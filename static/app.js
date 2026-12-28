/* ==========================================================================
   Skydive Freefall — cliente da interface
   ========================================================================== */
(() => {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const root = document.documentElement;

  const LS_HISTORY = 'sf_history_v1';
  const LS_SOUND = 'sf_sound_v1';

  const DEFAULT_STATUS = 'Pronta quando você quiser';
  const LISTENING_STATUS = 'Ouvindo… pode falar';

  const VERB_ICON = {
    click: 'i-cursor',
    double: 'i-cursor',
    point: 'i-cursor',
    move: 'i-move',
    drag: 'i-move',
    scroll: 'i-scroll',
    press: 'i-keycap',
    hold: 'i-keycap',
    release: 'i-keycap',
    type: 'i-type',
    wait: 'i-clock',
    open: 'i-open',
    copy: 'i-copy',
  };

  const state = {
    ws: null,
    connected: false,
    reconnectTimer: null,
    reconnectMs: 250,
    ending: false,
    submitting: false,
    submitTimer: null,
    micPending: false,
    transcrevendo: false,
    micTimer: null,

    agent: 'idle',
    phase: 'idle',
    status: DEFAULT_STATUS,
    mic: false,
    task: null,
    source: null,
    startedAt: null,
    activity: [],
    history: [],
    hearing: null,
    previa: '',
    ocultarPrevia: false,
    vista: 'icone',
    seq: null,
    aviso: '',
    destino: 'barra',
    pedido: null,
    ttft: null,
    info: null,

    soundOn: true,
    tab: 'activity',
    levelTarget: 0,
    level: 0,
  };

  /* ------------------------------------------------------------------ DOM */
  const dom = {
    input: $('input'),
    composer: $('composer'),
    sendBtn: $('sendBtn'),
    stopBtn: $('stopBtn'),
    micBtn: $('micBtn'),
    statusPill: $('statusPill'),
    statusIc: $('statusIc'),
    statusText: $('statusText'),
    hearing: $('hearing'),
    hearingText: $('hearingText'),
    feed: $('feed'),
    empty: $('empty'),
    history: $('history'),
    feedWrap: $('feedWrap'),
    tabActivity: $('tabActivity'),
    tabHistory: $('tabHistory'),
    histCount: $('histCount'),
    ttftChip: $('ttftChip'),
    elapsed: $('elapsed'),
    toasts: $('toasts'),
    disconnected: $('disconnected'),
    discText: $('discText'),
    soundBtn: $('soundBtn'),
    soundIcon: $('soundIcon'),
    quitBtn: $('sair'),
    ondas: Array.from(document.querySelectorAll('#ondas i')),
    modelChip: $('modelChip'),
    favicon: $('favicon'),
    micBars: Array.from(document.querySelectorAll('.mic-btn .wave i')),
  };

  const sounds = {
    start: new Audio('static/assets/start.wav'),
    end: new Audio('static/assets/end.wav'),
  };
  Object.values(sounds).forEach((a) => {
    a.preload = 'auto';
    a.volume = 0.75;
  });
  function playSound(name) {
    // Os sons dos alto-falantes podem ativar a detecção de voz sem querer.
    if (!state.soundOn || state.mic || state.micPending) return;
    try {
      const a = sounds[name];
      if (!a) return;
      a.currentTime = 0;
      const p = a.play();
      if (p && p.catch) p.catch(() => {});
    } catch (_) { /* ignora */ }
  }

  /* ------------------------------------------------------------ utilidades */
  function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }

  function svgIcon(name, cls = 'ic') {
    const NS = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(NS, 'svg');
    svg.setAttribute('class', cls);
    svg.setAttribute('aria-hidden', 'true');
    const use = document.createElementNS(NS, 'use');
    use.setAttribute('href', '#' + name);
    svg.appendChild(use);
    return svg;
  }

  function iconHTML(name) {
    return `<svg class="ic" aria-hidden="true"><use href="#${name}"/></svg>`;
  }

  function fmtMs(ms) {
    if (ms == null || isNaN(ms)) return '';
    if (ms < 1000) return `${Math.round(ms)} ms`;
    return `${(ms / 1000).toFixed(1).replace('.', ',')} s`;
  }

  function modelLabel(id) {
    if (id === 'gemini') return 'Gemini Flash Lite';
    if (id === 'ollama') return 'IA local (Ollama)';
    return id ? id.split('-').map(w => w==='gpt' ? 'GPT' : w.charAt(0).toUpperCase()+w.slice(1)).join(' ').replace('GPT ', 'GPT‑') : 'Conectar conta';
  }

  function fmtClock(tsSec) {
    if (!tsSec) return '';
    const d = new Date(tsSec * 1000);
    const hh = String(d.getHours()).padStart(2, '0');
    const mm = String(d.getMinutes()).padStart(2, '0');
    return `${hh}:${mm}`;
  }

  function fmtWhen(tsSec) {
    if (!tsSec) return '';
    const d = new Date(tsSec * 1000);
    const now = new Date();
    const hm = fmtClock(tsSec);
    if (d.toDateString() === now.toDateString()) return hm;
    return `${String(d.getDate()).padStart(2, '0')}/${String(d.getMonth() + 1).padStart(2, '0')} ${hm}`;
  }

  function safeStorageGet(key, fallback) {
    try {
      const raw = localStorage.getItem(key);
      return raw == null ? fallback : JSON.parse(raw);
    } catch (_) {
      return fallback;
    }
  }
  function safeStorageSet(key, value) {
    try { localStorage.setItem(key, JSON.stringify(value)); } catch (_) { /* ignora */ }
  }

  function clamp01(v) { return Math.max(0, Math.min(1, Number(v) || 0)); }

  /* -------------------------------------------------------------- historico */
  function mergeHistory(a, b) {
    const out = [];
    const seen = new Set();
    for (const h of [...(a || []), ...(b || [])]) {
      if (!h || typeof h !== 'object') continue;
      const key = `${h.at}|${h.task}`;
      if (seen.has(key)) continue;
      seen.add(key);
      out.push(h);
    }
    out.sort((x, y) => (y.at || 0) - (x.at || 0));
    return out.slice(0, 40);
  }
  function saveHistory() { safeStorageSet(LS_HISTORY, state.history.slice(0, 40)); }

  /* ------------------------------------------------------------- toasts */
  function toast(text, kind = 'info') {
    if (!text) return;
    if (state.vista !== 'painel') {
      if (kind === 'warn' || kind === 'error') {
        state.aviso = text;
        renderIlha();
        if (state.connected && ['icone','aviso'].includes(state.vista)) avisoRapido(text, 'erro');
        if (state.vista === 'barra') mostrar('menu');
      }
      return;
    }
    while (dom.toasts.children.length >= 4) dom.toasts.firstElementChild.remove();
    const t = el('div', 'toast');
    t.dataset.kind = kind;
    const ic = kind === 'warn' || kind === 'error' ? 'i-alert' : 'i-sparkle';
    t.appendChild(svgIcon(ic));
    t.appendChild(el('span', '', text));
    const kill = () => {
      if (!t.isConnected) return;
      t.classList.add('out');
      setTimeout(() => t.remove(), 260);
    };
    t.addEventListener('click', kill);
    dom.toasts.appendChild(t);
    setTimeout(kill, kind === 'error' ? 6500 : kind === 'warn' ? 4800 : 3600);
  }

  /* ----------------------------------------------------------- status / orb */
  function isBusy() { return state.agent === 'running'; }

  function setAgentAttr() {
    root.dataset.agent = state.agent || 'idle';
    const running = isBusy();
    $('orbState').src = 'static/assets/blossom-' + (state.agent === 'stopped' ? 'stop' : 'check') + '.png';
    dom.favicon.setAttribute('href', running ? 'static/assets/app-running.ico' : 'static/assets/app-open.ico');
    dom.sendBtn.hidden = false;
    dom.stopBtn.hidden = !running;
    if (!running) dom.stopBtn.classList.remove('pressed');
    updateSendState();
  }

  function updateStatus() {
    let tone = 'idle';
    let icon = 'i-sparkle';
    let text = state.status || DEFAULT_STATUS;

    if (isBusy()) {
      tone = 'working';
      icon = null;
      if (state.phase === 'paused') icon = 'i-resume';
      if (state.phase === 'listening') { icon = 'i-mic'; text = 'Ouvindo sua correção…'; }
      if (!text || /pronta/i.test(text)) text = 'Trabalhando…';
    } else if (state.mic && state.transcrevendo) {
      tone = 'listening';
      icon = null;
      text = 'Transcrevendo…';
    } else if (state.agent === 'done') {
      tone = 'done';
      icon = 'i-check';
      text = state.status || 'Concluído';
    } else if (state.agent === 'stopped') {
      tone = 'stopped';
      icon = 'i-x';
      text = state.status || 'Parado';
    } else if (state.agent === 'error') {
      tone = 'error';
      icon = 'i-alert';
      text = state.status || 'Algo deu errado';
    } else if (state.mic) {
      tone = 'listening';
      icon = 'i-mic';
      text = state.status && !/pronta quando/i.test(state.status) ? state.status : LISTENING_STATUS;
    } else {
      tone = 'idle';
      icon = 'i-sparkle';
      text = state.status && !/ouvindo/i.test(state.status) ? state.status : DEFAULT_STATUS;
    }

    dom.statusPill.dataset.tone = tone;
    dom.statusText.textContent = text;
    dom.statusIc.innerHTML = icon ? iconHTML(icon) : '<span class="spinner"></span>';
    dom.statusPill.title = tone === 'working' ? 'Clique para parar a tarefa' : '';
    dom.statusPill.style.pointerEvents = tone === 'working' ? 'auto' : 'none';

    const running = isBusy();
    dom.elapsed.hidden = !running;
    dom.elapsed.classList.toggle('running', running);
    const showTtft = running && state.ttft != null;
    dom.ttftChip.hidden = !showTtft;
    if (showTtft) dom.ttftChip.textContent = `1ª resposta ${fmtMs(state.ttft)}`;
    if (running) updateElapsed();
    renderIlha();
  }

  function updateElapsed() {
    if (!isBusy() || !state.startedAt) return;
    const s = Math.max(0, Date.now() / 1000 - state.startedAt);
    dom.elapsed.textContent = `${s.toFixed(1).replace('.', ',')} s`;
  }

  function updateMicUI() {
    root.dataset.mic = state.mic ? 'on' : 'off';
    updateSendState();
    renderIlha();
    dom.micBtn.classList.toggle('on', state.mic);
    dom.micBtn.classList.toggle('pending', state.micPending);
    dom.micBtn.setAttribute('aria-pressed', state.mic ? 'true' : 'false');
    const label = state.mic ? 'Desativar microfone (Ctrl+M)' : 'Ativar microfone (Ctrl+M)';
    dom.micBtn.title = label;
    dom.micBtn.setAttribute('aria-label', label);
    if (!state.mic) {
      exibirPrevia('');
      state.transcrevendo = false;
      state.levelTarget = 0;
      hideHearing();
    }
  }

  function updateHearing() {
    const text = state.hearing;
    if (text) {
      dom.hearing.hidden = false;
      dom.hearingText.textContent = text;
      dom.hearing.title = text;
    } else {
      dom.hearing.hidden = true;
      dom.hearingText.textContent = '';
    }
  }
  function hideHearing() {
    if (state.hearing != null) {
      state.hearing = null;
      updateHearing();
    }
  }

  /* ------------------------- Ícone, barra flutuante e menu de contexto */
  const host = (msg) => window.chrome.webview.postMessage(msg);
  let ultimaVista = '';
  let tempoAviso;
  // A prévia é só uma legenda. Não edita o campo nem envia comandos ao agente.
  function exibirPrevia(texto) {
    state.previa = state.mic && state.connected ? texto : '';
    if (!state.previa) {
      state.ocultarPrevia = false;
      if (root.dataset.previa === 'on') {
        delete root.dataset.previa;
        if (state.vista === 'aviso') mostrar('icone');
      }
    } else if (!state.ocultarPrevia && ['icone','aviso'].includes(state.vista)) {
      clearTimeout(tempoAviso);
      root.dataset.previa = 'on';
      const curto = texto.length <= 56 ? texto : '…' + texto.slice(-53).replace(/^\S*\s/, '');
      $('textoAviso').textContent = curto + ' …';
      $('lerAviso').title = 'Prévia da fala · ' + texto;
      $('lerAviso').onclick = () => mostrar('barra');
      $('seguirAviso').hidden = true;
      if (state.vista !== 'aviso') mostrar('aviso');
    }
    updateSendState();
  }
  function avisoRapido(texto, tipo) {
    if (!['icone','aviso'].includes(state.vista) || !state.connected) return;
    clearTimeout(tempoAviso);
    delete root.dataset.previa;
    $('textoAviso').textContent = texto;
    $('lerAviso').title = texto;
    $('seguirAviso').hidden = tipo !== 'pausa';
    $('lerAviso').onclick = () => ['pausa','inicio'].includes(tipo) ? mostrar('barra') :
      tipo === 'erro' ? mostrar('menu') : verPainel('activity');
    mostrar('aviso');
    tempoAviso = setTimeout(() => {
      if (state.vista === 'aviso') mostrar('icone');
    }, tipo === 'inicio' ? 1800 : 7800);
  }
  $('seguirAviso').onclick = continuar;
  $('fecharAviso').onclick = recolher;
  function redimensionar() {
    let alvo = 'vista:' + state.vista;
    if (state.vista === 'menu') alvo += ':' + $('opcoes').offsetHeight;
    if (state.vista === 'barra') alvo += ':' + dom.composer.offsetHeight;
    if (ultimaVista !== alvo) { ultimaVista = alvo; host(alvo); }
  }
  // Os rótulos de voz e o texto de várias linhas podem mudar a altura.
  const layout = new ResizeObserver(redimensionar);
  layout.observe(dom.composer);
  layout.observe($('opcoes'));

  function renderIlha() {
    const pausado = isBusy() && state.phase === 'paused';
    const falando = isBusy() && state.phase === 'listening';
    root.dataset.fase = isBusy() ? state.phase : 'idle';
    root.dataset.alerta = String(!!state.aviso);
    root.dataset.rede = state.connected ? 'ok' : 'off';
    const titulo = !state.connected ? dom.discText.textContent :
      pausado ? 'Tarefa pausada' : falando ? 'Ouvindo sua correção…' :
      state.transcrevendo ? 'Transcrevendo…' : isBusy() ? state.status :
      state.mic ? 'Microfone ligado' : state.agent === 'idle' ?
      (modelLabel(state.info?.opcoes?.modelo)) : state.status;
    $('estadoMenu').textContent = titulo;
    $('estadoMenu').title = titulo;
    const resumo = state.agent === 'done' && state.history[0]?.summary;
    $('ilha').title = (state.aviso || (resumo && resumo.slice(0,220)) || titulo) + (state.mic ? ' · Escuta ativa' : '') +
      '\nClique para digitar · Botão direito para opções';
    $('ilha').setAttribute('aria-label', $('ilha').title);
    $('avisoMenu').hidden = !state.aviso;
    $('avisoMenu').textContent = state.aviso;
    $('falar').setAttribute('aria-pressed',String(state.mic));
    $('falar').querySelector('span').textContent = state.micPending ? 'Aguarde…' : state.mic ? 'Desligar microfone' : 'Ativar microfone';
    $('digitar').querySelector('span').textContent = isBusy() ? 'Corrigir pedido' : 'Digitar';
    $('retomar').hidden = !pausado;
    $('continuar').hidden = !pausado || !!dom.input.value.trim();
    $('parar').hidden = !isBusy();
    $('sons').setAttribute('aria-pressed',String(state.soundOn));
  }

  function mostrar(vista) {
    if (vista !== 'aviso' && root.dataset.previa === 'on') {
      state.ocultarPrevia = true;
      delete root.dataset.previa;
    }
    if (vista !== 'icone' && !state.connected) {
      state.destino = vista === 'barra' ? 'barra' : 'menu';
      vista = 'conexao';
    }
    // A pausa acontece antes de digitar. Só uma instrução nova ou uma
    // retomada explícita pode devolver o controle ao agente.
    if (!['icone','aviso'].includes(vista) && ['icone','aviso'].includes(state.vista) && isBusy() && state.connected &&
        !['paused','listening'].includes(state.phase)) send({type:'pause',seq:state.seq});
    state.vista = vista;
    root.dataset.vista = vista;
    renderIlha();
    if (vista === 'barra' || vista === 'painel') autosize();
    redimensionar();
    if (vista === 'barra') dom.input.focus({preventScroll:true});
    if (vista === 'painel') scrollFeed();
  }

  function recolher() {
    mostrar('icone');
    host('devolver');
  }
  function trabalhar() {
    // A mensagem active também devolve o foco e confirma a janela ao servidor.
    state.submitting = false;
    state.aviso = '';
    clearTimeout(state.submitTimer);
    mostrar('icone');
    host('active');
  }
  function verPainel(tab) {
    mostrar('painel');
    setTab(tab);
    state.aviso = '';
    renderIlha();
  }
  function continuar() {
    if (isBusy() && state.phase === 'paused') send({type:'resume',seq:state.seq});
  }

  $('ilha').onclick = () => mostrar('barra');
  document.addEventListener('contextmenu', (e) => {
    if (settings.open || e.target.closest('textarea, input, select')) return;
    e.preventDefault();
    mostrar('menu');
  });
  $('digitar').onclick = () => mostrar('barra');
  $('falar').onclick = () => toggleMic();
  $('retomar').onclick = $('continuar').onclick = continuar;
  $('parar').onclick = stopTask;
  $('atividade').onclick = () => verPainel('activity');
  $('historico').onclick = () => verPainel('history');
  $('conta').onclick = () => openSettings();
  $('sons').onclick = () => dom.soundBtn.click();
  $('fecharMenu').onclick = $('recolher').onclick = recolher;
  document.addEventListener('keydown', (e) => {
    if (state.vista !== 'menu' || !['ArrowUp','ArrowDown'].includes(e.key)) return;
    e.preventDefault();
    const lista = [...document.querySelectorAll('.grupo button:not([hidden])')];
    const i = lista.indexOf(document.activeElement);
    lista[i < 0 ? (e.key === 'ArrowDown' ? 0 : lista.length-1) :
      (i + (e.key === 'ArrowDown' ? 1 : -1) + lista.length) % lista.length].focus();
  });

  function updateSoundUI() {
    renderIlha();
    dom.soundBtn.setAttribute('aria-pressed', state.soundOn ? 'true' : 'false');
    dom.soundBtn.classList.toggle('off', !state.soundOn);
    dom.soundIcon.setAttribute('href', state.soundOn ? '#i-speaker' : '#i-speaker-off');
    dom.soundBtn.title = state.soundOn ? 'Sons de início e fim: ligados' : 'Sons de início e fim: desligados';
  }

  /* ---------------------------------------------------------- nivel de audio */
  function applyLevelToBars(lvl) {
    const t = performance.now();
    const factors = [0.72, 1.0, 0.58, 0.86, 0.66];
    for (let i = 0; i < dom.micBars.length; i++) {
      const wobble = 0.05 + 0.045 * Math.abs(Math.sin(t / 150 + i * 1.37));
      const s = 0.16 + Math.min(1, lvl * factors[i] * 1.45 + wobble * lvl);
      dom.ondas[i].style.transform = dom.micBars[i].style.transform = `scaleY(${s.toFixed(3)})`;
    }
  }

  let levelLastApplied = -1;
  function levelLoop() {
    const target = state.mic ? state.levelTarget : 0;
    state.level += (target - state.level) * 0.34;
    if (state.level < 0.003 && target === 0) state.level = 0;
    if (Math.abs(state.level - levelLastApplied) > 0.0035 || (state.level === 0 && levelLastApplied !== 0)) {
      levelLastApplied = state.level;
      root.style.setProperty('--lvl', state.level.toFixed(3));
      if (state.mic || state.level > 0.001) applyLevelToBars(state.level);
    }
    requestAnimationFrame(levelLoop);
  }
  requestAnimationFrame(levelLoop);

  /* ---------------------------------------------------------------- input */
  function maxInputHeight() { return 112; }
  function minInputHeight() { return 38; }

  function autosize() {
    const v = dom.input.value;
    if (!v) {
      dom.input.style.height = '';
      updateSendState();
      return;
    }
    dom.input.style.height = 'auto';
    const max = maxInputHeight();
    const min = minInputHeight();
    dom.input.style.height = Math.min(max, Math.max(min, dom.input.scrollHeight)) + 'px';
    updateSendState();
  }

  function updateSendState() {
    dom.sendBtn.disabled = !dom.input.value.trim();
    $('endMic').hidden = !state.mic || isBusy() || !dom.sendBtn.disabled;
    $('continuar').hidden = !isBusy() || state.phase !== 'paused' || !dom.sendBtn.disabled;
    dom.input.placeholder = state.micPending ? 'Aguarde…' : state.previa ? state.previa.slice(-38) + ' …' :
      state.transcrevendo ? 'Transcrevendo…' :
      state.mic ? (isBusy() ? 'Fale a correção…' : 'Ouvindo… pode falar') : isBusy() ? 'Corrigir pedido' : 'Controlar computador';
  }

  function submitText() {
    const text = dom.input.value.replace(/\s+/g, ' ').trim();
    if (!text) return;
    if (state.submitting) return;
    if (!state.connected) {
      toast('Sem conexão com o agente. Aguarde reconectar.', 'warn');
      return;
    }
    if (!state.info?.opcoes?.modelo) return openSettings();
    const pedido = { type:'submit', text };
    if (isBusy()) pedido.seq = state.seq;
    if (!send(pedido)) return toast('Conexão indisponível. Tente novamente.', 'error');
    state.pedido = text;
    state.submitting = true;
    clearTimeout(state.submitTimer);
    state.submitTimer = setTimeout(() => {
      if (state.submitting) toast('O agente não confirmou o pedido. Verifique a conexão.', 'warn');
      state.submitting = false; state.pedido = null;
    }, 5000);
  }

  function stopTask() {
    if (!state.connected || !isBusy()) return;
    dom.stopBtn.classList.add('pressed');
    send({ type: 'stop' });
  }

  function toggleMic() {
    if (!state.connected) {
      toast('Sem conexão com o agente. Aguarde reconectar.', 'warn');
      return;
    }
    if (!state.mic && !state.info?.opcoes?.modelo) return openSettings();
    if (state.micPending) return;
    const want = !state.mic;
    if (want && isBusy() && !['paused','listening'].includes(state.phase)) send({type:'pause',seq:state.seq});
    state.micPending = true;
    updateMicUI();
    if (!send({ type: 'mic', on: want })) {
      state.micPending = false;
      updateMicUI();
      return;
    }
    clearTimeout(state.micTimer);
    state.micTimer = setTimeout(() => {
      state.micPending = false;
      updateMicUI();
      toast('O microfone não respondeu. Verifique a entrada de áudio do Windows.', 'warn');
    }, 7000);
  }

  /* ------------------------------------------------------------------ feed */
  const itemNodes = new Map();

  function scrollFeed(force = true) {
    if (!force) return;
    requestAnimationFrame(() => {
      dom.feed.scrollTop = dom.feed.scrollHeight;
    });
  }

  function updateEmpty() {
    const hasFeed = dom.feed.children.length > 0;
    dom.empty.hidden = state.tab !== 'activity' || hasFeed;
    dom.feed.style.display = state.tab === 'activity' && hasFeed ? '' : 'none';
  }

  function clearFeed() {
    dom.feed.replaceChildren();
    itemNodes.clear();
  }

  function makeUserBubble(task, source, atSec) {
    const wrap = el('div', 'item item-user');
    wrap.dataset.item = 'user';
    const bubble = el('div', 'user-bubble');
    bubble.appendChild(svgIcon(source === 'voice' ? 'i-mic' : 'i-keyboard'));
    bubble.appendChild(el('span', '', task));
    wrap.appendChild(bubble);
    const meta = el('div', 'user-meta');
    meta.textContent = `${source === 'voice' ? 'você · por voz' : 'você'}${atSec ? ' · ' + fmtClock(atSec) : ''}`;
    wrap.appendChild(meta);
    return wrap;
  }

  function appendUserBubble(task, source, atSec) {
    clearFeed();
    const node = makeUserBubble(task, source, atSec);
    dom.feed.appendChild(node);
    itemNodes.set('user', node);
    updateEmpty();
    scrollFeed();
  }

  function buildActivityNode(item) {
    if (item.kind === 'correction') {
      const node = makeUserBubble(item.text, item.source, item.t);
      node.querySelector('.user-meta').prepend('Correção · ');
      return node;
    }
    if (item.kind === 'think') {
      const node = el('div', 'item item-think');
      node.dataset.state = item.state || 'running';
      if (item.id) node.dataset.itemId = item.id;
      const ic = el('span', 'think-ic');
      ic.appendChild(svgIcon('i-sparkle'));
      node.appendChild(ic);
      const txt = el('span', 'think-text', item.text || 'Analisando a tela…');
      const dots = el('span', 'think-dots');
      dots.appendChild(el('i'));
      dots.appendChild(el('i'));
      dots.appendChild(el('i'));
      txt.appendChild(dots);
      node.appendChild(txt);
      return node;
    }

    if (item.kind === 'warn' || item.kind === 'error') {
      const node = el('div', 'item item-warn');
      node.dataset.level = item.kind === 'error' ? 'error' : 'warn';
      if (item.id) node.dataset.itemId = item.id;
      node.appendChild(svgIcon('i-alert'));
      node.appendChild(el('span', '', item.text || ''));
      return node;
    }

    const verb = item.verb || '';
    const node = el('div', 'item item-action');
    node.dataset.state = item.state || 'running';
    if (item.id) node.dataset.itemId = item.id;
    if (item.raw) node.title = item.raw;

    const ic = el('span', 'act-ic');
    ic.appendChild(svgIcon(VERB_ICON[verb] || 'i-sparkle'));
    node.appendChild(ic);
    node.appendChild(el('span', 'act-text', item.text || verb || 'Ação'));

    const meta = el('span', 'act-meta');
    const stateNow = item.state || 'running';
    if (stateNow === 'running') {
      const sp = el('span', 'spinner');
      meta.appendChild(sp);
    } else if (stateNow === 'done') {
      meta.appendChild(svgIcon('i-check'));
      if (item.ms != null) meta.appendChild(el('span', '', fmtMs(item.ms)));
    } else if (stateNow === 'error') {
      meta.appendChild(svgIcon('i-alert'));
    }
    node.appendChild(meta);
    if (stateNow === 'error' && item.error) {
      node.style.flexWrap = 'wrap';
      node.appendChild(el('div', 'act-err', item.error));
    }
    return node;
  }

  function appendActivityItem(item) {
    const node = buildActivityNode(item);
    if (item.id) itemNodes.set(item.id, node);
    dom.feed.appendChild(node);
    updateEmpty();
    scrollFeed();
  }

  function updateActivityItem(id, patch) {
    const node = itemNodes.get(id);
    if (!node) return;
    const nowState = patch.state || node.dataset.state;
    node.dataset.state = nowState;

    if (node.classList.contains('item-action')) {
      const meta = node.querySelector('.act-meta');
      if (meta) {
        meta.replaceChildren();
        if (nowState === 'running') {
          meta.appendChild(el('span', 'spinner'));
        } else if (nowState === 'done') {
          meta.appendChild(svgIcon('i-check'));
          if (patch.ms != null) {
            meta.appendChild(el('span', '', fmtMs(patch.ms)));
            node.title = `${node.title ? node.title + ' — ' : ''}${fmtMs(patch.ms)}`;
          }
        } else if (nowState === 'error') {
          meta.appendChild(svgIcon('i-alert'));
          node.title = `${node.title ? node.title + ' — ' : ''}${patch.error || 'falhou'}`;
        }
      }
      const oldErr = node.querySelector('.act-err');
      if (oldErr) oldErr.remove();
      if (nowState === 'error' && patch.error) {
        node.style.flexWrap = 'wrap';
        node.appendChild(el('div', 'act-err', patch.error));
      }
    }
    scrollFeed();
  }

  function buildActionRowMetrics(result) {
    const chips = el('div', 'res-chips');
    if (result.turns) chips.appendChild(el('span', 'res-chip', `${result.turns} ${result.turns === 1 ? 'turno' : 'turnos'}`));
    if (result.commands) chips.appendChild(el('span', 'res-chip', `${result.commands} ${result.commands === 1 ? 'ação' : 'ações'}`));
    if (result.ttft_ms != null) chips.appendChild(el('span', 'res-chip accent', `1ª resposta ${fmtMs(result.ttft_ms)}`));
    if (result.source === 'voice') chips.appendChild(el('span', 'res-chip', 'por voz'));
    if (result.elapsed_ms != null) chips.appendChild(el('span', 'res-chip', `total ${fmtMs(result.elapsed_ms)}`));
    return chips;
  }

  /* -------------------------------------------------------------- historico */
  function renderHistory() {
    const count = state.history.length;
    dom.histCount.hidden = count === 0;
    dom.histCount.textContent = String(count);
    dom.history.replaceChildren();
    if (!count) {
      const empty = el('div', 'hist-empty', 'As tarefas concluídas aparecem aqui. Clique em uma para usar o comando de novo.');
      dom.history.appendChild(empty);
      return;
    }
    for (const h of state.history) {
      const btn = el('button', 'hist-item');
      btn.type = 'button';
      btn.dataset.status = h.status || 'error';
      btn.title = 'Usar este comando de novo';
      const ic = el('span', 'hist-ic');
      let icName = 'i-alert';
      const st = h.status || 'error';
      if (st === 'done') icName = 'i-check';
      else if (st === 'stopped') icName = 'i-x';
      else if (st === 'asked') icName = 'i-message';
      ic.appendChild(svgIcon(icName));
      btn.appendChild(ic);

      const body = el('div', 'hist-body');
      body.appendChild(el('div', 'hist-task', h.task || ''));
      const subText = (h.ok ? (h.summary || h.title || 'Concluído') : (h.error || h.summary || h.title || 'Não concluído'));
      body.appendChild(el('div', 'hist-sub', subText));
      btn.appendChild(body);

      const meta = el('div', 'hist-meta');
      meta.textContent = `${fmtWhen(h.at)}${h.elapsed_ms != null ? ' · ' + fmtMs(h.elapsed_ms) : ''}`;
      btn.appendChild(meta);

      btn.addEventListener('click', () => {
        if (isBusy()) {
          toast('Pare a tarefa atual antes de reutilizar outro comando.', 'warn');
          return;
        }
        dom.input.value = h.task || '';
        autosize();
        setTab('activity');
        dom.input.focus();
        dom.input.setSelectionRange(dom.input.value.length, dom.input.value.length);
      });
      dom.history.appendChild(btn);
    }
  }

  function setTab(tab) {
    state.tab = tab === 'history' ? 'history' : 'activity';
    const act = state.tab === 'activity';
    dom.tabActivity.classList.toggle('active', act);
    dom.tabHistory.classList.toggle('active', !act);
    dom.tabActivity.setAttribute('aria-selected', act ? 'true' : 'false');
    dom.tabHistory.setAttribute('aria-selected', !act ? 'true' : 'false');
    $('panel').classList.toggle('history-open',!act);
    dom.history.hidden = act;
    if (!act) {
      dom.feed.style.display = 'none';
      dom.empty.hidden = true;
    } else {
      updateEmpty();
      scrollFeed();
    }
  }

  /* ------------------------------------------------------- estado completo */
  function applySnapshot(snap) {
    if (!snap) return;
    state.seq = snap.seq;
    state.task = snap.task || null;
    state.source = snap.source || null;
    state.startedAt = snap.started_at || null;
    state.activity = Array.isArray(snap.activity) ? snap.activity.slice() : [];
    state.history = mergeHistory(snap.history || [], safeStorageGet(LS_HISTORY, []));
    saveHistory();
    state.hearing = snap.hearing || null;
    state.mic = !!snap.mic;
    state.micPending = false;
    state.info = snap.info || null;
    state.ttft = null;
    state.ending = false;
    state.submitting = false;
    clearTimeout(state.submitTimer);

    // O ícone é a vista permanente enquanto o agente trabalha.
    if (!snap.auto_compact) send({type:'set_auto_compact',on:true});
    state.agent = snap.agent || 'idle';
    state.phase = snap.phase || 'idle';
    state.status = snap.status || DEFAULT_STATUS;

    // feed reconstruido a partir do snapshot
    rebuildFeedFromSnapshot();

    setAgentAttr();
    updateStatus();
    updateMicUI();
    updateSoundUI();
    updateHearing();
    if (state.vista === 'conexao') mostrar(state.destino);
    renderHistory();
    setTab(state.tab);
    updateEmpty();
    scrollFeed();

    if (state.info?.opcoes) {
      renderSettings(state.info.opcoes);
      if (!state.info.opcoes.modelo && !settings.open) {
        state.aviso = 'Conecte uma conta em Conta e voz.';
        renderIlha();
      }
    }
    if (state.info && state.info.init_error) {
      toast('O agente não iniciou: ' + state.info.init_error, 'error');
    }
  }

  // Reconstrucao limpa do feed a partir do snapshot
  function rebuildFeedFromSnapshot() {
    const snapTask = state.task;
    const snapSource = state.source;
    const snapStarted = state.startedAt;
    clearFeed();
    if (!snapTask) {
      updateEmpty();
      return;
    }
    const u = makeUserBubble(snapTask, snapSource, snapStarted);
    dom.feed.appendChild(u);
    itemNodes.set('user', u);
    for (const item of state.activity) {
      const node = buildActivityNode(item);
      if (item.id) itemNodes.set(item.id, node);
      dom.feed.appendChild(node);
    }
    const latest = state.history[0];
    const revisada = state.activity.some(item => item.kind === 'correction') &&
      latest?.task?.startsWith(snapTask + '\n');
    if (!isBusy() && latest && (latest.task === snapTask || revisada) && (!snapStarted || (latest.at || 0) >= snapStarted - 1)) {
      const node = buildResultNode(latest);
      dom.feed.appendChild(node);
      itemNodes.set('result', node);
    }
    if (isBusy()) {
      // mantem o estado visual coerente
      state.agent = 'running';
    }
  }

  function buildResultNode(result) {
    const status = result.status || 'error';
    const ok = status === 'done';
    const node = el('section', 'item item-result');
    node.dataset.status = status;
    node.dataset.item = 'result';

    const head = el('div', 'res-head');
    const ic = el('span', 'res-ic');
    let icName = 'i-alert';
    if (ok) icName = 'i-check';
    else if (status === 'stopped') icName = 'i-x';
    else if (status === 'asked') icName = 'i-message';
    ic.appendChild(svgIcon(icName));
    head.appendChild(ic);

    const body = el('div', 'res-body');
    const top = el('div', 'res-top');
    top.appendChild(el('span', 'res-title', result.title || (ok ? 'Concluído' : 'Algo deu errado')));
    if (result.elapsed_ms != null) top.appendChild(el('span', 'res-time', fmtMs(result.elapsed_ms)));
    body.appendChild(top);
    if (result.summary) body.appendChild(el('div', 'res-summary', result.summary));
    if (result.error) body.appendChild(el('div', 'res-error', result.error));
    if (ok && !result.summary && !result.error) body.appendChild(el('div', 'res-summary', 'Tarefa concluída.'));
    head.appendChild(body);
    node.appendChild(head);

    if (result.turns || result.commands || result.ttft_ms != null || result.elapsed_ms != null) {
      node.appendChild(buildActionRowMetrics(result));
    }
    return node;
  }

  /* ---------------------------------------------------------------- rede */
  function send(obj) {
    const ws = state.ws;
    if (!ws || ws.readyState !== 1) return false;
    try {
      ws.send(JSON.stringify(obj));
      return true;
    } catch (_) {
      return false;
    }
  }

  function showDisconnected() {
    dom.disconnected.hidden = false;
    dom.discText.textContent = state.ending
      ? 'Skydive Freefall foi encerrado. Abra o atalho para iniciar de novo.'
      : 'Reconectando ao agente…';
  }
  function hideDisconnected() {
    dom.disconnected.hidden = true;
  }

  function scheduleReconnect() {
    if (state.reconnectTimer) return;
    const delay = state.reconnectMs;
    state.reconnectMs = Math.min(3000, Math.round(state.reconnectMs * 1.6));
    state.reconnectTimer = setTimeout(() => {
      state.reconnectTimer = null;
      connect();
    }, delay);
  }

  let endpoint = null;
  window.chrome.webview.addEventListener('message', ({data}) => {
    if (data.acao) {
      $('atalhoTexto').textContent = data.atalhoTexto ? 'Ctrl+Alt+Espaço' : '';
      $('atalhoMic').textContent = data.atalhoMic ? 'Ctrl+Alt+M' : 'Ctrl+M';
      if (data.acao === 'fora' && ['barra','menu','conexao'].includes(state.vista)) mostrar('icone');
      if (data.acao === 'atalhoTexto') {
        if (state.vista === 'barra') recolher();
        else mostrar('barra');
      }
      if (data.acao === 'digitar' && state.vista === 'barra') dom.input.focus({preventScroll:true});
      if (data.acao === 'microfone' && !settings.open) toggleMic();
      return;
    }
    if (data.pronto) return void send({type:'painel_pronto'});
    if (data.falha) {
      endpoint = null;
      if (!state.ending) {
        dom.disconnected.hidden = false;
        dom.discText.textContent = data.falha;
        state.aviso = data.falha;
        renderIlha();
        $('retry').hidden = false;
      }
    } else if (data.porta && data.sessao) {
      endpoint = data;
      connect();
    }
  });
  function requestConnection() {
    $('retry').hidden = true;
    dom.discText.textContent = 'Conectando ao Freefall…';
    window.chrome.webview.postMessage('connect');
  }
  $('retry').onclick = requestConnection;
  function connect() {
    if (!endpoint || state.ending) return;
    if (state.ws && (state.ws.readyState === 0 || state.ws.readyState === 1)) return;
    let ws;
    try {
      ws = new WebSocket('ws://127.0.0.1:' + endpoint.porta + '/ws', [endpoint.sessao]);
    } catch (_) {
      scheduleReconnect();
      return;
    }
    state.ws = ws;
    ws.onopen = () => {
      state.connected = true;
      state.aviso = '';
      state.reconnectMs = 250;
      state.ending = false;
      hideDisconnected();
    };
    ws.onmessage = (ev) => {
      let msg;
      try { msg = JSON.parse(ev.data); } catch (_) { return; }
      if (msg && typeof msg === 'object') handleMessage(msg);
    };
    ws.onclose = () => {
      if (state.ws === ws) state.ws = null;
      if (settings.open) settings.close();
      state.connected = false;
      state.micPending = false;
      clearTimeout(state.micTimer);
      if (state.vista !== 'icone') mostrar('conexao');
      window.chrome.webview.postMessage('idle');
      if (endpoint) showDisconnected();
      state.mic = false;
      updateMicUI();
      scheduleReconnect();
    };
    ws.onerror = () => {
      try { ws.close(); } catch (_) { /* ignora */ }
    };
  }

  /* ------------------------------------------------------------- mensagens */
  function handleMessage(msg) {
    switch (msg.type) {
      case 'retomar':
        if (msg.seq != null && state.seq !== msg.seq) break;
        if (state.pedido && state.pedido === dom.input.value.replace(/\s+/g,' ').trim()) dom.input.value = '';
        state.pedido = null;
        trabalhar();
        if (state.ultimaCorrecao) avisoRapido('Ouvi “' + state.ultimaCorrecao + '”', 'inicio');
        state.ultimaCorrecao = null;
        break;
      case 'salvo':
        state.aviso = '';
        settings.close();
        toast('Preferências salvas.');
        break;
      case 'hello':
        applySnapshot(msg.snapshot);
        break;

      case 'status': {
        const faseAntes = state.phase;
        state.agent = msg.agent || 'idle';
        state.phase = msg.phase || 'idle';
        state.status = msg.status || '';
        setAgentAttr();
        updateStatus();
        if (state.phase === 'paused' && faseAntes !== 'paused')
          avisoRapido('Em pausa. Fale, digite ou clique em ▶ para continuar.', 'pausa');
        if (state.phase === 'listening' && state.vista === 'aviso') mostrar('icone');
        break;
      }

      case 'task_start': {
        state.submitting = false;
        clearTimeout(state.submitTimer);
        if (settings.open) settings.close();
        state.seq = msg.seq;
        if (msg.source !== 'voice' && state.pedido === dom.input.value.replace(/\s+/g,' ').trim()) dom.input.value = '';
        state.pedido = null;
        state.task = msg.task || '';
        state.source = msg.source || 'text';
        state.startedAt = msg.started_at || Date.now() / 1000;
        state.activity = [];
        state.ttft = null;
        state.agent = 'running';
        state.phase = 'thinking';
        state.status = 'Pensando…';
        state.hearing = null;
        updateHearing();
        setTab('activity');
        appendUserBubble(state.task, state.source, state.startedAt);
        setAgentAttr();
        updateStatus();
        trabalhar();
        state.ultimaCorrecao = null;
        avisoRapido(state.source === 'voice' ? 'Ouvi “' + state.task + '”' : 'Pedido recebido. Analisando a tela…', 'inicio');
        $('visionStats').hidden = true;
        playSound('start');
        break;
      }

      case 'activity_add': {
        const item = msg.item;
        if (!item) break;
        if (item.kind === 'correction') state.ultimaCorrecao = item.source === 'voice' ? item.text : null;
        state.activity.push(item);
        appendActivityItem(item);
        break;
      }

      case 'activity_update': {
        const id = msg.id;
        if (!id) break;
        const existing = state.activity.find((a) => a.id === id);
        if (existing) {
          existing.state = msg.state || existing.state;
          if (msg.ms != null) existing.ms = msg.ms;
          if (msg.error) existing.error = msg.error;
        }
        updateActivityItem(id, msg);
        break;
      }

      case 'visao': {
        const stats = $('visionStats');
        stats.hidden = false;
        stats.textContent = [msg.direto ? 'Local' : msg.motor, msg.largura+' × '+msg.altura,
          'Leitura '+msg.leitura+' ms', msg.alvos===1?'1 controle':msg.alvos+' controles'].join('  ·  ');
        stats.title = 'Última leitura local da tela e dos controles. O tempo do modelo é separado.' +
          (msg.fps ? ' Captura via '+msg.motor+' a '+msg.fps+' leituras/s.' : '');
        break;
      }
      case 'metric': {
        if (msg.ttft_ms != null) {
          state.ttft = msg.ttft_ms;
          dom.ttftChip.hidden = !isBusy();
          if (isBusy()) dom.ttftChip.textContent = `1ª resposta ${fmtMs(state.ttft)}`;
        }
        break;
      }

      case 'result': {
        const result = msg.result;
        state.submitting = false;
        clearTimeout(state.submitTimer);
        dom.stopBtn.classList.remove('pressed');
        if (result) {
          // fecha itens que ficaram "running"
          for (const item of state.activity) {
            if ((item.kind === 'action' || item.kind === 'think') && item.state === 'running') {
              item.state = 'done';
              updateActivityItem(item.id, { state: 'done' });
            }
          }
          const old = itemNodes.get('result');
          const fresh = buildResultNode(result);
          if (old && old.isConnected) old.replaceWith(fresh);
          else dom.feed.appendChild(fresh);
          itemNodes.set('result', fresh);
          updateEmpty();
          scrollFeed();
        }
        if (msg.history_item) {
          state.history = mergeHistory([msg.history_item], state.history).slice(0, 40);
          saveHistory();
          renderHistory();
        }
        window.chrome.webview.postMessage('idle');
        if (state.vista === 'menu') recolher();
        if (result) avisoRapido(result.error || result.summary || result.title || 'Ver resultado', 'resultado');
        playSound('end');
        break;
      }

      case 'compact':
        // O fim de uma tarefa não deve reabrir o painel.
        break;

      case 'mic': {
        const mudou = state.micPending && state.mic !== !!msg.on;
        if (mudou) state.aviso = '';
        state.mic = !!msg.on;
        state.micPending = false;
        clearTimeout(state.micTimer);
        if (!state.mic) state.levelTarget = 0;
        updateMicUI();
        updateStatus();
        clearTimeout(state.semSinal);
        if (state.mic) {
          state.semSinal = setTimeout(() => {
            if (state.mic && !isBusy()) toast('Sem sinal do microfone. Confira se a entrada padrão do Windows está muda.', 'warn');
          }, 9000);
        }
        if (mudou && state.mic && ['menu','icone','aviso'].includes(state.vista)) {
          if (state.vista === 'menu') mostrar('barra');
          else avisoRapido('Microfone ligado. Pode falar.', 'inicio');
        }
        if (mudou && !state.mic && state.vista === 'aviso') mostrar('icone');
        break;
      }

      case 'level':
        if (msg.v > .01) clearTimeout(state.semSinal);
        if (state.mic) state.levelTarget = clamp01(msg.v);
        break;

      case 'transcrevendo':
        state.transcrevendo = !!msg.on;
        updateSendState();
        updateStatus();
        break;
      case 'hearing': {
        if (msg.partial) exibirPrevia(msg.text || '');
        state.hearing = msg.text || null;
        if (!state.mic && state.hearing) {
          // previa so faz sentido com o microfone ligado
          state.hearing = null;
        }
        updateHearing();
        break;
      }

      case 'notice':
        if (state.submitting && ['warn','error'].includes(msg.kind)) {
          state.submitting = false;
          clearTimeout(state.submitTimer);
        }
        if (settings.open) $('settingsStatus').textContent = msg.text || '';
        else toast(msg.text || '', msg.kind || 'info');
        break;

      case 'pong':
      default:
        break;
    }
  }

  /* ------------------------------------------------------------- eventos UI */
  dom.composer.addEventListener('submit', (e) => {
    e.preventDefault();
    submitText();
  });

  dom.input.addEventListener('input', autosize);
  dom.input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.keyCode !== 229) {
      e.preventDefault();
      submitText();
    }
  });

  $('endMic').onclick = toggleMic;
  dom.micBtn.addEventListener('click', toggleMic);
  dom.stopBtn.addEventListener('click', stopTask);
  dom.statusPill.addEventListener('click', () => {
    if (isBusy()) stopTask();
  });

  dom.tabActivity.addEventListener('click', () => setTab('activity'));
  dom.tabHistory.addEventListener('click', () => setTab('history'));

  dom.soundBtn.addEventListener('click', () => {
    state.soundOn = !state.soundOn;
    safeStorageSet(LS_SOUND, state.soundOn);
    updateSoundUI();
  });

  dom.quitBtn.addEventListener('click', () => {
    if (state.ending) return;
    state.ending = true;
    send({ type: 'quit' });
    showDisconnected();
    state.mic = false;
    updateMicUI();
    setTimeout(() => {
      window.chrome?.webview?.postMessage('close');
      try { window.close(); } catch (_) { /* ignora */ }
    }, 700);
  });

  document.querySelectorAll('.suggest').forEach((btn) => {
    btn.addEventListener('click', () => {
      const fill = btn.dataset.fill || '';
      if (!fill) return;
      if (isBusy()) {
        toast('Já existe uma tarefa em andamento. Pare-a antes de enviar outra.', 'warn');
        return;
      }
      dom.input.value = fill;
      autosize();
      submitText();
    });
  });

  let lastEsc = -Infinity;
  window.addEventListener('keydown', (e) => {
    if (settings.open) return;
    if (e.key === 'Escape' && !e.ctrlKey && !e.altKey && !e.metaKey) {
      const now = performance.now();
      if (now - lastEsc <= 1000) {
        lastEsc = -Infinity;
        if (isBusy()) {
          e.preventDefault();
          stopTask();
        }
      } else {
        lastEsc = now;
        e.preventDefault();
        if (state.vista !== 'icone') recolher();
      }
      return;
    }
    if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && String(e.key).toLowerCase() === 'm') {
      e.preventDefault();
      toggleMic();
    }
  });

  // Conta e preferências. Somente os nomes apresentados pelo servidor são aceitos.
  const settings = $('settings');
  const models = $('models'), voices = $('voices');
  let voltaAjustes = 'menu';
  settings.addEventListener('close', () => {
    $('geminiKey').value = '';
    if (state.vista === 'ajustes') mostrar(voltaAjustes);
  });
  function openSettings() {
    if (isBusy() || state.mic) return toast('Pare a tarefa e desligue o microfone para alterar as opções.', 'warn');
    if (!state.info?.opcoes) return;
    renderSettings(state.info.opcoes);
    $('settingsStatus').textContent = '';
    if (!settings.open) {
      voltaAjustes = state.vista === 'icone' ? 'menu' : state.vista;
      mostrar('ajustes');
      settings.showModal();
    }
  }
  function explain() {
    const id = models.value;
    $('fastRow').hidden = !(state.info?.opcoes?.rapidos || []).includes(id);
    $('modelNote').textContent = id === 'gemini' ? 'Usa sua chave do Google AI Studio.' :
      id === 'ollama' ? 'Roda neste PC pelo Ollama, sem custo nem envio da tela para a nuvem. É mais lento para carregar (30–60 s na primeira vez) e menos preciso que os modelos em nuvem.' :
      id === 'gpt-6-luna' ? 'Leve e rápido para tarefas simples no Windows.' :
      id === 'gpt-6.1-terra' ? 'Especializado em interpretar telas e controlar o computador.' :
      id ? 'Usa seu plano do ChatGPT com esforço de raciocínio baixo.' : 'Conecte uma conta para ver os modelos.';
    $('voiceNote').textContent = ({
      chatgpt:'O ChatGPT transcreve após uma pausa. O áudio usa a cota do plano.',
      whisper:'Reconhecimento local mais leve. Só o texto segue para o agente.',
      small:'Prévia ao vivo e reconhecimento local em português. Usa a GPU quando disponível. Só o texto final segue para o agente.',
      gemini:'O áudio é enviado ao Google para transcrição.'
    })[voices.value] || 'Nenhum modo de voz disponível.';
    const usaGemini = id === 'gemini' || voices.value === 'gemini';
    $('geminiRow').hidden = !usaGemini;
    $('geminiKey').placeholder = state.info?.opcoes?.gemini ? 'Chave configurada · cole outra para trocar' : 'Cole sua chave aqui';
    $('apply').disabled = !id || !voices.value || state.info?.opcoes?.login;
  }
  function renderSettings(o) {
    dom.modelChip.querySelector('.chip-text').textContent = modelLabel(o.modelo)+(o.rapido?' · Fast':'');
    dom.modelChip.title = 'Conta e voz · ' + modelLabel(o.modelo);
    dom.modelChip.classList.toggle('off', !o.modelo);
    $('plan').textContent = o.plano && o.plano.toLowerCase() !== 'chatgpt' ? 'ChatGPT ' + o.plano[0].toUpperCase()+o.plano.slice(1) : 'ChatGPT';
    $('connection').textContent = o.login ? 'Aguardando o navegador…' : o.plano ? 'Conectado pelo Codex' : 'Conta desconectada';
    $('login').hidden = !!o.plano || o.login;
    $('refresh').disabled = o.login;
    $('accountNote').textContent = o.login ? 'Conclua o login na janela do navegador.' : o.aviso || '';
    models.replaceChildren(); voices.replaceChildren();
    for (const id of o.modelos) models.add(new Option(modelLabel(id),id));
    models.add(new Option('Gemini Flash Lite','gemini'));
    if (o.ollama) models.add(new Option('IA local · Ollama' + (o.ollama_modelo ? ' (' + o.ollama_modelo + ')' : ''),'ollama'));
    if (o.audio) voices.add(new Option('ChatGPT · '+modelLabel(o.audio),'chatgpt'));
    if (o.small) voices.add(new Option('Whisper Small · Maior precisão neste PC','small'));
    if (o.local) voices.add(new Option('Whisper Base · Mais leve neste PC','whisper'));
    voices.add(new Option('Gemini · Nuvem','gemini'));
    if (o.modelo) models.value = o.modelo;
    if (o.voz) voices.value = o.voz; else if (o.small) voices.value = 'small';
    $('fast').checked = !!o.rapido;
    explain();
  }
  models.onchange = voices.onchange = explain;
  $('refresh').onclick = () => {
    $('refresh').disabled = true;
    $('accountNote').textContent = 'Consultando a conta do Codex…';
    $('apply').disabled = true;
    send({type:'atualizar'});
  };
  $('login').onclick = () => send({type:'entrar'});
  $('apply').onclick = () => send({type:'configurar',chaveGemini:$('geminiRow').hidden ? '' : $('geminiKey').value.trim(),modelo:models.value,voz:voices.value,rapido:!$("fastRow").hidden && $("fast").checked});
  $('dismiss').onclick = () => settings.close();
  dom.modelChip.onclick = openSettings;
  $('closePanel').onclick = () => window.chrome.webview.postMessage('close');

  // ticker do tempo decorrido
  setInterval(() => {
    if (isBusy()) updateElapsed();
  }, 100);

  /* ------------------------------------------------------------- start */
  state.soundOn = safeStorageGet(LS_SOUND, true) !== false;
  const savedHistory = safeStorageGet(LS_HISTORY, []);
  state.history = mergeHistory(savedHistory, []);

  updateSoundUI();
  updateMicUI();
  updateStatus();
  setAgentAttr();
  renderHistory();
  setTab('activity');
  autosize();
  requestConnection();

  mostrar('icone');
})();


