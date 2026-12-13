document.addEventListener('DOMContentLoaded', function () {
    const addModal = document.getElementById('modal-agregar-material');
    const searchInput = document.getElementById('buscar-material-unificado');
    const materialsList = document.getElementById('materiales-catalogo');
    if (!addModal || !searchInput || !materialsList) {
        return;
    }

    const csrfToken = document.querySelector('[name=csrfmiddlewaretoken]')?.value || '';
    const pageContainer = document.querySelector('.cierre-ot-form-container[data-material-add-url]');
    const tableBody = document.getElementById('lista-materiales');
    const costInput = document.getElementById('input-costo-real');
    const warehouseProductInput = document.getElementById('producto-almacen-material');
    const warehouseInput = document.getElementById('bodega-origen-material');
    const stockOutput = document.getElementById('stock-disponible-material');
    const stockDataElement = document.getElementById('stock-productos-por-bodega');
    const stockByProductAndWarehouse = stockDataElement
        ? JSON.parse(stockDataElement.textContent)
        : {};
    const catalogPanel = addModal.querySelector('[data-materials-panel="catalog"]');
    const purchaseForm = addModal.querySelector('[data-quick-purchase-form]');
    const purchaseError = purchaseForm
        ? purchaseForm.querySelector('[data-purchase-error]')
        : null;
    const modeButtons = Array.from(addModal.querySelectorAll('[data-materials-mode]'));
    const quantityInput = document.getElementById('input-cantidad');
    const photoInput = document.getElementById('input-foto-factura');
    const observationInput = document.getElementById('input-observaciones-material');
    const addError = document.getElementById('error-material');
    const addButton = document.getElementById('btn-guardar-material');
    let activeTrigger = null;
    let requestInProgress = false;
    let purchaseRequestInProgress = false;
    const numberFormat = new Intl.NumberFormat('es-CO', {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
    });
    const catalogOptions = Array.from(materialsList.options);

    function normalizeSearchText(text) {
        return text.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLocaleLowerCase();
    }

    function updateMaterialSuggestions() {
        const query = normalizeSearchText(searchInput.value.trim());
        const matchingOptions = catalogOptions.filter(function (option) {
            return normalizeSearchText(option.value).includes(query);
        });
        materialsList.replaceChildren(...matchingOptions.map(option => option.cloneNode(true)));
    }

    function showModal(modal) {
        modal.hidden = false;
    }

    function hideModal(modal) {
        modal.hidden = true;
    }

    function setMaterialsMode(mode) {
        catalogPanel.hidden = mode !== 'catalog';
        purchaseForm.hidden = mode !== 'purchase';
        modeButtons.forEach(function (button) {
            const active = button.dataset.materialsMode === mode;
            button.classList.toggle('is-active', active);
            button.setAttribute('aria-pressed', active ? 'true' : 'false');
        });
    }

    function updateAvailableStock() {
        if (!stockOutput) return;
        const productId = warehouseProductInput.value;
        const productStocks = stockByProductAndWarehouse[productId] || {};
        const selectedWarehouse = warehouseInput.selectedOptions[0];
        if (!productId) {
            stockOutput.textContent = 'Selecciona un producto para consultar existencias.';
            return;
        }
        if (warehouseInput.value) {
            const stock = productStocks[warehouseInput.value] || '0';
            stockOutput.textContent = `Disponible en ${selectedWarehouse.textContent.trim()}: ${numberFormat.format(Number(stock))}.`;
            return;
        }
        const toolbag = Array.from(warehouseInput.options).find(
            option => option.dataset.bodegaTipo === 'MALETIN_TECNICO'
        );
        const principal = Array.from(warehouseInput.options).find(
            option => option.dataset.bodegaTipo === 'PRINCIPAL'
        );
        const bagStock = toolbag ? productStocks[toolbag.value] || '0' : null;
        const principalStock = principal ? productStocks[principal.value] || '0' : '0';
        stockOutput.textContent = toolbag
            ? `Maletín asignado: ${numberFormat.format(Number(bagStock))}; Bodega Principal: ${numberFormat.format(Number(principalStock))}. Se aplicará la selección automática al guardar.`
            : `Bodega Principal: ${numberFormat.format(Number(principalStock))}.`;
    }

    function displayErrors(target, payload) {
        if (payload && payload.errors) {
            target.textContent = Object.values(payload.errors)
                .flatMap(function (errors) {
                    return Array.isArray(errors) ? errors : [errors];
                })
                .map(function (error) {
                    return typeof error === 'string'
                        ? error
                        : (error && error.message) || JSON.stringify(error);
                })
                .join(' ');
        } else {
            target.textContent = (payload && (payload.error || payload.message))
                || 'No se pudo completar la operación.';
        }
    }

    function validateNumber(input, minimum) {
        const rawValue = input.value.trim();
        if (!rawValue) {
            return false;
        }
        const value = Number(rawValue);
        return Number.isFinite(value) && value >= minimum;
    }

    async function readResponse(response) {
        const payload = await response.json();
        if (!response.ok || !payload.ok) {
            throw payload;
        }
        return payload;
    }

    function appendMaterialRow(material) {
        if (!tableBody || tableBody.querySelector(`[data-material-ot-id="${material.id}"]`)) {
            return false;
        }
        const emptyRow = document.getElementById('sin-materiales');
        if (emptyRow) {
            emptyRow.remove();
        }

        const row = document.createElement('tr');
        row.dataset.materialOtId = material.id;
        const nameCell = document.createElement('td');
        const quantityCell = document.createElement('td');
        const costCell = document.createElement('td');
        const invoiceCell = document.createElement('td');
        const observationCell = document.createElement('td');
        nameCell.dataset.label = 'Material';
        quantityCell.dataset.label = 'Cantidad';
        costCell.dataset.label = 'Costo unitario real';
        invoiceCell.dataset.label = 'Factura';
        observationCell.dataset.label = 'Observaciones';
        nameCell.textContent = material.material;
        if (material.producto_almacen) {
            const warehouseProduct = document.createElement('small');
            warehouseProduct.textContent = `\nAlmacén: ${material.producto_almacen}`;
            nameCell.appendChild(warehouseProduct);
        }
        quantityCell.textContent = numberFormat.format(Number(material.cantidad));
        costCell.textContent = `$ ${numberFormat.format(Number(material.costo_real))}`;

        if (material.foto_url) {
            const link = document.createElement('a');
            link.href = material.foto_url;
            link.target = '_blank';
            link.rel = 'noopener';
            link.textContent = 'Ver factura';
            invoiceCell.appendChild(link);
        } else {
            invoiceCell.textContent = '—';
        }
        observationCell.textContent = material.observaciones || '—';

        row.append(nameCell, quantityCell, costCell, invoiceCell, observationCell);
        tableBody.appendChild(row);
        return true;
    }

    function openAddModal(trigger) {
        activeTrigger = trigger;
        const endpoint = trigger.dataset.materialAddUrl
            || (pageContainer && pageContainer.dataset.materialAddUrl);
        const createEndpoint = trigger.dataset.materialCreateUrl
            || (pageContainer && pageContainer.dataset.materialCreateUrl);
        const purchaseEndpoint = trigger.dataset.materialPurchaseUrl
            || (pageContainer && pageContainer.dataset.materialPurchaseUrl);
        addModal.dataset.materialAddUrl = endpoint || '';
        addModal.dataset.materialCreateUrl = createEndpoint || '';
        purchaseForm.action = purchaseEndpoint
            || purchaseForm.getAttribute('action')
            || '#';
        addError.textContent = '';
        if (purchaseError) purchaseError.textContent = '';
        setMaterialsMode('catalog');
        updateAvailableStock();
        showModal(addModal);
        searchInput.focus();
    }

    document.querySelectorAll('.btn-abrir-modal-material, #btn-abrir-modal-material')
        .forEach(function (trigger) {
            trigger.addEventListener('click', function () {
                openAddModal(trigger);
            });
        });

    document.getElementById('btn-cancelar-material').addEventListener('click', function () {
        hideModal(addModal);
    });
    modeButtons.forEach(function (button) {
        button.addEventListener('click', function () {
            setMaterialsMode(button.dataset.materialsMode);
        });
    });
    addModal.querySelector('[data-cancel-material-purchase]')
        .addEventListener('click', function () {
            hideModal(addModal);
        });

    purchaseForm.addEventListener('submit', async function (event) {
        event.preventDefault();
        if (purchaseRequestInProgress) return;

        if (purchaseError) purchaseError.textContent = '';
        const submitButton = purchaseForm.querySelector('[type="submit"]');
        if (submitButton) submitButton.disabled = true;
        purchaseRequestInProgress = true;

        try {
            const response = await fetch(purchaseForm.action, {
                method: 'POST',
                headers: {
                    'X-Requested-With': 'XMLHttpRequest',
                    'Accept': 'application/json',
                },
                body: new FormData(purchaseForm),
                credentials: 'same-origin',
            });
            let material;
            try {
                material = await response.json();
            } catch {
                throw { error: 'El servidor no devolvió una respuesta JSON válida.' };
            }
            if (!response.ok || !material.ok) {
                throw material;
            }

            appendMaterialRow(material);
            if (activeTrigger && activeTrigger.dataset.materialCount !== undefined) {
                const count = Number(activeTrigger.dataset.materialCount) + 1;
                activeTrigger.dataset.materialCount = String(count);
                activeTrigger.textContent = `➕ Materiales (${count})`;
            }
            purchaseForm.reset();
            const productInput = purchaseForm.querySelector('[name="producto"]');
            if (productInput) {
                productInput.dispatchEvent(new Event('change', { bubbles: true }));
            }
            hideModal(addModal);
        } catch (error) {
            if (purchaseError) {
                displayErrors(purchaseError, error);
            }
        } finally {
            purchaseRequestInProgress = false;
            if (submitButton) submitButton.disabled = false;
        }
    });

    function findMaterialOption(name) {
        const normalizedName = normalizeSearchText(name.trim());
        return catalogOptions.find(function (option) {
            return normalizeSearchText(option.value.trim()) === normalizedName;
        });
    }

    searchInput.addEventListener('input', function () {
        const selectedWarehouseOption = warehouseProductInput.selectedOptions[0];
        const linkedMaterialId = selectedWarehouseOption
            ? selectedWarehouseOption.dataset.materialId
            : '';
        const linkedMaterial = catalogOptions.find(
            option => option.dataset.id === linkedMaterialId
        );
        if (
            linkedMaterial
            && normalizeSearchText(searchInput.value.trim())
                !== normalizeSearchText(linkedMaterial.value.trim())
        ) {
            warehouseProductInput.value = '';
            costInput.disabled = false;
        }
        updateMaterialSuggestions();
        const option = findMaterialOption(searchInput.value);
        costInput.value = warehouseProductInput.value
            ? ''
            : (option ? option.dataset.costo : '');
    });

    warehouseProductInput.addEventListener('change', function () {
        const selectedOption = warehouseProductInput.selectedOptions[0];
        const linkedMaterialId = selectedOption
            ? selectedOption.dataset.materialId
            : '';
        costInput.disabled = Boolean(warehouseProductInput.value);
        costInput.value = '';
        if (!linkedMaterialId) {
            updateAvailableStock();
            return;
        }

        const linkedMaterial = catalogOptions.find(
            option => option.dataset.id === linkedMaterialId
        );
        if (!linkedMaterial) {
            addError.textContent = 'El material asociado no está disponible en el catálogo de esta OT.';
            warehouseProductInput.value = '';
            return;
        }

        searchInput.value = linkedMaterial.value;
        updateMaterialSuggestions();
        updateAvailableStock();
    });
    warehouseInput.addEventListener('change', updateAvailableStock);

    addButton.addEventListener('click', async function () {
        if (requestInProgress) {
            return;
        }
        addError.textContent = '';
        const materialName = searchInput.value.trim();
        if (!materialName) {
            addError.textContent = 'Escribe o selecciona un material.';
            searchInput.focus();
            return;
        }
        if (materialName.length > 150) {
            addError.textContent = 'El nombre del material no puede superar 150 caracteres.';
            searchInput.focus();
            return;
        }
        if (!validateNumber(quantityInput, 0.01)) {
            addError.textContent = 'Ingresa una cantidad válida, mayor que cero.';
            quantityInput.focus();
            return;
        }
        if (!warehouseProductInput.value && !validateNumber(costInput, 0)) {
            addError.textContent = 'Ingresa un costo real válido (cero o mayor).';
            costInput.focus();
            return;
        }

        addButton.disabled = true;
        requestInProgress = true;
        try {
            let materialId;
            const selectedWarehouseOption = warehouseProductInput.selectedOptions[0];
            const linkedMaterialId = selectedWarehouseOption
                ? selectedWarehouseOption.dataset.materialId
                : '';
            const linkedMaterialOption = linkedMaterialId
                ? catalogOptions.find(option => option.dataset.id === linkedMaterialId)
                : null;
            if (
                linkedMaterialId
                && (
                    !linkedMaterialOption
                    || normalizeSearchText(materialName)
                        !== normalizeSearchText(linkedMaterialOption.value.trim())
                )
            ) {
                throw new Error(
                    'El producto de almacén requiere su material asociado del catálogo.'
                );
            }
            const option = linkedMaterialOption || findMaterialOption(materialName);
            if (option) {
                materialId = option.dataset.id;
            } else {
                if (warehouseProductInput.value) {
                    throw new Error(
                        'Para descontar un producto de almacén, selecciona un material existente del catálogo.'
                    );
                }
                if (!addModal.dataset.materialCreateUrl) {
                    throw new Error('No está disponible la creación automática de materiales.');
                }
                const createResponse = await fetch(addModal.dataset.materialCreateUrl, {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json',
                        'X-CSRFToken': csrfToken,
                    },
                    credentials: 'same-origin',
                    body: JSON.stringify({
                        categoria: 'repuestos',
                        nombre: materialName,
                        costo_base: costInput.value,
                    }),
                });
                const createdMaterial = await readResponse(createResponse);
                materialId = String(createdMaterial.id);
                const createdOption = document.createElement('option');
                createdOption.value = createdMaterial.nombre;
                createdOption.dataset.id = materialId;
                createdOption.dataset.costo = createdMaterial.costo_base;
                createdOption.label = `${createdMaterial.codigo} — ${createdMaterial.nombre}`;
                catalogOptions.push(createdOption);
                updateMaterialSuggestions();
            }

            const formData = new FormData();
            formData.append('material', materialId);
            formData.append('producto_almacen', warehouseProductInput.value);
            formData.append('bodega_origen', warehouseInput.value);
            formData.append('cantidad', quantityInput.value);
            formData.append('costo_real', costInput.value);
            formData.append('observaciones', observationInput.value);
            if (photoInput.files[0]) {
                formData.append('foto_factura', photoInput.files[0]);
            }

            const response = await fetch(addModal.dataset.materialAddUrl, {
                method: 'POST',
                headers: { 'X-CSRFToken': csrfToken },
                body: formData,
                credentials: 'same-origin',
            });
            const material = await readResponse(response);
            appendMaterialRow(material);
            if (!material.duplicate && activeTrigger && activeTrigger.dataset.materialCount !== undefined) {
                const count = Number(activeTrigger.dataset.materialCount) + 1;
                activeTrigger.dataset.materialCount = String(count);
                activeTrigger.textContent = `➕ Materiales (${count})`;
            }
            quantityInput.value = '1';
            costInput.value = '';
            costInput.disabled = false;
            warehouseProductInput.value = '';
            warehouseInput.value = '';
            updateAvailableStock();
            photoInput.value = '';
            observationInput.value = '';
            searchInput.value = '';
            updateMaterialSuggestions();
            hideModal(addModal);
        } catch (error) {
            displayErrors(addError, error);
        } finally {
            requestInProgress = false;
            addButton.disabled = false;
        }
    });

    addModal.addEventListener('click', function (event) {
        if (event.target === addModal) hideModal(addModal);
    });

    document.addEventListener('keydown', function (event) {
        if (event.key === 'Escape' && !addModal.hidden) {
            hideModal(addModal);
        }
    });
});
