/* Construction Robotics Task Contracts · static project website. */
(() => {
  'use strict';

  const data = window.TASK_CONTRACTS_DATA;
  if (!data) {
    console.error('Task contracts examples missing: data/examples.js was not loaded.');
    return;
  }

  const $ = (id) => document.getElementById(id);
  const escapeHtml = (text) => String(text).replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[c]));

  function formatCode(code) {
    const source = String(code);
    // A simple, self-contained highlighter. It does not execute displayed code.
    const isJson = /^[\s\r\n]*[\[{]/.test(source);
    if (!isJson) {
      return source.split('\n').map((line) => {
        if (/^\s*#/.test(line)) return '<span class="syntax-comment">' + escapeHtml(line) + '</span>';
        const match = line.match(/^(\s*(?:-\s*)?)([A-Za-z_][\w.\-]*)(:)(.*)$/);
        if (!match) return escapeHtml(line);
        return escapeHtml(match[1]) + '<span class="syntax-key">' + escapeHtml(match[2]) + '</span>' + escapeHtml(match[3]) + '<span class="syntax-rest">' + escapeHtml(match[4]) + '</span>';
      }).join('\n');
    }
    const pattern = /"(?:\\.|[^"\\])*"(?=\s*:)|"(?:\\.|[^"\\])*"|\b(?:true|false|null)\b|(?<![\w.-])-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/g;
    let html = '';
    let previous = 0;
    for (const match of source.matchAll(pattern)) {
      html += escapeHtml(source.slice(previous, match.index));
      const token = match[0];
      const suffix = source.slice(match.index + token.length);
      const key = token.startsWith('"') && /^\s*:/.test(suffix);
      const cls = key ? 'syntax-key' : token.startsWith('"') ? 'syntax-string' : token === 'null' ? 'syntax-null' : 'syntax-number';
      html += '<span class="' + cls + '">' + escapeHtml(token) + '</span>';
      previous = match.index + token.length;
    }
    return html + escapeHtml(source.slice(previous));
  }

  function displayCode(elementId, code) {
    $(elementId).innerHTML = formatCode(code);
  }

  let activeGroup = 'robot';
  let activeId = '';

  function selectContract(id) {
    const items = data.contracts.filter((entry) => entry.group === activeGroup);
    const example = items.find((entry) => entry.id === id) || items[0];
    if (!example) return;
    activeId = example.id;
    $('contract-kicker').textContent = example.kicker;
    $('contract-title').textContent = example.title;
    $('contract-description').textContent = example.description;
    $('contract-filename').textContent = example.filename;
    $('contract-source').href = example.path;
    $('viewer-count').textContent = String(items.indexOf(example) + 1).padStart(2, '0') + ' / ' + String(items.length).padStart(2, '0');
    displayCode('contract-code', example.code);
    [...$('contract-menu').children].forEach((button) => {
      const active = button.dataset.example === activeId;
      button.classList.toggle('active', active);
      button.setAttribute('aria-pressed', String(active));
    });
  }

  function selectGroup(group) {
    activeGroup = group;
    const items = data.contracts.filter((entry) => entry.group === group);
    const menu = $('contract-menu');
    menu.replaceChildren();
    for (const entry of items) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'example-option';
      button.dataset.example = entry.id;
      const title = document.createElement('span');
      title.textContent = entry.title;
      const tag = document.createElement('small');
      tag.textContent = entry.tag;
      button.append(title, tag);
      button.addEventListener('click', () => selectContract(entry.id));
      menu.appendChild(button);
    }
    document.querySelectorAll('[data-group]').forEach((tab) => {
      const selected = tab.dataset.group === group;
      tab.classList.toggle('active', selected);
      tab.setAttribute('aria-selected', String(selected));
      tab.tabIndex = selected ? 0 : -1;
      if (selected) $('contract-panel').setAttribute('aria-labelledby', tab.id);
    });
    selectContract(items[0].id);
  }

  document.querySelectorAll('[data-group]').forEach((tab, index, tabs) => {
    tab.addEventListener('click', () => selectGroup(tab.dataset.group));
  });
  selectGroup(activeGroup);

  const permissions = [
    {label: 'Request authoritative source', allowed: ['STRICT', 'ASSISTED', 'FLEXIBLE']},
    {label: 'Registry / file lookup', allowed: ['ASSISTED', 'FLEXIBLE']},
    {label: 'Template / constant / enum default', allowed: ['FLEXIBLE']},
    {label: 'Mark selected status UNKNOWN', allowed: ['FLEXIBLE']}
  ];
  const modeDescriptions = {
    STRICT: {title: 'Request, do not infer.', text: 'Missing values must be provided by an authoritative source. No automatic lookup, default, or replacement is permitted.'},
    ASSISTED: {title: 'Retrieve from approved sources.', text: 'Allows registry and file lookups in addition to authoritative requests. An unavailable source still leaves the field unresolved.'},
    FLEXIBLE: {title: 'Controlled completion.', text: 'Permits reviewed templates, constants, enum defaults, and explicit UNKNOWN for selected fields. It never invents physical measurements or safety limits.'}
  };
  function selectMode(mode) {
    const description = modeDescriptions[mode];
    $('resolution-mode-info').innerHTML = '<h3>' + escapeHtml(description.title) + '</h3><p>' + escapeHtml(description.text) + '</p>';
    $('resolution-permissions').replaceChildren();
    permissions.forEach(({label, allowed}) => {
      const row = document.createElement('div');
      row.className = 'permission-row';
      const name = document.createElement('strong');
      name.textContent = label;
      const state = document.createElement('span');
      const permitted = allowed.includes(mode);
      state.className = permitted ? 'yes' : 'no';
      state.textContent = permitted ? '✓ Permitted' : '—';
      row.append(name, state);
      $('resolution-permissions').appendChild(row);
    });
    document.querySelectorAll('[data-mode]').forEach((tab) => {
      const selected = tab.dataset.mode === mode;
      tab.classList.toggle('active', selected);
      tab.setAttribute('aria-selected', String(selected));
    });
  }
  document.querySelectorAll('[data-mode]').forEach((button) => button.addEventListener('click', () => selectMode(button.dataset.mode)));
  selectMode('STRICT');

  const resolutionCaptions = {
    rule: 'Example field rule: a missing localization status may be explicitly represented as UNKNOWN only under a policy that permits it.',
    policy: 'FLEXIBLE defines permissible operations. It does not override contract-specific field restrictions or safety requirements.',
    source: 'Source declarations identify approved retrieval routes; they do not guarantee that a value is present or trusted.'
  };
  function showResolution(key) {
    const entry = data.resolution[key];
    displayCode('resolution-code', entry.code);
    $('resolution-caption').textContent = resolutionCaptions[key];
    document.querySelectorAll('[data-resolution]').forEach((button) => {
      const selected = button.dataset.resolution === key;
      button.classList.toggle('active', selected);
      button.setAttribute('aria-selected', String(selected));
    });
  }
  document.querySelectorAll('[data-resolution]').forEach((button) => button.addEventListener('click', () => showResolution(button.dataset.resolution)));
  showResolution('rule');

  displayCode('validation-code', data.validation_yaml);

  function showVerification(key) {
    const entry = data.verification.find((item) => item.id === key);
    if (!entry) return;
    $('verify-label').textContent = entry.label;
    $('verify-title').textContent = entry.title;
    $('verify-description').textContent = entry.description;
    $('verify-filename').textContent = entry.filename;
    $('verify-source').href = entry.path;
    displayCode('verify-code', entry.code);
    document.querySelectorAll('[data-verification]').forEach((button) => {
      const active = button.dataset.verification === key;
      button.classList.toggle('active', active);
      button.setAttribute('aria-pressed', String(active));
    });
  }
  document.querySelectorAll('[data-verification]').forEach((button) => button.addEventListener('click', () => showVerification(button.dataset.verification)));
  showVerification('rules');

  async function copyToClipboard(text) {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return;
    }
    const temp = document.createElement('textarea');
    temp.value = text;
    temp.setAttribute('readonly', '');
    temp.style.position = 'fixed';
    temp.style.left = '-9999px';
    document.body.appendChild(temp);
    temp.select();
    const result = document.execCommand('copy');
    temp.remove();
    if (!result) throw new Error('Copy unsupported');
  }
  const citation = $('cite-code');
  const citationCopy = document.querySelector('[data-copy="cite-code"]');
  if (citation && citationCopy) {
    citationCopy.disabled = !citation.textContent.trim();
    $('cite-note').hidden = !citationCopy.disabled;
  }
  document.querySelectorAll('[data-copy]').forEach((button) => {
    button.addEventListener('click', async () => {
      const id = button.dataset.copy;
      const value = $(id).textContent;
      const original = button.textContent;
      try {
        await copyToClipboard(value);
        button.textContent = 'Copied ✓';
      } catch (_) {
        button.textContent = 'Select & copy';
        const selection = window.getSelection();
        const range = document.createRange();
        range.selectNodeContents($(id));
        selection.removeAllRanges();
        selection.addRange(range);
      }
      window.setTimeout(() => { button.textContent = original; }, 1800);
    });
  });

  function validUrl(value) {
    try {
      const url = new URL(value);
      return ['https:', 'http:'].includes(url.protocol) ? url.href : null;
    } catch (_) {
      return null;
    }
  }
  const workbenchUrl = validUrl(data.config.workbench_url);
  if (workbenchUrl) {
    const link = $('workbench-link');
    link.href = workbenchUrl;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    $('workbench-label').textContent = 'Try it yourself';
    $('workbench-note').textContent = 'Open workbench ↗';
    link.setAttribute('aria-label', 'Open the interactive contract workbench in a new tab');
    $('explore-examples-link').hidden = false;
  }

  const paperUrl = validUrl(data.config.paper_url);
  if (paperUrl) {
    const link = $('paper-link');
    link.href = paperUrl;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    link.querySelector('.button-note').textContent = '↗';
    const card = document.querySelector('.publication-card');
    card.querySelector('h3').textContent = 'Read the paper';
    card.querySelector('p').textContent = 'View the research publication and accompanying methodology.';
    const paperLink = document.createElement('a');
    paperLink.className = 'text-link';
    paperLink.href = paperUrl;
    paperLink.target = '_blank';
    paperLink.rel = 'noopener noreferrer';
    paperLink.textContent = 'Paper ↗';
    card.appendChild(paperLink);
  }
  const videoUrl = validUrl(data.config.video_url);
  if (videoUrl) {
    const link = $('video-link');
    link.href = videoUrl;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    link.querySelector('.button-note').textContent = '↗';
    const frame = $('video-frame');
    frame.querySelector('h3').textContent = 'Watch the robotic experiments';
    frame.querySelector('p').textContent = 'Open video ↗';
    frame.tabIndex = 0;
    frame.setAttribute('role', 'link');
    frame.setAttribute('aria-label', 'Open robotic experiment video');
    frame.addEventListener('click', () => window.open(videoUrl, '_blank', 'noopener'));
    frame.addEventListener('keydown', (event) => {
      if (event.key === 'Enter') window.open(videoUrl, '_blank', 'noopener');
    });
    frame.style.cursor = 'pointer';
  }

  const toggle = document.querySelector('.mobile-toggle');
  const navigation = document.querySelector('.navigation');
  toggle.addEventListener('click', () => {
    const open = navigation.classList.toggle('open');
    toggle.setAttribute('aria-expanded', String(open));
  });
  navigation.querySelectorAll('a').forEach((anchor) => anchor.addEventListener('click', () => {
    navigation.classList.remove('open');
    toggle.setAttribute('aria-expanded', 'false');
  }));
  if ('IntersectionObserver' in window) {
    const observer = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting) {
          navigation.querySelectorAll('a').forEach((link) => link.classList.toggle('active', link.hash === '#' + entry.target.id));
        }
      });
    }, {rootMargin: '-25% 0px -65% 0px'});
    document.querySelectorAll('section[id]').forEach((section) => observer.observe(section));
  }
})();
