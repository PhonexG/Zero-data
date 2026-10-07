import { state, addTable, addFieldToTable, loadSchemaFromTemplate, validateStateBeforeGeneration, exportPayload } from './state.js';
import { renderTabs, renderActiveTable } from './ui.js';
import { createGenerationTask, pollTaskStatus, fetchCatalog, fetchTemplateConfig, triggerDownload, generateConfigFromPrompt } from './api.js';
import { initContextMenu } from './contextMenu.js';
import { showToast } from './toast.js';

// DOM-елементи
const tabsHeader = document.getElementById('tabsHeader');
const tablesContainer = document.getElementById('tablesContainer');
const addTableBtn = document.getElementById('addTableBtn');
const generateBtn = document.getElementById('generateBtn');
const loadTemplateBtn = document.getElementById('loadTemplateBtn');
const catalogSelect = document.getElementById('catalogSelect');
const exportFormatSelect = document.getElementById('exportFormat');
const databaseTypeSelect = document.getElementById('databaseType');
const statusContainer = document.getElementById('statusContainer');
const statusText = document.getElementById('statusText');

function refreshUI(options = {}) {
  renderTabs(tabsHeader, (tableId) => {
    state.activeTableId = tableId;
    refreshUI();
  });
  if (!options.tabsOnly) {
    renderActiveTable(tablesContainer, refreshUI);
  }
}

function setBusy(isBusy, message = "") {
  generateBtn.disabled = isBusy;
  statusContainer.classList.toggle('hidden', !isBusy);
  statusText.textContent = message;
}

/**
 * Завантаження каталогу пресетів з бекенду (Task 4)
 */
async function loadCatalogList() {
  try {
    const catalog = await fetchCatalog();
    catalogSelect.innerHTML = '<option value="">Оберіть готовий шаблон...</option>';
    
    // Підтримуємо як масив рядків ['ecommerce', ...], так і масив об'єктів [{ id, name }, ...]
    if (Array.isArray(catalog)) {
      catalog.forEach(item => {
        const value = typeof item === 'object' ? item.id : item;
        const title = typeof item === 'object' ? (item.name || item.id) : item;
        catalogSelect.innerHTML += `<option value="${value}">${title}</option>`;
      });
    } else if (typeof catalog === 'object') {
      Object.keys(catalog).forEach(key => {
        catalogSelect.innerHTML += `<option value="${key}">${key}</option>`;
      });
    }
  } catch (err) {
    catalogSelect.innerHTML = '<option value="">Помилка завантаження каталогу</option>';
    showToast(`Не вдалося завантажити каталог: ${err.message}`, "error");
  }
}

/**
 * Завантаження вибраного шаблону
 */
loadTemplateBtn.addEventListener('click', async () => {
  const selectedTemplate = catalogSelect.value;
  if (!selectedTemplate) {
    showToast("Будь ласка, оберіть шаблон зі списку!", "warning");
    return;
  }

  setBusy(true, "Завантаження конфігурації шаблону...");

  try {
    const templateConfig = await fetchTemplateConfig(selectedTemplate);
    loadSchemaFromTemplate(templateConfig);
    exportFormatSelect.value = state.exportFormat;
    databaseTypeSelect.value = state.databaseType;
    refreshUI();
    showToast(`Шаблон "${selectedTemplate}" успішно завантажено!`, "success");
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    setBusy(false);
  }
});

/**
 * Запуск генерації
 */
generateBtn.addEventListener('click', async () => {
  const validationError = validateStateBeforeGeneration();
  if (validationError) {
    showToast(validationError, "warning");
    return;
  }

  const payload = exportPayload();
  setBusy(true, "Створення завдання генерації на сервері...");

  try {
    const taskId = await createGenerationTask(payload);
    setBusy(true, `Завдання прийнято (${taskId}). Очікування черги...`);

    pollTaskStatus(taskId, {
      onProgress: (status) => {
        setBusy(true, `Генерація даних... [${status}]`);
      },
      onSuccess: (downloadUrl) => {
        setBusy(true, "Файл готовий! Завантаження...");
        triggerDownload(downloadUrl);
        setTimeout(() => setBusy(false), 2000);
      },
      onError: (errMsg) => {
        setBusy(false);
        showToast(`Помилка генерації: ${errMsg}`, "error");
      }
    });
  } catch (err) {
    setBusy(false);
    showToast(err.message, "error");
  }
});

// Кнопка нової таблиці
addTableBtn.addEventListener('click', () => {
  addTable();
  refreshUI();
});

exportFormatSelect.addEventListener('change', (e) => { state.exportFormat = e.target.value; });
databaseTypeSelect.addEventListener('change', (e) => { state.databaseType = e.target.value; });

/**
 * Ініціалізація сторінки
 */
function init() {
  loadCatalogList();

  // Ініціалізація контекстного меню ШІ
  const contextMenu = initContextMenu({
    onPromptSubmit: async (prompt) => {
      setBusy(true, "ШІ формує конфігурацію схеми...");
      try {
        const config = await generateConfigFromPrompt(prompt);
        loadSchemaFromTemplate(config);
        exportFormatSelect.value = state.exportFormat;
        databaseTypeSelect.value = state.databaseType;
        refreshUI();
        showToast("Конфігурацію схеми успішно сформовано.", "success");
      } finally {
        setBusy(false);
      }
    },
    onAddTable: () => {
      addTable();
      refreshUI();
      showToast("Додано нову таблицю.", "info");
    },
    onGenerate: () => {
      generateBtn.click();
    }
  });

  const openAiMenuBtn = document.getElementById('openAiMenuBtn');
  if (openAiMenuBtn) {
    openAiMenuBtn.addEventListener('click', (e) => {
      e.stopPropagation();
      const rect = openAiMenuBtn.getBoundingClientRect();
      contextMenu.open(Math.min(rect.left, window.innerWidth - 360), rect.bottom + 8);
    });
  }

  // Чистий старт з 1 порожньої таблиці
  const initialTable = addTable("table_1", 100);
  addFieldToTable(initialTable.id, {
    name: "id",
    generator: "unique_id",
    primary_key: true
  });
  refreshUI();
}

document.addEventListener('DOMContentLoaded', init);