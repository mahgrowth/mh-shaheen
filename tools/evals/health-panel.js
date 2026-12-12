  /* ── صحة شاهين (health-panel) ── */
  (function shaheenHealth() {
    var p = panel('guard shh', 'h-shh', 'صحة شاهين', { icon: 'shield' });
    var S = isObj(D.shaheen_health) ? D.shaheen_health : null;
    if (S && fmtDate(S.updated)) add(p.h, el('span', 'n', 'تحديث ' + fmtDate(S.updated)));
    function whole(v) { return (typeof v === 'number' && isFinite(v) && v >= 0) ? v : null; }
    var pr = S && isObj(S.procedures) ? S.procedures : {};
    var ev = S && isObj(S.evals) ? S.evals : {};
    var over = whole(pr.over_90);
    var total = whole(pr.total);
    var pend = arr(D.approvals).filter(function (a) { return isObj(a) && (a.status === 'pending' || a.status === 'frozen'); }).length;
    var ePassed = whole(ev.passed);
    var eFailed = whole(ev.failed);
    var eTotal = whole(ev.total);
    var big = el('div', 'big');
    function box(value, label, warn, hasValue) {
      var b = el('div', warn ? 'w' : null);
      add(b, el('b', null, hasValue ? String(value) : '⚪'), el('span', null, label));
      if (!hasValue) b.setAttribute('aria-label', label + ': ' + ND);
      big.appendChild(b);
    }
    box(over, 'إجراءات عمرها فوق 90 يوم', over !== null && over > 0, over !== null);
    box(pend, 'عمليات معلقة بالبوابة', pend > 0, true);
    var evOk = ePassed !== null && eTotal !== null;
    box(evOk ? ePassed + '/' + eTotal : '', 'نجاح آخر اختبارات', eFailed !== null && eFailed > 0, evOk);
    box(fmtDate(ev.date) || '', 'تاريخ آخر تشغيل', false, !!fmtDate(ev.date));
    p.s.appendChild(big);
    var notes = [];
    if (over === null) notes.push('عدد الإجراءات القديمة: ' + ND + ' · يتحدث أول كل شهر');
    else notes.push('من ' + (total === null ? ND : total) + ' إجراء بالقاعدة · العمر = اليوم − آخر تحقق' + (pr.oldest_days !== undefined && whole(pr.oldest_days) !== null ? ' · أقدمها ' + whole(pr.oldest_days) + ' يوم' : ''));
    if (!evOk) notes.push('الاختبارات: ' + ND + ' · هذي نتيجة فحص الحزمة قبل الإصدار');
    else notes.push('الاختبارات فحص الحزمة قبل الإصدار' + (ev.version ? ' (النسخة ' + String(ev.version).slice(0, 20) + ')' : '') + (eFailed ? ' · فشل ' + eFailed : ''));
    notes.forEach(function (n) { add(p.s, el('p', 'note plain', n)); });
    var rows = auditList.slice(0, 5);
    add(p.s, el('p', 'note', 'آخر 5 أسطر بسجل التدقيق'));
    if (!rows.length) add(p.s, el('p', 'empty', ND));
    else {
      var ul = el('ul', 'list');
      rows.forEach(function (a) {
        var li = add(el('li'), el('span', 'd', fmtDT(a.time) || '—'), el('span', 'x plain', [txt(a.event), txt(a.result)].filter(Boolean).join(' ← ') || ND));
        if (txt(a.ref)) add(li, add(el('span', 'tag line'), bdi(txt(a.ref))));
        ul.appendChild(li);
      });
      p.s.appendChild(ul);
    }
    if (SAMPLE) add(p.s, el('span', 'fict', '(أرقام المثال خيالية)'));
    bottom.appendChild(p.s);
  })();

