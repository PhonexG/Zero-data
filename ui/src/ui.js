import { GENERATORS } from './constants.js';
import { state, getActiveTable, deleteTable, addFieldToTable, removeFieldFromTable } from './state.js';
import { showToast } from './toast.js';

export function renderTabs(container, onSelectTab) {
  container.innerHTML = '';
  state.tables.forEach(table => {
    const tabBtn = document.createElement('button');
    tabBtn.className = `tab-btn ${table.id === state.activeTableId ? 'active' : ''}`;
    tabBtn.type = 'button';
    tabBtn.textContent = table.name || 'Таблиця';
    tabBtn.addEventListener('click', () => onSelectTab(table.id));
    container.appendChild(tabBtn);
  });
}

export function renderActiveTable(container, onRefresh) {
  container.innerHTML = '';
  const currentTable = getActiveTable();
  if (!currentTable) return;

  const card = document.createElement('div');
  card.className = 'card table-card';

  card.innerHTML = `
    <div class="table-meta-row">
      <div class="form-group">
        <label>Назва таблиці:</label>
        <input type="text" class="table-name-input" value="${currentTable.name}">
      </div>
      <div class="form-group">
        <label>Кількість рядків:</label>
        <input type="number" class="table-rows-input" value="${currentTable.rows_count}" min="1">
      </div>
      <button type="button" class="btn btn-danger remove-table-btn">Видалити таблицю</button>
    </div>

    <hr class="divider">

    <div class="fields-header">
      <h4>Поля таблиці</h4>
      <button type="button" class="btn btn-secondary add-field-btn">+ Додати колонку</button>
    </div>

    <div class="fields-container" id="fieldsList_${currentTable.id}"></div>
  `;

  card.querySelector('.table-name-input').addEventListener('input', (e) => {
    currentTable.name = e.target.value;
    onRefresh({ tabsOnly: true });
  });

  card.querySelector('.table-rows-input').addEventListener('input', (e) => {
    currentTable.rows_count = parseInt(e.target.value, 10) || 0;
  });

  card.querySelector('.remove-table-btn').addEventListener('click', () => {
  try {
    deleteTable(currentTable.id);
    onRefresh({ tabsOnly: false });
  } catch (err) {
    showToast(err.message, "warning");
  }
  });

  const fieldsContainer = card.querySelector(`#fieldsList_${currentTable.id}`);
  card.querySelector('.add-field-btn').addEventListener('click', () => {
    const newField = addFieldToTable(currentTable.id);
    renderFieldRow(fieldsContainer, currentTable, newField);
  });

  currentTable.fields.forEach(field => {
    renderFieldRow(fieldsContainer, currentTable, field);
  });

  container.appendChild(card);
}

function renderFieldRow(container, currentTable, field) {
  const row = document.createElement('div');
  row.className = 'field-card';

  const generatorOptions = Object.entries(GENERATORS).map(([key, config]) => 
    `<option value="${key}" ${field.generator === key ? 'selected' : ''}>${config.label}</option>`
  ).join('');

  row.innerHTML = `
    <div class="field-main-row">
      <input type="text" placeholder="Назва колонки (field_name)" class="field-name-input" value="${field.name || ''}">
      <select class="field-generator-select">${generatorOptions}</select>
      <label class="checkbox-label pk-wrapper">
        <input type="checkbox" class="field-pk-check" ${field.primary_key ? 'checked' : ''}> PK
      </label>
      <button type="button" class="btn btn-outline toggle-anomalies-btn">⚙ Аномалії</button>
      <button type="button" class="btn btn-danger-link remove-field-btn">✕</button>
    </div>
    <div class="generator-params-box"></div>
    <div class="field-anomalies-box hidden"></div>
  `;

  const nameInput = row.querySelector('.field-name-input');
  const pkCheck = row.querySelector('.field-pk-check');
  const generatorSelect = row.querySelector('.field-generator-select');
  const paramsBox = row.querySelector('.generator-params-box');
  const anomaliesBox = row.querySelector('.field-anomalies-box');
  const toggleAnomaliesBtn = row.querySelector('.toggle-anomalies-btn');

  nameInput.addEventListener('input', (e) => { field.name = e.target.value.trim(); });
  pkCheck.addEventListener('change', (e) => { field.primary_key = e.target.checked; });

  function updateDisplay() {
    field.generator = generatorSelect.value;
    const config = GENERATORS[field.generator];
    field.type = config.inferredType;

    renderGeneratorParams(paramsBox, currentTable, field);
    renderAnomaliesPanel(anomaliesBox, field);

    if (config.hasEdgeCases) {
      toggleAnomaliesBtn.style.display = 'inline-block';
    } else {
      toggleAnomaliesBtn.style.display = 'none';
      anomaliesBox.classList.add('hidden');
      field.edge_cases = null;
    }
  }

  generatorSelect.addEventListener('change', () => {
    field.params = {};
    updateDisplay();
  });

  toggleAnomaliesBtn.addEventListener('click', () => {
    anomaliesBox.classList.toggle('hidden');
  });

  row.querySelector('.remove-field-btn').addEventListener('click', () => {
    removeFieldFromTable(currentTable.id, field.id);
    row.remove();
  });

  container.appendChild(row);
  updateDisplay();
}

