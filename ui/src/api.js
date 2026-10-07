/**
 * 1. Відправка завдання генерації
 */
export async function createGenerationTask(payload) {
  const response = await fetch('/api/v1/generate/', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload)
  });

  if (!response.ok) {
    const errorText = await response.text();
    throw new Error(`Помилка сервера (${response.status}): ${errorText}`);
  }

  const data = await response.json();
  if (!data.task_id) {
    throw new Error("Сервер не повернув task_id.");
  }
  return data.task_id;
}

/**
 * 2. Полінг статусу кожні 1-2 секунди за ТЗ
 */
export function pollTaskStatus(taskId, { onProgress, onSuccess, onError }) {
  const pollInterval = 1500;

  const poll = async () => {
    try {
      const response = await fetch(`/api/v1/tasks/${taskId}/`);
      if (!response.ok) {
        throw new Error(`Помилка опитування задачі (${response.status})`);
      }

      const task = await response.json();

      if (task.status === "SUCCESS") {
        onSuccess(task.download_url);
      } else if (task.status === "FAILURE") {
        onError(task.error || "Невідома помилка під час обробки завдання");
      } else {
        onProgress(task.status || "processing");
        setTimeout(poll, pollInterval);
      }
    } catch (err) {
      onError(err.message);
    }
  };

  poll();
}

/**
 * 3. Запит до API каталогу шаблонів
 */
export async function fetchCatalog() {
  const res = await fetch('/api/v1/catalog/');
  if (!res.ok) {
    throw new Error(`Не вдалося отримати каталог шаблонів (${res.status})`);
  }
  return await res.json();
}

/**
 * 4. Завантаження конфігурації конкретного шаблону
 */
export async function fetchTemplateConfig(templateId) {
  const res = await fetch(`/api/v1/catalog/${templateId}/`);
  if (!res.ok) {
    throw new Error(`Не вдалося завантажити конфіг шаблону "${templateId}" (${res.status})`);
  }
  return await res.json();
}

/**
 * 5. Ініціація завантаження результату
 */
export function triggerDownload(downloadUrl) {
  const link = document.createElement('a');
  link.href = downloadUrl;
  link.setAttribute('download', '');
  document.body.appendChild(link);
  link.click();
  link.remove();
}
/**
 * 6. Генерація схеми за текстовим промтом через ШІ (AIOperator)
 */
export async function generateConfigFromPrompt(prompt) {
  const response = await fetch('/api/v1/ai/prompt/', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ prompt: prompt.trim() })
  });

  if (!response.ok) {
    const errorData = await response.json().catch(() => ({}));
    throw new Error(errorData.error || `Помилка сервера ШІ (${response.status})`);
  }

  const data = await response.json();
  if (!data.config) {
    throw new Error("Сервер не повернув конфігурацію схеми.");
  }
  return data.config;
}
