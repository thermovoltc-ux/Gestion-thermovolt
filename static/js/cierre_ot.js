document.addEventListener('DOMContentLoaded', function() {
    var infoBtn = document.getElementById('infoOtBtn');
    var infoModal = document.getElementById('infoOtModal');
    var closeInfo = document.getElementById('closeInfoOtModal');
    if (infoBtn && infoModal && closeInfo) {
        infoBtn.addEventListener('click', function() {
            infoModal.style.display = 'block';
        });
        closeInfo.addEventListener('click', function() {
            infoModal.style.display = 'none';
        });
        window.addEventListener('click', function(event) {
            if (event.target === infoModal) {
                infoModal.style.display = 'none';
            }
        });
    }
});

document.addEventListener('DOMContentLoaded', function() {
    console.log('DOM cargado, inicializando firmas...');

    const canvasTecnico = document.getElementById('signature-canvas-tecnico');
    const canvasReceptor = document.getElementById('signature-canvas-receptor');

    if (!canvasTecnico) {
        console.error('Canvas del técnico no encontrado');
        return;
    }
    if (!canvasReceptor) {
        console.error('Canvas del receptor no encontrado');
        return;
    }

    function setupCanvasBackground(canvas) {
        const ctx = canvas.getContext('2d');
        ctx.fillStyle = 'white';
        ctx.fillRect(0, 0, canvas.width, canvas.height);
    }

    setupCanvasBackground(canvasTecnico);
    const signaturePadTecnico = new SignaturePad(canvasTecnico, {
        minWidth: 1,
        maxWidth: 3,
        penColor: 'rgb(0,0,0)',
        backgroundColor: 'rgb(255,255,255)'
    });
    console.log('✅ SignaturePad técnico inicializado:', signaturePadTecnico);
    console.log('Canvas técnico visible:', canvasTecnico.offsetWidth > 0 && canvasTecnico.offsetHeight > 0);

    const clearButtonTecnico = document.getElementById('clear-signature-tecnico');
    clearButtonTecnico.addEventListener('click', function() {
        signaturePadTecnico.clear();
        setupCanvasBackground(canvasTecnico);
        console.log('Firma del técnico limpiada');
    });

    setupCanvasBackground(canvasReceptor);
    const signaturePadReceptor = new SignaturePad(canvasReceptor, {
        minWidth: 1,
        maxWidth: 3,
        penColor: 'rgb(0,0,0)',
        backgroundColor: 'rgb(255,255,255)'
    });
    console.log('✅ SignaturePad receptor inicializado:', signaturePadReceptor);
    console.log('Canvas receptor visible:', canvasReceptor.offsetWidth > 0 && canvasReceptor.offsetHeight > 0);
    const clearButtonReceptor = document.getElementById('clear-signature-receptor');
    clearButtonReceptor.addEventListener('click', function() {
        signaturePadReceptor.clear();
        setupCanvasBackground(canvasReceptor);
    });

    const signatureOverlay = document.getElementById('signature-overlay');
    const overlayCanvas = document.getElementById('signature-canvas-overlay');
    const overlayTitle = document.getElementById('overlay-title');
    const closeOverlayBtn = document.getElementById('close-signature-overlay');
    const saveOverlayBtn = document.getElementById('save-signature-overlay');
    const clearOverlayBtn = document.getElementById('clear-signature-overlay');
    let overlayPad;
    let currentSignType = null;

    function resizeOverlayCanvas() {
        const ratio = Math.max(window.devicePixelRatio || 1, 1);
        const width = overlayCanvas.offsetWidth;
        const height = overlayCanvas.offsetHeight;
        overlayCanvas.width = Math.round(width * ratio);
        overlayCanvas.height = Math.round(height * ratio);
        const ctx = overlayCanvas.getContext('2d');
        ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
        ctx.fillStyle = 'white';
        ctx.fillRect(0, 0, overlayCanvas.offsetWidth, overlayCanvas.offsetHeight);
    }

    function openSignatureOverlay(type) {
        currentSignType = type;
        overlayTitle.textContent = type === 'tecnico' ? 'Firma del Técnico' : 'Firma de la Persona que Recibe';

        signatureOverlay.style.display = 'flex';

        requestAnimationFrame(() => {
            overlayCanvas.style.transform = 'none';
            overlayCanvas.style.width = '100%';
            overlayCanvas.style.height = '100%';
            resizeOverlayCanvas();

            overlayPad = new SignaturePad(overlayCanvas, {
                minWidth: 2,
                maxWidth: 4,
                penColor: 'rgb(0,0,0)',
                backgroundColor: 'rgb(255,255,255)'
            });

            const sourcePad = type === 'tecnico' ? signaturePadTecnico : signaturePadReceptor;
            if (!sourcePad.isEmpty()) {
                overlayPad.fromDataURL(sourcePad.toDataURL());
            } else {
                overlayPad.clear();
            }
        });
    }

    function closeSignatureOverlay() {
        signatureOverlay.style.display = 'none';
        overlayCanvas.style.transform = 'none';
        overlayCanvas.style.width = '100%';
        overlayCanvas.style.height = '100%';
    }

    document.querySelectorAll('.cierre-ot-mobile-sign-btn').forEach(function(button) {
        button.addEventListener('click', function() {
            openSignatureOverlay(this.dataset.sign);
        });
    });

    closeOverlayBtn.addEventListener('click', closeSignatureOverlay);

    clearOverlayBtn.addEventListener('click', function() {
        if (overlayPad) {
            overlayPad.clear();
            const ctx = overlayCanvas.getContext('2d');
            ctx.fillStyle = 'white';
            ctx.fillRect(0, 0, overlayCanvas.width, overlayCanvas.height);
        }
    });

    saveOverlayBtn.addEventListener('click', function() {
        if (!overlayPad || overlayPad.isEmpty()) {
            return;
        }

        const dataURL = overlayPad.toDataURL();
        if (currentSignType === 'tecnico') {
            signaturePadTecnico.clear();
            setupCanvasBackground(canvasTecnico);
            signaturePadTecnico.fromDataURL(dataURL);
            firmaTecnicoTextarea.value = dataURL;
        } else {
            signaturePadReceptor.clear();
            setupCanvasBackground(canvasReceptor);
            signaturePadReceptor.fromDataURL(dataURL);
            firmaReceptorTextarea.value = dataURL;
        }

        scheduleDraftSave();
        closeSignatureOverlay();
    });

    const form = document.querySelector('form');
    if (!form) {
        console.error('Formulario no encontrado');
        return;
    }

    const firmaTecnicoTextarea = document.getElementById('firma-tecnico-data');
    const firmaReceptorTextarea = document.getElementById('firma-receptor-data');
    const submitButton = document.getElementById('submit-cierre-ot');
    const statusDiv = document.getElementById('cierre-ot-status');
    let formSubmitting = false;

    if (!firmaTecnicoTextarea) {
        console.error('Textarea de firma del técnico no encontrado');
        return;
    }
    if (!firmaReceptorTextarea) {
        console.error('Textarea de firma del receptor no encontrado');
        return;
    }

    if (!submitButton) {
        console.error('Botón de envío no encontrado');
        return;
    }

    console.log('Todos los elementos del DOM encontrados correctamente');

    const imageInputs = Array.from(form.querySelectorAll(
        'input[type="file"][name="imagenes_antes"], input[type="file"][name="imagenes_despues"]'
    ));
    const pendingImageInputs = new Set();
    const pendingImageBatches = new Map();
    const imageSyncErrors = new Set();
    const imageStatusElements = new Map();
    const imageGalleryElements = new Map();
    const imageFallbackFields = new Map();
    const imageStates = new Map();
    let imageCompressionQueue = Promise.resolve();
    const maxImageDimension = 1280;
    const jpegQuality = 0.72;
    const maxImageBytes = 15 * 1024 * 1024;
    const imageExtensions = /\.(jpe?g|png|webp|heic|heif)$/i;

    function formatFileSize(bytes) {
        if (bytes < 1024 * 1024) {
            return `${Math.round(bytes / 1024)} KB`;
        }
        return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
    }

    function setImageStatus(input, message, type) {
        const status = imageStatusElements.get(input);
        if (!status) {
            return;
        }

        status.replaceChildren(document.createTextNode(message));
        status.hidden = !message;
        status.className = `cierre-ot-alert cierre-ot-alert-${type}`;
    }

    function fileIdentity(file) {
        return `${file.name}\u0000${file.size}\u0000${file.lastModified}`;
    }

    function imageFileError(file) {
        if (!file.size) {
            return 'El archivo está vacío.';
        }
        if (file.size > maxImageBytes) {
            return `El archivo supera el máximo de ${formatFileSize(maxImageBytes)}.`;
        }
        if (!(file.type && file.type.startsWith('image/')) && !imageExtensions.test(file.name)) {
            return 'El archivo no tiene un tipo o extensión de imagen permitidos.';
        }
        return '';
    }

    function setInputFiles(input) {
        const state = imageStates.get(input);
        const transfer = new DataTransfer();
        state.entries.forEach(entry => transfer.items.add(entry.file));
        input.files = transfer.files;

        const fallbackField = imageFallbackFields.get(input);
        if (fallbackField) {
            fallbackField.value = JSON.stringify(
                state.entries.map(entry => Boolean(entry.normalizeOnServer))
            );
        }
        imageSyncErrors.delete(input);
    }

    function updateImageSummary(input, type, message) {
        const state = imageStates.get(input);
        const label = input.name === 'imagenes_antes' ? 'antes' : 'después';
        const totalSize = state.entries.reduce((total, entry) => total + entry.file.size, 0);
        state.summary.textContent = `${state.entries.length} fotos de ${label} listas — tamaño total: ${formatFileSize(totalSize)}.`;
        const rejectedMessage = state.rejectedFiles.length
            ? ` Se rechazaron archivos inválidos: ${state.rejectedFiles.join(' ')}`
            : '';
        setImageStatus(
            input,
            `${message || state.summary.textContent}${rejectedMessage}`,
            state.rejectedFiles.length ? 'warning' : (type || 'success')
        );
    }

    function renderImageGallery(input) {
        const state = imageStates.get(input);
        const gallery = imageGalleryElements.get(input);
        gallery.replaceChildren();

        state.entries.forEach(function(entry, index) {
            const card = document.createElement('div');
            card.className = 'cierre-ot-image-card';

            if (entry.previewUrl) {
                const preview = document.createElement('img');
                preview.src = entry.previewUrl;
                preview.alt = `Vista previa ${index + 1}: ${entry.file.name}`;
                preview.loading = 'lazy';
                card.appendChild(preview);
            }

            const number = document.createElement('span');
            number.className = 'cierre-ot-image-number';
            number.textContent = `#${index + 1}`;
            card.appendChild(number);

            const details = document.createElement('span');
            details.className = 'cierre-ot-image-name';
            details.textContent = `${entry.file.name} — ${formatFileSize(entry.file.size)}${entry.normalizeOnServer ? ' — original para normalizar' : ''}`;
            details.title = details.textContent;
            card.appendChild(details);

            const removeButton = document.createElement('button');
            removeButton.type = 'button';
            removeButton.className = 'cierre-ot-image-remove';
            removeButton.textContent = '✕';
            removeButton.setAttribute('aria-label', `Quitar foto ${index + 1}: ${entry.file.name}`);
            removeButton.addEventListener('click', function() {
                const entryIndex = state.entries.indexOf(entry);
                if (entryIndex < 0) {
                    return;
                }
                if (entry.previewUrl) {
                    URL.revokeObjectURL(entry.previewUrl);
                }
                state.entries.splice(entryIndex, 1);
                try {
                    setInputFiles(input);
                } catch (error) {
                    imageSyncErrors.add(input);
                    setImageStatus(input, `No se pudo actualizar la lista de fotos: ${error.message}`, 'error');
                }
                renderImageGallery(input);
                updateImageSummary(input);
            });
            card.appendChild(removeButton);
            gallery.appendChild(card);
        });

        state.summary.className = 'cierre-ot-image-gallery-summary';
        gallery.appendChild(state.summary);

        const clearButton = document.createElement('button');
        clearButton.type = 'button';
        clearButton.className = 'cierre-ot-image-clear';
        clearButton.textContent = 'Vaciar sección';
        clearButton.disabled = state.entries.length === 0;
        clearButton.addEventListener('click', function() {
            state.entries.forEach(entry => {
                if (entry.previewUrl) {
                    URL.revokeObjectURL(entry.previewUrl);
                }
            });
            state.entries = [];
            try {
                setInputFiles(input);
            } catch (error) {
                imageSyncErrors.add(input);
                setImageStatus(input, `No se pudo vaciar la sección: ${error.message}`, 'error');
            }
            renderImageGallery(input);
            updateImageSummary(input);
        });
        gallery.appendChild(clearButton);
        updateImageSummary(input);
    }

    function loadImageFile(file) {
        return new Promise((resolve, reject) => {
            const image = new Image();
            const objectUrl = URL.createObjectURL(file);
            image.onload = function() {
                URL.revokeObjectURL(objectUrl);
                resolve(image);
            };
            image.onerror = function() {
                URL.revokeObjectURL(objectUrl);
                reject(new Error(`No se pudo leer "${file.name}" como imagen.`));
            };
            try {
                image.src = objectUrl;
            } catch (error) {
                URL.revokeObjectURL(objectUrl);
                reject(error);
            }
        });
    }

    function canvasToJpegBlob(canvas) {
        return new Promise((resolve, reject) => {
            try {
                canvas.toBlob(function(blob) {
                    if (blob) {
                        resolve(blob);
                    } else {
                        reject(new Error('El navegador no pudo exportar la imagen comprimida.'));
                    }
                }, 'image/jpeg', jpegQuality);
            } catch (error) {
                reject(error);
            }
        });
    }

    async function compressImageFile(file) {
        const image = await loadImageFile(file);
        if (!image.naturalWidth || !image.naturalHeight) {
            throw new Error(`La imagen "${file.name}" no tiene dimensiones válidas.`);
        }

        const scale = Math.min(
            1,
            maxImageDimension / Math.max(image.naturalWidth, image.naturalHeight)
        );
        const canvas = document.createElement('canvas');
        canvas.width = Math.max(1, Math.round(image.naturalWidth * scale));
        canvas.height = Math.max(1, Math.round(image.naturalHeight * scale));

        try {
            const context = canvas.getContext('2d');
            if (!context) {
                throw new Error('El navegador no pudo preparar el lienzo de compresión.');
            }
            context.drawImage(image, 0, 0, canvas.width, canvas.height);

            const blob = await canvasToJpegBlob(canvas);
            if (blob.size >= file.size) {
                return { file: file, reduced: false, normalizeOnServer: true };
            }

            const baseName = file.name.replace(/\.[^.]+$/, '') || 'foto';
            return {
                file: new File([blob], `${baseName}.jpg`, {
                    type: 'image/jpeg',
                    lastModified: file.lastModified
                }),
                reduced: true,
                normalizeOnServer: false
            };
        } finally {
            canvas.width = 0;
            canvas.height = 0;
        }
    }

    async function compressSelectedImages(input, entries) {
        try {
            for (let index = 0; index < entries.length; index += 1) {
                const entry = entries[index];
                setImageStatus(
                    input,
                    `Comprimiendo foto ${index + 1} de ${entries.length}...`,
                    'info'
                );

                try {
                    const result = await compressImageFile(entry.file);
                    if (result.file !== entry.file) {
                        if (entry.previewUrl) {
                            URL.revokeObjectURL(entry.previewUrl);
                        }
                        entry.file = result.file;
                        entry.previewUrl = URL.createObjectURL(result.file);
                    }
                    entry.normalizeOnServer = result.normalizeOnServer;
                } catch (error) {
                    entry.normalizeOnServer = true;
                    console.warn(
                        `Se conservará el original "${entry.file.name}" para normalizarlo en el servidor:`,
                        error
                    );
                }
            }
        } catch (error) {
            entries.forEach(entry => {
                entry.normalizeOnServer = true;
            });
            console.error('Error preparando las fotos; se conservarán los originales:', error);
            setImageStatus(
                input,
                `Se conservarán las fotos originales para normalizarlas en el servidor. ${error.message}`,
                'warning'
            );
        } finally {
            try {
                setInputFiles(input);
                renderImageGallery(input);
                const originalCount = imageStates.get(input).entries.filter(
                    entry => entry.normalizeOnServer
                ).length;
                const label = input.name === 'imagenes_antes' ? 'antes' : 'después';
                const originalMessage = originalCount
                    ? ` ${originalCount} foto(s) se enviarán originales para normalizar en el servidor.`
                    : '';
                updateImageSummary(
                    input,
                    'success',
                    `${imageStates.get(input).summary.textContent}${originalMessage}`
                );
            } catch (error) {
                imageSyncErrors.add(input);
                setImageStatus(input, `No se pudo sincronizar la lista de fotos: ${error.message}`, 'error');
            }

            const remainingBatches = (pendingImageBatches.get(input) || 1) - 1;
            if (remainingBatches <= 0) {
                pendingImageBatches.delete(input);
                pendingImageInputs.delete(input);
            } else {
                pendingImageBatches.set(input, remainingBatches);
            }
            if (!formSubmitting) {
                submitButton.disabled = pendingImageInputs.size > 0;
            }
        }
    }

    imageInputs.forEach(input => {
        const section = input.closest('.cierre-ot-image-upload-section');
        const status = document.createElement('div');
        status.className = 'cierre-ot-alert cierre-ot-alert-info';
        status.hidden = true;
        status.setAttribute('role', 'status');
        status.setAttribute('aria-live', 'polite');
        status.style.marginTop = '10px';

        const gallery = section.querySelector(`[data-image-gallery="${input.name}"]`);
        const fallbackField = form.querySelector(`[name="${input.name}_originales"]`);
        const summary = document.createElement('span');
        const state = { entries: [], rejectedFiles: [], summary: summary };
        imageStatusElements.set(input, status);
        imageGalleryElements.set(input, gallery);
        imageFallbackFields.set(input, fallbackField);
        imageStates.set(input, state);
        input.closest('.cierre-ot-form-group').insertAdjacentElement('afterend', status);
        renderImageGallery(input);

        input.addEventListener('change', function() {
            const selectedFiles = Array.from(input.files || []);

            if (!selectedFiles.length) {
                try {
                    setInputFiles(input);
                    renderImageGallery(input);
                    updateImageSummary(input);
                } catch (error) {
                    imageSyncErrors.add(input);
                    setImageStatus(input, `No se pudo restaurar la lista acumulada: ${error.message}`, 'error');
                }
                return;
            }

            const existingKeys = new Set(
                imageStates.get(input).entries.map(entry => entry.identity)
            );
            const newEntries = [];
            const rejectedFiles = [];
            imageStates.get(input).rejectedFiles = rejectedFiles;

            selectedFiles.forEach(file => {
                const error = imageFileError(file);
                if (error) {
                    rejectedFiles.push(`${file.name}: ${error}`);
                    return;
                }

                const identity = fileIdentity(file);
                if (existingKeys.has(identity)) {
                    return;
                }
                existingKeys.add(identity);
                const entry = {
                    file: file,
                    identity: identity,
                    normalizeOnServer: true,
                    previewUrl: URL.createObjectURL(file)
                };
                imageStates.get(input).entries.push(entry);
                newEntries.push(entry);
            });

            try {
                setInputFiles(input);
                renderImageGallery(input);
            } catch (error) {
                imageSyncErrors.add(input);
                setImageStatus(input, `No se pudo sincronizar la lista de fotos: ${error.message}`, 'error');
                return;
            }

            if (!newEntries.length) {
                const message = rejectedFiles.length
                    ? imageStates.get(input).summary.textContent
                    : 'Esas fotos ya estaban agregadas en esta sección.';
                updateImageSummary(input, rejectedFiles.length ? 'warning' : 'success', message);
                return;
            }

            pendingImageInputs.add(input);
            pendingImageBatches.set(input, (pendingImageBatches.get(input) || 0) + 1);
            submitButton.disabled = true;
            const label = input.name === 'imagenes_antes' ? 'antes' : 'después';
            setImageStatus(input, `Comprimiendo ${newEntries.length} foto(s) nuevas de ${label}...`, 'info');

            const task = imageCompressionQueue.then(
                () => compressSelectedImages(input, newEntries),
                () => compressSelectedImages(input, newEntries)
            );
            imageCompressionQueue = task.catch(error => {
                console.error('Error inesperado en la cola de compresión:', error);
            });

            if (rejectedFiles.length) {
                setImageStatus(input, `Se rechazaron archivos inválidos: ${rejectedFiles.join(' ')}`, 'warning');
            }
        });
    });

    const draftContainer = document.querySelector('.cierre-ot-form-container[data-ot-id]');
    const draftOtId = draftContainer ? draftContainer.dataset.otId : '';
    const draftUserId = draftContainer ? draftContainer.dataset.userId : '';
    const draftStorageKey = draftOtId && draftUserId
        ? `borrador_cierre_ot_${draftUserId}_${draftOtId}`
        : '';
    const pendingDraftKeyName = 'cierre_ot_pending_draft_key';
    const materialModalFieldIds = [
        'buscar-material-unificado',
        'producto-almacen-material',
        'input-cantidad',
        'input-costo-real',
        'input-observaciones-material'
    ];
    const draftStatus = document.createElement('small');
    draftStatus.setAttribute('role', 'status');
    draftStatus.setAttribute('aria-live', 'polite');
    draftStatus.style.display = 'block';
    draftStatus.style.minHeight = '1em';
    draftStatus.style.marginBottom = '8px';
    draftStatus.style.color = '#64748b';
    if (statusDiv) {
        statusDiv.insertAdjacentElement('beforebegin', draftStatus);
    } else {
        form.appendChild(draftStatus);
    }

    let isRestoringDraft = false;
    let draftSaveTimer = null;

    function showDraftStatus(message, isError) {
        draftStatus.textContent = message;
        draftStatus.style.color = isError ? '#b91c1c' : '#64748b';
    }

    function isDraftControl(control) {
        return control.name
            && control.name !== 'csrfmiddlewaretoken'
            && control.name !== 'operation_id'
            && control.name !== 'firma_digital'
            && control.name !== 'firma_receptor'
            && control.type !== 'file'
            && !['submit', 'button', 'reset'].includes(control.type);
    }

    function collectDraftFields() {
        const fields = {};
        Array.from(form.elements).forEach(function(control) {
            if (!isDraftControl(control)) {
                return;
            }

            const entry = {
                type: control.type || control.tagName.toLowerCase(),
                value: control.value
            };
            if (control.type === 'checkbox' || control.type === 'radio') {
                entry.checked = control.checked;
            }
            if (control.tagName === 'SELECT' && control.multiple) {
                entry.selectedValues = Array.from(control.selectedOptions, option => option.value);
            }
            if (!fields[control.name]) {
                fields[control.name] = [];
            }
            fields[control.name].push(entry);
        });
        return fields;
    }

    function collectMaterialModalFields() {
        const fields = {};
        materialModalFieldIds.forEach(function(id) {
            const control = document.getElementById(id);
            if (control) {
                fields[id] = {
                    value: control.value,
                    disabled: control.disabled
                };
            }
        });
        return fields;
    }

    function restoreMaterialModalFields(fields) {
        if (!fields || typeof fields !== 'object') {
            return;
        }
        materialModalFieldIds.forEach(function(id) {
            const control = document.getElementById(id);
            const savedField = fields[id];
            if (!control || !savedField || typeof savedField !== 'object') {
                return;
            }
            if (typeof savedField.value === 'string') {
                control.value = savedField.value;
            }
            if (typeof savedField.disabled === 'boolean') {
                control.disabled = savedField.disabled;
            }
        });
    }

    function saveDraft() {
        if (!draftStorageKey) {
            showDraftStatus('No se pudo identificar esta OT para guardar el borrador.', true);
            console.error('Falta el identificador de usuario u OT para guardar el borrador local.');
            return false;
        }

        const draft = {
            version: 1,
            savedAt: new Date().toISOString(),
            fields: collectDraftFields(),
            materialModal: collectMaterialModalFields(),
            signatures: {
                tecnico: firmaTecnicoTextarea.value,
                receptor: firmaReceptorTextarea.value
            }
        };

        try {
            localStorage.setItem(draftStorageKey, JSON.stringify(draft));
            showDraftStatus('Borrador guardado automáticamente.', false);
            return true;
        } catch (error) {
            console.error('No se pudo guardar el borrador local del cierre de OT:', error);
            showDraftStatus('No se pudo guardar el borrador local en este navegador.', true);
            return false;
        }
    }

    function syncSignatureField(signaturePad, textarea) {
        if (!signaturePad.isEmpty()) {
            textarea.value = signaturePad.toDataURL();
        }
    }

    function scheduleDraftSave() {
        if (isRestoringDraft) {
            return;
        }
        syncSignatureField(signaturePadTecnico, firmaTecnicoTextarea);
        syncSignatureField(signaturePadReceptor, firmaReceptorTextarea);
        showDraftStatus('Guardando borrador...', false);
        if (draftSaveTimer) {
            clearTimeout(draftSaveTimer);
        }
        draftSaveTimer = setTimeout(function() {
            draftSaveTimer = null;
            saveDraft();
        }, 400);
    }

    function restoreDraftFields(fields) {
        const fieldIndexes = {};
        Array.from(form.elements).forEach(function(control) {
            if (!isDraftControl(control)) {
                return;
            }

            const index = fieldIndexes[control.name] || 0;
            fieldIndexes[control.name] = index + 1;
            const entries = fields[control.name];
            const entry = Array.isArray(entries) ? entries[index] : null;
            if (!entry || typeof entry !== 'object') {
                return;
            }

            if (control.type === 'checkbox' || control.type === 'radio') {
                control.checked = Boolean(entry.checked);
            } else if (control.tagName === 'SELECT' && control.multiple) {
                const selectedValues = new Set(entry.selectedValues || []);
                Array.from(control.options).forEach(option => {
                    option.selected = selectedValues.has(option.value);
                });
            } else if (typeof entry.value === 'string') {
                control.value = entry.value;
            }
        });
    }

    async function restoreDraft() {
        if (!draftStorageKey) {
            return;
        }

        let draft;
        try {
            const serializedDraft = localStorage.getItem(draftStorageKey);
            if (!serializedDraft) {
                return;
            }
            draft = JSON.parse(serializedDraft);
            if (!draft || draft.version !== 1 || !draft.fields || typeof draft.fields !== 'object') {
                throw new Error('El borrador guardado no tiene un formato compatible.');
            }
        } catch (error) {
            console.error('No se pudo leer el borrador local del cierre de OT:', error);
            showDraftStatus('No se pudo leer el borrador guardado.', true);
            try {
                localStorage.removeItem(draftStorageKey);
            } catch (removeError) {
                console.error('No se pudo eliminar el borrador local inválido:', removeError);
            }
            return;
        }

        const hasValidationErrors = Boolean(form.querySelector('.cierre-ot-alert-error'));
        if (hasValidationErrors) {
            try {
                sessionStorage.removeItem(pendingDraftKeyName);
            } catch (error) {
                console.error('No se pudo limpiar el indicador temporal del borrador:', error);
            }
        } else if (!window.confirm('Se encontró un borrador local para esta OT. ¿Deseas recuperarlo?')) {
            try {
                localStorage.removeItem(draftStorageKey);
                showDraftStatus('Se descartó el borrador local.', false);
            } catch (error) {
                console.error('No se pudo eliminar el borrador local rechazado:', error);
                showDraftStatus('No se pudo eliminar el borrador local rechazado.', true);
                return;
            }
            try {
                sessionStorage.removeItem(pendingDraftKeyName);
            } catch (error) {
                console.error('No se pudo limpiar el indicador del borrador rechazado:', error);
            }
            return;
        }

        isRestoringDraft = true;
        try {
            restoreDraftFields(draft.fields);
            restoreMaterialModalFields(draft.materialModal);
            const signatures = draft.signatures || {};
            const technicianSignature = typeof signatures.tecnico === 'string'
                ? signatures.tecnico
                : '';
            const receiverSignature = typeof signatures.receptor === 'string'
                ? signatures.receptor
                : '';

            firmaTecnicoTextarea.value = technicianSignature;
            firmaReceptorTextarea.value = receiverSignature;
            signaturePadTecnico.clear();
            signaturePadReceptor.clear();
            if (technicianSignature) {
                await signaturePadTecnico.fromDataURL(technicianSignature);
            }
            if (receiverSignature) {
                await signaturePadReceptor.fromDataURL(receiverSignature);
            }
            showDraftStatus(
                'Borrador recuperado. Las fotos y facturas adjuntas deben seleccionarse nuevamente.',
                false
            );
        } catch (error) {
            console.error('No se pudo restaurar por completo el borrador del cierre de OT:', error);
            showDraftStatus('No se pudo restaurar por completo el borrador.', true);
        } finally {
            isRestoringDraft = false;
        }
    }

    form.addEventListener('input', function(event) {
        if (event.target.type !== 'file') {
            scheduleDraftSave();
        }
    });
    form.addEventListener('change', function(event) {
        if (event.target.type !== 'file') {
            scheduleDraftSave();
        }
    });

    [canvasTecnico, canvasReceptor].forEach(function(canvas) {
        ['pointerup', 'mouseup', 'touchend'].forEach(function(eventName) {
            canvas.addEventListener(eventName, function() {
                scheduleDraftSave();
            });
        });
    });
    clearButtonTecnico.addEventListener('click', function() {
        firmaTecnicoTextarea.value = '';
        scheduleDraftSave();
    });
    clearButtonReceptor.addEventListener('click', function() {
        firmaReceptorTextarea.value = '';
        scheduleDraftSave();
    });
    window.addEventListener('pagehide', saveDraft);
    const materialModal = document.getElementById('modal-agregar-material');
    if (materialModal) {
        new MutationObserver(scheduleDraftSave).observe(materialModal, {
            attributes: true,
            attributeFilter: ['hidden']
        });
    }
    restoreDraft();

    form.addEventListener('submit', function(e) {
        try {
            imageInputs.forEach(setInputFiles);
        } catch (error) {
            e.preventDefault();
            imageInputs.forEach(input => imageSyncErrors.add(input));
            if (statusDiv) {
                statusDiv.textContent = `No se pudo preparar la lista completa de fotos: ${error.message}`;
            }
            return;
        }

        if (pendingImageInputs.size > 0) {
            e.preventDefault();
            if (statusDiv) {
                statusDiv.textContent = 'Espera a que termine la compresión de las fotos antes de enviar.';
            }
            return;
        }

        if (imageSyncErrors.size > 0) {
            e.preventDefault();
            if (statusDiv) {
                statusDiv.textContent = 'No se pudo sincronizar la lista de fotos. Vuelve a seleccionar las fotos afectadas antes de enviar.';
            }
            return;
        }

        if (formSubmitting) {
            console.log('Intento de envío duplicado bloqueado');
            e.preventDefault();
            return;
        }

        try {
            formSubmitting = true;
            console.log('Formulario enviado - iniciando procesamiento de firmas');

            if (!signaturePadTecnico.isEmpty()) {
                const dataURLTecnico = signaturePadTecnico.toDataURL();
                firmaTecnicoTextarea.value = dataURLTecnico;
                console.log('Firma del técnico guardada en textarea, longitud:', dataURLTecnico.length);
            } else {
                firmaTecnicoTextarea.value = '';
                console.log('Firma del técnico está vacía');
            }

            if (!signaturePadReceptor.isEmpty()) {
                const dataURLReceptor = signaturePadReceptor.toDataURL();
                firmaReceptorTextarea.value = dataURLReceptor;
                console.log('Firma del receptor guardada en textarea, longitud:', dataURLReceptor.length);
            } else {
                firmaReceptorTextarea.value = '';
                console.log('Firma del receptor está vacía');
            }

            if (draftSaveTimer) {
                clearTimeout(draftSaveTimer);
                draftSaveTimer = null;
            }
            if (saveDraft()) {
                try {
                    sessionStorage.setItem(pendingDraftKeyName, draftStorageKey);
                } catch (error) {
                    console.error('No se pudo registrar la limpieza del borrador tras el envío:', error);
                    showDraftStatus('El borrador quedará guardado localmente hasta que se confirme el envío.', true);
                }
            }

            console.log('Firmas procesadas, permitiendo envío nativo del formulario');

            if (statusDiv) {
                statusDiv.textContent = 'El informe está siendo procesado. No cierre esta página ni vuelva a presionar el botón.';
            }
            submitButton.disabled = true;
            submitButton.textContent = 'Procesando informe...';
        } catch (error) {
            console.error('Error procesando formulario:', error);
            formSubmitting = false;
            e.preventDefault();
            alert('Error procesando el formulario: ' + error.message);
        }
    });

    submitButton.addEventListener('click', function(e) {
        if (formSubmitting) {
            e.preventDefault();
            console.log('Doble clic bloqueado');
        }
    });

    function actualizarEstadoInforme() {
        const operationInput = document.getElementById('operation-id');
        if (!operationInput) {
            return;
        }
        const operationId = operationInput.value;
        if (!operationId) {
            return;
        }

        const otId = document.querySelector('[data-ot-id]')?.dataset.otId;
        if (!otId) {
            return;
        }

        const statusUrl = `/Gestion_ot/informes/estado/${otId}/${encodeURIComponent(operationId)}/`;
        fetch(statusUrl)
            .then(response => {
                if (!response.ok) {
                    throw new Error('HTTP ' + response.status);
                }
                return response.json();
            })
            .then(data => {
                const statusDiv = document.getElementById('cierre-ot-status');
                if (!statusDiv) return;

                const isError = data.estado === 'ERROR';
                statusDiv.replaceChildren();
                statusDiv.style.color = isError ? '#b91c1c' : '#1f2937';

                const statusMessage = document.createElement('div');
                statusMessage.textContent = `Estado: ${data.estado.replace(/_/g, ' ')} - ${data.mensaje}`;
                statusDiv.appendChild(statusMessage);

                if (isError && data.last_error) {
                    const errorDetail = document.createElement('div');
                    errorDetail.textContent = `Detalle: ${data.last_error}`;
                    statusDiv.appendChild(errorDetail);
                }

                if (data.puede_reintentar && data.url_reintentar) {
                    const retryButton = document.createElement('button');
                    retryButton.type = 'button';
                    retryButton.textContent = 'Reintentar procesamiento';
                    retryButton.style.marginTop = '8px';
                    retryButton.addEventListener('click', function() {
                        retryButton.disabled = true;
                        retryButton.textContent = 'Encolando reintento...';
                        fetch(data.url_reintentar, {
                            method: 'POST',
                            headers: {
                                'X-CSRFToken': form.querySelector('[name=csrfmiddlewaretoken]')?.value || ''
                            }
                        })
                            .then(response => response.json().then(result => {
                                if (!response.ok) {
                                    throw new Error(result.error || `HTTP ${response.status}`);
                                }
                                return result;
                            }))
                            .then(() => {
                                statusDiv.textContent = 'Reintento manual en cola.';
                                statusDiv.style.color = '#1f2937';
                                actualizarEstadoInforme();
                            })
                            .catch(error => {
                                console.error('Error reintentando el informe:', error);
                                statusDiv.textContent = `No se pudo reintentar el informe: ${error.message}`;
                                statusDiv.style.color = '#b91c1c';
                            });
                    });
                    statusDiv.appendChild(retryButton);
                }

                if (['ENVIADO', 'ERROR'].includes(data.estado)) {
                    const submitButton = document.getElementById('submit-cierre-ot');
                    if (submitButton) {
                        submitButton.disabled = false;
                        submitButton.textContent = 'Guardar y enviar informe';
                    }
                }
            })
            .catch(error => {
                console.error('Error consultando estado del informe:', error);
            });
    }

    const operationInput = document.getElementById('operation-id');
    if (operationInput && operationInput.value) {
        actualizarEstadoInforme();
        setInterval(actualizarEstadoInforme, 10000);
    }
});
