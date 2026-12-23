(function () {
  'use strict';

  let STATE = null;
  let activeId = null;
  let filterMode = 'all';
  let studioTokens = [];
  let loadedImg = null;
  let popCtx = null;
  let parsedQuestions = [];
  let matchedQa = [];
  let scriptBlocks = [];
  let qpImgData = null; // { base64, mime }
  let asImgData = null; // { base64, mime }

  const esc = (s) => String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#039;');

  function toast(msg, kind) {
    const host = document.getElementById('toasts');
    const el = document.createElement('div');
    el.className = 'toast ' + (kind || '');
    el.textContent = msg;
    host.appendChild(el);
    requestAnimationFrame(() => el.classList.add('show'));
    setTimeout(() => { el.classList.remove('show'); setTimeout(() => el.remove(), 220); }, 2600);
  }

  async function api(url, method, body) {
    const opts = { method: method || 'GET', headers: { 'Content-Type': 'application/json' } };
    if (body !== undefined) opts.body = JSON.stringify(body);
    const res = await fetch(url, opts);
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || 'Request failed');
    return data;
  }

  function activeSub() {
    return STATE.submissions.find((s) => s.id === activeId) || STATE.submissions[0];
  }

  function renderTokens(el, tokens, source, highlights) {
    const hl = new Set();
    (highlights || []).forEach((h) => h.toLowerCase().split(/\s+/).forEach((w) => { if (w.length >= 3) hl.add(w); }));

    el.innerHTML = tokens.map((t) => {
      if (t.token_type !== 'word') return t.text;
      const safe = esc(t.text);
      if (t.needs_approval && t.status === 'pending') {
        return `<span class="tok-flag" data-src="${source}" data-idx="${t.index}" title="Confidence ${Math.round(t.confidence * 100)}% — click for teacher approval">${safe}</span>`;
      }
      if (t.status === 'approved') {
        return `<span class="tok-ok" data-src="${source}" data-idx="${t.index}" title="Approved (was: ${esc(t.original)})">${safe}</span>`;
      }
      if (t.status === 'illegible') {
        return `<span class="tok-ill" data-src="${source}" data-idx="${t.index}" title="Marked illegible">${safe}</span>`;
      }
      const bare = t.text.toLowerCase().replace(/[^a-z0-9]/g, '');
      return hl.has(bare) ? `<span class="tok-hit">${safe}</span>` : safe;
    }).join('');

    el.querySelectorAll('[data-idx]').forEach((node) => {
      node.addEventListener('click', (e) => {
        e.stopPropagation();
        const mIdx = node.dataset.midx !== undefined ? Number(node.dataset.midx) : undefined;
        openPopover(node.dataset.src, Number(node.dataset.idx), node, mIdx);
      });
    });
  }

  function renderWave(seedText) {
    const seed = seedText.split('').reduce((a, c) => a + c.charCodeAt(0), 0);
    let d1 = 'M 10 18 ', d2 = 'M 10 34 ';
    for (let x = 22; x < 660; x += 15) {
      const a = Math.sin((x + seed * 5) * 0.14) * 5;
      const b = Math.cos((x + seed * 3) * 0.17) * 4;
      d1 += `Q ${x - 7} ${18 + a}, ${x} ${18 - a * 0.4} `;
      if (x < 500) d2 += `Q ${x - 7} ${34 + b}, ${x} ${34 - b * 0.4} `;
    }
    document.getElementById('scanWave').innerHTML =
      `<path d="${d1}" fill="none" stroke="#334155" stroke-width="1.6" opacity="0.72"/>` +
      `<path d="${d2}" fill="none" stroke="#334155" stroke-width="1.4" opacity="0.52"/>`;
  }

  function renderAll() {
    if (!STATE) return;
    document.getElementById('reviewBadge').textContent = STATE.kpis.review_pending;
    if (document.getElementById('twTotal')) {
      document.getElementById('twTotal').textContent = STATE.kpis.total;
      document.getElementById('twAuto').textContent = STATE.kpis.auto_graded;
      document.getElementById('twReview').textContent = STATE.kpis.review_pending;
      document.getElementById('twApproved').textContent = STATE.kpis.approved;
    }
    document.getElementById('qProgressText').textContent = `${STATE.kpis.approved}/${STATE.kpis.total} done`;
    document.getElementById('qProgressFill').style.width = `${STATE.kpis.total ? Math.round((STATE.kpis.approved / STATE.kpis.total) * 100) : 0}%`;
    document.getElementById('gateSlider').value = Math.round(STATE.gate_threshold * 100);
    document.getElementById('gateLabel').textContent = `${Math.round(STATE.gate_threshold * 100)}%`;

    const filtered = STATE.submissions.filter((s) => {
      if (filterMode === 'review') return !s.evaluation.routing.auto_graded && s.status !== 'approved';
      if (filterMode === 'auto') return s.evaluation.routing.auto_graded;
      if (filterMode === 'approved') return s.status === 'approved';
      return true;
    });

    const listEl = document.getElementById('queueList');
    listEl.innerHTML = filtered.length ? filtered.map((s) => {
      const ev = s.evaluation;
      const badge = s.status === 'approved' ? `<span class="t-app">Approved</span>`
        : ev.routing.auto_graded ? `<span class="t-auto">Auto</span>` : `<span class="t-rev">Review</span>`;
      return `<button class="qcard ${s.id === activeId ? 'active' : ''}" data-sid="${s.id}">
        <div class="qc-top"><span>${esc(s.student_name)}</span><span class="mono-sm">${s.final_score}/${s.question.max_marks}</span></div>
        <div class="qc-tags">${badge}${s.question.q_type === 'numerical' ? `<span class="t-num">AST Calc</span>` : ''}<span class="mono-sm">${Math.round(ev.result.confidence * 100)}%</span></div>
      </button>`;
    }).join('') : `<p class="muted-sm" style="padding:12px;text-align:center">No scripts match filter.</p>`;

    listEl.querySelectorAll('.qcard').forEach((b) => {
      b.addEventListener('click', () => { activeId = b.dataset.sid; closePop(); renderAll(); });
    });

    const sub = activeSub();
    if (sub) {
      activeId = sub.id;
      const ev = sub.evaluation;
      const q = sub.question;
      const rp = document.getElementById('routePill');
      rp.textContent = sub.status === 'approved' ? 'Approved in SQLite' : (ev.routing.auto_graded ? '✓ Confident Auto-Grade' : '⚠ Teacher Review');
      rp.className = 'route-pill ' + (ev.routing.auto_graded || sub.status === 'approved' ? 'r-auto' : 'r-rev');

      document.getElementById('typePill').textContent = q.q_type === 'numerical' ? 'Numerical · Python AST' : 'Subjective · TF-IDF Rubric';
      document.getElementById('studentHeading').textContent = `${sub.student_name} (${sub.roll_no})`;
      document.getElementById('questionPrompt').textContent = `${q.id}: ${q.prompt}`;
      document.getElementById('confVal').textContent = `${Math.round(ev.result.confidence * 100)}%`;
      document.getElementById('confVal').style.color = ev.result.confidence >= STATE.gate_threshold ? 'var(--emerald)' : 'var(--amber)';

      const banner = document.getElementById('routeBanner');
      if (ev.routing.reasons.length && sub.status !== 'approved') {
        banner.style.display = 'block';
        banner.innerHTML = `<strong>Held for Quick Teacher Review:</strong> ${esc(ev.routing.reasons.join(' · '))}`;
      } else banner.style.display = 'none';

      renderWave(sub.id);
      document.getElementById('ocrMetaChip').textContent = ev.ocr_summary.pending_count > 0
        ? `${ev.ocr_summary.pending_count} unclear word(s)` : `Avg OCR ${Math.round(ev.ocr_summary.avg_confidence * 100)}%`;
      renderTokens(document.getElementById('transcriptBox'), sub.tokens, 'desk', ev.result.highlights);

      const calcCard = document.getElementById('calcCard');
      if (q.q_type === 'numerical') {
        calcCard.style.display = 'block';
        document.getElementById('calcExpChip').textContent = `Exact: ${ev.result.expected} ${ev.result.expected_unit}`;
        document.getElementById('calcStuChip').textContent = `Student: ${ev.result.extracted_value !== null ? ev.result.extracted_value + ' ' + ev.result.extracted_unit : 'Unparsed'}`;
        document.getElementById('calcSteps').innerHTML = ev.result.steps.map((st) => `<li>${esc(st)}</li>`).join('');
      } else calcCard.style.display = 'none';

      document.getElementById('feedbackInput').value = sub.feedback || ev.result.feedback;

      const rList = document.getElementById('rubricList');
      if (q.q_type === 'numerical') {
        document.getElementById('rubricTitle').textContent = 'AST Math Verification';
        document.getElementById('rubricTag').textContent = 'Zero AI Math';
        document.getElementById('rubricDesc').textContent = 'Evaluated deterministically in Python via ast.parse.';
        rList.innerHTML = `
          <div class="kp ${ev.result.status === 'correct' ? 'covered' : ev.result.status === 'partial' ? 'partial' : 'missing'}">
            <div class="kp-top"><span>Value Accuracy (±${q.tolerance_pct}%)</span><span>${ev.result.status.toUpperCase()}</span></div>
            <div class="kp-meta">Expected <b>${ev.result.expected} ${esc(ev.result.expected_unit)}</b></div>
          </div>
          <div class="kp ${ev.result.unit_ok ? 'covered' : 'partial'}">
            <div class="kp-top"><span>Unit Check</span><span>${ev.result.unit_ok ? 'OK' : 'CHECK'}</span></div>
            <div class="kp-meta">Required: <b>${esc(ev.result.expected_unit || 'None')}</b></div>
          </div>
          <div class="kp ${ev.result.formula_shown ? 'covered' : 'missing'}">
            <div class="kp-top"><span>Method Shown</span><span>${ev.result.formula_shown ? 'YES' : 'NO'}</span></div>
            <div class="kp-meta">Partial method credit if arithmetic slips.</div>
          </div>`;
      } else {
        document.getElementById('rubricTitle').textContent = 'Key-Point Rubric';
        document.getElementById('rubricTag').textContent = 'TF-IDF + Meaning';
        document.getElementById('rubricDesc').textContent = 'Partial credit (0% / 50% / 100%) per key point via Python TF-IDF cosine similarity.';
        rList.innerHTML = ev.result.breakdown.map((b) => `
          <div class="kp ${b.status}">
            <div class="kp-top"><span>${esc(b.point)}</span><span class="mono-sm">${b.awarded}/${b.max_marks}</span></div>
            <div class="kp-meta">Match ${b.similarity_pct}% (TF-IDF ${b.tfidf_pct}%) ${b.matched_terms.length ? `· <b>${esc(b.matched_terms.join(', '))}</b>` : ''}</div>
          </div>`).join('');
      }

      document.getElementById('dcDraft').textContent = `${ev.result.score} / ${q.max_marks}`;
      document.getElementById('overrideInput').value = sub.override_score !== null ? sub.override_score : '';
      document.getElementById('dcFinal').textContent = `${sub.final_score} / ${q.max_marks}`;
      document.getElementById('dcHint').textContent = ev.ocr_summary.pending_count > 0 ? `${ev.ocr_summary.pending_count} OCR flag(s) pending` : '';
    }

    // Question dropdowns & catalog
    document.getElementById('sendQid').innerHTML = STATE.questions.map((q) => `<option value="${q.id}">${q.id} (${q.q_type})</option>`).join('');
    document.getElementById('questionList').innerHTML = STATE.questions.map((q) => `
      <div class="cat-item">
        <strong>${q.id} · ${q.q_type === 'numerical' ? 'Numerical (AST)' : 'Subjective (TF-IDF Rubric)'} · ${q.max_marks} marks</strong>
        <p class="muted-sm">${esc(q.prompt)}</p>
        ${q.q_type === 'numerical' ? `<div class="mono-sm" style="color:var(--cobalt);margin-top:4px">${esc(q.formula)} = ${q.exact_answer} ${esc(q.unit)}</div>` : `<div class="mono-sm" style="margin-top:4px">${q.rubric.length} rubric key points</div>`}
      </div>`).join('');

    // Report
    const pctSaved = STATE.kpis.total ? Math.round((STATE.kpis.auto_graded / STATE.kpis.total) * 100) : 0;
    document.getElementById('reportKpis').innerHTML = [
      { v: STATE.kpis.total, l: 'Total Scripts (SQLite)' },
      { v: `${STATE.kpis.auto_graded} (${pctSaved}%)`, l: 'Auto-Graded Confidently' },
      { v: STATE.kpis.review_pending, l: 'Awaiting Teacher Review' },
      { v: `${STATE.kpis.approved}/${STATE.kpis.total}`, l: 'Finalized & Saved' }
    ].map((k) => `<div class="kpi"><strong>${k.v}</strong><span>${k.l}</span></div>`).join('');

    document.getElementById('reportTable').innerHTML = `
      <thead><tr><th>Student</th><th>Q</th><th>Mode</th><th>Route</th><th>Confidence</th><th>OCR Flags</th><th>Score</th></tr></thead>
      <tbody>${STATE.submissions.map((s) => `
        <tr>
          <td><strong>${esc(s.student_name)}</strong> (${s.roll_no})</td>
          <td>${s.question_id}</td>
          <td>${s.question.q_type === 'numerical' ? 'AST Calc' : 'TF-IDF Rubric'}</td>
          <td><span class="${s.evaluation.routing.auto_graded ? 't-auto' : 't-rev'}">${s.evaluation.routing.auto_graded ? 'Auto' : 'Review'}</span></td>
          <td class="mono-sm">${Math.round(s.evaluation.result.confidence * 100)}%</td>
          <td class="mono-sm">${s.evaluation.ocr_summary.pending_count}</td>
          <td><strong>${s.final_score}/${s.question.max_marks}</strong></td>
        </tr>`).join('')}</tbody>`;

    document.getElementById('auditList').innerHTML = STATE.audit_log.map((a) => `
      <div class="audit-item"><span><strong>${esc(a.action)}</strong> — ${esc(a.details)}</span><span style="color:var(--muted)">${esc(a.created_at)}</span></div>`).join('');
  }

  function openPopover(src, idx, el, matchIdx) {
    const tokens = src === 'desk' ? activeSub().tokens
      : src === 'match' ? (matchedQa[matchIdx]?.tokens || [])
      : studioTokens;
    const tok = tokens.find((t) => t.index === idx);
    if (!tok) return;
    popCtx = { src, idx, matchIdx };
    document.getElementById('popReason').textContent = `${tok.reason || 'Low OCR confidence'} (${Math.round(tok.confidence * 100)}%)`;
    document.getElementById('popBarFill').style.width = `${Math.round(tok.confidence * 100)}%`;
    document.getElementById('popInput').value = tok.text;
    const sugs = document.getElementById('popSugs');
    sugs.innerHTML = (tok.suggestions || []).map((s) => `<button class="pop-sug" data-v="${esc(s)}">${esc(s)}</button>`).join('');
    sugs.querySelectorAll('.pop-sug').forEach((b) => {
      b.addEventListener('click', () => {
        if (b.dataset.v === 'Mark Illegible') applyPop('illegible');
        else { document.getElementById('popInput').value = b.dataset.v; applyPop('approve'); }
      });
    });
    const p = document.getElementById('wordPopover');
    p.style.display = 'block';
    const r = el.getBoundingClientRect();
    p.style.left = Math.min(window.innerWidth - 304, Math.max(12, r.left)) + 'px';
    p.style.top = Math.min(window.innerHeight - 230, r.bottom + 8) + 'px';
  }

  function closePop() { document.getElementById('wordPopover').style.display = 'none'; popCtx = null; }

  async function applyPop(action) {
    if (!popCtx) return;
    const val = document.getElementById('popInput').value.trim();
    if (popCtx.src === 'desk') {
      STATE = await api(`/api/scripts/${activeId}/tokens/${popCtx.idx}`, 'POST', { action, text: val });
      renderAll();
      toast('Saved OCR approval to SQLite & re-evaluated!', 'ok');
    } else if (popCtx.src === 'match') {
      const m = matchedQa[popCtx.matchIdx];
      const tok = m && m.tokens.find((t) => t.index === popCtx.idx);
      if (tok) {
        if (action === 'approve') { tok.text = val || tok.text; tok.status = 'approved'; tok.needs_approval = false; }
        if (action === 'keep') { tok.status = 'approved'; tok.needs_approval = false; }
        if (action === 'illegible') { tok.status = 'illegible'; tok.needs_approval = false; }
        m.answer_text = m.tokens.map((t) => t.text).join('');
      }
      renderMatchGrid();
      toast('Updated unclear word in matched answer!', 'ok');
    } else {
      const tok = studioTokens.find((t) => t.index === popCtx.idx);
      if (tok) {
        if (action === 'approve') { tok.text = val || tok.text; tok.status = 'approved'; tok.needs_approval = false; }
        if (action === 'keep') { tok.status = 'approved'; tok.needs_approval = false; }
        if (action === 'illegible') { tok.status = 'illegible'; tok.needs_approval = false; }
      }
      renderTokens(document.getElementById('studioTranscript'), studioTokens, 'studio', []);
    }
    closePop();
  }

  async function runStudioAnalyze() {
    const res = await api('/api/ocr/analyze', 'POST', { text: document.getElementById('ocrInput').value });
    studioTokens = res.tokens;
    renderTokens(document.getElementById('studioTranscript'), studioTokens, 'studio', []);
    document.getElementById('studioSummary').textContent =
      `${res.summary.total_words} words · ${res.summary.pending_count} unclear word(s) marked for teacher approval · Avg OCR ${Math.round(res.summary.avg_confidence * 100)}%`;
  }

  function refreshCanvas() {
    if (!loadedImg) return;
    const c = document.getElementById('ppCanvas');
    c.style.display = 'block';
    document.getElementById('uploadMsg').style.display = 'none';
    const scale = Math.min(1, 680 / loadedImg.naturalWidth);
    c.width = Math.round(loadedImg.naturalWidth * scale);
    c.height = Math.round(loadedImg.naturalHeight * scale);
    const ctx = c.getContext('2d');
    ctx.drawImage(loadedImg, 0, 0, c.width, c.height);
    const gray = document.getElementById('ppGray').checked;
    const con = Number(document.getElementById('ppContrast').value);
    const thr = Number(document.getElementById('ppThresh').value);
    const d = ctx.getImageData(0, 0, c.width, c.height);
    for (let i = 0; i < d.data.length; i += 4) {
      let lum = gray ? 0.299 * d.data[i] + 0.587 * d.data[i + 1] + 0.114 * d.data[i + 2] : (d.data[i] + d.data[i + 1] + d.data[i + 2]) / 3;
      lum = Math.max(0, Math.min(255, (lum - 128) * con + 128));
      if (thr > 0) lum = lum >= thr ? 255 : 0;
      if (gray || thr > 0) d.data[i] = d.data[i + 1] = d.data[i + 2] = lum;
    }
    ctx.putImageData(d, 0, 0);
  }

  async function previewMath() {
    const out = document.getElementById('mathPreview');
    try {
      const vars = JSON.parse(document.getElementById('newVars').value || '{}');
      const res = await api('/api/math/preview', 'POST', { formula: document.getElementById('newFormula').value, variables: vars });
      out.textContent = `✓ Python AST Result: ${res.result} ${document.getElementById('newUnit').value}`;
      out.style.color = '#065f46';
    } catch (e) {
      out.textContent = `⚠ ${e.message}`;
      out.style.color = '#be123c';
    }
  }

  // Events
  document.querySelectorAll('.cm-tab').forEach((t) => {
    t.addEventListener('click', () => {
      document.querySelectorAll('.cm-tab').forEach((x) => x.classList.remove('active'));
      document.querySelectorAll('.cm-panel').forEach((x) => x.classList.remove('active'));
      t.classList.add('active');
      document.getElementById('tab-' + t.dataset.tab).classList.add('active');
      closePop();
      if (t.dataset.tab === 'rubrics') previewMath();
    });
  });

  document.querySelectorAll('.fchip').forEach((c) => {
    c.addEventListener('click', () => {
      document.querySelectorAll('.fchip').forEach((x) => x.classList.remove('active'));
      c.classList.add('active'); filterMode = c.dataset.filter; renderAll();
    });
  });

  document.getElementById('gateSlider').addEventListener('input', (e) => {
    document.getElementById('gateLabel').textContent = `${e.target.value}%`;
  });
  document.getElementById('gateSlider').addEventListener('change', async (e) => {
    STATE = await api('/api/gate', 'POST', { threshold: Number(e.target.value) / 100 });
    renderAll();
    toast(`Confidence gate saved: ${e.target.value}%`, 'ok');
  });

  document.getElementById('regenFbBtn').addEventListener('click', () => {
    document.getElementById('feedbackInput').value = activeSub().evaluation.result.feedback;
  });
  document.getElementById('approveBtn').addEventListener('click', async () => {
    const sub = activeSub();
    const ov = document.getElementById('overrideInput').value;
    STATE = await api(`/api/scripts/${sub.id}/approve`, 'POST', {
      override_score: ov === '' ? null : Number(ov),
      feedback: document.getElementById('feedbackInput').value
    });
    const idx = STATE.submissions.findIndex((x) => x.id === sub.id);
    const next = STATE.submissions.slice(idx + 1).find((x) => x.status !== 'approved') || STATE.submissions[(idx + 1) % STATE.submissions.length];
    if (next) activeId = next.id;
    renderAll();
    toast(`Approved ${sub.student_name} in SQLite!`, 'ok');
  });

  document.getElementById('resetBtn').addEventListener('click', async () => {
    STATE = await api('/api/reset', 'POST', {});
    activeId = STATE.submissions[0]?.id;
    renderAll();
    toast('Reset checkmate.db demo data', '');
  });

  document.getElementById('popClose').addEventListener('click', closePop);
  document.getElementById('popApproveBtn').addEventListener('click', () => applyPop('approve'));
  document.getElementById('popKeepBtn').addEventListener('click', () => applyPop('keep'));
  document.getElementById('popIllBtn').addEventListener('click', () => applyPop('illegible'));
  document.addEventListener('click', (e) => {
    const p = document.getElementById('wordPopover');
    if (p.style.display === 'block' && !p.contains(e.target) && !e.target.dataset.idx) closePop();
  });

  document.getElementById('scanFile').addEventListener('change', (e) => {
    const f = e.target.files[0];
    if (!f) return;
    const img = new Image();
    img.onload = () => { loadedImg = img; refreshCanvas(); };
    img.src = URL.createObjectURL(f);
  });
  ['ppGray', 'ppContrast', 'ppThresh'].forEach((id) => document.getElementById(id).addEventListener('input', refreshCanvas));
  document.getElementById('runOcrBtn').addEventListener('click', runStudioAnalyze);
  document.getElementById('loadNumSampleBtn').addEventListener('click', () => {
    document.getElementById('ocrInput').value = 'Given m = 12 kg, acceleratlon a = 3.5 m/s2. F0rce F = m * a = 12 * 3.5 = 42 N';
    runStudioAnalyze();
  });
  document.getElementById('sendScriptBtn').addEventListener('click', async () => {
    const res = await api('/api/scripts', 'POST', {
      student_name: document.getElementById('sendStuName').value,
      roll_no: document.getElementById('sendStuRoll').value,
      question_id: document.getElementById('sendQid').value,
      raw_text: document.getElementById('ocrInput').value,
      tokens: studioTokens
    });
    STATE = res.state;
    activeId = res.created.id;
    document.querySelector('[data-tab="queue"]').click();
    renderAll();
    toast(`Added ${res.created.id} into SQLite queue!`, 'ok');
  });

  document.getElementById('newQType').addEventListener('change', (e) => {
    const isNum = e.target.value === 'numerical';
    document.getElementById('subjFields').style.display = isNum ? 'none' : 'block';
    document.getElementById('numFields').style.display = isNum ? 'block' : 'none';
    if (isNum) previewMath();
  });
  ['newFormula', 'newVars', 'newUnit'].forEach((id) => document.getElementById(id).addEventListener('input', previewMath));
  document.getElementById('saveQBtn').addEventListener('click', async () => {
    const type = document.getElementById('newQType').value;
    const prompt = document.getElementById('newQPrompt').value.trim();
    const max_marks = Number(document.getElementById('newQMarks').value) || 5;
    if (!prompt) { toast('Enter question prompt', 'warn'); return; }
    try {
      let payload = { q_type: type, prompt, max_marks };
      if (type === 'numerical') {
        payload.formula = document.getElementById('newFormula').value;
        payload.variables = JSON.parse(document.getElementById('newVars').value || '{}');
        payload.unit = document.getElementById('newUnit').value;
        payload.tolerance_pct = Number(document.getElementById('newTol').value) || 1;
        payload.method_hints = [payload.formula.toLowerCase().replace(/\s+/g, '')];
      } else {
        const parse = (raw, id, m) => {
          const [pt, kws] = raw.split('|');
          return { id, point: (pt || 'Key point').trim(), max_marks: m, min_hits: 1, keywords: (kws || '').split(',').map((k) => k.trim()).filter(Boolean) };
        };
        const half = Math.ceil(max_marks / 2);
        payload.rubric = [];
        if (document.getElementById('kp1').value.trim()) payload.rubric.push(parse(document.getElementById('kp1').value, 'kp1', half));
        if (document.getElementById('kp2').value.trim()) payload.rubric.push(parse(document.getElementById('kp2').value, 'kp2', max_marks - half));
      }
      const res = await api('/api/questions', 'POST', payload);
      STATE = res.state;
      document.getElementById('newQPrompt').value = '';
      renderAll();
      toast(`Saved ${res.created.id} into checkmate.db!`, 'ok');
    } catch (e) { toast(e.message, 'warn'); }
  });

  // ---- Full Exam Upload & Evaluate Workflow ----
  function setStepper(activeStep) {
    document.querySelectorAll('#examStepper .step').forEach((el) => {
      el.classList.toggle('active', Number(el.dataset.step) <= activeStep);
    });
  }

  function renderParsedQuestions() {
    document.getElementById('qpParsedCount').textContent = `${parsedQuestions.length} question(s) parsed`;
    document.getElementById('qpParsedPreview').innerHTML = parsedQuestions.map((q) => `
      <div class="pq-item">
        <div class="pq-top">
          <span>${q.id} · ${q.q_type === 'numerical' ? 'Numerical (Python AST)' : 'Subjective (TF-IDF Rubric)'}</span>
          <span class="mono-sm">${q.max_marks} marks</span>
        </div>
        <div>${esc(q.prompt)}</div>
        ${q.q_type === 'numerical'
          ? `<div class="mono-sm" style="color:var(--cobalt);margin-top:3px">Formula: ${esc(q.formula)} = ${q.exact_answer} ${esc(q.unit)}</div>`
          : `<div class="muted-sm" style="margin-top:2px">Auto-rubric: ${q.rubric.map((r) => r.point).join(' · ')}</div>`}
      </div>`).join('');
  }

  async function parseQp() {
    const text = document.getElementById('qpTextInput').value;
    if (!text.trim()) { toast('Upload or paste a question paper first', 'warn'); return; }
    const res = await api('/api/exam/parse-questions', 'POST', { text });
    parsedQuestions = res.questions;
    renderParsedQuestions();
    toast(`Parsed ${res.count} question(s) & auto-built rubrics!`, 'ok');
  }

  function renderMatchGrid() {
    const grid = document.getElementById('matchGrid');
    grid.innerHTML = matchedQa.map((m, mi) => {
      const q = m.question;
      const found = Boolean(m.answer_text && m.answer_text.trim());
      const badgeCls = !found ? 'mb-miss' : (m.match_method === 'explicit_label' ? 'mb-label' : 'mb-sem');
      const badgeTxt = !found ? 'Not Found in Script'
        : (m.match_method === 'explicit_label' ? `Matched Label (Ans ${esc(m.explicit_label)})` : `AI Semantic Search (${Math.round(m.match_confidence * 100)}%)`);
      const blockOpts = `<option value="-1">— Unattempted / None —</option>` + scriptBlocks.map((b) =>
        `<option value="${b.index}" ${m.block_index === b.index ? 'selected' : ''}>Block #${b.index + 1}${b.explicit_label ? ` (Label: ${b.explicit_label})` : ' (Unlabeled)'}: ${esc(b.text.slice(0, 40))}…</option>`
      ).join('');
      return `<div class="match-card ${found ? 'matched' : 'missing'}">
        <div class="mc-head">
          <div style="flex:1">
            <strong>${q.id}: ${esc(q.prompt)}</strong>
            <div class="mono-sm">${q.q_type === 'numerical' ? `Numerical · Formula: ${esc(q.formula)}` : `Subjective · ${q.rubric.length} rubric key points`} · ${q.max_marks} mark${q.max_marks === 1 ? '' : 's'}</div>
          </div>
          <span class="mc-badge ${badgeCls}">${badgeTxt}</span>
        </div>
        ${found ? `<div class="mb-track" style="margin-bottom:8px;height:5px"><div class="mb-fill ${m.match_method === 'explicit_label' ? 'acc' : 'rel'}" style="width:${Math.round((m.match_confidence || 0.5) * 100)}%"></div></div>` : ''}
        <div class="mc-ans" id="matchAns_${mi}">${found ? '' : '<em style="color:var(--muted)">No matching answer found in the transcribed script.</em>'}</div>
        ${!found ? `<div class="missing-entry"><input type="text" id="manualAns_${mi}" placeholder="Enter answer if OCR skipped this line…" /><button class="btn-soft sm save-manual-btn" data-mi="${mi}">+ Add Answer</button></div>` : ''}
        <div class="mc-controls">
          <label>Reassign block:</label>
          <select class="reassign-sel" data-mi="${mi}">${blockOpts}</select>
        </div>
      </div>`;
    }).join('');

    matchedQa.forEach((m, mi) => {
      if (m.answer_text && m.answer_text.trim()) {
        const el = document.getElementById(`matchAns_${mi}`);
        renderTokens(el, m.tokens || [], 'match', []);
        el.querySelectorAll('[data-idx]').forEach((node) => { node.dataset.midx = mi; });
      }
    });

    grid.querySelectorAll('.save-manual-btn').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const mi = Number(btn.dataset.mi);
        const val = document.getElementById(`manualAns_${mi}`).value.trim();
        if (!val) { toast('Type the missing answer first', 'warn'); return; }
        const analyzed = await api('/api/ocr/analyze', 'POST', { text: val });
        matchedQa[mi].answer_text = val;
        matchedQa[mi].tokens = analyzed.tokens;
        matchedQa[mi].match_method = 'manual_teacher_entry';
        matchedQa[mi].match_confidence = 1.0;
        renderMatchGrid();
        toast(`Added missing answer for ${matchedQa[mi].question.id}!`, 'ok');
      });
    });

    grid.querySelectorAll('.reassign-sel').forEach((sel) => {
      sel.addEventListener('change', async () => {
        const mi = Number(sel.dataset.mi);
        const bi = Number(sel.value);
        if (bi < 0) {
          matchedQa[mi].block_index = null;
          matchedQa[mi].answer_text = '';
          matchedQa[mi].tokens = [];
          matchedQa[mi].match_method = 'not_found';
        } else {
          const blk = scriptBlocks.find((b) => b.index === bi);
          const analyzed = await api('/api/ocr/analyze', 'POST', { text: blk.text });
          matchedQa[mi].block_index = bi;
          matchedQa[mi].answer_text = blk.text;
          matchedQa[mi].tokens = analyzed.tokens;
          matchedQa[mi].match_method = 'manual_teacher_pick';
        }
        renderMatchGrid();
      });
    });
  }

  async function runMatchQa() {
    if (!parsedQuestions.length) await parseQp();
    const scriptText = document.getElementById('asTextInput').value;
    if (!scriptText.trim()) { toast('Upload or paste the written answer script first', 'warn'); return; }
    const res = await api('/api/exam/match', 'POST', { questions: parsedQuestions, script_text: scriptText });
    matchedQa = res.matches;
    scriptBlocks = res.blocks;
    document.getElementById('matchPanelCard').style.display = 'block';
    setStepper(3);
    renderMatchGrid();
    document.getElementById('matchPanelCard').scrollIntoView({ behavior: 'smooth', block: 'start' });
    toast(`Searched & matched ${matchedQa.filter((m) => m.answer_text).length}/${matchedQa.length} answers!`, 'ok');
  }

  function renderScorecard(data) {
    const card = document.getElementById('scorecardCard');
    card.style.display = 'block';
    document.getElementById('scTitle').textContent = `${data.exam_title} — Scorecard`;
    document.getElementById('scMeta').textContent = `${data.student_name} (${data.roll_no}) · Saved to SQLite Batch #${data.batch_id}`;
    document.getElementById('scGrandTotal').textContent = `${data.total_awarded}/${data.total_max}`;
    document.getElementById('scPct').textContent = `${data.percentage}%`;

    // Render radial SVG score ring widget
    const ring = document.getElementById('scRingSvg');
    if (ring) {
      const r = 46, circ = 2 * Math.PI * r;
      const off = circ * (1 - Math.max(0, Math.min(100, data.percentage)) / 100);
      ring.innerHTML = `<circle cx="56" cy="56" r="${r}" fill="none" stroke="rgba(255,255,255,0.16)" stroke-width="10"/>
        <circle cx="56" cy="56" r="${r}" fill="none" stroke="#34d399" stroke-width="10" stroke-linecap="round"
        stroke-dasharray="${circ}" stroke-dashoffset="${off}" transform="rotate(-90 56 56)"/>`;
    }

    const avgMatch = data.results.length
      ? Math.round(data.results.reduce((a, x) => a + (x.evaluation.result.qa_match_pct || 0), 0) / data.results.length)
      : 0;
    const autoCnt = data.results.filter((x) => x.evaluation.routing.auto_graded).length;
    const mini = document.getElementById('scMiniStats');
    if (mini) {
      mini.innerHTML = `
        <span class="sc-mini-chip">Avg AI Match: ${avgMatch}%</span>
        <span class="sc-mini-chip">Auto-Graded: ${autoCnt}/${data.results.length}</span>
        <span class="sc-mini-chip">Needs Review: ${data.results.length - autoCnt}</span>`;
    }

    const showMeters = !document.getElementById('optShowMeters') || document.getElementById('optShowMeters').checked;
    document.getElementById('scResultsList').innerHTML = data.results.map((r) => {
      const ev = r.evaluation;
      const q = r.question;
      const matchPct = Math.round(ev.result.qa_match_pct || 0);
      const scorePct = Math.round(ev.result.score_pct || 0);
      const confPct = Math.round((ev.result.confidence || 0) * 100);
      const metersHtml = showMeters ? `
        <div class="meters-row">
          <div class="meter-box"><div class="mb-top"><span>Q↔A Match %</span><strong>${matchPct}%</strong></div><div class="mb-track"><div class="mb-fill rel" style="width:${matchPct}%"></div></div></div>
          <div class="meter-box"><div class="mb-top"><span>Score Accuracy</span><strong>${scorePct}%</strong></div><div class="mb-track"><div class="mb-fill acc" style="width:${scorePct}%"></div></div></div>
          <div class="meter-box"><div class="mb-top"><span>AI Confidence</span><strong>${confPct}%</strong></div><div class="mb-track"><div class="mb-fill conf" style="width:${confPct}%"></div></div></div>
        </div>` : '';
      const aiBox = ev.result.ai_insight
        ? `<div class="ai-insight-box">🤖 <strong>Gemini AI Insight:</strong> Match ${ev.result.ai_insight.match_pct}% · Suggested ${ev.result.ai_insight.suggested_score}/${q.max_marks} — ${esc(ev.result.ai_insight.remark)}</div>` : '';
      const kpHtml = (ev.result.breakdown || []).map((b) =>
        `<span class="kp-pill ${b.status}">${esc(b.point)}: ${b.awarded}/${b.max_marks}</span>`
      ).join('');
      const stepsHtml = q.q_type === 'numerical' && ev.result.steps
        ? `<div class="mono-sm" style="margin-top:6px;color:var(--cobalt)">${ev.result.steps.map(esc).join(' · ')}</div>` : '';
      return `<div class="sc-qcard">
        <div class="sc-qtop">
          <div>
            <strong>${q.id}: ${esc(q.prompt)}</strong>
            <div class="mono-sm">${ev.routing.auto_graded ? '✓ Auto-Graded' : '⚠ Flagged for Teacher Review'} · Match: ${r.match_method}</div>
          </div>
          <div class="sc-qscore">${ev.result.score} / ${q.max_marks}</div>
        </div>
        ${metersHtml}
        <div class="muted-sm"><strong>Extracted Answer:</strong> ${esc(r.answer_text || 'Unattempted')}</div>
        ${kpHtml ? `<div class="sc-kps">${kpHtml}</div>` : ''}
        ${stepsHtml}
        ${aiBox}
        <div class="sc-fb">${esc(ev.result.feedback)}</div>
      </div>`;
    }).join('');
    card.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  function renderBatchHistory() {
    const list = document.getElementById('batchHistoryList');
    if (!list || !STATE) return;
    const batches = STATE.exam_batches || [];
    list.innerHTML = batches.length ? batches.map((b) => `
      <div class="audit-item">
        <span><strong>${esc(b.exam_title)}</strong> — ${esc(b.student_name)} (${esc(b.roll_no)})</span>
        <span><strong>${b.total_awarded}/${b.total_max}</strong> · ${esc(b.created_at)}</span>
      </div>`).join('') : `<p class="muted-sm">No full-exam batches saved yet. Try "Load Sample Exam &amp; Out-of-Order Script" above!</p>`;
  }

  function readUploadedFile(file, kind, appendMode) {
    if (!file) return;
    if (file.type.startsWith('image/')) {
      const reader = new FileReader();
      reader.onload = async () => {
        const data = { base64: reader.result, mime: file.type };
        if (kind === 'qp') {
          qpImgData = data;
          document.getElementById('qpImgPreview').src = reader.result;
          document.getElementById('qpImgWrap').style.display = 'block';
          document.getElementById('qpParsedCount').textContent = 'Running OCR…';
        } else {
          asImgData = data;
          document.getElementById('asImgPreview').src = reader.result;
          document.getElementById('asImgWrap').style.display = 'block';
          document.getElementById('asTranscribeStatus').textContent = `Running OCR on ${file.name}…`;
        }
        toast(`Loaded "${file.name}" — running OCR automatically…`, '');
        await runAiTranscribe(kind, appendMode);
      };
      reader.readAsDataURL(file);
    } else {
      const reader = new FileReader();
      reader.onload = () => {
        if (kind === 'qp') {
          document.getElementById('qpTextInput').value = reader.result;
          parseQp();
        } else {
          document.getElementById('asTextInput').value = appendMode && document.getElementById('asTextInput').value.trim()
            ? document.getElementById('asTextInput').value.trim() + '\n\n' + reader.result
            : reader.result;
          document.getElementById('asTranscribeStatus').textContent = `Loaded ${file.name}`;
        }
      };
      reader.readAsText(file);
    }
  }

  async function runAiTranscribe(kind, appendMode) {
    const imgData = kind === 'qp' ? qpImgData : asImgData;
    const apiKey = document.getElementById('geminiKeyInput').value.trim();
    const fallbackText = kind === 'qp' ? document.getElementById('qpTextInput').value : document.getElementById('asTextInput').value;
    if (!imgData && !fallbackText.trim()) { toast('Upload an image or paste text first', 'warn'); return; }
    try {
      const res = await api('/api/exam/transcribe', 'POST', {
        image_base64: imgData ? imgData.base64 : '',
        mime_type: imgData ? imgData.mime : 'image/jpeg',
        api_key: apiKey,
        doc_kind: kind === 'qp' ? 'question_paper' : 'written_script',
        fallback_text: fallbackText
      });
      if (kind === 'qp') {
        if (res.text && res.text.trim()) {
          document.getElementById('qpTextInput').value = res.text;
          await parseQp();
          toast(`Question paper read via ${res.engine}!`, 'ok');
        } else {
          document.getElementById('qpParsedCount').textContent = 'No text detected — try clearer image or Gemini key';
          toast(res.note || 'Could not detect clear text in image.', 'warn');
        }
      } else {
        if (res.text && res.text.trim()) {
          const cur = document.getElementById('asTextInput').value.trim();
          document.getElementById('asTextInput').value = (appendMode && cur) ? (cur + '\n\n' + res.text) : res.text;
          document.getElementById('asTranscribeStatus').textContent = `✓ ${res.engine} · ${res.summary.total_words} words · ${res.summary.pending_count} unclear flagged`;
          toast(`Script transcribed via ${res.engine} (${res.summary.total_words} words)!`, 'ok');
        } else {
          document.getElementById('asTranscribeStatus').textContent = 'No text detected — try clearer photo or add Gemini key';
          toast(res.note || 'Could not detect clear text in image.', 'warn');
        }
      }
    } catch (e) {
      if (kind === 'qp') document.getElementById('qpParsedCount').textContent = 'OCR failed';
      else document.getElementById('asTranscribeStatus').textContent = 'OCR failed';
      toast(e.message, 'warn');
    }
  }

  document.getElementById('qpFileInput').addEventListener('change', (e) => readUploadedFile(e.target.files[0], 'qp', false));
  document.getElementById('asFileInput').addEventListener('change', async (e) => {
    const files = [...(e.target.files || [])];
    for (let i = 0; i < files.length; i++) {
      readUploadedFile(files[i], 'as', i > 0);
    }
  });
  document.getElementById('aiTranscribeQpBtn').addEventListener('click', () => runAiTranscribe('qp', false));
  document.getElementById('aiTranscribeAsBtn').addEventListener('click', () => runAiTranscribe('as', false));
  document.getElementById('parseQpBtn').addEventListener('click', parseQp);
  document.getElementById('matchQaBtn').addEventListener('click', runMatchQa);

  document.getElementById('evaluateBatchBtn').addEventListener('click', async () => {
    try {
      const res = await api('/api/exam/evaluate', 'POST', {
        exam_title: document.getElementById('exTitle').value,
        student_name: document.getElementById('exStudent').value,
        roll_no: document.getElementById('exRoll').value,
        matches: matchedQa,
        save_to_queue: true,
        api_key: document.getElementById('geminiKeyInput').value.trim()
      });
      STATE = res.state;
      setStepper(4);
      renderAll();
      renderBatchHistory();
      renderScorecard(res);
      toast(`Full exam evaluated: ${res.total_awarded}/${res.total_max} (${res.percentage}%)`, 'ok');
    } catch (e) { toast(e.message, 'warn'); }
  });

  document.getElementById('goQueueAfterEvalBtn').addEventListener('click', () => {
    document.querySelector('[data-tab="queue"]').click();
  });

  if (document.getElementById('optShowMeters')) {
    document.getElementById('optShowMeters').addEventListener('change', (e) => {
      document.querySelectorAll('.meters-row').forEach((el) => {
        el.style.display = e.target.checked ? 'grid' : 'none';
      });
    });
  }

  document.getElementById('loadSampleExamBtn').addEventListener('click', async () => {
    document.getElementById('qpTextInput').value =
`Q1. Explain database normalization (1NF, 2NF, 3NF) and discuss its benefits and trade-offs. [10 marks]
Q2. Calculate the net force F acting on a body of mass m = 12 kg accelerating at a = 3.5 m/s². [6 marks]
Q3. What is overfitting in Machine Learning? Name two techniques to prevent it. [8 marks]
Q4. Differentiate between TCP and UDP protocols with examples. [6 marks]`;

    // Notice answers are intentionally OUT OF ORDER, ONE is unlabeled, and contains messy OCR tokens!
    document.getElementById('asTextInput').value =
`Overfltting occurs when a model memorizes training noise and gives poor test accuracy on unseen data. We can prevent it using regularization and cross-validation.

Ans 2: Given m = 12 kg and a = 3.5 m/s2. Formula F = m * a = 12 * 3.5 = 42 N

Ans 1: Normaiization decomposes a databa5e table to reduce duplicate rows and anomalies. 1NF keeps atomic single values. 2NF fixes [unclear] keys and 3NF fixes transitive dependency chains. A foreign key preserves integrity though extra joins affect performance.`;

    document.getElementById('asTranscribeStatus').textContent = 'Sample out-of-order script loaded (Q4 left unattempted!)';
    await parseQp();
    await runMatchQa();
  });

  async function init() {
    try {
      STATE = await api('/api/state');
      activeId = STATE.submissions[0]?.id;
      document.getElementById('apiStatus').textContent = '● SQLite Connected';
      renderAll();
      renderBatchHistory();
      runStudioAnalyze();
      const wantTab = new URLSearchParams(window.location.search).get('tab');
      if (wantTab) {
        const btn = document.querySelector(`[data-tab="${wantTab}"]`);
        if (btn) btn.click();
      }
    } catch (e) {
      document.getElementById('apiStatus').textContent = '● API Offline';
      document.getElementById('apiStatus').style.color = '#fda4af';
      toast('Start server with: python server.py', 'warn');
    }
  }
  init();
})();