function renderGeneratorParams(paramsBox, currentTable, field) {
  const config = GENERATORS[field.generator];
  paramsBox.innerHTML = '';

  if (config.isForeignKey) {
    renderForeignKeyParams(paramsBox, currentTable, field);
    return;
  }function renderGeneratorParams(paramsBox, currentTable, field) {
  const config = GENERATORS[field.generator];
  paramsBox.innerHTML = '';

  if (config.isForeignKey) {
    renderForeignKeyParams(paramsBox, currentTable, field);
    return;
  }

  if (config.isCustomWeighted) {
    renderWeightedParams(paramsBox, field);
    return;
  }function renderGeneratorParams(paramsBox, currentTable, field) {
  const config = GENERATORS[field.generator];
  paramsBox.innerHTML = '';

  if (config.isForeignKey) {
    renderForeignKeyParams(paramsBox, currentTable, field);
    return;
  }

  if (config.isCustomWeighted) {
    renderWeightedParams(paramsBox, field);
    return;
  }

  if (!config.params || config.params.length === 0) {
    paramsBox.style.display = 'none';
    return;
  }

  paramsBox.style.display = 'flex';
  field.params = field.params || {};

  config.params.forEach(paramConfig => {
    // Встановлюємо дефолт тільки якщо він явно заданий і не є порожнім рядком
    if (field.params[paramConfig.key] === undefined && paramConfig.default !== "" && paramConfig.default !== undefined) {
      field.params[paramConfig.key] = paramConfig.default;
    }

    const currentValue = field.params[paramConfig.key] !== undefined ? field.params[paramConfig.key] : '';

    const wrapper = document.createElement('div');
    wrapper.className = 'param-item';
    wrapper.innerHTML = `
      <label>${paramConfig.label}:</label>
      <input type="${paramConfig.type}" value="${currentValue}">
    `;

    wrapper.querySelector('input').addEventListener('input', (e) => {
      const val = e.target.value.trim();

      if (val === '') {
        // Якщо поле очистили — видаляємо ключ, щоб він взагалі не існував
        delete field.params[paramConfig.key];
      } else if (paramConfig.type === 'number') {
        const parsed = parseFloat(val);
        if (!Number.isNaN(parsed)) {
          field.params[paramConfig.key] = parsed;
        } else {
          delete field.params[paramConfig.key];
        }
      } else {
        field.params[paramConfig.key] = val;
      }
    });

    paramsBox.appendChild(wrapper);
  });
}

  if (!config.params || config.params.length === 0) {
    paramsBox.style.display = 'none';
    return;
  }

  paramsBox.style.display = 'flex';
  field.params = field.params || {};

  config.params.forEach(paramConfig => {
    // Встановлюємо дефолт тільки якщо він явно заданий і не є порожнім рядком
    if (field.params[paramConfig.key] === undefined && paramConfig.default !== "" && paramConfig.default !== undefined) {
      field.params[paramConfig.key] = paramConfig.default;
    }

    const currentValue = field.params[paramConfig.key] !== undefined ? field.params[paramConfig.key] : '';

    const wrapper = document.createElement('div');
    wrapper.className = 'param-item';
    wrapper.innerHTML = `
      <label>${paramConfig.label}:</label>
      <input type="${paramConfig.type}" value="${currentValue}">
    `;

    wrapper.querySelector('input').addEventListener('input', (e) => {
      const val = e.target.value.trim();

      if (val === '') {
        // Якщо поле очистили — видаляємо ключ, щоб він взагалі не існував
        delete field.params[paramConfig.key];
      } else if (paramConfig.type === 'number') {
        const parsed = parseFloat(val);
        if (!Number.isNaN(parsed)) {
          field.params[paramConfig.key] = parsed;
        } else {
          delete field.params[paramConfig.key];
        }
      } else {
        field.params[paramConfig.key] = val;
      }
    });

    paramsBox.appendChild(wrapper);
  });
}

  if (config.isCustomWeighted) {
    renderWeightedParams(paramsBox, field);
    return;
  }

  if (!config.params || config.params.length === 0) {
    paramsBox.style.display = 'none';
    return;
  }

  paramsBox.style.display = 'flex';
  field.params = field.params || {};

  config.params.forEach(paramConfig => {
    // Встановлюємо дефолт тільки якщо він явно заданий і не є порожнім рядком
    if (field.params[paramConfig.key] === undefined && paramConfig.default !== "" && paramConfig.default !== undefined) {
      field.params[paramConfig.key] = paramConfig.default;
    }

    const currentValue = field.params[paramConfig.key] !== undefined ? field.params[paramConfig.key] : '';

    const wrapper = document.createElement('div');
    wrapper.className = 'param-item';
    wrapper.innerHTML = `
      <label>${paramConfig.label}:</label>
      <input type="${paramConfig.type}" value="${currentValue}">
    `;

    wrapper.querySelector('input').addEventListener('input', (e) => {
      const val = e.target.value.trim();

      if (val === '') {
        // Якщо поле очистили — видаляємо ключ, щоб він взагалі не існував
        delete field.params[paramConfig.key];
      } else if (paramConfig.type === 'number') {
        const parsed = parseFloat(val);
        if (!Number.isNaN(parsed)) {
          field.params[paramConfig.key] = parsed;
        } else {
          delete field.params[paramConfig.key];
        }
      } else {
        field.params[paramConfig.key] = val;
      }
    });

    paramsBox.appendChild(wrapper);
  });
}

