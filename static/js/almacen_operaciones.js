(() => {
  const currency = new Intl.NumberFormat('es-CO', {
    style: 'currency',
    currency: 'COP',
    maximumFractionDigits: 0,
  });
  const quantityFormat = new Intl.NumberFormat('es-CO', {
    maximumFractionDigits: 3,
  });

  document.querySelectorAll('[data-warehouse-lines]').forEach((form) => {
    const list = form.querySelector('[data-line-list]');
    const template = form.querySelector('template[data-line-template]');
    const addButton = form.querySelector('[data-add-line]');
    const total = form.querySelector('[data-grand-total]');
    if (!list || !template || !addButton) return;

    let catalog = [];
    if (form.dataset.transferCatalogId) {
      const catalogElement = document.getElementById(form.dataset.transferCatalogId);
      if (catalogElement) {
        try {
          catalog = JSON.parse(catalogElement.textContent);
        } catch (error) {
          console.error('No se pudo leer el catálogo de productos para transferencia.', error);
        }
      }
    }

    const updateReceiptTotals = () => {
      let sum = 0;
      list.querySelectorAll('[data-line-item]').forEach((row) => {
        const quantity = Number(row.querySelector('[name="cantidad"]')?.value || 0);
        const cost = Number(row.querySelector('[name="costo_unitario"]')?.value || 0);
        const subtotal = quantity * cost;
        const output = row.querySelector('[data-line-subtotal]');
        if (output) output.textContent = currency.format(subtotal);
        sum += subtotal;
      });
      if (total) total.textContent = currency.format(sum);
    };

    const updateTransferAvailability = () => {
      if (form.dataset.warehouseLines !== 'transfer') return;
      const originId = form.querySelector('[name="bodega_origen"]')?.value || '';
      list.querySelectorAll('[data-line-item]').forEach((row) => {
        const productId = row.querySelector('[name="producto"]')?.value || '';
        const output = row.querySelector('[data-available-stock]');
        const quantity = row.querySelector('[name="cantidad"]');
        const product = catalog.find((item) => String(item.id) === productId);
        const available = product && originId
          ? Number(product.stock[originId] || 0)
          : null;
        if (output) {
          output.textContent = available === null
            ? 'Selecciona origen y producto'
            : `${quantityFormat.format(available)} ${product.unidad}`;
          output.classList.toggle(
            'warehouse-stock-low',
            available !== null && quantity && Number(quantity.value || 0) > available,
          );
        }
        if (quantity) {
          quantity.max = available === null ? '' : String(Math.max(available, 0));
          quantity.setCustomValidity(
            available !== null && Number(quantity.value || 0) > available
              ? 'La cantidad supera el stock disponible en el origen.'
              : '',
          );
        }
      });
    };

    const addLine = () => {
      const fragment = template.content.cloneNode(true);
      const row = fragment.querySelector('[data-line-item]');
      if (!row) return;
      row.querySelector('[data-remove-line]')?.addEventListener('click', () => {
        row.remove();
        if (!list.querySelector('[data-line-item]')) addLine();
        updateReceiptTotals();
        updateTransferAvailability();
      });
      row.addEventListener('input', () => {
        updateReceiptTotals();
        updateTransferAvailability();
      });
      row.addEventListener('change', updateTransferAvailability);
      list.appendChild(fragment);
      updateReceiptTotals();
      updateTransferAvailability();
    };

    addButton.addEventListener('click', addLine);
    form.querySelector('[name="bodega_origen"]')?.addEventListener(
      'change',
      updateTransferAvailability,
    );
    addLine();
  });

  document.querySelectorAll('[data-physical-count]').forEach((form) => {
    const inputs = Array.from(form.querySelectorAll('[data-count-input]'));
    const applyButton = form.querySelector('[name="accion"][value="aplicar"]');
    const updateApplyState = () => {
      if (!applyButton) return;
      applyButton.disabled = !inputs.length || inputs.some(
        (input) => !input.value.trim() || !input.checkValidity(),
      );
    };
    inputs.forEach((input) => {
      const updateDifference = () => {
        const row = input.closest('tr');
        const differenceOutput = row?.querySelector('[data-count-difference]');
        const impactOutput = row?.querySelector('[data-count-impact]');
        const physicalText = input.value.trim();
        if (!physicalText) {
          if (differenceOutput) differenceOutput.textContent = '—';
          if (impactOutput) impactOutput.textContent = '—';
          updateApplyState();
          return;
        }
        const physical = Number(physicalText);
        const difference = physical - Number(input.dataset.system || 0);
        const impact = difference * Number(input.dataset.cost || 0);
        if (differenceOutput) {
          differenceOutput.textContent = quantityFormat.format(difference);
          differenceOutput.classList.toggle('is-positive', difference > 0);
          differenceOutput.classList.toggle('is-negative', difference < 0);
        }
        if (impactOutput) impactOutput.textContent = currency.format(impact);
        updateApplyState();
      };
      input.addEventListener('input', updateDifference);
      updateDifference();
    });
    updateApplyState();
  });
})();
