/* ==========================================================================
   LÓGICA DEL MONITOR REAL DE EMPLEO PÚBLICO Y CONVOCATORIAS EN VALENCIA
   Carga dinámicamente los datos reales extraídos por scraper.py en ofertas.json
   ========================================================================== */

document.addEventListener('DOMContentLoaded', () => {
  let allConvocatorias = [];
  let allFuentes = [];

  let activeEntityFilter = 'all';
  let activeStatusFilter = 'all';
  let activeLevelFilter = 'all';
  let activeLangFilter = 'all';
  let searchQuery = '';

  // Elementos DOM
  const gridContainer = document.getElementById('convocatorias-grid');
  const sourcesGrid = document.getElementById('sources-grid');
  const resultsCount = document.getElementById('results-count');
  const lastUpdatedBadge = document.getElementById('last-updated-badge');
  const searchInput = document.getElementById('search-input');
  const entityPills = document.querySelectorAll('#entity-filters .filter-btn');
  const statusSelect = document.getElementById('status-select');
  const levelSelect = document.getElementById('level-select');
  const langSelect = document.getElementById('lang-select');
  const btnSyncLive = document.getElementById('btn-sync-live');
  const alertsForm = document.getElementById('alerts-form');
  const btnTestTelegram = document.getElementById('btn-test-telegram');

  const telegramTokenInput = document.getElementById('telegram-token');
  const telegramChatIdInput = document.getElementById('telegram-chat-id');

  // Stats DOM
  const statTotal = document.getElementById('stat-total');
  const statHighMatch = document.getElementById('stat-high-match');
  const statOpen = document.getElementById('stat-open');
  const statBolsas = document.getElementById('stat-bolsas');

  // Cargar configuración local del navegador (nunca se guarda en el repositorio)
  if (localStorage.getItem('vto_tg_token')) telegramTokenInput.value = localStorage.getItem('vto_tg_token');
  if (localStorage.getItem('vto_tg_chat_id')) telegramChatIdInput.value = localStorage.getItem('vto_tg_chat_id');

  // Carga inicial desde ofertas.json
  loadOfertasJson(false);

  async function loadOfertasJson(showNotification = false) {
    btnSyncLive.disabled = true;
    btnSyncLive.innerHTML = '⌛ Cargando datos reales...';

    try {
      const resp = await fetch(`./ofertas.json?t=${Date.now()}`, { cache: 'no-store' });
      if (!resp.ok) {
        throw new Error(`HTTP ${resp.status}`);
      }
      const data = await resp.json();

      const todayStr = new Date().toLocaleDateString('sv-SE');
      allConvocatorias = (data.ofertas || []).map(item => {
        // Si una oferta tenía fecha_fin y ya venció hoy, marcarla como cerrada
        if (item.fecha_fin && item.fecha_fin < todayStr && (item.estado === 'open' || item.estado === 'bolsa')) {
          return { ...item, estado: 'closed', plazo: `Plazo finalizado (${item.fecha_fin})` };
        }
        return item;
      });
      allFuentes = data.fuentes || [];

      if (data.updated_at) {
        const dt = new Date(data.updated_at);
        const formatted = dt.toLocaleString('es-ES', {
          day: '2-digit',
          month: '2-digit',
          year: 'numeric',
          hour: '2-digit',
          minute: '2-digit'
        });
        lastUpdatedBadge.innerHTML = `<span class="live-dot"></span> Actualizado: ${formatted}`;
      } else {
        lastUpdatedBadge.innerHTML = `<span class="live-dot"></span> Datos reales cargados`;
      }

      renderSources();
      filterAndRender();

      if (showNotification) {
        showToast(`✅ ${allConvocatorias.length} convocatorias reales cargadas desde ${allFuentes.length} fuentes oficiales.`);
      }
    } catch (err) {
      lastUpdatedBadge.innerHTML = `<span class="live-dot" style="background: var(--accent-amber);"></span> Sin conexión a ofertas.json`;
      gridContainer.innerHTML = `
        <div style="grid-column: 1 / -1; text-align: center; padding: 3rem 2rem; background: var(--bg-card); border-radius: var(--radius-lg); border: 1px solid var(--border-glass);">
          <div style="font-size: 2.5rem; margin-bottom: 1rem;">📡</div>
          <h3 style="font-family: var(--font-heading); margin-bottom: 0.5rem;">No se pudo cargar ofertas.json</h3>
          <p style="color: var(--text-secondary); max-width: 560px; margin: 0 auto;">
            Si estás abriendo <code>index.html</code> directamente como archivo local (<code>file://</code>), el navegador bloquea la lectura de <code>ofertas.json</code> por CORS. Ábrelo desde tu web en GitHub Pages o ejecuta <code>py -m http.server 8000</code> en la carpeta del proyecto.
          </p>
        </div>
      `;
      resultsCount.textContent = 'Error al cargar datos';
    } finally {
      btnSyncLive.disabled = false;
      btnSyncLive.innerHTML = '🔄 Recargar Datos';
    }
  }

  // Event Listeners
  searchInput.addEventListener('input', (e) => {
    searchQuery = e.target.value.toLowerCase().trim();
    filterAndRender();
  });

  entityPills.forEach(pill => {
    pill.addEventListener('click', () => {
      entityPills.forEach(p => p.classList.remove('active'));
      pill.classList.add('active');
      activeEntityFilter = pill.getAttribute('data-entity');
      filterAndRender();
    });
  });

  statusSelect.addEventListener('change', (e) => {
    activeStatusFilter = e.target.value;
    filterAndRender();
  });

  levelSelect.addEventListener('change', (e) => {
    activeLevelFilter = e.target.value;
    filterAndRender();
  });

  langSelect.addEventListener('change', (e) => {
    activeLangFilter = e.target.value;
    filterAndRender();
  });

  btnSyncLive.addEventListener('click', () => loadOfertasJson(true));

  alertsForm.addEventListener('submit', (e) => {
    e.preventDefault();
    localStorage.setItem('vto_tg_token', telegramTokenInput.value.trim());
    localStorage.setItem('vto_tg_chat_id', telegramChatIdInput.value.trim());
    showToast('✅ Credenciales guardadas únicamente en el almacenamiento local de tu navegador.');
  });

  btnTestTelegram.addEventListener('click', async () => {
    const token = telegramTokenInput.value.trim();
    const chatId = telegramChatIdInput.value.trim();

    if (!token || !chatId) {
      showToast('⚠️ Introduce tu Telegram Bot Token y Chat ID arriba para probar desde el navegador.');
      return;
    }

    showToast('💬 Enviando mensaje de prueba a Telegram...');
    btnTestTelegram.disabled = true;

    const messageText = `⚡ <b>VALENCIA TECH OPS - PRUEBA MANUAL</b>\n\nConexión verificada correctamente.\n📊 Convocatorias activas cargadas: <b>${allConvocatorias.length}</b>\n🌐 <a href="https://luisangel994.github.io/Programa_Empleo/">Abrir Panel Web</a>`;

    try {
      const resp = await fetch(`https://api.telegram.org/bot${token}/sendMessage`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          chat_id: chatId,
          text: messageText,
          parse_mode: 'HTML'
        })
      });
      const data = await resp.json();
      if (data.ok) {
        showToast('🎉 ¡Notificación enviada a Telegram! Revisa tu móvil.');
      } else {
        showToast(`❌ Error de Telegram: ${data.description || 'Token o Chat ID inválidos'}`);
      }
    } catch (err) {
      showToast(`❌ Error de red con Telegram: ${err.message}`);
    } finally {
      btnTestTelegram.disabled = false;
    }
  });

  function filterAndRender() {
    const filtered = allConvocatorias.filter(item => {
      if (item.estado === 'closed') return false;
      if (activeEntityFilter !== 'all' && item.categoria !== activeEntityFilter) return false;
      if (activeStatusFilter !== 'all' && item.estado !== activeStatusFilter) return false;
      if (activeLevelFilter !== 'all' && !(item.nivel || '').toLowerCase().includes(activeLevelFilter.toLowerCase())) return false;

      const valText = (item.valenciano || '').toLowerCase();
      if (activeLangFilter === 'no-val' && !valText.includes('no ')) return false;
      if (activeLangFilter === 'val' && valText.includes('no ')) return false;

      if (searchQuery !== '') {
        const haystack = `${item.titulo} ${item.organismo} ${item.descripcion} ${item.ubicacion} ${item.fuente} ${item.nivel}`.toLowerCase();
        if (!haystack.includes(searchQuery)) return false;
      }
      return true;
    });

    renderCards(filtered);
    updateStats(filtered);
  }

  function escapeHtml(str) {
    return String(str || '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function renderCards(data) {
    resultsCount.textContent = `Mostrando ${data.length} Convocatoria${data.length === 1 ? '' : 's'} Real${data.length === 1 ? '' : 'es'}`;

    if (data.length === 0) {
      gridContainer.innerHTML = `
        <div style="grid-column: 1 / -1; text-align: center; padding: 4rem 2rem; background: var(--bg-card); border-radius: var(--radius-lg); border: 1px solid var(--border-glass);">
          <div style="font-size: 3rem; margin-bottom: 1rem;">🔎</div>
          <h3 style="font-family: var(--font-heading); margin-bottom: 0.5rem;">No hay convocatorias con estos filtros</h3>
          <p style="color: var(--text-secondary);">Prueba cambiando la entidad, el estado o limpiando la búsqueda.</p>
        </div>
      `;
      return;
    }

    gridContainer.innerHTML = data.map(item => {
      const score = item.match_score || 80;
      const matchColor = score >= 90 ? 'var(--accent-emerald)' : score >= 80 ? 'var(--accent-cyan)' : 'var(--accent-amber)';
      const deadlineClass = item.estado === 'open' ? 'open' : '';
      const statusTag =
        item.estado === 'open' ? '🟢 PLAZO ABIERTO' :
        item.estado === 'bolsa' ? '🟣 BOLSA ACTIVA' :
        item.estado === 'process' ? '🟡 EN SELECCIÓN' : '🔴 CERRADA';

      return `
        <div class="conv-card">
          <div>
            <div class="card-top">
              <span class="organism-badge">${escapeHtml(item.organismo)}</span>
              <span class="match-badge" style="color: ${matchColor}; border-color: ${matchColor};">
                ⚡ ${score}% Match
              </span>
            </div>

            <h4 class="card-title">${escapeHtml(item.titulo)}</h4>

            <div class="card-details">
              <span class="detail-pill"><strong>Estado:</strong> ${statusTag}</span>
              <span class="detail-pill"><strong>Nivel:</strong> ${escapeHtml(item.nivel)}</span>
              <span class="detail-pill"><strong>Lugar:</strong> ${escapeHtml(item.ubicacion)}</span>
            </div>

            <p style="font-size: 0.85rem; color: var(--text-secondary); margin-bottom: 1rem; line-height: 1.5;">
              ${escapeHtml(item.descripcion)}
            </p>

            <div class="requirements-box">
              <div class="req-title">Datos de la Convocatoria Oficial</div>
              <ul class="req-list">
                <li class="req-item">
                  <span class="req-icon check">🏛️</span>
                  <span><strong>Tipo:</strong> ${escapeHtml(item.tipo)}</span>
                </li>
                <li class="req-item">
                  <span class="req-icon check">📡</span>
                  <span><strong>Fuente:</strong> ${escapeHtml(item.fuente)}</span>
                </li>
                <li class="req-item">
                  <span class="req-icon check">🌐</span>
                  <span><strong>Valenciano:</strong> ${escapeHtml(item.valenciano)}</span>
                </li>
                <li class="req-item">
                  <span class="req-icon check">🇬🇧</span>
                  <span><strong>Inglés:</strong> ${escapeHtml(item.ingles)}</span>
                </li>
              </ul>
            </div>
          </div>

          <div class="card-footer">
            <span class="deadline-text ${deadlineClass}">
              📅 ${escapeHtml(item.plazo)}
            </span>
            <a href="${escapeHtml(item.url)}" target="_blank" rel="noopener" class="btn btn-outline" style="font-size: 0.8rem; padding: 0.4rem 0.8rem;">
              Ver Oficial 🔗
            </a>
          </div>
        </div>
      `;
    }).join('');
  }

  function renderSources() {
    if (!sourcesGrid) return;
    sourcesGrid.innerHTML = allFuentes.map(f => {
      const ok = f.estado === 'ok';
      return `
        <a href="${escapeHtml(f.url)}" target="_blank" rel="noopener" class="source-card">
          <div class="source-top">
            <span class="source-status ${ok ? 'ok' : 'err'}">${ok ? '🟢 ACTIVA' : '⚠️ REVISAR'}</span>
            <span class="source-count">${f.encontradas} oferta${f.encontradas === 1 ? '' : 's'}</span>
          </div>
          <div class="source-name">${escapeHtml(f.nombre)}</div>
          <div class="source-url">${escapeHtml(f.url)}</div>
        </a>
      `;
    }).join('');
  }

  function updateStats(data) {
    statTotal.textContent = data.length;
    statHighMatch.textContent = data.filter(d => (d.match_score || 0) >= 85).length;
    statOpen.textContent = data.filter(d => d.estado === 'open').length;
    statBolsas.textContent = data.filter(d => d.estado === 'bolsa' || d.estado === 'process').length;
  }

  function showToast(message) {
    const toast = document.getElementById('toast');
    const toastMsg = document.getElementById('toast-message');
    toastMsg.textContent = message;
    toast.classList.add('active');
    setTimeout(() => toast.classList.remove('active'), 4500);
  }
});
