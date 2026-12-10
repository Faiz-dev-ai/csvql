'use strict';
const byId = id => document.getElementById(id);
let datasets = [];
let mode = 'natural';
let maxBytes = 0;
let busy = false;
const input = byId('input');
const drafts = {natural: '', manual: ''};

async function request(path, options) {
  const response = await fetch(path, options);
  const body = await response.json();
  if (!response.ok && !body.error) throw Error('The local server could not process this request.');
  return body;
}

function node(tag, text) {
  const element = document.createElement(tag);
  element.textContent = text;
  return element;
}

function schema() {
  const dataset = datasets.find(item => item.dataset_id === byId('dataset').value);
  byId('schema').replaceChildren();
  byId('schema-count').textContent = dataset ? `${dataset.columns.length} columns` : '';
  for (const column of dataset?.columns ?? []) {
    const row = node('li', '');
    row.append(node('span', column.name), node('small', column.inferred_type));
    if (column.samples.length) row.title = 'Sample values: ' + column.samples.join(', ');
    byId('schema').append(row);
  }
  byId('examples').hidden = mode !== 'natural' || dataset?.dataset_id !== 'employees';
  input.placeholder = mode === 'manual' ? `SELECT * FROM ${dataset?.dataset_id ?? 'dataset'} LIMIT 10;` : 'What would you like to know about this dataset?';
}

async function loadDatasets(selected) {
  const data = await request('/datasets');
  if (data.error) throw Error(data.error.message);
  datasets = data.datasets;
  maxBytes = data.max_upload_bytes;
  const select = byId('dataset');
  select.replaceChildren(...datasets.map(item => new Option(item.dataset_id, item.dataset_id)));
  if (selected) select.value = selected;
  byId('upload-hint').textContent = `UTF-8 CSV · up to ${(maxBytes / 1048576).toPrecision(3)} MB`;
  schema();
}
async function health() {
  let model;
  try { model = (await request('/health')).ollama; } catch { model = null; }
  const status = byId('model');
  status.textContent = model?.available ? `Ollama · ${model.model}` : 'Ollama unavailable';
  status.classList.toggle('good', Boolean(model?.available));
}

function setMode(next) {
  if (busy || next === mode) return;
  drafts[mode] = input.value;
  mode = next;
  input.value = drafts[mode];
  input.maxLength = mode === 'manual' ? 16000 : 4000;
  input.classList.toggle('mono', mode === 'manual');
  byId('query-label').textContent = mode === 'manual' ? 'SQL statement' : 'Question';
  for (const name of ['natural', 'manual']) byId(name).setAttribute('aria-pressed', String(mode === name));
  schema();
}

function highlight(sql) {
  const parts = sql.split(/('(?:''|[^'])*'|"(?:""|[^"])*"|\b(?:SELECT|FROM|WHERE|AND|OR|NOT|ORDER|GROUP|BY|LIMIT|ASC|DESC|COUNT|SUM|AVG|MIN|MAX)\b)/gi);
  return parts.map((text, i) => {
    if (i % 2 === 0) return document.createTextNode(text);
    const token = node('span', text);
    token.className = text.startsWith("'") || text.startsWith('"') ? 'literal' : 'keyword';
    return token;
  });
}

