document.addEventListener('DOMContentLoaded', function () {
    const root = document.querySelector('[data-ot-admin]');
    const finance = document.querySelector('.admin-ot-financials');
    const billingForm = document.getElementById('admin-ot-billing-form');
    const serviceForm = document.getElementById('admin-service-form');
    const serviceRows = document.querySelector('[data-services-body]');
    const materialForm = document.querySelector('[data-admin-material-form]');
    if (!root || !finance || !billingForm || !serviceForm || !serviceRows || !materialForm) return;

    const totalMaterialsEl = document.getElementById('admin-material-total');
    const materialCostEl = document.getElementById('admin-material-cost');
    const laborEl = document.getElementById('admin-labor-total');
    const invoiceEl = document.getElementById('admin-invoice-total');
    const profitEl = document.getElementById('admin-profit-total');
    const marginEl = document.getElementById('admin-margin-total');
    const profitCard = document.getElementById('admin-profit-card');
    const marginCard = document.getElementById('admin-margin-card');
    const prefacturaTotalEl = document.getElementById('admin-prefactura-total');
    const draftStatus = document.querySelector('[data-finance-draft-status]');
    const saveMessage = document.getElementById('admin-ot-save-message');
    const serviceMessage = serviceForm.querySelector('[data-service-message]');
    const csrf = billingForm.querySelector('[name=csrfmiddlewaretoken]').value;

    const materialSearch = document.getElementById('admin-material-search');
    const materialId = document.getElementById('admin-material-id');
    const materialCategory = document.getElementById('filtro-categoria-material');
    const materialDatalist = document.getElementById('admin-materials-datalist');
    const materialOptions = Array.from(materialDatalist.querySelectorAll('option'));
    const materialCostInput = materialForm.querySelector('[name=costo_real]');
    const materialQuantityInput = materialForm.querySelector('[name=cantidad]');
    const productSelect = materialForm.querySelector('[name=producto_almacen]');
    const applyMargin = document.getElementById('aplicar-margen');
    const draftSalePrice = materialForm.querySelector('[data-draft-sale-price]');
    const draftMaterialSubtotal = materialForm.querySelector('[data-draft-material-subtotal]');
    const serviceName = document.getElementById('admin-service-name');
    const serviceQuantity = document.getElementById('admin-service-quantity');
    const servicePrice = document.getElementById('admin-service-price');
    const serviceSubtotalEl = serviceForm.querySelector('[data-service-subtotal]');
    const serviceDatalist = document.getElementById('servicios-datalist');
    const serviceOptions = Array.from(serviceDatalist.querySelectorAll('option'));
    const categoryNames = {
        R: 'repuestos',
        M: 'maquinaria',
        F: 'frio',
        L: 'locativos',
    };
    const priceMarkupCategories = new Set(['repuestos', 'maquinaria', 'frio', 'locativos']);
    const productCostsElement = document.getElementById('costos-promedio-productos');
    const productCosts = productCostsElement
        ? JSON.parse(productCostsElement.textContent)
        : {};

    const totalMaterialsInitial = parseLocalizedNumber(finance.dataset.totalMateriales);
    const materialCostInitial = parseLocalizedNumber(finance.dataset.costoMateriales);
    const invoiceInitial = parseLocalizedNumber(finance.dataset.ingresoTotal);
    const laborInitial = parseLocalizedNumber(finance.dataset.manoObra);
    const payrollInitial = finance.dataset.costoNomina !== ''
        ? parseLocalizedNumber(finance.dataset.costoNomina)
        : null;
    if (!Number.isFinite(totalMaterialsInitial) ||
        !Number.isFinite(materialCostInitial) ||
        !Number.isFinite(invoiceInitial) ||
        !Number.isFinite(laborInitial) ||
        (payrollInitial !== null && !Number.isFinite(payrollInitial))) {
        throw new Error('El resumen financiero contiene valores numéricos inválidos.');
    }

    function parseLocalizedNumber(value) {
        const cleaned = String(value == null ? '' : value)
            .trim()
            .replace(/[^\d,.-]/g, '');
        if (!cleaned) return NaN;
        const normalized = cleaned.includes(',')
            ? cleaned.replace(/\./g, '').replace(',', '.')
            : cleaned;
        const parsed = Number(normalized);
        return Number.isFinite(parsed) ? parsed : NaN;
    }

    function formatNumber(value, currency) {
        if (!Number.isFinite(value)) return '—';
        const formatted = value.toLocaleString('es-CO', {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2,
        });
        return currency ? '$ ' + formatted : formatted;
    }

    function formatNumberInput(input, currency) {
        input.type = 'text';
        input.inputMode = 'decimal';
        const unformat = function () {
            const parsed = parseLocalizedNumber(input.value);
            if (Number.isFinite(parsed)) input.value = String(parsed);
        };
        input.addEventListener('focus', unformat);
        input.addEventListener('blur', function () {
            const parsed = parseLocalizedNumber(input.value);
            if (Number.isFinite(parsed)) input.value = formatNumber(parsed, currency);
            updatePreview();
        });
        const parentForm = input.closest('form');
        if (parentForm) parentForm.addEventListener('submit', unformat);
        if (input.value.trim()) {
            const parsed = parseLocalizedNumber(input.value);
            if (Number.isFinite(parsed)) input.value = formatNumber(parsed, currency);
        }
    }

    function normalizeSearchText(text) {
        return text.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLocaleLowerCase();
    }

    function updateDatalist(datalist, options, query) {
        const normalizedQuery = normalizeSearchText(query.trim());
        const matches = options.filter(option =>
            normalizeSearchText(option.value).includes(normalizedQuery)
        );
        datalist.replaceChildren(...matches.map(option => option.cloneNode(true)));
    }

    function updateMaterialDatalist() {
        const category = categoryNames[materialCategory.value];
        const categoryOptions = materialOptions.filter(
            option => option.dataset.categoria === category
        );
        updateDatalist(materialDatalist, categoryOptions, materialSearch.value);
        const match = categoryOptions.find(option =>
            normalizeSearchText(option.value.trim()) === normalizeSearchText(materialSearch.value.trim())
        );
        materialId.value = match ? match.dataset.materialId : '';
        if (!productSelect.value) {
            materialCostInput.value = match
                ? formatNumber(parseLocalizedNumber(match.dataset.costoBase), true)
                : '';
        }
        updatePreview();
    }

    function updateProductCost() {
        const productId = productSelect.value;
        materialCostInput.readOnly = Boolean(productId);
        materialCostInput.setAttribute('aria-readonly', productId ? 'true' : 'false');
        if (productId) {
            const averageCost = parseLocalizedNumber(productCosts[productId]);
            materialCostInput.value = Number.isFinite(averageCost)
                ? formatNumber(averageCost, true)
                : '';
        } else {
            updateMaterialDatalist();
            return;
        }
        updatePreview();
    }

    function materialDraft() {
        const name = materialSearch.value.trim();
        const productId = productSelect.value;
        const quantity = parseLocalizedNumber(materialQuantityInput.value);
        const cost = parseLocalizedNumber(materialCostInput.value);
        if (!name || (productId && !materialId.value) ||
            !Number.isFinite(quantity) || quantity <= 0 ||
            !Number.isFinite(cost) || cost < 0) {
            return null;
        }
        const category = categoryNames[materialCategory.value];
        if (!category) return null;
        const salePrice = applyMargin.checked && priceMarkupCategories.has(category)
            ? cost / 0.7
            : cost;
        return {
            quantity: quantity,
            cost: cost,
            salePrice: salePrice,
            saleSubtotal: quantity * salePrice,
            costSubtotal: quantity * cost,
        };
    }

    function serviceDraftTotal() {
        const quantity = parseLocalizedNumber(serviceQuantity.value);
        const price = parseLocalizedNumber(servicePrice.value);
        if (!Number.isFinite(quantity) || quantity <= 0 ||
            !Number.isFinite(price) || price <= 0) {
            return null;
        }
        return quantity * price;
    }

    function updateServiceSubtotal() {
        const subtotal = serviceDraftTotal();
        serviceSubtotalEl.textContent = subtotal === null
            ? ''
            : 'Subtotal del servicio: ' + formatNumber(subtotal, true);
    }

    function rowTotals() {
        let sales = 0;
        let costs = 0;
        document.querySelectorAll('.admin-ot-material-form').forEach(function (form) {
            const quantity = parseLocalizedNumber(form.querySelector('[name=cantidad]').value);
            const cost = parseLocalizedNumber(form.querySelector('[name=costo_real]').value);
            const sale = parseLocalizedNumber(form.querySelector('[name=precio_venta_aplicado]').value);
            const rowSubtotal = Number.isFinite(quantity) && Number.isFinite(sale)
                ? quantity * sale
                : 0;
            const rowCost = Number.isFinite(quantity) && Number.isFinite(cost)
                ? quantity * cost
                : 0;
            sales += rowSubtotal;
            costs += rowCost;
            const subtotalEl = form.querySelector('[data-material-subtotal]');
            if (subtotalEl) subtotalEl.textContent = formatNumber(rowSubtotal, true);
        });
        return {sales: sales, costs: costs};
    }

    function updateKpiState(profit, margin) {
        [profitCard, marginCard].forEach(card => {
            card.classList.remove('is-positive', 'is-warning', 'is-negative');
        });
        if (!Number.isFinite(profit)) return;
        if (profit > 0 && Number.isFinite(margin) && margin >= 20) {
            profitCard.classList.add('is-positive');
            marginCard.classList.add('is-positive');
        } else if (profit >= 0 && (!Number.isFinite(margin) || margin < 20)) {
            profitCard.classList.add('is-warning');
            marginCard.classList.add('is-warning');
        } else {
            profitCard.classList.add('is-negative');
            marginCard.classList.add('is-negative');
        }
    }

    function updatePreview() {
        const totals = rowTotals();
        const draftMaterial = materialDraft();
        const draftService = serviceDraftTotal();
        const materialSales = totals.sales + (draftMaterial ? draftMaterial.saleSubtotal : 0);
        const materialCosts = totals.costs + (draftMaterial ? draftMaterial.costSubtotal : 0);
        const savedLabor = parseLocalizedNumber(finance.dataset.manoObra);
        if (!Number.isFinite(savedLabor)) {
            throw new Error('El valor guardado de mano de obra no es válido.');
        }
        const labor = savedLabor + (draftService === null ? 0 : draftService);
        const invoice = materialSales + labor;
        const payrollRaw = finance.dataset.costoNomina;
        const payroll = payrollRaw !== ''
            ? parseLocalizedNumber(payrollRaw)
            : NaN;
        if (payrollRaw !== '' && !Number.isFinite(payroll)) {
            throw new Error('El costo de nómina contiene un valor inválido.');
        }

        totalMaterialsEl.textContent = formatNumber(materialSales, true);
        materialCostEl.textContent = formatNumber(materialCosts, true);
        laborEl.textContent = formatNumber(labor, true);
        invoiceEl.textContent = formatNumber(invoice, true);
        prefacturaTotalEl.textContent = formatNumber(invoice, true);
        finance.dataset.totalMateriales = String(materialSales);
        finance.dataset.costoMateriales = String(materialCosts);
        finance.dataset.ingresoTotal = String(invoice);

        if (draftMaterial) {
            draftSalePrice.textContent = formatNumber(draftMaterial.salePrice, true);
            draftMaterialSubtotal.textContent = formatNumber(draftMaterial.saleSubtotal, true);
        } else {
            draftSalePrice.textContent = '—';
            draftMaterialSubtotal.textContent = '—';
        }

        if (Number.isFinite(payroll)) {
            const profit = invoice - materialCosts - payroll;
            const margin = invoice !== 0 ? profit * 100 / invoice : NaN;
            const displayedMargin = Number.isFinite(margin)
                ? Math.round((margin + Number.EPSILON) * 100) / 100
                : NaN;
            profitEl.textContent = formatNumber(profit, true);
            marginEl.textContent = Number.isFinite(displayedMargin)
                ? displayedMargin.toFixed(2) + '%'
                : '—';
            updateKpiState(profit, displayedMargin);
        } else {
            profitEl.textContent = 'No calculable';
            marginEl.textContent = '—';
            updateKpiState(NaN, NaN);
        }

        const serviceQuantityValue = parseLocalizedNumber(serviceQuantity.value);
        const hasServiceInput = Boolean(
            serviceName.value.trim() ||
            servicePrice.value.trim() ||
            (Number.isFinite(serviceQuantityValue) && serviceQuantityValue !== 1)
        );
        const hasMaterialInput = Boolean(
            materialSearch.value.trim() ||
            productSelect.value ||
            materialQuantityInput.value.trim() ||
            materialCostInput.value.trim()
        );
        const hasDraft = Boolean(
            draftMaterial ||
            draftService !== null ||
            hasMaterialInput ||
            hasServiceInput
        );
        updateServiceSubtotal();
        draftStatus.textContent = hasDraft
            ? 'Incluye borrador sin guardar'
            : 'Totales guardados';
        draftStatus.classList.toggle('is-draft', hasDraft);
    }

    function appendServiceRow(service) {
        const emptyRow = serviceRows.querySelector('[data-service-empty]');
        if (emptyRow) emptyRow.remove();

        const row = document.createElement('tr');
        row.dataset.servicioRow = service.id;
        [
            ['Servicio', service.nombre],
            ['Cantidad', formatNumber(parseLocalizedNumber(service.cantidad), false)],
            ['Precio unitario', formatNumber(parseLocalizedNumber(service.precio_unitario), true)],
            ['Total', formatNumber(parseLocalizedNumber(service.total), true)],
        ].forEach(function (item) {
            const cell = document.createElement('td');
            cell.dataset.label = item[0];
            cell.textContent = item[1];
            row.appendChild(cell);
        });

        const actions = document.createElement('td');
        actions.dataset.label = 'Acciones';
        actions.className = 'tv-cell-actions';
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'admin-ot-btn admin-ot-btn-danger btn-eliminar-servicio';
        button.dataset.deleteUrl = service.delete_url;
        button.setAttribute('aria-label', 'Eliminar servicio ' + service.nombre);
        button.title = 'Eliminar servicio';
        button.textContent = 'Eliminar';
        actions.appendChild(button);
        row.appendChild(actions);
        serviceRows.appendChild(row);
    }

    async function deleteService(button) {
        if (!window.confirm('¿Eliminar este servicio de la OT?')) return;
        button.disabled = true;
        saveMessage.classList.remove('error');
        saveMessage.textContent = 'Eliminando servicio…';
        try {
            const response = await fetch(button.dataset.deleteUrl, {
                method: 'POST',
                headers: {
                    'X-CSRFToken': csrf,
                    'X-Requested-With': 'XMLHttpRequest',
                },
                credentials: 'same-origin',
            });
            const data = await response.json();
            if (!response.ok || !data.ok) {
                throw new Error(data.error || 'No se pudo eliminar el servicio.');
            }
            button.closest('tr').remove();
            if (!serviceRows.querySelector('[data-servicio-row]')) {
                const emptyRow = document.createElement('tr');
                emptyRow.dataset.serviceEmpty = '';
                const emptyCell = document.createElement('td');
                emptyCell.colSpan = 5;
                emptyCell.dataset.label = '';
                emptyCell.className = 'admin-ot-muted';
                emptyCell.textContent = 'No hay servicios facturados en esta OT.';
                emptyRow.appendChild(emptyCell);
                serviceRows.appendChild(emptyRow);
            }
            finance.dataset.manoObra = data.mano_obra;
            finance.dataset.ingresoTotal = data.total_facturado;
            updatePreview();
            saveMessage.textContent = 'Se eliminó el servicio y se actualizó la facturación.';
        } catch (error) {
            saveMessage.classList.add('error');
            saveMessage.textContent = error.message;
            button.disabled = false;
        }
    }

    [
        ...document.querySelectorAll(
            '.admin-ot-material-form [name=cantidad], .admin-ot-add-material [name=cantidad], ' +
            '.admin-service-form [name=cantidad]'
        ),
    ].forEach(input => formatNumberInput(input, false));
    [
        ...document.querySelectorAll(
            '.admin-ot-material-form [name=costo_real], .admin-ot-material-form [name=precio_venta_aplicado], ' +
            '.admin-ot-add-material [name=costo_real], .admin-service-form [name=precio_unitario]'
        ),
    ].forEach(input => formatNumberInput(input, true));

    materialSearch.addEventListener('input', updateMaterialDatalist);
    materialCategory.addEventListener('change', updateMaterialDatalist);
    productSelect.addEventListener('change', updateProductCost);
    materialForm.addEventListener('input', updatePreview);
    applyMargin.addEventListener('change', updatePreview);
    document.querySelectorAll('.admin-ot-material-form input').forEach(input => {
        input.addEventListener('input', updatePreview);
    });

    serviceName.addEventListener('input', function () {
        updateDatalist(serviceDatalist, serviceOptions, serviceName.value);
        const match = serviceOptions.find(option =>
            normalizeSearchText(option.value.trim()) === normalizeSearchText(serviceName.value.trim())
        );
        servicePrice.value = match
            ? formatNumber(parseLocalizedNumber(match.dataset.precio), true)
            : '';
        updatePreview();
    });
    [serviceQuantity, servicePrice].forEach(input => {
        input.addEventListener('input', updatePreview);
    });

    serviceRows.addEventListener('click', function (event) {
        const button = event.target.closest('.btn-eliminar-servicio');
        if (button) deleteService(button);
    });

    serviceForm.addEventListener('submit', async function (event) {
        event.preventDefault();
        const submitButton = serviceForm.querySelector('[type=submit]');
        submitButton.disabled = true;
        serviceMessage.classList.remove('error');
        serviceMessage.textContent = 'Agregando servicio…';
        try {
            const response = await fetch(serviceForm.action, {
                method: 'POST',
                headers: {
                    'X-CSRFToken': csrf,
                    'X-Requested-With': 'XMLHttpRequest',
                },
                body: new FormData(serviceForm),
                credentials: 'same-origin',
            });
            const data = await response.json();
            if (!response.ok || !data.ok) {
                throw new Error(data.error || 'No se pudo agregar el servicio.');
            }
            appendServiceRow(data);
            finance.dataset.manoObra = data.mano_obra;
            finance.dataset.totalMateriales = data.total_materiales;
            finance.dataset.costoMateriales = data.costo_materiales;
            finance.dataset.ingresoTotal = data.total_facturado;
            if (data.costo_nomina !== null) finance.dataset.costoNomina = data.costo_nomina;
            serviceForm.reset();
            updatePreview();
            serviceMessage.textContent = 'Servicio agregado y totales actualizados.';
        } catch (error) {
            serviceMessage.classList.add('error');
            serviceMessage.textContent = error.message;
        } finally {
            submitButton.disabled = false;
        }
    });

    billingForm.addEventListener('submit', async function (event) {
        event.preventDefault();
        saveMessage.classList.remove('error');
        saveMessage.textContent = 'Guardando…';
        try {
            const response = await fetch(root.dataset.updateUrl, {
                method: 'POST',
                headers: {
                    'X-CSRFToken': csrf,
                    'X-Requested-With': 'XMLHttpRequest',
                },
                body: new FormData(billingForm),
                credentials: 'same-origin',
            });
            const data = await response.json();
            if (!response.ok || !data.ok) {
                throw new Error(data.error || 'Revisa los datos del formulario.');
            }
            finance.dataset.totalMateriales = data.total_materiales;
            finance.dataset.manoObra = data.mano_obra;
            if (data.costo_nomina !== null) finance.dataset.costoNomina = data.costo_nomina;
            saveMessage.textContent = 'Prefactura generada. Redirigiendo a Facturación…';
            window.location.href = data.redirect_url;
        } catch (error) {
            saveMessage.classList.add('error');
            saveMessage.textContent = error.message || 'No se pudo guardar. Comprueba tu conexión e inténtalo de nuevo.';
        }
    });

    updateProductCost();
    updateDatalist(serviceDatalist, serviceOptions, '');
    updatePreview();
});
