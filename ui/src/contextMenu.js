import { showToast } from './toast.js';

/**
 * Модуль контекстного меню для генерації схем за текстовим запитом
 */
export function initContextMenu({ onPromptSubmit, onAddTable, onGenerate }) {
  const menu = document.createElement('div');
  menu.id = 'aiContextMenu';
  menu.className = 'ai-context-menu hidden';
  menu.innerHTML = `
    <div class="context-menu-header">
      <div class="context-menu-title">
        <span>ШІ-генератор конфігурації</span>
      </div>
      <button type="button" class="context-menu-close" title="Закрити (Esc)">&times;</button>
    </div>

    <div class="context-menu-body">
      <div class="prompt-box">
        <label for="contextPromptInput" class="prompt-label">Параметри або опис схеми:</label>
        <textarea 
          id="contextPromptInput" 
          placeholder="Введіть вимоги до датасету (наприклад: 500 клієнтів фінтеху з 5% аномалій у транзакціях)..."
          rows="3"
        ></textarea>
        
        <div class="prompt-chips">
          <button type="button" class="chip-btn" data-prompt="Інтернет-магазин на 500 замовлень з позиціями та товарами">E-commerce (500 rows)</button>
          <button type="button" class="chip-btn" data-prompt="Фінтех транзакції з 5% аномалій та шахрайських операцій">Fintech (5% fraud)</button>
          <button type="button" class="chip-btn" data-prompt="Медична база пацієнтів та візитів на 1000 записів">Healthcare (1000 rows)</button>
          <button type="button" class="chip-btn" data-prompt="SaaS CRM клієнти та підписки без аномалій">SaaS CRM (Clean)</button>
        </div>

        <div class="prompt-actions">
          <button type="button" id="contextSubmitBtn" class="btn btn-primary btn-sm">
            <span class="btn-text">Сформувати схему</span>
            <div class="spinner-sm hidden"></div>
          </button>
        </div>
      </div>

      <div class="context-menu-divider"></div>

      <div class="quick-actions-list">
        <button type="button" class="quick-action-item" id="contextAddTableBtn">
          <span>+ Додати порожню таблицю</span>
        </button>
        <button type="button" class="quick-action-item" id="contextGenerateBtn">
          <span>&gt; Запустити генерацію датасету</span>
        </button>
      </div>
    </div>
  `;

  document.body.appendChild(menu);

  const promptInput = menu.querySelector('#contextPromptInput');
  const submitBtn = menu.querySelector('#contextSubmitBtn');
  const btnText = submitBtn.querySelector('.btn-text');
  const spinner = submitBtn.querySelector('.spinner-sm');
  const closeBtn = menu.querySelector('.context-menu-close');
  const addTableBtn = menu.querySelector('#contextAddTableBtn');
  const generateBtn = menu.querySelector('#contextGenerateBtn');
  const chipButtons = menu.querySelectorAll('.chip-btn');

  let isSubmitting = false;

  function showMenu(x, y) {
    menu.classList.remove('hidden');

    const menuWidth = menu.offsetWidth || 340;
    const menuHeight = menu.offsetHeight || 360;
    const padding = 16;

    let posX = x;
    let posY = y;

    if (posX + menuWidth > window.innerWidth - padding) {
      posX = Math.max(padding, window.innerWidth - menuWidth - padding);
    }
    if (posY + menuHeight > window.innerHeight - padding) {
      posY = Math.max(padding, window.innerHeight - menuHeight - padding);
    }

    menu.style.left = `${posX}px`;
    menu.style.top = `${posY}px`;

    setTimeout(() => {
      promptInput.focus();
    }, 50);
  }

  function hideMenu() {
    if (isSubmitting) return;
    menu.classList.add('hidden');
  }

  chipButtons.forEach((chip) => {
    chip.addEventListener('click', () => {
      promptInput.value = chip.dataset.prompt;
      promptInput.focus();
    });
  });

  async function handleSubmit() {
    const prompt = promptInput.value.trim();
    if (!prompt) {
      showToast('Введіть текст вимог до схеми.', 'warning');
      promptInput.focus();
      return;
    }

    isSubmitting = true;
    submitBtn.disabled = true;
    btnText.textContent = 'Обробка...';
    spinner.classList.remove('hidden');

    try {
      await onPromptSubmit(prompt);
      promptInput.value = '';
      hideMenu();
    } catch (err) {
      showToast(`Помилка: ${err.message}`, 'error');
    } finally {
      isSubmitting = false;
      submitBtn.disabled = false;
      btnText.textContent = 'Сформувати схему';
      spinner.classList.add('hidden');
    }
  }

  submitBtn.addEventListener('click', handleSubmit);

  promptInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey || !e.shiftKey)) {
      e.preventDefault();
      handleSubmit();
    }
  });

  closeBtn.addEventListener('click', hideMenu);

  addTableBtn.addEventListener('click', () => {
    hideMenu();
    if (onAddTable) onAddTable();
  });

  generateBtn.addEventListener('click', () => {
    hideMenu();
    if (onGenerate) onGenerate();
  });

  document.addEventListener('contextmenu', (e) => {
    if (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA' || e.target.tagName === 'SELECT') {
      return;
    }

    e.preventDefault();
    showMenu(e.clientX, e.clientY);
  });

  document.addEventListener('click', (e) => {
    if (!menu.classList.contains('hidden') && !menu.contains(e.target) && !e.target.closest('#openAiMenuBtn')) {
      hideMenu();
    }
  });

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && !menu.classList.contains('hidden')) {
      hideMenu();
    } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
      e.preventDefault();
      if (menu.classList.contains('hidden')) {
        showMenu(Math.max(16, (window.innerWidth - 340) / 2), 100);
      } else {
        hideMenu();
      }
    }
  });

  return {
    open: (x, y) => {
      const defaultX = x !== undefined ? x : Math.max(16, (window.innerWidth - 340) / 2);
      const defaultY = y !== undefined ? y : 100;
      showMenu(defaultX, defaultY);
    },
    close: hideMenu
  };
}