function renderForeignKeyParams(paramsBox, currentTable, field) {
  paramsBox.style.display = 'flex';
  field.params = field.params || {};

  // ВИПРАВЛЕНО: використання state.tables замість неоголошеної tables
  const otherTables = state.tables.filter(t => t.id !== currentTable.id);
  const parentTableName = field.params.parent_table || (otherTables[0] ? otherTables[0].name : "");
  const selectedParentTable = state.tables.find(t => t.name === parentTableName);

  const tableOptions = state.tables.map(t => 
    `<option value="${t.name}" ${t.name === parentTableName ? 'selected' : ''}>${t.name}</option>`
  ).join('');

  let fieldOptions = '<option value="">(Немає колонок)</option>';
  if (selectedParentTable && selectedParentTable.fields.length > 0) {
    fieldOptions = selectedParentTable.fields.map(f => 
      `<option value="${f.name}" ${f.name === field.params.parent_field ? 'selected' : ''}>${f.name}</option>`
    ).join('');
  }

  paramsBox.innerHTML = `
    <div class="param-item">
      <label>Батьківська таблиця:</label>
      <select class="fk-parent-table">${tableOptions}</select>
    </div>
    <div class="param-item">
      <label>Батьківське поле:</label>
      <select class="fk-parent-field">${fieldOptions}</select>
    </div>
    <div class="param-item">
      <label>Розподіл зв'язку:</label>
      <select class="fk-distribution">
        <option value="uniform" ${field.params.distribution === 'uniform' ? 'selected' : ''}>Uniform</option>
        <option value="power_law" ${field.params.distribution === 'power_law' ? 'selected' : ''}>Power Law</option>
      </select>
    </div>
  `;

  const parentTableSelect = paramsBox.querySelector('.fk-parent-table');
  const parentFieldSelect = paramsBox.querySelector('.fk-parent-field');
  const distSelect = paramsBox.querySelector('.fk-distribution');

  field.params.parent_table = parentTableSelect.value;
  field.params.parent_field = parentFieldSelect.value;
  field.params.distribution = distSelect.value;

  parentTableSelect.addEventListener('change', (e) => {
    field.params.parent_table = e.target.value;
    const pTable = state.tables.find(t => t.name === e.target.value);
    if (pTable && pTable.fields.length > 0) {
      parentFieldSelect.innerHTML = pTable.fields.map(f => `<option value="${f.name}">${f.name}</option>`).join('');
      field.params.parent_field = pTable.fields[0].name;
    } else {
      parentFieldSelect.innerHTML = '<option value="">(Немає колонок)</option>';
      field.params.parent_field = "";
    }
  });

  parentFieldSelect.addEventListener('change', (e) => {
    field.params.parent_field = e.target.value;
  });

  distSelect.addEventListener('change', (e) => {
    field.params.distribution = e.target.value;
  });
}

