// 1 типи, на майбутнє
const FIELD_TYPES = {
  uuid: {
    label: "UUID",
    params: []
  },
  name: {
    label: "Ім'я",
    params: []
  },
  normal: {
    label: "Нормальний розподіл",
    params: [
      { key: "mean", label: "Mean", type: "number", default: 0 },
      { key: "std_dev", label: "Std Dev", type: "number", default: 1 }
    ]
  }
};

// 2 ініціалізація + допоміжне
const container = document.getElementById('fieldsContainer');
const addFieldBtn = document.getElementById('addFieldBtn');
const generateBtn = document.getElementById('generateBtn');

// 3 функція генерації списку опцій на основі типу
function getTypeOptionsHtml() {
  return Object.entries(FIELD_TYPES)
    .map(([key, info]) => `<option value="${key}">${info.label}</option>`)
    .join('');
}

// 4 Рендер динамічних інпутів параметрів для обраного типу
function renderDynamicParams(paramsContainer, typeKey) {
  const typeConfig = FIELD_TYPES[typeKey];
  if (!typeConfig || typeConfig.params.length === 0) {
    paramsContainer.innerHTML = '';
    return;
  }

  paramsContainer.innerHTML = typeConfig.params.map(param => `
    <span style="margin-left: 8px;">
      <label>${param.label}: </label>
      <input 
        type="${param.type}" 
        data-key="${param.key}" 
        value="${param.default}" 
        style="width: 70px;"
      >
    </span>
  `).join('');
}

// 5 + рядочок в таблицю
addFieldBtn.addEventListener('click', () => {
  const fieldRow = document.createElement('div');
  fieldRow.className = 'field-row';
  fieldRow.style.margin = "10px 0";

  fieldRow.innerHTML = `
    <input type="text" placeholder="Назва колонки" class="field-name">
    <select class="field-type" style="margin-left: 5px;">
      ${getTypeOptionsHtml()}
    </select>
    <span class="params-container"></span>
    <button type="button" style="margin-left: 10px;" onclick="this.parentElement.remove()">Видалити</button>
  `;

  const typeSelect = fieldRow.querySelector('.field-type');
  const paramsContainer = fieldRow.querySelector('.params-container');

  // 6 Слухач на зміну селектора для показу відповідних інпутів
  typeSelect.addEventListener('change', (e) => {
    renderDynamicParams(paramsContainer, e.target.value);
  });

  // 7 Ініціалізація параметрів для початково обраного значення
  renderDynamicParams(paramsContainer, typeSelect.value);

  container.appendChild(fieldRow);
});

// 8 все до кучі...
generateBtn.addEventListener('click', async () => {
  const payload = {
    table_name: document.getElementById('tableName').value.trim() || 'data',
    rows: parseInt(document.getElementById('rowCount').value, 10) || 10,
    fields: []
  };

  const rows = document.querySelectorAll('.field-row');
  rows.forEach(row => {
    const name = row.querySelector('.field-name').value.trim();
    const type = row.querySelector('.field-type').value;

    if (!name) return;

    const fieldData = { name, type };

    // 9 Автоматично витягуємо всі динамічні параметри, якщо вони є
    row.querySelectorAll('.params-container input').forEach(input => {
      const key = input.dataset.key;
      const val = input.value;
      fieldData[key] = input.type === 'number' ? (parseFloat(val) || 0) : val;
    });

    payload.fields.push(fieldData);
  });

  console.log("Зібраний JSON для відправки:", JSON.stringify(payload, null, 2));

  // 10 ...і POST запит на бекенд
  try {
    const response = await fetch('http://localhost:8000/api/v1/generate/', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json'
      },
      body: JSON.stringify(payload)
    });

    if (response.ok) {
      // 11 + csv файл та автозавантаження його
      const blob = await response.blob();
      const downloadUrl = window.URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = downloadUrl;
      link.download = `${payload.table_name}.csv`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(downloadUrl);
    } else {
      const errorText = await response.text();
      alert(`Помилка сервера (${response.status}): ${errorText}`);
    }
  } catch (err) {
    console.error("Помилка зв'язку з бекендом:", err);
    alert("Не вдалося з'єднатися з сервером. Перевір, чи запущений контейнер на порту 8000.");
  }
});