function render(result, sqlMode) {
  const badge = byId('validation');
  badge.hidden = !result.validation_status || result.validation_status === 'not_run';
  const passed = result.validation_status === 'passed';
  const intent = result.intent_status;
  const intentFailed = ['mismatch', 'uncertain', 'unavailable'].includes(intent);
  badge.textContent = intentFailed ? 'Intent check stopped query'
    : !passed ? 'Validation failed'
    : result.error ? 'Execution failed'
    : intent === 'match' ? 'SQL and intent checked' : 'SQL validated';
  badge.className = 'pill ' + (passed && !result.error && !intentFailed ? 'good' : 'bad');
  const status = byId('status');
  status.classList.toggle('error', Boolean(result.error));
  if (result.status === 'success') {
    status.textContent = result.overall_count != null
      ? `Overall count: ${result.overall_count} · ${result.row_count} breakdown rows${result.truncated ? ' · breakdown capped' : ''}`
      : result.row_count ? `${result.row_count} rows returned${result.truncated ? ' · capped' : ''}` : 'No matching rows.';
  } else {
    status.textContent = result.error?.message || result.message || 'Query could not be completed.';
  }
  byId('suggestion').hidden = !result.suggestion;
  byId('suggestion').textContent = result.suggestion || '';
  byId('sql-box').hidden = !result.sql;
  byId('sql-title').textContent = sqlMode ? 'Submitted SQL' : result.overall_sql ? 'Generated SQL · two separate queries' : 'Generated SQL';
  byId('sql').replaceChildren(...highlight(result.overall_sql ? `${result.sql.replace(/;\s*$/, '')};\n\n${result.overall_sql};` : result.sql || ''));
  const table = byId('table');
  table.replaceChildren();
  byId('table-wrap').hidden = !result.columns?.length || result.status !== 'success';
  if (!byId('table-wrap').hidden) {
    const heading = table.createTHead().insertRow();
    for (const name of result.columns) {
      const th = node('th', name);
      th.scope = 'col';
      heading.append(th);
    }
    const tbody = table.createTBody();
    for (const record of result.rows) {
      const row = tbody.insertRow();
      for (const name of result.columns) row.append(node('td', record[name] ?? 'NULL'));
    }
  }
  const metrics = byId('metrics');
  metrics.replaceChildren();
  metrics.hidden = !result.timings;
  for (const [key, label] of Object.entries({
    translation_ms: 'Translation', validation_ms: 'Validation', intent_ms: 'Intent check', execution_ms: 'Execution',
    serialization_ms: 'Serialization', total_ms: 'Total'
  })) {
    if (result.timings?.[key] == null || ((key === 'translation_ms' || key === 'intent_ms') && sqlMode)) continue;
    const group = node('div', '');
    group.append(node('dt', label), node('dd', `${result.timings[key].toFixed(2)} ms`));
    metrics.append(group);
  }
}

byId('query').addEventListener('submit', async event => {
  event.preventDefault();
  if (busy) return;
  const dataset_id = byId('dataset').value;
  const query = input.value.trim();
  if (!dataset_id || !query) return;
  const sqlMode = mode === 'manual';
  busy = true;
  byId('execute').disabled = true;
  byId('dataset').disabled = true;
  byId('results').setAttribute('aria-busy', 'true');
  render({message: 'Running query…'}, sqlMode);
  try {
    const result = await request(sqlMode ? '/query' : '/ask', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({dataset_id, [sqlMode ? 'sql' : 'question']: query})
    });
    render(result, sqlMode);
  } catch (error) {
    render({error: {message: error.message}}, sqlMode);
  } finally {
    busy = false;
    byId('execute').disabled = false;
    byId('dataset').disabled = false;
    byId('results').setAttribute('aria-busy', 'false');
  }
});

byId('dataset').addEventListener('change', schema);
byId('natural').addEventListener('click', () => setMode('natural'));
byId('manual').addEventListener('click', () => setMode('manual'));
for (const example of document.querySelectorAll('.example')) {
  example.addEventListener('click', () => { input.value = example.dataset.question; input.focus(); });
}
byId('copy').addEventListener('click', async () => {
  try {
    await navigator.clipboard.writeText(byId('sql').textContent);
    byId('copy').textContent = 'Copied';
  } catch {
    byId('copy').textContent = 'Select and copy';
  }
  setTimeout(() => { byId('copy').textContent = 'Copy'; }, 1600);
});
byId('upload').addEventListener('click', () => byId('file').click());
byId('file').addEventListener('change', async () => {
  const chooser = byId('file');
  const file = chooser.files[0];
  chooser.value = '';
  if (!file) return;
  const hint = byId('upload-hint');
  if (file.size > maxBytes && maxBytes) {
    hint.textContent = `CSV exceeds ${maxBytes} bytes.`;
    return;
  }
  byId('upload').disabled = true;
  hint.textContent = 'Checking CSV…';
  try {
    const result = await request('/datasets/upload', {
      method: 'POST', headers: {'Content-Type': 'text/csv', 'X-Filename': encodeURIComponent(file.name)}, body: file
    });
    if (result.error) throw Error(result.error.message);
    await loadDatasets(result.dataset_id);
    hint.textContent = 'CSV uploaded.';
  } catch (error) {
    hint.textContent = error.message;
  } finally {
    byId('upload').disabled = false;
  }
});
loadDatasets().catch(error => { byId('upload-hint').textContent = error.message; });
health();
setInterval(health, 30000);