function renderWeightedParams(paramsBox, field) {
  paramsBox.style.display = 'block';
  if (!field.params || Object.keys(field.params).length === 0) {
    field.params = { "Option1": 0.7, "Option2": 0.3 };
  }

  function updateWeightedUI() {
    paramsBox.innerHTML = `
      <div style="margin-bottom: 5px; font-weight: 500;">Варіанти вибору та їхні ваги:</div>
      <div class="weighted-list"></div>
      <button type="button" class="btn btn-outline add-weight-pair-btn" style="margin-top: 5px; padding: 3px 8px; font-size: 12px;">+ Додати варіант</button>
    `;

    const list = paramsBox.querySelector('.weighted-list');

    const syncParams = () => {
      const newParams = {};
      list.querySelectorAll('.param-inline-pair').forEach(pRow => {
        const k = pRow.querySelector('.w-val').value.trim();
        const w = parseFloat(pRow.querySelector('.w-weight').value) || 0;
        if (k) newParams[k] = w;
      });
      field.params = newParams;
    };

    Object.entries(field.params).forEach(([val, weight]) => {
      const row = document.createElement('div');
      row.className = 'param-inline-pair';
      row.innerHTML = `
        <input type="text" placeholder="Значення" class="w-val" value="${val}">
        <input type="number" placeholder="Вага" class="w-weight" step="0.01" value="${weight}">
        <button type="button" class="btn-danger-link remove-pair-btn">✕</button>
      `;

      row.querySelector('.w-val').addEventListener('input', syncParams);
      row.querySelector('.w-weight').addEventListener('input', syncParams);
      row.querySelector('.remove-pair-btn').addEventListener('click', () => {
        row.remove();
        syncParams();
      });

      list.appendChild(row);
    });

    paramsBox.querySelector('.add-weight-pair-btn').addEventListener('click', () => {
      const nextKey = `Option_${Object.keys(field.params).length + 1}`;
      field.params[nextKey] = 0.1;
      updateWeightedUI();
    });
  }

  updateWeightedUI();
}

