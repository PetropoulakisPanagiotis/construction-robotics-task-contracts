'use strict';

const $ = (id) => document.getElementById(id);
const status = (text, error = false) => {
  $('status').textContent = text;
  $('status').classList.toggle('error', error);
};

function elt(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function showScan(data) {
  $('total').textContent = data.topic_count;
  $('unresolved').textContent = data.unresolved_count ?? '—';
  $('scan-time').textContent = new Date(data.scanned_at).toLocaleString();
  if (data.source === 'fixture') status('OFFLINE FIXTURE — demonstration data, not a live ROS graph.');
  else status(`ROS graph scanned successfully. ${data.topic_count} unique topics.`);
}

async function scan() {
  $('refresh').disabled = true;
  status('Scanning live ROS graph and message definitions…');
  try {
    const response = await fetch('/api/scan');
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'Scan failed');
    showScan(data);
    await search();
  } catch (error) {
    status(error.message, true);
  } finally {
    $('refresh').disabled = false;
  }
}

function fieldLine(field, highlight = false) {
  const row = elt('div', highlight ? 'field field-hit' : 'field');
  row.append(elt('code', 'field-path', field.path));
  row.append(elt('code', 'field-type', field.type));
  return row;
}

function render(data) {
  $('total').textContent = data.topic_count;
  $('filtered').textContent = data.filtered_count;
  const tags = $('intents');
  tags.replaceChildren();
  for (const name of data.intents) tags.append(elt('span', 'tag', name));
  const area = $('results');
  area.replaceChildren();
  if (!data.results.length) {
    area.append(elt('div', 'empty', 'No matching topic found in this graph snapshot. Try a broader query or refresh the graph.'));
    return;
  }
  for (const topic of data.results) {
    const article = elt('article', 'result');
    const head = elt('div', 'result-head');
    const left = elt('div');
    left.append(elt('div', 'topic-name', topic.name));
    for (const message of topic.messages) {
      const type = elt('div', 'message-name', message.type);
      if (!message.resolved) type.append(elt('span', 'warn', ' · UNRESOLVED'));
      left.append(type);
      if (message.warning) left.append(elt('div', 'detail-warning', message.warning));
    }
    head.append(left, elt('div', 'score', `SCORE ${topic.score.toFixed(1)}`));
    article.append(head);
    if (topic.matched_fields.length) {
      const label = elt('div', 'section-label', 'MATCHING FIELD PATHS');
      article.append(label);
      const matches = elt('div', 'fields');
      topic.matched_fields.forEach(field => matches.append(fieldLine(field, true)));
      article.append(matches);
    }
    const details = elt('details', 'details');
    const totalFields = topic.messages.reduce((count, item) => count + item.fields.length, 0);
    const summary = elt('summary', null, `Browse all message fields (${totalFields})`);
    details.append(summary);
    for (const message of topic.messages) {
      details.append(elt('div', 'section-label', message.type));
      if (message.fields.length === 0) details.append(elt('div', 'detail-warning', message.warning || 'No fields found.'));
      const allFields = elt('div', 'fields');
      message.fields.forEach(field => allFields.append(fieldLine(field)));
      details.append(allFields);
    }
    article.append(details);
    area.append(article);
  }
  if (data.filtered_count > data.results.length) {
    area.append(elt('div', 'empty', `Showing first ${data.results.length} of ${data.filtered_count} matching topics. Use the terminal CLI to request more.`));
  }
}

async function search() {
  $('search-button').disabled = true;
  status($('engine').value === 'llm' ? 'Running local model and ranking ROS field paths…' : 'Matching topic names, message types and nested fields…');
  try {
    const response = await fetch('/api/search', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        query: $('query').value,
        engine: $('engine').value,
        device: $('device').value,
        model: $('model').value,
        limit: 80,
      }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'Search failed');
    render(data);
    status(`${data.filtered_count} of ${data.topic_count} topics match · ${data.engine} mode · ${data.source} snapshot`);
  } catch (error) {
    status(error.message, true);
  } finally {
    $('search-button').disabled = false;
  }
}

$('search-form').addEventListener('submit', (event) => {
  event.preventDefault();
  search();
});
async function checkBackend() {
  if ($('engine').value !== 'llm') {
    $('backend-info').textContent = 'Keyword search works without an LLM.';
    return;
  }
  try {
    const response = await fetch('/api/backend');
    const info = await response.json();
    if (!response.ok) throw new Error(info.error || 'Backend unavailable');
    $('backend-info').textContent = `llama-cpp-python: ${info.llama_cpp_python} · GPU offload: ${info.gpu_offload}. ` +
      'Install a backend with: ros-topic-finder backend install --device gpu (or cpu)';
  } catch (error) {
    $('backend-info').textContent = error.message;
  }
}

$('engine').addEventListener('change', () => {
  const enabled = $('engine').value === 'llm';
  $('device').disabled = !enabled;
  $('model').disabled = !enabled;
  checkBackend();
});
$('refresh').addEventListener('click', scan);
for (const button of document.querySelectorAll('[data-example]')) {
  button.addEventListener('click', () => {
    $('query').value = button.dataset.example;
    search();
  });
}
scan();