function renderAnomaliesPanel(anomaliesBox, field) {
  const isEnabled = Boolean(field.edge_cases);
  const edge = field.edge_cases || {
    null_probability: 0.01,
    outlier_probability: 0.02,
    mode: "extremeness", // 'extremeness' або 'bounds'
    extremeness: "mild",
    outlier_side: "both",
    outlier_min: 0,
    outlier_max: 1000
  };

  anomaliesBox.innerHTML = `
    <div class="anomalies-header">
      <label class="checkbox-label">
        <input type="checkbox" class="toggle-anomaly-active" ${isEnabled ? 'checked' : ''}>
        <strong>Увімкнути генерацію аномалій (Edge Cases)</strong>
      </label>
    </div>

    <div class="anomalies-body ${isEnabled ? '' : 'disabled-overlay'}">
      <div class="param-item">
        <label>Null Probability (0.0 - 1.0):</label>
        <input type="number" step="0.01" min="0" max="1" class="anomaly-null" value="${edge.null_probability ?? 0}">
      </div>

      <div class="param-item">
        <label>Outlier Probability (0.0 - 1.0):</label>
        <input type="number" step="0.01" min="0" max="1" class="anomaly-outlier-prob" value="${edge.outlier_probability ?? 0}">
      </div>

      <div class="param-item">
        <label>Тип налаштування екстремальності:</label>
        <select class="anomaly-mode-select">
          <option value="extremeness" ${!edge.outlier_min && !edge.outlier_max ? 'selected' : ''}>Множник (Mild / Extreme)</option>
          <option value="bounds" ${edge.outlier_min !== undefined || edge.outlier_max !== undefined ? 'selected' : ''}>Явні межі (Min / Max)</option>
        </select>
      </div>

      <div class="anomaly-mode-container"></div>
    </div>
  `;

  const toggleCheck = anomaliesBox.querySelector('.toggle-anomaly-active');
  const body = anomaliesBox.querySelector('.anomalies-body');
  const nullInput = anomaliesBox.querySelector('.anomaly-null');
  const outlierProbInput = anomaliesBox.querySelector('.anomaly-outlier-prob');
  const modeSelect = anomaliesBox.querySelector('.anomaly-mode-select');
  const modeContainer = anomaliesBox.querySelector('.anomaly-mode-container');

  function updateModeInputs() {
    if (modeSelect.value === 'extremeness') {
      modeContainer.innerHTML = `
        <div class="param-item">
          <label>Екстремальність:</label>
          <select class="anomaly-extremeness">
            <option value="mild" ${edge.extremeness === 'mild' ? 'selected' : ''}>Mild (3σ)</option>
            <option value="extreme" ${edge.extremeness === 'extreme' ? 'selected' : ''}>Extreme (7-10σ)</option>
          </select>
        </div>
        <div class="param-item">
          <label>Напрям викидів:</label>
          <select class="anomaly-side">
            <option value="both" ${edge.outlier_side === 'both' ? 'selected' : ''}>Обидва (both)</option>
            <option value="positive_only" ${edge.outlier_side === 'positive_only' ? 'selected' : ''}>Тільки позитивні (positive_only)</option>
            <option value="negative_only" ${edge.outlier_side === 'negative_only' ? 'selected' : ''}>Тільки негативні (negative_only)</option>
          </select>
        </div>
      `;
      const sideSelect = modeContainer.querySelector('.anomaly-side');
      const extremenessSelect = modeContainer.querySelector('.anomaly-extremeness');

      const syncExtremeness = () => {
        if (field.edge_cases) {
          field.edge_cases.extremeness = extremenessSelect.value;
          field.edge_cases.outlier_side = sideSelect.value;
          delete field.edge_cases.outlier_min;
          delete field.edge_cases.outlier_max;
        }
      };

      sideSelect.addEventListener('change', syncExtremeness);
      extremenessSelect.addEventListener('change', syncExtremeness);
    } else {
      modeContainer.innerHTML = `
        <div class="param-item">
          <label>Outlier Min:</label>
          <input type="number" class="anomaly-min" value="${edge.outlier_min ?? 0}">
        </div>
        <div class="param-item">
          <label>Outlier Max:</label>
          <input type="number" class="anomaly-max" value="${edge.outlier_max ?? 10000}">
        </div>
      `;
      const minIn = modeContainer.querySelector('.anomaly-min');
      const maxIn = modeContainer.querySelector('.anomaly-max');
      const updateBounds = () => {
        if (field.edge_cases) {
          field.edge_cases.outlier_min = parseFloat(minIn.value) || 0;
          field.edge_cases.outlier_max = parseFloat(maxIn.value) || 0;
          delete field.edge_cases.extremeness;
          delete field.edge_cases.outlier_side;
        }
      };
      minIn.addEventListener('input', updateBounds);
      maxIn.addEventListener('input', updateBounds);
    }
  }

  updateModeInputs();

  toggleCheck.addEventListener('change', (e) => {
    if (e.target.checked) {
      body.classList.remove('disabled-overlay');
      field.edge_cases = {
        null_probability: parseFloat(nullInput.value) || 0,
        outlier_probability: parseFloat(outlierProbInput.value) || 0
      };
      if (modeSelect.value === 'extremeness') {
        field.edge_cases.extremeness = modeContainer.querySelector('.anomaly-extremeness')?.value || 'mild';
        field.edge_cases.outlier_side = modeContainer.querySelector('.anomaly-side')?.value || 'both';
      } else {
        field.edge_cases.outlier_min = parseFloat(modeContainer.querySelector('.anomaly-min')?.value) || 0;
        field.edge_cases.outlier_max = parseFloat(modeContainer.querySelector('.anomaly-max')?.value) || 10000;
      }
    } else {
      body.classList.add('disabled-overlay');
      field.edge_cases = null;
    }
  });

  nullInput.addEventListener('input', () => {
    if (field.edge_cases) field.edge_cases.null_probability = parseFloat(nullInput.value) || 0;
  });

  outlierProbInput.addEventListener('input', () => {
    if (field.edge_cases) field.edge_cases.outlier_probability = parseFloat(outlierProbInput.value) || 0;
  });

  modeSelect.addEventListener('change', () => {
    updateModeInputs();
    if (field.edge_cases) {
      if (modeSelect.value === 'extremeness') {
        field.edge_cases.extremeness = 'mild';
        field.edge_cases.outlier_side = 'both';
        delete field.edge_cases.outlier_min;
        delete field.edge_cases.outlier_max;
      } else {
        field.edge_cases.outlier_min = 0;
        field.edge_cases.outlier_max = 10000;
        delete field.edge_cases.extremeness;
        delete field.edge_cases.outlier_side;
      }
    }
  });
}